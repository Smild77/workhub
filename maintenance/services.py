"""
The repair-ticket workflow lives here, in one place, so the API stays thin and
the rules can be tested without HTTP.

    รอรับงาน ──รับงาน──▶ รับงานแล้ว ──เริ่มซ่อม──▶ กำลังซ่อม ──ซ่อมเสร็จ──▶ รอตรวจรับ ──ตรวจรับ──▶ ปิดงาน
                                                     │   ▲                      │
                                             รออะไหล่ │   │ เริ่มซ่อม             │ ส่งกลับ (ยังไม่หาย)
                                                     ▼   │                      │
                                                    รออะไหล่ ◀───────────────────┘ (กลับไป "กำลังซ่อม")

    ยกเลิก: ทำได้ตอน "รอรับงาน" หรือ "รับงานแล้ว" (ผู้แจ้ง หรือผู้ดูแลหมวด)

Everything the frontend shows is a CODE it translates itself; the Thai `text` /
`message` stored next to a code is only a fallback.

Errors (English message, code, params["field"]):
  ValidationError (HTTP 400, top-level `code` = the code below)
    required            field title / name        a mandatory text is empty
    too_long            field title / location / code / name
    invalid_choice      field priority
    note_required       field note                reject / wait_parts / cancel without a reason
    action_taken_required  field action_taken     complete without "what was done"
    place_required      field location            neither machine nor location given
    machine_not_found   field machine             unknown / inactive machine code
    assignee_not_allowed   field assignee_id      assignee has no USE level
    assignee_not_found  field assignee_id
    comment_empty       field text                comment with no text and no files
    invalid_code        field code                machine code not [A-Z0-9][A-Z0-9_-]*
    code_taken          field code                machine code already exists
    invalid_file_type / file_too_large  field files   (from core.services.validate_upload)
  PermissionDenied (403 forbidden)  this user could never do it on this ticket
  Conflict (409)  "status_changed": the user's role is fine but the ticket's
                  status no longer allows it (someone else got there first)

Timeline events (TicketEvent.code, params):
  created                      {}
  accept|start|wait_parts|complete|verify|reject|cancel   {}   (kind "status"; note holds the reason)
  assigned                     {"assignee": <name>}
  unassigned                   {}
  edited                       {"fields": ["title", "priority", ...]}
  comment                      {"files": <number of files>}     (note holds the text)

Notifications (core.Notification.code, params) - every one has params
`number` and `title`; `place`, `actor` (display name) and `note` (max 80
chars) where listed:
  maintenance.new          to technicians   number, title, place, actor
  maintenance.new_urgent   to technicians + managers (priority 4)   number, title, place, actor
  maintenance.assigned     to the new assignee   number, title, actor
  maintenance.moved_away   to the previous assignee   number, title, actor
  maintenance.accepted     to reporter   number, title, actor
  maintenance.started      to reporter   number, title, actor
  maintenance.waiting_parts   to reporter   number, title, actor, note
  maintenance.done         to reporter   number, title, actor
  maintenance.verified     to assignee   number, title, actor
  maintenance.rejected     to assignee   number, title, actor, note
  maintenance.cancelled    to assignee   number, title, actor, note
  maintenance.comment      to reporter + assignee   number, title, actor
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.template.defaultfilters import truncatechars
from django.utils import timezone

from core.cache import forget
from core.errors import Conflict
from core.models import Level
from core.permissions import get_level, user_ids_with_level
from core.services import audit, next_document_number, notify, save_attachments
from core.templatetags.workhub import display_name

from .models import MODULE, Machine, Ticket, TicketEvent

S = Ticket.Status


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    to_status: str
    from_statuses: frozenset
    needs_note: bool = False
    note_label: str = ""
    style: str = "primary"  # primary | secondary | success | danger | ghost
    hint: str = ""


ACTIONS: dict[str, Action] = {
    a.key: a
    for a in [
        Action("accept", "รับงาน", S.ACCEPTED, frozenset({S.NEW}), hint="ยืนยันว่าเห็นงานนี้แล้ว และจะเป็นคนดูแล"),
        Action("start", "เริ่มซ่อม", S.IN_PROGRESS, frozenset({S.ACCEPTED, S.WAITING_PARTS})),
        Action(
            "wait_parts",
            "รออะไหล่",
            S.WAITING_PARTS,
            frozenset({S.IN_PROGRESS}),
            needs_note=True,
            note_label="รออะไหล่อะไร คาดว่าจะได้เมื่อไหร่",
            style="secondary",
        ),
        Action(
            "complete",
            "ซ่อมเสร็จ · กรอกรายงาน",
            S.DONE,
            frozenset({S.IN_PROGRESS}),
            style="success",
            hint="กรอกสาเหตุ สิ่งที่แก้ และแนบรูปหลังซ่อม แล้วระบบจะส่งให้ผู้แจ้งตรวจรับ",
        ),
        Action("verify", "ตรวจรับแล้ว · ปิดงาน", S.CLOSED, frozenset({S.DONE}), style="success"),
        Action(
            "reject",
            "ยังไม่หาย · ส่งกลับให้ช่าง",
            S.IN_PROGRESS,
            frozenset({S.DONE}),
            needs_note=True,
            note_label="ยังมีปัญหาอะไรอยู่",
            style="danger",
        ),
        Action(
            "cancel",
            "ยกเลิกใบแจ้ง",
            S.CANCELLED,
            frozenset({S.NEW, S.ACCEPTED}),
            needs_note=True,
            note_label="เหตุผลที่ยกเลิก",
            style="ghost",
        ),
    ]
}


class WorkflowError(Exception):
    """Raised for an unknown action key (programming error, not user error)."""


# --- Who is who ------------------------------------------------------------------


def is_technician(user) -> bool:
    if not user.is_authenticated:
        return False
    cached = getattr(user, "_is_technician", None)
    if cached is None:
        cached = user.groups.filter(name=settings.WORKHUB_TECHNICIAN_GROUP).exists()
        user._is_technician = cached
    return cached


def technician_ids() -> set[int]:
    User = get_user_model()
    ids = set(
        User.objects.filter(is_active=True, groups__name=settings.WORKHUB_TECHNICIAN_GROUP).values_list(
            "id", flat=True
        )
    )
    # Only those who can actually use the module.
    return ids & user_ids_with_level(MODULE, Level.USE)


def manager_ids() -> set[int]:
    """Users with MANAGE level through a group (superusers are left out so the
    system admin is not spammed with every repair)."""
    User = get_user_model()
    return set(
        User.objects.filter(
            is_active=True,
            groups__module_access__module=MODULE,
            groups__module_access__level__gte=Level.MANAGE,
        ).values_list("id", flat=True)
    )


def assignable_users():
    """People a job can be assigned to: technicians first; if no technician
    group is set up yet, anyone who can use the module."""
    User = get_user_model()
    ids = technician_ids() or user_ids_with_level(MODULE, Level.USE)
    return User.objects.filter(id__in=ids).order_by("first_name", "username")


# --- Permission checks -----------------------------------------------------------


def _check(user, ticket: Ticket, key: str) -> tuple[bool, bool]:
    """(role_ok, state_ok): may this kind of user ever do `key` on this
    ticket, and does the ticket's current state allow it right now?"""
    level = get_level(user, MODULE)
    if level < Level.USE:
        return False, False
    manage = level >= Level.MANAGE
    is_reporter = ticket.reporter_id == user.id
    is_assignee = ticket.assignee_id is not None and ticket.assignee_id == user.id
    status = ticket.status

    action = ACTIONS.get(key)
    if key == "accept":
        return (
            is_assignee or is_technician(user) or manage,
            status in action.from_statuses and (ticket.assignee_id is None or is_assignee),
        )
    if key in {"start", "wait_parts", "complete"}:
        return is_assignee or manage, status in action.from_statuses
    if key in {"verify", "reject"}:
        # The inspection is the check on the repair: whoever did (or owns) the job never signs it off.
        # A manager may step in for the reporter, but only on somebody else's job.
        return (is_reporter or manage) and not is_assignee, status in action.from_statuses
    if key == "cancel":
        return is_reporter or manage, status in action.from_statuses
    if key == "assign":
        return manage, status in Ticket.OPEN
    if key == "edit":
        return (
            is_reporter or manage,
            (is_reporter and status == S.NEW) or (manage and status in Ticket.ACTIVE),
        )
    if key == "comment":
        return True, True
    if key == "upload":
        return is_reporter or is_assignee or manage or is_technician(user), True
    return False, False


