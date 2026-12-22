"""
Shared services every module uses: notifications, audit log, attachments,
document numbers. Modules call these instead of touching the models directly,
so behaviour stays the same everywhere.
"""

from __future__ import annotations

import os
from typing import Iterable

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import view_as
from .images import check_upload, shrink_image
from .models import Attachment, AuditLog, DocumentCounter, Notification, SystemSetting

# --- Notifications -------------------------------------------------------------


def notify(
    recipients: Iterable,
    message: str,
    url: str = "",
    module: str = "",
    actor=None,
    code: str = "",
    params: dict | None = None,
) -> int:
    """Create one notification per recipient. The actor never notifies themself.
    `recipients` may contain users or user IDs; duplicates are ignored.

    `code` + `params` let the frontend render the text in the reader's language
    (key "notifications.<code>"); `message` is the fallback shown when the key
    is missing."""
    actor_id = getattr(actor, "pk", None)
    ids = set()
    for r in recipients:
        if r is None:
            continue
        rid = getattr(r, "pk", r)
        if rid != actor_id:
            ids.add(rid)
    now = timezone.now()
    Notification.objects.bulk_create(
        [
            Notification(
                recipient_id=rid,
                actor=actor,
                module=module,
                code=code,
                params=params or {},
                message=message[:255],
                url=url,
                created_at=now,
            )
            for rid in ids
        ]
    )
    return len(ids)


def unread_count(user) -> int:
    if not user.is_authenticated:
        return 0
    return Notification.objects.filter(recipient=user, is_read=False).count()


# --- Audit log -----------------------------------------------------------------


def client_ip(request) -> str | None:
    if request is None:
        return None
    remote = request.META.get("REMOTE_ADDR")
    n = int(getattr(settings, "WORKHUB_TRUSTED_PROXIES", 0) or 0)
    if n <= 0:
        return remote
    # Only the entries appended by our own proxies can be trusted: take the
    # Nth one from the right. Anything the client put in front is ignored.
    parts = [p.strip() for p in (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",") if p.strip()]
    if len(parts) >= n:
        return parts[-n]
    return remote


def audit(actor, module: str, action: str, message: str, obj=None, request=None) -> AuditLog:
    entry = AuditLog(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        module=module,
        action=action,
        message=message[:500],
        ip_address=client_ip(request),
    )
    admin = view_as.acting_admin(request)
    if admin is not None:
        entry.acting_admin = admin
        entry.acting_admin_username = admin.get_username()
    if obj is not None:
        entry.content_type = ContentType.objects.get_for_model(obj)
        entry.object_id = obj.pk
        entry.object_repr = str(obj)[:200]
    entry.save()
    return entry


# --- Document numbers ----------------------------------------------------------


DOC_YEAR_KEY = "doc_year"


def configured_year_mode() -> str:
    """What .env asks for: "be" (Buddhist Era, default) or "ce"."""
    return "be" if settings.WORKHUB_DOC_YEAR == "be" else "ce"


def doc_year_mode() -> str:
    """The year mode in use. Once the first document number was issued it is the value
    saved in the database (a later change of WORKHUB_DOC_YEAR does not apply: it would
    restart the counters); until then it is the configured one."""
    stored = SystemSetting.objects.filter(key=DOC_YEAR_KEY).values_list("value", flat=True).first()
    return stored if stored in ("be", "ce") else configured_year_mode()


def document_year(when) -> int:
    """Year used in document numbers and printed dates: Buddhist Era or Common Era (see doc_year_mode)."""
    return when.year + 543 if doc_year_mode() == "be" else when.year


def next_document_number(prefix: str, when=None, digits: int = 4) -> str:
    """Return e.g. MR-6912-0007 (พ.ศ. 2569, Dec). The counter restarts every
    month per prefix. Safe under concurrent requests (row lock on Postgres).
    The first call saves the year mode in the database and locks it."""
    when = timezone.localtime(when or timezone.now())
    with transaction.atomic():
        setting, _ = SystemSetting.objects.get_or_create(key=DOC_YEAR_KEY, defaults={"value": configured_year_mode()})
        year = when.year + 543 if setting.value == "be" else when.year
        period = f"{year % 100:02d}{when.month:02d}"
        key = f"{prefix}-{period}"
        counter, _ = DocumentCounter.objects.select_for_update().get_or_create(key=key)
        counter.last_value += 1
        counter.save(update_fields=["last_value"])
        return f"{key}-{counter.last_value:0{digits}d}"


# --- Attachments ---------------------------------------------------------------


def validate_upload(f) -> None:
    """Raise ValidationError(code "invalid_file_type" / "file_too_large" / "image_too_large", field "files")."""
    ext = os.path.splitext(f.name)[1].lower().lstrip(".")
    allowed = settings.WORKHUB_ALLOWED_UPLOAD_EXTENSIONS
    if ext not in allowed:
        raise ValidationError(
            f"File type .{ext or '?'} is not allowed (allowed: {', '.join(allowed)})",
            code="invalid_file_type",
            params={"field": "files"},
        )
    max_bytes = settings.WORKHUB_MAX_UPLOAD_MB * 1024 * 1024
    if f.size > max_bytes:
        raise ValidationError(
            f"File {f.name} is larger than {settings.WORKHUB_MAX_UPLOAD_MB} MB",
            code="file_too_large",
            params={"field": "files"},
        )
    check_upload(f)  # image_too_large


def save_attachments(obj, files, module: str, user, kind: str = "") -> list[Attachment]:
    """Validate and store uploaded files. Photos are downsized first
    (core.images.shrink_image); `original_name` keeps the user's name, with the
    extension fixed if the image was re-encoded."""
    files = list(files or [])
    for f in files:
        validate_upload(f)  # check everything before saving anything
    saved = []
    ct = ContentType.objects.get_for_model(obj)
    for f in files:
        original_name = os.path.basename(f.name)
        f = shrink_image(f)
        new_ext = os.path.splitext(f.name)[1].lower()
        if new_ext != os.path.splitext(original_name)[1].lower():
            original_name = os.path.splitext(original_name)[0] + new_ext
        att = Attachment(
            content_type=ct,
            object_id=obj.pk,
            module=module,
            kind=kind,
            original_name=original_name[:255],
            size=f.size,
            uploaded_by=user,
        )
        att.file.save(os.path.basename(f.name), f, save=False)
        att.save()
        saved.append(att)
    return saved
