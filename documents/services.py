"""
The documents workflow lives here, in one place, so the API stays thin and the
rules can be tested without HTTP. See docs/DOCUMENTS.md.

    ร่าง ──ส่ง──▶ รีวิว (in_review) ──อนุมัติ──▶ approved
     │              │  ▲   └──ไม่อนุมัติ──▶ rejected
     │   ให้แก้ไข   ▼  │ ส่งใหม่
     │            changes
     └─ หมวดไม่มีสายรีวิว ──▶ done           ยกเลิกได้ตอน draft / changes / in_review

Errors (English message, code, params["field"]):
  ValidationError (HTTP 400, top-level `code` = the code when there is one error, else "validation")
    required, too_long                       field title / name / code / data.<field> / help / label
    invalid_number, invalid_choice,
    invalid_date, invalid_value              field data.<field>
    in_future                                field doc_date
    template_inactive                        field template_id   not active, or its category is closed
    template_invalid (AppError)              field file          + every problem found, with its place
    invalid_file_type / invalid_file / file_too_large / uncompressed_too_large   field file
    code_invalid                             field code          template code
    template_locked                          field fields / amount_field   only a draft template can change
    category_not_found                       field category_id
    render_failed, template_file_missing     field template      the file could not be written
    negative_total, too_large                field data.<sum field>   a calculated total below zero / 10^12 or more
    name_taken                               field name          category name used
    prefix_invalid / prefix_taken / prefix_reserved / prefix_locked   field prefix
    group_not_found                          field group_ids
    route_not_found / route_inactive         field review_route_id
  PermissionDenied (403)  this user could never do it
  Conflict "status_changed" (409)  the page is out of date, or the state moved on

Timeline events (DocumentEvent kind / code, params):
  flow      created / submitted {"review": number} / resubmitted / done / cancelled
  edit      edited
  review    review_changes / review_approved / review_rejected / review_cancelled
  download  downloaded

Notifications (core.Notification.code; params number, title, actor; to the requester):
  documents.changes (+ note) · documents.approved · documents.rejected (+ note) · documents.cancelled (+ note)
"""

from __future__ import annotations

import io
import logging
import re
import uuid
from datetime import date

from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.template.defaultfilters import truncatechars
from django.utils import timezone
from PIL import Image, ImageOps

from core.errors import AppError, Conflict
from core.models import Level, Profile
from core.permissions import get_level
from core.services import audit, next_document_number, notify
from core.templatetags.workhub import display_name
from reviews import services as review_services
from reviews.models import ReviewAssignment, ReviewRequest, ReviewRoute

from .models import MODULE, RESERVED_PREFIXES, Category, Document, DocumentEvent, FormTemplate
from .templating import values as tvalues
from .templating.parse import parse_template
from .templating.render import RenderError, render
from .templating.syntax import MAX_STEPS
from .templating.upload import inspect_upload

log = logging.getLogger(__name__)

S = Document.Status
TS = FormTemplate.Status
K = DocumentEvent.Kind
ACTION_KEYS = ("edit", "submit", "cancel", "delete", "download")
PREFIX_RE = re.compile(r"^[A-Z]{2,5}$")
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,19}$")


# --- Small helpers -----------------------------------------------------------------------------------


def _invalid(message, code, field):
    return ValidationError(message, code=code, params={"field": field})


def _many(errors: list[tuple[str, str, str]]):
    """One ValidationError holding every (field, code, message)."""
    return ValidationError([ValidationError(m, code=c, params={"field": f}) for f, c, m in errors])


def _label(doc: Document) -> str:
    return f"{doc.number} {truncatechars(doc.title, 40)}"


def _np(doc: Document, **extra) -> dict:
    return {"number": doc.number, "title": doc.title, **extra}


def _event(doc, user, kind, code, params=None, note=""):
    return DocumentEvent.objects.create(document=doc, actor=user, kind=kind, code=code, params=params or {}, note=note)


def _lock(doc: Document) -> Document:
    return Document.objects.select_for_update().select_related("category", "template", "requester").get(pk=doc.pk)


def level_of(user) -> int:
    return get_level(user, MODULE)