def can(user, ticket: Ticket, key: str) -> bool:
    role_ok, state_ok = _check(user, ticket, key)
    return role_ok and state_ok


def available_actions(user, ticket: Ticket) -> list[Action]:
    return [a for a in ACTIONS.values() if can(user, ticket, a.key)]


def action_keys(user, ticket: Ticket) -> list[str]:
    """Everything this user may do with the ticket right now, as keys for the
    UI: workflow actions plus "edit", "assign", "comment", "upload"."""
    keys = [a.key for a in available_actions(user, ticket)]
    keys += [k for k in ("edit", "assign", "comment", "upload") if can(user, ticket, k)]
    return keys


def machine_action_keys(user, machine: Machine) -> list[str]:
    level = get_level(user, MODULE)
    keys = []
    if level >= Level.MANAGE:
        keys.append("edit")
    if level >= Level.USE and machine.is_active:
        keys.append("report")
    return keys


def _require(user, ticket, key):
    """Wrong role -> PermissionDenied; right role but the ticket moved on -> Conflict."""
    role_ok, state_ok = _check(user, ticket, key)
    if not role_ok:
        raise PermissionDenied("forbidden")
    if not state_ok:
        raise Conflict("status_changed", "The ticket's status has changed, reload and try again")


def _event(ticket, user, kind, text="", note="", from_status="", to_status="", code="", params=None):
    return TicketEvent.objects.create(
        ticket=ticket,
        actor=user,
        kind=kind,
        text=text[:200],
        note=note,
        from_status=from_status,
        to_status=to_status,
        code=code,
        params=params or {},
    )


