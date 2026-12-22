"""
Core endpoints: login/logout, who am I, my work, notifications, files, tokens.
Mounted at /api/ by config/api.py. Everything except auth/csrf and auth/login
requires a logged-in user (set globally on the NinjaAPI).
"""

import mimetypes
import os
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.middleware.csrf import get_token
from ninja import File, Router, UploadedFile
from ninja.utils import check_csrf

from . import registry, view_as
from .api_utils import paginate
from .auth import session_auth
from .errors import AppError, TooManyAttempts
from .models import ApiToken, Attachment, AuditLog, Level, Notification, Profile
from .permissions import get_level, has_level
from .schemas import (
    AuditPage,
    CountOut,
    DepartmentIn,
    GoOut,
    LanguageIn,
    ConfigOut,
    ThemeIn,
    LoginIn,
    MeOut,
    NotificationPage,
    OkOut,
    PasswordChangeIn,
    TokenCreatedOut,
    TokenIn,
    TokenOut,
    WorkSectionOut,
)
from .services import audit, client_ip, unread_count

router = Router(tags=["core"])


def display_name(user) -> str:
    return (user.get_full_name() or "").strip() or user.get_username()


# --- Auth -------------------------------------------------------------------------


def _attempt_key(request, username: str) -> str:
    return f"login-fail:{(username or '').lower()}:{client_ip(request)}"


@router.get("/auth/csrf", auth=None, response=OkOut)
def csrf(request):
    """Sets the csrftoken cookie. The frontend calls this once before login."""
    get_token(request)  # marks the cookie to be (re)sent by CsrfViewMiddleware
    return {"ok": True}


@router.get("/config", auth=None, response=ConfigOut)
def public_config(request):
    """Branding for every page including the login page (no secrets here)."""
    return {"site_name": settings.WORKHUB_SITE_NAME, "accent": settings.WORKHUB_ACCENT}


@router.post("/auth/login", auth=None, response=MeOut)
def login_view(request, payload: LoginIn):
    # No auth on this endpoint, so ninja doesn't check CSRF for us: do it here
    # (stops other sites from logging a browser into an account).
    if check_csrf(request) is not None:
        raise PermissionDenied("csrf_failed")

    key = _attempt_key(request, payload.username)
    failures = cache.get(key, 0)
    if failures >= settings.WORKHUB_LOGIN_MAX_FAILURES:
        raise TooManyAttempts(settings.WORKHUB_LOGIN_LOCK_SECONDS)

    user = authenticate(request, username=payload.username, password=payload.password)
    if user is None or not user.is_active:
        cache.set(key, failures + 1, settings.WORKHUB_LOGIN_LOCK_SECONDS)
        raise AppError("invalid_credentials", "Wrong username or password")

    cache.delete(key)
    login(request, user)  # also fires user_logged_in -> audit log
    return _me(request.user)


@router.post("/auth/logout", response=OkOut)
def logout_view(request):
    if view_as.real_user(request):
        request.user = request.real_user  # it is the administrator who logs out
    logout(request)
    return {"ok": True}


@router.post("/auth/password", response=OkOut, auth=session_auth)  # never with an API token
def change_password(request, payload: PasswordChangeIn):
    view_as.forbid(request)
    user = request.user
    key = _attempt_key(request, user.get_username())  # same counter as login
    failures = cache.get(key, 0)
    if failures >= settings.WORKHUB_LOGIN_MAX_FAILURES:
        raise TooManyAttempts(settings.WORKHUB_LOGIN_LOCK_SECONDS)
    if not user.check_password(payload.old_password):
        cache.set(key, failures + 1, settings.WORKHUB_LOGIN_LOCK_SECONDS)
        raise ValidationError("Old password is wrong", code="wrong_password", params={"field": "old_password"})
    if payload.new_password == payload.old_password:
        raise ValidationError("Choose a different password", code="password_unchanged", params={"field": "new_password"})
    password_validation.validate_password(payload.new_password, user)  # raises ValidationError(code=...)
    cache.delete(key)
    user.set_password(payload.new_password)
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)
    Profile.objects.filter(user=user).update(must_change_password=False)
    audit(user, "core", "password_change", f"{user.get_username()} changed password", request=request)
    return {"ok": True}


# --- Me ---------------------------------------------------------------------------


def _module_path(spec) -> str | None:
    return spec.frontend_path


def _me(user, real=None) -> dict:
    """`real` is the administrator when `user` is someone they are using the site as."""
    profile = Profile.for_user(user)
    modules = []
    for spec in registry.all_modules():
        level = int(get_level(user, spec.key))
        if spec.is_ready and level < Level.VIEW:
            continue  # hidden from people with no access
        modules.append(
            {"key": spec.key, "ready": spec.is_ready, "level": level, "order": spec.order, "path": _module_path(spec)}
        )
    return {
        "id": user.pk,
        "username": user.get_username(),
        "display_name": display_name(user),
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "language": profile.language,
        "theme": profile.theme,
        "groups": list(user.groups.values_list("name", flat=True)),
        "has_signature": bool(profile.signature),
        "department": profile.department,
        "must_change_password": profile.must_change_password and real is None,
        "view_as_enabled": settings.WORKHUB_ALLOW_VIEW_AS and (real or user).is_superuser,
        "acting_as": {"real_user": {"id": real.pk, "name": display_name(real)}} if real else None,
        "modules": modules,
        "unread": unread_count(user),
    }