def _require(user, level):
    if level_of(user) < level:
        raise PermissionDenied("forbidden")


def _milliseconds(moment):
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def _check_stamp(doc: Document, updated_at) -> None:
    """The page sent the `updated_at` it saw; anything newer means somebody else changed the document.
    The API prints times to the millisecond (JSON), so that is the precision compared."""
    if updated_at is None or _milliseconds(doc.updated_at) != _milliseconds(updated_at):
        raise Conflict("status_changed", "The document has changed, reload and try again")


# --- Who can see / do what ----------------------------------------------------------------------------


class ViewScope:
    """What a list needs to ask `can_view` for many documents with a constant number of
    queries: the user's categories (via groups) and the reviews they may open, looked up once."""

    def __init__(self, user, docs):
        self.categories = set(
            Category.objects.filter(groups__in=user.groups.all()).values_list("pk", flat=True)
        ) if level_of(user) >= Level.VIEW else set()
        reviews = {d.review_id: d.review for d in docs if d.review_id}
        self.reviews = review_services.visible_review_ids(user, list(reviews.values()))


def can_view(user, doc: Document, scope: ViewScope | None = None) -> bool:
    level = level_of(user)
    if level < Level.VIEW:
        return False
    if level >= Level.MANAGE or user.pk in (doc.requester_id, doc.created_by_id):
        return True
    # Other people's drafts are private to their maker (and MANAGE): group members see a document once it is sent.
    if doc.status != S.DRAFT:
        if scope is not None:
            if doc.category_id in scope.categories:
                return True
        elif doc.category.groups.filter(pk__in=user.groups.values("pk")).exists():
            return True
    if not doc.review_id:
        return False
    if scope is not None:
        return doc.review_id in scope.reviews
    return review_services.can_view(user, doc.review)


def _is_creator(user, doc: Document) -> bool:
    return doc.created_by_id == user.pk and level_of(user) >= Level.USE


def action_keys(user, doc: Document, scope: ViewScope | None = None) -> list[str]:
    """What this user may do with the document right now (for the UI buttons)."""
    keys = []
    creator = _is_creator(user, doc)
    if creator and doc.status in Document.EDITABLE:
        keys += ["edit", "submit"]
    if doc.status in Document.CANCELLABLE and (creator or level_of(user) >= Level.MANAGE):
        keys.append("cancel")
    if creator and doc.status == S.DRAFT and doc.submitted_at is None and doc.review_id is None:
        keys.append("delete")
    if can_view(user, doc, scope):
        keys.append("download")
    return keys


# --- Checking input --------------------------------------------------------------------------------------


def _clean_title(title, errors):
    title = (title or "").strip()
    if not title:
        errors.append(("title", "required", "Title is required"))
    elif len(title) > Document._meta.get_field("title").max_length:
        errors.append(("title", "too_long", "Title is too long"))
    return title


def _clean_doc_date(value, errors) -> date:
    today = timezone.localdate()
    if value in (None, ""):
        return today
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            errors.append(("doc_date", "invalid_date", "Enter a valid date"))
            return today
    if value > today:
        errors.append(("doc_date", "in_future", "The document date cannot be in the future"))
    return value


def _clean_department(value, user, errors) -> str:
    if value is None:
        return Profile.for_user(user).department
    value = str(value).strip()
    if len(value) > Document._meta.get_field("department").max_length:
        errors.append(("department", "too_long", "Department is too long"))
    return value


def _clean_values(template: FormTemplate, data, errors) -> dict:
    clean, problems = tvalues.clean_data(template.fields, data)
    errors.extend((f"data.{name}", code, message) for name, code, message in problems)
    if not problems:  # totals only make sense when every input was readable
        errors.extend((f"data.{name}", code, message) for name, code, message in tvalues.check_totals(template.fields, clean))
    return clean


def _amount(template: FormTemplate, clean: dict):
    return tvalues.amount_of(template.fields, template.amount_field, clean)


# --- Documents -----------------------------------------------------------------------------------------------


