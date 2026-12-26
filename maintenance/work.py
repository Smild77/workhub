"""What the maintenance module puts on the "งานของฉัน" page."""

from django.db.models import Q
from django.utils import timezone

from core.models import Level
from core.registry import WorkSection

from .models import Ticket
from .services import is_technician

LIMIT = 5


def _qs():
    return Ticket.objects.select_related("machine", "reporter", "assignee")


def _section(title, qs, more_query, **kwargs):
    count = qs.count()
    return WorkSection(
        title=title,
        items=list(qs[:LIMIT]),
        count=count,
        more_url=f"/maintenance/?{more_query}" if count > LIMIT else None,
        **kwargs,
    )


def work_item(t: Ticket) -> dict:
    """One ticket as shown in a "งานของฉัน" box (used by /api/me/work)."""
    return {
        "number": t.number,
        "title": t.title,
        "place": t.place,
        "status": t.status,
        "priority": t.priority,
        "assignee": (t.assignee.get_full_name() or t.assignee.get_username()) if t.assignee_id else None,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "created_at": t.created_at.isoformat(),
        "is_overdue": t.is_overdue,
        "is_active": t.is_active,
        "age_days": t.age_days,
        "url": t.get_absolute_url(),
        "is_log": t.is_log,
    }


def my_work(user, level):
    sections = []
    open_ = Ticket.OPEN
    if level >= Level.USE:
        sections.append(
            _section(
                "งานซ่อมที่มอบให้ฉัน",
                _qs().filter(assignee=user, status__in=open_).order_by("-priority", "created_at"),
                f"tab=open&assignee={user.pk}",
                key="assigned_to_me",
                empty_text="ไม่มีงานซ่อมค้างอยู่ที่คุณ",
            )
        )
        # My reports, but never my own logs; a manager also checks everybody else's logs.
        to_verify = Q(reporter=user, work_date__isnull=True)
        if level >= Level.MANAGE:
            to_verify |= Q(work_date__isnull=False) & ~Q(reporter=user) & ~Q(assignee=user)
        sections.append(
            _section(
                "รอฉันตรวจรับ",
                _qs().filter(to_verify, status=Ticket.Status.DONE).order_by("done_at"),
                "tab=done",
                key="to_verify",
                tone="attention",
                empty_text="ไม่มีงานรอตรวจรับ",
                help_text="ช่างซ่อมเสร็จแล้ว ไปดูหน้างานแล้วกด 'ตรวจรับ' หรือ 'ส่งกลับ' ถ้ายังไม่หาย",
            )
        )
    if is_technician(user) or level >= Level.MANAGE:
        sections.append(
            _section(
                "งานใหม่ ยังไม่มีคนรับ",
                _qs().filter(status=Ticket.Status.NEW, assignee__isnull=True).order_by("-priority", "created_at"),
                "tab=new",
                key="unassigned",
                tone="attention",
                empty_text="ไม่มีงานใหม่ค้าง",
            )
        )
    if level >= Level.MANAGE:
        sections.append(
            _section(
                "เกินกำหนดเสร็จ",
                _qs().filter(status__in=open_, due_date__lt=timezone.localdate()).order_by("due_date"),
                "tab=overdue",
                key="overdue",
                tone="danger",
                empty_text="ไม่มีงานเกินกำหนด",
            )
        )
    if level >= Level.USE:
        sections.append(
            _section(
                "งานที่ฉันแจ้ง (ยังไม่เสร็จ)",
                _qs().filter(reporter=user, status__in=open_, work_date__isnull=True).order_by("-created_at"),
                "tab=open&mine=1",
                key="reported_by_me",
                tone="info",
                empty_text="ไม่มีงานที่คุณแจ้งค้างอยู่",
            )
        )
    return sections