def _label(ticket: Ticket) -> str:
    return f"{ticket.number} {truncatechars(ticket.title, 40)}"


def _np(ticket: Ticket, **extra) -> dict:
    """Standard notification params."""
    return {"number": ticket.number, "title": ticket.title, **extra}


def _changed() -> None:
    """Drop the cached dashboard / board numbers after any write."""
    from . import selectors

    forget(*selectors.CACHE_KEYS)
    transaction.on_commit(lambda: forget(*selectors.CACHE_KEYS))


def _invalid(message, code, field):
    return ValidationError(message, code=code, params={"field": field})


# --- Create / edit ---------------------------------------------------------------


def resolve_machine(code: str | None, current: Machine | None = None) -> Machine | None:
    """Machine for a code from the UI (None/"" = no machine). Only active
    machines can be picked (the one the ticket already has is always fine)."""
    code = (code or "").strip().upper()
    if not code:
        return None
    machine = Machine.objects.filter(code=code).first()
    if machine is None or not (machine.is_active or (current is not None and current.pk == machine.pk)):
        raise _invalid(f"Unknown machine {code}", "machine_not_found", "machine")
    return machine


def _clean_title(title) -> str:
    title = (title or "").strip()
    if not title:
        raise _invalid("Title is required", "required", "title")
    if len(title) > Ticket._meta.get_field("title").max_length:
        raise _invalid("Title is too long", "too_long", "title")
    return title


def _clean_priority(value) -> int:
    if value not in Ticket.Priority.values:
        raise _invalid("Priority must be 1-4", "invalid_choice", "priority")
    return int(value)


def _clean_location(location) -> str:
    location = (location or "").strip()
    if len(location) > Ticket._meta.get_field("location").max_length:
        raise _invalid("Location is too long", "too_long", "location")
    return location