@router.get("/me", response=MeOut)
def me(request):
    return _me(request.user, view_as.real_user(request))


@router.put("/me/language", response=OkOut)
def set_language(request, payload: LanguageIn):
    if payload.language not in Profile.Language.values:
        raise ValidationError("Unknown language", code="invalid_choice", params={"field": "language"})
    profile = Profile.for_user(request.user)
    profile.language = payload.language
    profile.save(update_fields=["language"])
    return {"ok": True}


@router.put("/me/theme", response=OkOut)
def set_theme(request, payload: ThemeIn):
    if payload.theme not in Profile.Theme.values:
        raise ValidationError("Unknown theme", code="invalid_choice", params={"field": "theme"})
    profile = Profile.for_user(request.user)
    profile.theme = payload.theme
    profile.save(update_fields=["theme"])
    return {"ok": True}


@router.put("/me/department", response=OkOut)
def set_department(request, payload: DepartmentIn):
    """The requester's department, printed on forms (documents module)."""
    department = payload.department.strip()
    max_length = Profile._meta.get_field("department").max_length
    if len(department) > max_length:
        raise ValidationError("Department is too long", code="too_long", params={"field": "department"})
    profile = Profile.for_user(request.user)
    profile.department = department
    profile.save(update_fields=["department"])
    return {"ok": True}


@router.get("/me/work", response=list[WorkSectionOut])
def my_work(request):
    """Everything waiting for this user, from every module they can see."""
    sections = []
    for spec in registry.all_modules():
        if not (spec.is_ready and spec.my_work):
            continue
        level = get_level(request.user, spec.key)
        if level < Level.VIEW:
            continue
        for s in spec.my_work(request.user, level) or []:
            serialize = spec.work_item or (lambda obj: {"id": getattr(obj, "pk", None), "label": str(obj)})
            sections.append(
                {
                    "module": spec.key,
                    "key": s.key,
                    "count": s.count,
                    "tone": s.tone,
                    "items": [serialize(obj) for obj in s.items],
                    "more_url": s.more_url,
                }
            )
    return sections


@router.get("/me/signature")
def my_signature(request):
    profile = Profile.for_user(request.user)
    if not profile.signature:
        raise Http404
    return _send_file(profile.signature, "signature" + os.path.splitext(profile.signature.name)[1], inline=True)


SIGNATURE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
SIGNATURE_MAX_BYTES = 1024 * 1024  # 1 MB


def _audit_signature(request, action: str) -> None:
    """Changing someone else's signature (view as) must leave a trace."""
    if view_as.real_user(request):
        audit(request.user, "core", action, f"{action} for {request.user.get_username()}", request=request)


@router.post("/me/signature", response=OkOut, auth=session_auth)
def upload_signature(request, file: UploadedFile = File(...)):
    ext = os.path.splitext(file.name or "")[1].lower()
    if ext not in SIGNATURE_EXTENSIONS:
        raise ValidationError("Use a PNG, JPG or WebP image", code="invalid_file_type", params={"field": "file"})
    if file.size > SIGNATURE_MAX_BYTES:
        raise ValidationError("File is larger than 1 MB", code="file_too_large", params={"field": "file"})
    try:  # the extension alone proves nothing: make sure it really is an image
        from PIL import Image

        Image.open(file).verify()
        file.seek(0)
    except Exception:
        raise ValidationError("Not a valid image", code="invalid_file_type", params={"field": "file"})
    profile = Profile.for_user(request.user)
    if profile.signature:
        profile.signature.delete(save=False)  # remove the old file from disk
    profile.signature.save(f"signature-{request.user.pk}{ext}", file, save=True)
    _audit_signature(request, "signature_upload")
    return {"ok": True}


@router.delete("/me/signature", response=OkOut, auth=session_auth)
def delete_signature(request):
    profile = Profile.for_user(request.user)
    if profile.signature:
        profile.signature.delete(save=False)
        profile.signature = None
        profile.save(update_fields=["signature"])
        _audit_signature(request, "signature_remove")
    return {"ok": True}


# --- Notifications ------------------------------------------------------------------


def _notification(n: Notification) -> dict:
    return {
        "id": n.pk,
        "module": n.module,
        "code": n.code,
        "params": n.params or {},
        "message": n.message,
        "url": n.url,
        "is_read": n.is_read,
        "created_at": n.created_at,
        "actor": display_name(n.actor) if n.actor_id else None,
    }