@transaction.atomic
def create_draft(user, template: FormTemplate, *, title, doc_date=None, data=None, department=None, http_request=None) -> Document:
    _require(user, Level.USE)
    template = FormTemplate.objects.select_related("category").get(pk=template.pk)
    if template.status != TS.ACTIVE or not template.category.is_active:
        raise _invalid("This template is not in use", "template_inactive", "template_id")
    errors: list = []
    title = _clean_title(title, errors)
    doc_date = _clean_doc_date(doc_date, errors)
    department = _clean_department(department, user, errors)
    clean = _clean_values(template, data, errors)
    if errors:
        raise _many(errors)
    doc = Document.objects.create(
        number=next_document_number(template.category.prefix),
        category=template.category,
        template=template,
        title=title,
        data=clean,
        doc_date=doc_date,
        requester=user,
        created_by=user,
        department=department,
        amount=_amount(template, clean),
    )
    _event(doc, user, K.FLOW, "created")
    audit(user, MODULE, "document_create", f"สร้างเอกสาร {_label(doc)}", doc, http_request)
    return doc


@transaction.atomic
def update_draft(user, doc: Document, *, updated_at, title=None, doc_date=None, department=None, data=None, http_request=None) -> Document:
    """Only the keys given change. `data` is merged over what is stored (clear a field by sending "")."""
    doc = _lock(doc)
    if not _is_creator(user, doc):
        raise PermissionDenied("forbidden")
    if doc.status not in Document.EDITABLE:
        raise Conflict("status_changed", "This document can no longer be edited")
    _check_stamp(doc, updated_at)
    errors: list = []
    new_title = _clean_title(title, errors) if title is not None else doc.title
    new_date = _clean_doc_date(doc_date, errors) if doc_date is not None else doc.doc_date
    new_department = _clean_department(department, user, errors) if department is not None else doc.department
    clean = _clean_values(doc.template, {**doc.data, **(data or {})}, errors)
    if errors:
        raise _many(errors)
    doc.title, doc.doc_date, doc.department, doc.data = new_title, new_date, new_department, clean
    doc.amount = _amount(doc.template, clean)
    doc.save()
    _event(doc, user, K.EDIT, "edited")
    audit(user, MODULE, "document_edit", f"แก้ไขเอกสาร {_label(doc)}", doc, http_request)
    return doc


# --- Writing the file -----------------------------------------------------------------------------------------


def signature_png(user) -> bytes | None:
    """The user's signature as a small PNG, or None when there is none or it cannot be read
    (a bad picture must never break a download)."""
    if user is None:
        return None
    try:
        profile = Profile.objects.filter(user=user).first()
        if profile is None or not profile.signature:
            return None
        with profile.signature.open("rb") as fh:
            img = Image.open(fh)
            img.load()
        img = ImageOps.exif_transpose(img).convert("RGBA")
        img.thumbnail((800, 300))
        out = io.BytesIO()
        img.save(out, "PNG", optimize=True)
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001
        log.warning("Signature of user %s could not be used: %r", getattr(user, "pk", None), exc)
        return None


def step_signers(review: ReviewRequest | None) -> dict[int, dict]:
    """Step N -> who really approved it first (the person who clicked, by decided_at)."""
    if review is None:
        return {}
    signers = {}
    steps = review.steps.filter(order__lte=MAX_STEPS).order_by("order")
    for step in steps:
        a = (
            ReviewAssignment.objects.filter(step=step, decision=ReviewAssignment.Decision.APPROVED)
            .select_related("decided_by", "reviewer")
            .order_by("decided_at", "id")
            .first()
        )
        if a is None:
            continue
        person = a.decided_by or a.reviewer
        signers[step.order] = {
            "name": display_name(person),
            "date": timezone.localtime(a.decided_at).date() if a.decided_at else None,
            "sign": signature_png(person),
        }
    return signers


def _system_values(doc: Document) -> dict:
    """Signatures appear only where they mean something: the requester's once the document
    was sent, the approvers' (name, date, signature) only on an approved document."""
    return {
        "doc_number": doc.number,
        "doc_date": doc.doc_date,
        "title": doc.title,
        "requester": display_name(doc.requester),
        "department": doc.department,
        "today": timezone.localdate(),
        "requester_sign": signature_png(doc.requester) if doc.submitted_at else None,
        "steps": step_signers(doc.review) if doc.status in Document.COMPLETED else {},
    }