@transaction.atomic
def create_ticket(reporter, data: dict, files=None, request=None) -> Ticket:
    if get_level(reporter, MODULE) < Level.USE:
        raise PermissionDenied("forbidden")
    title = _clean_title(data.get("title"))
    location = _clean_location(data.get("location"))
    machine = data.get("machine")
    if machine is None and not location:
        raise _invalid("Pick a machine or give a location", "place_required", "location")
    ticket = Ticket(
        number=next_document_number("MR"),
        title=title,
        description=(data.get("description") or "").strip(),
        machine=machine,
        location=location,
        priority=_clean_priority(data.get("priority") or Ticket.Priority.NORMAL),
        due_date=data.get("due_date"),
        reporter=reporter,
    )
    ticket.save()
    _event(ticket, reporter, TicketEvent.Kind.CREATED, text="แจ้งซ่อม", to_status=S.NEW, code="created")
    if files:
        save_attachments(ticket, files, MODULE, reporter, kind="before")

    url = ticket.get_absolute_url()
    urgent = ticket.priority >= Ticket.Priority.URGENT
    recipients = technician_ids() or manager_ids()
    if urgent:
        recipients |= manager_ids()
    prefix = "🚨 ด่วนมาก " if urgent else ""
    notify(
        recipients,
        f"{prefix}แจ้งซ่อมใหม่ {_label(ticket)} · {ticket.place}",
        url,
        MODULE,
        actor=reporter,
        code="maintenance.new_urgent" if urgent else "maintenance.new",
        params=_np(ticket, place=ticket.place, actor=display_name(reporter)),
    )
    audit(reporter, MODULE, "ticket_create", f"แจ้งซ่อม {_label(ticket)}", ticket, request)
    _changed()
    return ticket


TRACKED_FIELDS = ["title", "description", "machine", "location", "priority", "due_date"]


@transaction.atomic
def update_ticket(ticket: Ticket, user, data: dict, request=None) -> Ticket:
    """Edit the reporter-supplied fields. Only keys present in `data` change:
    title, description, machine (Machine | None), location, priority, due_date."""
    ticket = Ticket.objects.select_for_update().get(pk=ticket.pk)
    _require(user, ticket, "edit")

    new = {}
    for name in TRACKED_FIELDS:
        if name not in data:
            continue
        value = data[name]
        if name == "title":
            value = _clean_title(value)
        elif name == "description":
            value = (value or "").strip()
        elif name == "location":
            value = _clean_location(value)
        elif name == "priority":
            value = _clean_priority(value)
        new[name] = value

    new_machine = new["machine"] if "machine" in new else ticket.machine
    new_location = new["location"] if "location" in new else ticket.location
    if new_machine is None and not new_location:
        raise _invalid("Pick a machine or give a location", "place_required", "location")

    changed = []
    for name, value in new.items():
        if getattr(ticket, name) != value:
            setattr(ticket, name, value)
            changed.append(name)
    if changed:
        ticket.save()
        labels = [str(Ticket._meta.get_field(n).verbose_name) for n in changed]
        text = "แก้ไข " + ", ".join(labels)
        _event(ticket, user, TicketEvent.Kind.EDITED, text=text, code="edited", params={"fields": changed})
        audit(user, MODULE, "ticket_edit", f"{text} ใน {_label(ticket)}", ticket, request)
        _changed()
    return ticket


# --- Assignment ------------------------------------------------------------------


def resolve_assignee(assignee_id: int | None):
    if assignee_id is None:
        return None
    user = get_user_model().objects.filter(pk=assignee_id, is_active=True).first()
    if user is None:
        raise _invalid("Unknown user", "assignee_not_found", "assignee_id")
    return user


@transaction.atomic
def assign(ticket: Ticket, user, assignee, request=None) -> Ticket:
    ticket = Ticket.objects.select_for_update().get(pk=ticket.pk)
    _require(user, ticket, "assign")
    if assignee is not None and get_level(assignee, MODULE) < Level.USE:
        raise _invalid("This person cannot use the maintenance module", "assignee_not_allowed", "assignee_id")
    previous = ticket.assignee
    if previous == assignee:
        return ticket
    ticket.assignee = assignee
    ticket.save(update_fields=["assignee", "updated_at"])
    url = ticket.get_absolute_url()
    actor_name = display_name(user)
    if assignee:
        text = f"มอบหมายให้ {display_name(assignee)}"
        notify(
            [assignee],
            f"คุณได้รับมอบหมายงานซ่อม {_label(ticket)}",
            url,
            MODULE,
            actor=user,
            code="maintenance.assigned",
            params=_np(ticket, actor=actor_name),
        )
        event_code, event_params = "assigned", {"assignee": display_name(assignee)}
    else:
        text = "ยกเลิกการมอบหมาย"
        event_code, event_params = "unassigned", {}
    if previous:
        notify(
            [previous],
            f"งาน {_label(ticket)} ถูกย้ายไปให้คนอื่นแล้ว",
            url,
            MODULE,
            actor=user,
            code="maintenance.moved_away",
            params=_np(ticket, actor=actor_name),
        )
    _event(ticket, user, TicketEvent.Kind.ASSIGNED, text=text, code=event_code, params=event_params)
    audit(user, MODULE, "ticket_assign", f"{text} · {_label(ticket)}", ticket, request)
    _changed()
    return ticket


