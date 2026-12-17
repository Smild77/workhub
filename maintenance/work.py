"""What the maintenance module puts on the "งานของฉัน" page."""

from django.urls import reverse
from django.utils import timezone

from core.models import Level
from core.registry import WorkSection

from .models import Ticket
from .services import is_technician

ROWS = "maintenance/_ticket_rows.html"
LIMIT = 5


def _qs():
    return Ticket.objects.select_related("machine", "reporter", "assignee")


def _section(title, qs, more_query, **kwargs):
    count = qs.count()
    return WorkSection(
        title=title,
        items=list(qs[:LIMIT]),
        template=ROWS,
        count=count,
        more_url=f"{reverse('maintenance:dashboard')}?{more_query}" if count > LIMIT else None,
        **kwargs,
    )


def my_work(user, level):
    sections = []
    open_ = Ticket.OPEN
    if level >= Level.USE:
        sections.append(
            _section(
                "งานซ่อมที่มอบให้ฉัน",
                _qs().filter(assignee=user, status__in=open_).order_by("-priority", "created_at"),
                f"tab=open&assignee={user.pk}",
                empty_text="ไม่มีงานซ่อมค้างอยู่ที่คุณ",
            )
        )
        sections.append(
            _section(
                "รอฉันตรวจรับ",
                _qs().filter(reporter=user, status=Ticket.Status.DONE).order_by("done_at"),
                "tab=done",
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
                tone="danger",
                empty_text="ไม่มีงานเกินกำหนด",
            )
        )
    if level >= Level.USE:
        sections.append(
            _section(
                "งานที่ฉันแจ้ง (ยังไม่เสร็จ)",
                _qs().filter(reporter=user, status__in=open_).order_by("-created_at"),
                "tab=open&mine=1",
                tone="info",
                empty_text="ไม่มีงานที่คุณแจ้งค้างอยู่",
            )
        )
    return sections