def _render(template: FormTemplate, values: dict, system: dict):
    try:
        return render(template, values, system)
    except RenderError as exc:
        raise _invalid(str(exc), "render_failed", "template") from exc
    except OSError as exc:
        raise _invalid("The template file is missing", "template_file_missing", "template") from exc
    except ValueError as exc:  # e.g. a total that cannot be written in words
        log.warning("Render failed: %r", exc)
        raise _invalid("The template could not be filled", "render_failed", "template") from exc


def _render_document(doc: Document):
    return _render(doc.template, doc.data, _system_values(doc))


def render_file(user, doc: Document, http_request=None):
    """The filled file for download: (bytes, file name, content type). Every download is logged."""
    if not can_view(user, doc):
        raise PermissionDenied("forbidden")
    result = _render_document(doc)
    with transaction.atomic():
        _event(doc, user, K.DOWNLOAD, "downloaded")
        audit(user, MODULE, "document_download", f"ดาวน์โหลดเอกสาร {_label(doc)}", doc, http_request)
    return result


# --- Submit / cancel / delete ---------------------------------------------------------------------------------------


def _review_upload(doc: Document) -> SimpleUploadedFile:
    data, name, content_type = _render_document(doc)
    return SimpleUploadedFile(name, data, content_type=content_type)


@transaction.atomic
def submit(user, doc: Document, *, updated_at, note="", http_request=None) -> Document:
    doc = _lock(doc)
    if not _is_creator(user, doc):
        raise PermissionDenied("forbidden")
    if doc.status not in Document.EDITABLE:
        raise Conflict("status_changed", "This document can no longer be submitted")
    _check_stamp(doc, updated_at)
    note = (note or "").strip()
    route = doc.category.review_route
    now = timezone.now()
    if doc.status == S.DRAFT:
        if route is None:
            doc.status, doc.submitted_at = S.DONE, now
            doc.save()
            _event(doc, user, K.FLOW, "submitted")
            _event(doc, user, K.FLOW, "done")
        else:
            doc.submitted_at = now  # before the file is made: the requester's signature appears from now on
            review = review_services.submit(
                user,
                title=truncatechars(str(doc), ReviewRequest._meta.get_field("title").max_length),
                description=note,
                route=route,
                files=[_review_upload(doc)],
                source=doc,
                source_module=MODULE,
                http_request=http_request,
            )
            doc.review, doc.status, doc.submitted_at = review, S.IN_REVIEW, now
            doc.save()
            _event(doc, user, K.FLOW, "submitted", {"review": review.number}, note)
    else:  # changes: new file, same review request, next version
        review = ReviewRequest.objects.get(pk=doc.review_id)
        review_services.resubmit(
            user, review, note=note, files=[_review_upload(doc)], version=review.version, http_request=http_request
        )
        doc.status = S.IN_REVIEW
        doc.save()
        _event(doc, user, K.FLOW, "resubmitted", {"review": review.number, "version": review.version + 1}, note)
    audit(user, MODULE, "document_submit", f"ส่งเอกสาร {_label(doc)}", doc, http_request)
    return doc


@transaction.atomic
def cancel(user, doc: Document, note="", http_request=None) -> Document:
    doc = _lock(doc)
    if not (_is_creator(user, doc) or level_of(user) >= Level.MANAGE):
        raise PermissionDenied("forbidden")
    if doc.status not in Document.CANCELLABLE:
        raise Conflict("status_changed", "This document can no longer be cancelled")
    note = (note or "").strip()
    review = ReviewRequest.objects.filter(pk=doc.review_id).first() if doc.review_id else None
    if review is not None and review.is_active:
        review_services.cancel(user, review, note=note, http_request=http_request)  # its signal finds us already cancelled
    doc.status = S.CANCELLED
    doc.save()
    _event(doc, user, K.FLOW, "cancelled", note=note)
    notify(
        [doc.requester],
        f"{_label(doc)} ถูกยกเลิก",
        doc.get_absolute_url(),
        MODULE,
        actor=user,
        code="documents.cancelled",
        params=_np(doc, actor=display_name(user), note=truncatechars(note, 80)),
    )
    audit(user, MODULE, "document_cancel", f"ยกเลิกเอกสาร {_label(doc)}", doc, http_request)
    return doc