# --- Status changes --------------------------------------------------------------

# action -> (who is told, notification code, Thai fallback)
_NOTIFY = {
    "accept": ("reporter", "maintenance.accepted", "{actor} รับงาน {label} แล้ว"),
    "start": ("reporter", "maintenance.started", "{actor} เริ่มซ่อม {label} แล้ว"),
    "wait_parts": ("reporter", "maintenance.waiting_parts", "{label} รออะไหล่: {note}"),
    "complete": ("reporter", "maintenance.done", "{label} ซ่อมเสร็จแล้ว รอคุณตรวจรับ"),
    "verify": ("assignee", "maintenance.verified", "{label} ผู้แจ้งตรวจรับแล้ว ปิดงานเรียบร้อย"),
    "reject": ("assignee", "maintenance.rejected", "{label} ถูกส่งกลับ: {note}"),
    "cancel": ("assignee", "maintenance.cancelled", "{label} ถูกยกเลิก: {note}"),
}
_NOTE_FIELD = {"wait_parts", "reject", "cancel"}  # notification params carry the note


@transaction.atomic
def perform(ticket: Ticket, user, key: str, note: str = "", request=None, report: dict | None = None) -> Ticket:
    """Run one workflow action. `report` is required for "complete"."""
    action = ACTIONS.get(key)
    if action is None:
        raise WorkflowError(f"Unknown action {key}")

    # Re-read with a row lock so two people clicking at once cannot both win.
    ticket = Ticket.objects.select_for_update().get(pk=ticket.pk)
    _require(user, ticket, key)

    note = (note or "").strip()
    if action.needs_note and not note:
        raise _invalid("A note is required", "note_required", "note")

    now = timezone.now()
    from_status = ticket.status

    if key == "accept":
        if ticket.assignee_id is None:
            ticket.assignee = user
        ticket.accepted_at = now
    elif key == "start":
        ticket.started_at = ticket.started_at or now
        ticket.accepted_at = ticket.accepted_at or now
    elif key == "complete":
        if not report or not (report.get("action_taken") or "").strip():
            raise _invalid("Describe what was done", "action_taken_required", "action_taken")
        for field in ("cause", "action_taken", "parts_used", "work_minutes"):
            if field in report:
                setattr(ticket, field, report[field])
        ticket.done_at = now
    elif key == "verify":
        ticket.closed_at = now
    elif key == "reject":
        ticket.reopen_count += 1
        ticket.done_at = None
    elif key == "cancel":
        ticket.closed_at = now

    ticket.status = action.to_status
    ticket.save()

    _event(
        ticket,
        user,
        TicketEvent.Kind.STATUS,
        text=action.label,
        note=note,
        from_status=from_status,
        to_status=action.to_status,
        code=key,
        params={"on_behalf_of": display_name(ticket.reporter)} if key in {"verify", "reject"} and user.pk != ticket.reporter_id else None,
    )

    who, code, template = _NOTIFY[key]
    target = ticket.reporter if who == "reporter" else ticket.assignee
    if target is not None:
        short_note = truncatechars(note, 80)
        params = _np(ticket, actor=display_name(user))
        if key in _NOTE_FIELD:
            params["note"] = short_note
        message = template.format(actor=display_name(user), label=_label(ticket), note=short_note)
        notify([target], message, ticket.get_absolute_url(), MODULE, actor=user, code=code, params=params)

    audit(user, MODULE, f"ticket_{key}", f"{action.label} · {_label(ticket)}", ticket, request)
    _changed()
    return ticket


