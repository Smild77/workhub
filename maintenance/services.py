"""
The repair-ticket workflow lives here, in one place, so views stay thin and
the rules can be tested without a browser.

    รอรับงาน ──รับงาน──▶ รับงานแล้ว ──เริ่มซ่อม──▶ กำลังซ่อม ──ซ่อมเสร็จ──▶ รอตรวจรับ ──ตรวจรับ──▶ ปิดงาน
                                                     │   ▲                      │
                                             รออะไหล่ │   │ เริ่มซ่อม             │ ส่งกลับ (ยังไม่หาย)
                                                     ▼   │                      │
                                                    รออะไหล่ ◀───────────────────┘ (กลับไป "กำลังซ่อม")

    ยกเลิก: ทำได้ตอน "รอรับงาน" หรือ "รับงานแล้ว" (ผู้แจ้ง หรือผู้ดูแลหมวด)
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.template.defaultfilters import truncatechars
from django.utils import timezone

from core.models import Level
from core.permissions import get_level, user_ids_with_level
from core.services import audit, next_document_number, notify, save_attachments
from core.templatetags.workhub import display_name

from .models import MODULE, Ticket, TicketEvent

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
    """Raised when an action is not possible right now (e.g. status changed)."""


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


def can(user, ticket: Ticket, key: str) -> bool:
    level = get_level(user, MODULE)
    if level < Level.USE:
        return False
    manage = level >= Level.MANAGE
    is_reporter = ticket.reporter_id == user.id
    is_assignee = ticket.assignee_id is not None and ticket.assignee_id == user.id

    action = ACTIONS.get(key)
    if action and ticket.status not in action.from_statuses:
        return False

    if key == "accept":
        return is_assignee or (ticket.assignee_id is None and (is_technician(user) or manage))
    if key in {"start", "wait_parts", "complete"}:
        return is_assignee or manage
    if key in {"verify", "reject", "cancel"}:
        return is_reporter or manage
    if key == "assign":
        return manage and ticket.status in Ticket.OPEN
    if key == "edit":
        return (is_reporter and ticket.status == S.NEW) or (manage and ticket.status in Ticket.ACTIVE)
    if key == "comment":
        return True
    if key == "upload":
        return is_reporter or is_assignee or manage or is_technician(user)
    return False


def available_actions(user, ticket: Ticket) -> list[Action]:
    return [a for a in ACTIONS.values() if can(user, ticket, a.key)]


def _require(user, ticket, key):
    if not can(user, ticket, key):
        raise PermissionDenied("ทำรายการนี้ไม่ได้ (ไม่มีสิทธิ์ หรือสถานะงานเปลี่ยนไปแล้ว)")


def _event(ticket, user, kind, text="", note="", from_status="", to_status=""):
    return TicketEvent.objects.create(
        ticket=ticket,
        actor=user,
        kind=kind,
        text=text[:200],
        note=note,
        from_status=from_status,
        to_status=to_status,
    )


def _label(ticket: Ticket) -> str:
    return f"{ticket.number} {truncatechars(ticket.title, 40)}"


# --- Create / edit ---------------------------------------------------------------


@transaction.atomic
def create_ticket(reporter, data: dict, files=None, request=None) -> Ticket:
    if get_level(reporter, MODULE) < Level.USE:
        raise PermissionDenied("ไม่มีสิทธิ์แจ้งซ่อม")
    ticket = Ticket(
        number=next_document_number("MR"),
        title=data["title"],
        description=data.get("description", ""),
        machine=data.get("machine"),
        location=data.get("location", ""),
        priority=data.get("priority") or Ticket.Priority.NORMAL,
        due_date=data.get("due_date"),
        reporter=reporter,
    )
    ticket.save()
    _event(ticket, reporter, TicketEvent.Kind.CREATED, text="แจ้งซ่อม", to_status=S.NEW)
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
    )
    audit(reporter, MODULE, "ticket_create", f"แจ้งซ่อม {_label(ticket)}", ticket, request)
    return ticket


TRACKED_FIELDS = ["title", "description", "machine", "location", "priority", "due_date"]


@transaction.atomic
def update_ticket(ticket: Ticket, user, form, request=None) -> Ticket:
    _require(user, ticket, "edit")
    changed = [form.fields[name].label for name in form.changed_data if name in TRACKED_FIELDS]
    form.save()
    if changed:
        text = "แก้ไข " + ", ".join(str(c) for c in changed)
        _event(ticket, user, TicketEvent.Kind.EDITED, text=text)
        audit(user, MODULE, "ticket_edit", f"{text} ใน {_label(ticket)}", ticket, request)
    return ticket


# --- Assignment ------------------------------------------------------------------


@transaction.atomic
def assign(ticket: Ticket, user, assignee, request=None) -> Ticket:
    _require(user, ticket, "assign")
    if assignee is not None and get_level(assignee, MODULE) < Level.USE:
        raise ValidationError("คนนี้ไม่มีสิทธิ์ใช้งานหมวดแจ้งซ่อม")
    previous = ticket.assignee
    if previous == assignee:
        return ticket
    ticket.assignee = assignee
    ticket.save(update_fields=["assignee", "updated_at"])
    url = ticket.get_absolute_url()
    if assignee:
        text = f"มอบหมายให้ {display_name(assignee)}"
        notify([assignee], f"คุณได้รับมอบหมายงานซ่อม {_label(ticket)}", url, MODULE, actor=user)
    else:
        text = "ยกเลิกการมอบหมาย"
    if previous:
        notify([previous], f"งาน {_label(ticket)} ถูกย้ายไปให้คนอื่นแล้ว", url, MODULE, actor=user)
    _event(ticket, user, TicketEvent.Kind.ASSIGNED, text=text)
    audit(user, MODULE, "ticket_assign", f"{text} · {_label(ticket)}", ticket, request)
    return ticket


# --- Status changes --------------------------------------------------------------

_NOTIFY_TEXT = {
    "accept": ("reporter", "{actor} รับงาน {label} แล้ว"),
    "start": ("reporter", "{actor} เริ่มซ่อม {label} แล้ว"),
    "wait_parts": ("reporter", "{label} รออะไหล่: {note}"),
    "complete": ("reporter", "{label} ซ่อมเสร็จแล้ว รอคุณตรวจรับ"),
    "verify": ("assignee", "{label} ผู้แจ้งตรวจรับแล้ว ปิดงานเรียบร้อย"),
    "reject": ("assignee", "{label} ถูกส่งกลับ: {note}"),
    "cancel": ("assignee", "{label} ถูกยกเลิก: {note}"),
}


@transaction.atomic
def perform(ticket: Ticket, user, key: str, note: str = "", request=None, report: dict | None = None) -> Ticket:
    """Run one workflow action. `report` is required for "complete"."""
    action = ACTIONS.get(key)
    if action is None:
        raise WorkflowError(f"ไม่รู้จักคำสั่ง {key}")

    # Re-read with a row lock so two people clicking at once cannot both win.
    ticket = Ticket.objects.select_for_update().get(pk=ticket.pk)
    _require(user, ticket, key)

    note = (note or "").strip()
    if action.needs_note and not note:
        raise ValidationError(f"กรุณากรอก: {action.note_label}")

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
            raise ValidationError("กรุณากรอกสิ่งที่แก้ไข")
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
    )

    who, template = _NOTIFY_TEXT[key]
    target = ticket.reporter if who == "reporter" else ticket.assignee
    if target is not None:
        message = template.format(actor=display_name(user), label=_label(ticket), note=truncatechars(note, 80))
        notify([target], message, ticket.get_absolute_url(), MODULE, actor=user)

    audit(user, MODULE, f"ticket_{key}", f"{action.label} · {_label(ticket)}", ticket, request)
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
    if not text and not files:
        raise ValidationError("พิมพ์ข้อความหรือแนบไฟล์อย่างน้อยหนึ่งอย่าง")
    if files:
        if not can(user, ticket, "upload"):
            raise PermissionDenied("ไม่มีสิทธิ์แนบไฟล์ในงานนี้")
        save_attachments(ticket, files, MODULE, user, kind="comment")
    summary = f"แนบไฟล์ {len(files)} ไฟล์" if files else ""
    event = _event(ticket, user, TicketEvent.Kind.COMMENT, text=summary, note=text)
    notify(
        [ticket.reporter, ticket.assignee],
        f"{display_name(user)} แสดงความคิดเห็นใน {_label(ticket)}",
        ticket.get_absolute_url(),
        MODULE,
        actor=user,
    )
    audit(user, MODULE, "ticket_comment", f"ความคิดเห็นใน {_label(ticket)}", ticket, request)
    return event