@transaction.atomic
def delete_draft(user, doc: Document, http_request=None) -> None:
    doc = _lock(doc)
    if not _is_creator(user, doc):
        raise PermissionDenied("forbidden")
    if doc.status != S.DRAFT or doc.submitted_at is not None or doc.review_id is not None:
        raise Conflict("status_changed", "Only a draft that was never sent can be deleted")
    audit(user, MODULE, "document_delete", f"ลบร่างเอกสาร {_label(doc)}", doc, http_request)
    doc.delete()


# --- Review results (called by receivers.py) --------------------------------------------------------------------------


def apply_review_result(doc: Document, *, status: str, actor, code: str, note: str = "", notify_code: str = "", message: str = ""):
    """Move the document to `status` after the review module said so, once. Returns False when
    nothing had to change (the signal came twice, or the document is already finished)."""
    doc = Document.objects.select_for_update().get(pk=doc.pk)
    allowed = {S.CHANGES: [S.IN_REVIEW]}.get(status, [S.IN_REVIEW, S.CHANGES])
    if doc.status not in allowed:
        return False
    doc.status = status
    doc.save()
    _event(doc, actor, K.REVIEW, code, note=note)
    if notify_code:
        notify(
            [doc.requester],
            message.format(label=_label(doc), note=truncatechars(note, 80)).strip(),
            doc.get_absolute_url(),
            MODULE,
            actor=actor,
            code=notify_code,
            params=_np(doc, actor=display_name(actor) if actor else "", note=truncatechars(note, 80)),
        )
    return True


# --- Templates (MANAGE) ---------------------------------------------------------------------------------------------------


def _clean_text(value, field, max_length, errors_required=True) -> str:
    value = (value or "").strip()
    if not value and errors_required:
        raise _invalid(f"{field} is required", "required", field)
    if len(value) > max_length:
        raise _invalid(f"{field} is too long", "too_long", field)
    return value


def _template_problems(errors: list[dict]) -> AppError:
    """400 template_invalid with every problem (and where it is) in `errors`."""
    return AppError(
        "template_invalid",
        f"The template cannot be used ({len(errors)} problem{'s' if len(errors) != 1 else ''}): {errors[0]['message']}",
        field="file",
        errors=[{"field": "file", "code": e["code"], "message": e["message"]} for e in errors],
    )


@transaction.atomic
def import_template(user, *, category: Category, code, name, file, http_request=None) -> FormTemplate:
    _require(user, Level.MANAGE)
    code = _clean_text(code, "code", FormTemplate._meta.get_field("code").max_length).upper()
    if not CODE_RE.match(code):
        raise _invalid("Use letters, digits, - . _ (e.g. FN-01)", "code_invalid", "code")
    name = _clean_text(name, "name", FormTemplate._meta.get_field("name").max_length)
    if file is None:
        raise _invalid("Choose a .docx or .xlsx file", "required", "file")
    kind, data = inspect_upload(file)
    fields, errors, warnings = parse_template(data, kind)
    if errors:
        raise _template_problems(errors)

    previous = list(FormTemplate.objects.select_for_update().filter(code=code).order_by("-revision"))
    if previous:
        old = {f["name"]: f for f in previous[0].fields}
        for f in fields:
            if f["name"] in old:  # keep what the manager typed for this field before
                f["label"], f["required"], f["help"] = old[f["name"]]["label"], old[f["name"]]["required"], old[f["name"]]["help"]
    amount_field = tvalues.default_amount_field(fields)
    if previous and previous[0].amount_field in {f["name"] for f in fields if f["type"] in ("money", "sum")}:
        amount_field = previous[0].amount_field
    tpl = FormTemplate(
        category=category,
        code=code,
        name=name,
        revision=previous[0].revision + 1 if previous else 1,
        kind=kind,
        fields=fields,
        amount_field=amount_field,
        warnings=warnings,
        created_by=user,
    )
    tpl.source.save(f"{uuid.uuid4().hex}.{kind}", ContentFile(data), save=False)
    tpl.save()
    audit(user, MODULE, "template_import", f"นำเข้าแม่แบบ {tpl}", tpl, http_request)
    return tpl