def complete(ticket: Ticket, user, report: dict, files=None, request=None) -> Ticket:
    with transaction.atomic():
        ticket = perform(ticket, user, "complete", note=report.get("note", ""), request=request, report=report)
        if files:
            save_attachments(ticket, files, MODULE, user, kind="after")
    return ticket


# --- Comments and files ----------------------------------------------------------


@transaction.atomic
def add_comment(ticket: Ticket, user, text: str, files=None, request=None) -> TicketEvent:
    _require(user, ticket, "comment")
    text = (text or "").strip()
    files = list(files or [])
    if not text and not files:
        raise _invalid("Write a message or attach a file", "comment_empty", "text")
    if files:
        if not can(user, ticket, "upload"):
            raise PermissionDenied("forbidden")
        save_attachments(ticket, files, MODULE, user, kind="comment")
    summary = f"แนบไฟล์ {len(files)} ไฟล์" if files else ""
    event = _event(
        ticket, user, TicketEvent.Kind.COMMENT, text=summary, note=text, code="comment", params={"files": len(files)}
    )
    notify(
        [ticket.reporter, ticket.assignee],
        f"{display_name(user)} แสดงความคิดเห็นใน {_label(ticket)}",
        ticket.get_absolute_url(),
        MODULE,
        actor=user,
        code="maintenance.comment",
        params=_np(ticket, actor=display_name(user)),
    )
    audit(user, MODULE, "ticket_comment", f"ความคิดเห็นใน {_label(ticket)}", ticket, request)
    _changed()
    return event


# --- Machines --------------------------------------------------------------------

CODE_RE = re.compile(r"[A-Z0-9][A-Z0-9_-]*")


def _require_manage(user):
    if get_level(user, MODULE) < Level.MANAGE:
        raise PermissionDenied("forbidden")


def _clean_machine(data: dict, machine: Machine | None) -> dict:
    """Validated values for the keys present in `data`."""
    out = {}
    if "code" in data:
        code = (data["code"] or "").strip().upper()
        max_len = Machine._meta.get_field("code").max_length
        if not CODE_RE.fullmatch(code):
            raise _invalid("Use only A-Z, 0-9, - and _ (start with a letter or digit)", "invalid_code", "code")
        if len(code) > max_len:
            raise _invalid("Code is too long", "too_long", "code")
        clash = Machine.objects.filter(code=code)
        if machine is not None:
            clash = clash.exclude(pk=machine.pk)
        if clash.exists():
            raise _invalid("This code is already used", "code_taken", "code")
        out["code"] = code
    if "name" in data:
        name = (data["name"] or "").strip()
        if not name:
            raise _invalid("Name is required", "required", "name")
        if len(name) > Machine._meta.get_field("name").max_length:
            raise _invalid("Name is too long", "too_long", "name")
        out["name"] = name
    if "location" in data:
        location = (data["location"] or "").strip()
        if len(location) > Machine._meta.get_field("location").max_length:
            raise _invalid("Location is too long", "too_long", "location")
        out["location"] = location
    if "note" in data:
        out["note"] = (data["note"] or "").strip()
    if "is_active" in data:
        out["is_active"] = bool(data["is_active"])
    return out


@transaction.atomic
def create_machine(user, data: dict, request=None) -> Machine:
    _require_manage(user)
    data = {"code": "", "name": "", **data}  # missing = empty -> the usual validation errors
    machine = Machine(**_clean_machine(data, None))
    machine.save()
    audit(user, MODULE, "machine_create", f"เพิ่มเครื่อง {machine}", machine, request)
    _changed()
    return machine


@transaction.atomic
def update_machine(machine: Machine, user, data: dict, request=None) -> Machine:
    _require_manage(user)
    for name, value in _clean_machine(data, machine).items():
        setattr(machine, name, value)
    machine.save()
    audit(user, MODULE, "machine_update", f"แก้ไขเครื่อง {machine}", machine, request)
    _changed()
    return machine