@router.get("/notifications", response=NotificationPage)
def notifications(request, page: int = 1, size: int = 30, unread_only: bool = False):
    qs = Notification.objects.filter(recipient=request.user).select_related("actor")
    if unread_only:
        qs = qs.filter(is_read=False)
    return paginate(qs, page, size, _notification)


@router.get("/notifications/count", response=CountOut)
def notification_count(request):
    """Tiny response for the bell, polled every ~30 s."""
    return {"unread": unread_count(request.user)}


@router.post("/notifications/{notification_id}/read", response=GoOut)
def notification_read(request, notification_id: int):
    n = get_object_or_404(Notification, pk=notification_id, recipient=request.user)
    if not n.is_read:
        n.is_read = True
        n.save(update_fields=["is_read"])
    safe = n.url and url_has_allowed_host_and_scheme(n.url, allowed_hosts={request.get_host()})
    return {"url": n.url if safe else ""}


@router.post("/notifications/read-all", response=OkOut)
def notification_read_all(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    return {"ok": True}


# --- Files --------------------------------------------------------------------------


def _send_file(field_file, download_name: str, inline: bool):
    """Return the file, or hand it to nginx when running behind it."""
    content_type, _ = mimetypes.guess_type(download_name)
    content_type = content_type or "application/octet-stream"
    disposition = "inline" if inline else "attachment"
    quoted = quote(download_name)
    if settings.WORKHUB_X_ACCEL:
        response = HttpResponse(content_type=content_type)
        response["X-Accel-Redirect"] = settings.WORKHUB_X_ACCEL_PREFIX + quote(field_file.name)
        response["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{quoted}"
        return response
    try:
        fh = field_file.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    return FileResponse(fh, as_attachment=not inline, filename=download_name, content_type=content_type)


@router.get("/files/{attachment_id}")
def file_download(request, attachment_id: int):
    att = get_object_or_404(Attachment, pk=attachment_id)
    if not has_level(request.user, att.module, Level.VIEW):
        raise PermissionDenied("forbidden")
    spec = registry.get(att.module)
    if spec is not None and spec.can_view_object is not None:
        obj = att.content_object
        if obj is None or not spec.can_view_object(request.user, obj):
            raise PermissionDenied("forbidden")
    inline = att.is_image or att.extension == "pdf"
    return _send_file(att.file, att.original_name, inline)


# --- API tokens (for scripts / other systems) -----------------------------------------


def _token(t: ApiToken) -> dict:
    return {
        "id": t.pk,
        "name": t.name,
        "prefix": t.prefix,
        "created_at": t.created_at,
        "last_used_at": t.last_used_at,
        "expires_at": t.expires_at,
        "revoked": t.revoked,
    }


@router.get("/me/tokens", response=list[TokenOut], auth=session_auth)
def list_tokens(request):
    return [_token(t) for t in ApiToken.objects.filter(user=request.user)]


@router.post("/me/tokens", response=TokenCreatedOut, auth=session_auth)
def create_token(request, payload: TokenIn):
    view_as.forbid(request)
    name = payload.name.strip()
    if not name:
        raise ValidationError("Name is required", code="required", params={"field": "name"})
    expires = timezone.now() + timedelta(days=payload.days) if payload.days else None
    token, raw = ApiToken.issue(request.user, name[:80], expires)
    audit(request.user, "core", "token_create", f"created API token {token.prefix}… ({token.name})", request=request)
    return {**_token(token), "token": raw}


@router.delete("/me/tokens/{token_id}", response=OkOut, auth=session_auth)
def revoke_token(request, token_id: int):
    view_as.forbid(request)
    token = get_object_or_404(ApiToken, pk=token_id, user=request.user)
    token.revoked = True
    token.save(update_fields=["revoked"])
    audit(request.user, "core", "token_revoke", f"revoked API token {token.prefix}…", request=request)
    return {"ok": True}


# --- Audit log (staff only) -----------------------------------------------------------


@router.get("/audit", response=AuditPage)
def audit_list(request, q: str = "", module: str = "", action: str = "", page: int = 1, size: int = 50):
    if not request.user.is_staff:
        raise PermissionDenied("forbidden")
    qs = AuditLog.objects.select_related("actor", "acting_admin")
    q = q.strip()
    if q:
        qs = qs.filter(
            Q(message__icontains=q)
            | Q(object_repr__icontains=q)
            | Q(actor__username__icontains=q)
            | Q(actor__first_name__icontains=q)
            | Q(actor__last_name__icontains=q)
            | Q(acting_admin_username__icontains=q)
        )
    if module:
        qs = qs.filter(module=module)
    if action:
        qs = qs.filter(action=action)
    return paginate(
        qs,
        page,
        size,
        lambda e: {
            "id": e.pk,
            "created_at": e.created_at,
            "actor": display_name(e.actor) if e.actor_id else None,
            "actor_username": e.actor.get_username() if e.actor_id else None,
            "acting_admin": e.acting_admin_username or None,
            "module": e.module,
            "action": e.action,
            "message": e.message,
            "object_repr": e.object_repr,
            "ip_address": e.ip_address,
        },
    )