@transaction.atomic
def update_template(user, tpl: FormTemplate, data: dict, http_request=None) -> FormTemplate:
    """Only keys present in `data` change. Active/retired: only `name`."""
    _require(user, Level.MANAGE)
    tpl = FormTemplate.objects.select_for_update().get(pk=tpl.pk)
    if "name" in data:
        tpl.name = _clean_text(data["name"], "name", FormTemplate._meta.get_field("name").max_length)
    locked = ("fields", "amount_field")
    if tpl.status != TS.DRAFT and any(key in data for key in locked):
        raise _invalid("Only a draft template can be changed (make a new revision)", "template_locked", next(k for k in locked if k in data))
    if "fields" in data:
        by_name = {f["name"]: f for f in tpl.fields}
        for item in data["fields"] or []:
            f = by_name.get(item.get("name"))
            if f is None:
                raise _invalid("Unknown field", "invalid_choice", "fields")
            if "label" in item:
                f["label"] = _clean_text(item["label"], "label", 80, errors_required=False) or f["name"]
            if "help" in item:
                f["help"] = _clean_text(item["help"], "help", 200, errors_required=False)
            if "required" in item:
                f["required"] = bool(item["required"])
            if "order" in item and isinstance(item["order"], int) and not isinstance(item["order"], bool):
                f["order"] = item["order"]
        tpl.fields = sorted(by_name.values(), key=lambda f: (f["order"], f["name"]))
    if "amount_field" in data:
        value = (data["amount_field"] or "").strip()
        if value and value not in {f["name"] for f in tpl.fields if f["type"] in ("money", "sum")}:
            raise _invalid("Pick a money or sum field", "invalid_choice", "amount_field")
        tpl.amount_field = value
    tpl.save()
    audit(user, MODULE, "template_update", f"แก้แม่แบบ {tpl}", tpl, http_request)
    return tpl


@transaction.atomic
def activate(user, tpl: FormTemplate, http_request=None) -> FormTemplate:
    """draft -> active; the active revision of the same code (if any) is retired."""
    _require(user, Level.MANAGE)
    siblings = list(FormTemplate.objects.select_for_update().filter(code=tpl.code))
    tpl = next(t for t in siblings if t.pk == tpl.pk)
    if tpl.status != TS.DRAFT:
        raise Conflict("status_changed", "Only a draft template can be activated")
    for other in siblings:
        if other.status == TS.ACTIVE:
            other.status = TS.RETIRED
            other.save(update_fields=["status"])
    tpl.status, tpl.activated_at = TS.ACTIVE, timezone.now()
    tpl.save(update_fields=["status", "activated_at"])
    audit(user, MODULE, "template_activate", f"เปิดใช้แม่แบบ {tpl}", tpl, http_request)
    return tpl


@transaction.atomic
def retire(user, tpl: FormTemplate, http_request=None) -> FormTemplate:
    _require(user, Level.MANAGE)
    tpl = FormTemplate.objects.select_for_update().get(pk=tpl.pk)
    if tpl.status != TS.ACTIVE:
        raise Conflict("status_changed", "Only an active template can be retired")
    tpl.status = TS.RETIRED
    tpl.save(update_fields=["status"])
    audit(user, MODULE, "template_retire", f"เลิกใช้แม่แบบ {tpl}", tpl, http_request)
    return tpl


def test_render(user, tpl: FormTemplate, values: dict | None = None, http_request=None):
    """A trial file for the manager to check where things land: sample values for whatever is
    not given, the manager's own signature in every signature place. Nothing is saved."""
    _require(user, Level.MANAGE)
    today = timezone.localdate()
    merged = {f["name"]: tvalues.sample_value(f, today) for f in tpl.fields if f["type"] != "sum"}
    merged.update({k: v for k, v in (values or {}).items() if k in merged})
    clean, problems = tvalues.clean_data(tpl.fields, merged, enforce_required=False)
    if problems:
        raise _many([(f"values.{n}", c, m) for n, c, m in problems])
    sign = signature_png(user)
    me = display_name(user)
    system = {
        "doc_number": f"{tpl.category.prefix}-TEST",
        "doc_date": today,
        "title": tpl.name,
        "requester": me,
        "department": Profile.for_user(user).department or "-",
        "today": today,
        "requester_sign": sign,
        "steps": {n: {"name": me, "date": today, "sign": sign} for n in range(1, MAX_STEPS + 1)},
    }
    result = _render(tpl, clean, system)
    audit(user, MODULE, "template_test", f"ทดลองแม่แบบ {tpl}", tpl, http_request)
    return result


# --- Categories (MANAGE) ---------------------------------------------------------------------------------------------------


def _clean_category(data: dict, category: Category | None):
    """Validate the keys present in `data`; returns the cleaned dict."""
    out = {}
    if category is None or "name" in data:
        name = _clean_text(data.get("name"), "name", Category._meta.get_field("name").max_length)
        clash = Category.objects.filter(name__iexact=name)
        if category is not None:
            clash = clash.exclude(pk=category.pk)
        if clash.exists():
            raise _invalid("A category with this name already exists", "name_taken", "name")
        out["name"] = name
    if category is None or "prefix" in data:
        prefix = (data.get("prefix") or "").strip()
        if not PREFIX_RE.match(prefix):
            raise _invalid("Use 2-5 capital letters A-Z (e.g. FN)", "prefix_invalid", "prefix")
        if prefix in RESERVED_PREFIXES:
            raise _invalid(f"{prefix} is used by another module", "prefix_reserved", "prefix")
        clash = Category.objects.filter(prefix=prefix)
        if category is not None:
            clash = clash.exclude(pk=category.pk)
        if clash.exists():
            raise _invalid("This prefix is used by another category", "prefix_taken", "prefix")
        if category is not None and prefix != category.prefix and category.documents.exists():
            raise _invalid("The prefix cannot change once documents exist", "prefix_locked", "prefix")
        out["prefix"] = prefix
    if "group_ids" in data:
        ids = set(data["group_ids"] or [])
        groups = list(Group.objects.filter(pk__in=ids))
        if len(groups) != len(ids):
            raise _invalid("Unknown group", "group_not_found", "group_ids")
        out["groups"] = groups
    if "review_route_id" in data:
        route = None
        if data["review_route_id"]:
            route = ReviewRoute.objects.filter(pk=data["review_route_id"]).first()
            if route is None:
                raise _invalid("Unknown review route", "route_not_found", "review_route_id")
            if not route.is_active and (category is None or category.review_route_id != route.pk):
                raise _invalid("This review route is not in use", "route_inactive", "review_route_id")
        out["review_route"] = route
    if "is_active" in data and data["is_active"] is not None:
        out["is_active"] = bool(data["is_active"])
    if "order" in data and data["order"] is not None:
        out["order"] = max(0, min(int(data["order"]), 32767))
    return out


@transaction.atomic
def create_category(user, data: dict, http_request=None) -> Category:
    _require(user, Level.MANAGE)
    clean = _clean_category(data, None)
    groups = clean.pop("groups", [])
    category = Category.objects.create(**clean)
    category.groups.set(groups)
    audit(user, MODULE, "category_create", f"สร้างหมวดเอกสาร {category.name} ({category.prefix})", category, http_request)
    return category


@transaction.atomic
def update_category(user, category: Category, data: dict, http_request=None) -> Category:
    _require(user, Level.MANAGE)
    category = Category.objects.select_for_update().get(pk=category.pk)
    clean = _clean_category(data, category)
    groups = clean.pop("groups", None)
    for key, value in clean.items():
        setattr(category, key, value)
    category.save()
    if groups is not None:
        category.groups.set(groups)
    audit(user, MODULE, "category_update", f"แก้หมวดเอกสาร {category.name}", category, http_request)
    return category
