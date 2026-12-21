"""What the review module puts on the "งานของฉัน" page."""

from dataclasses import dataclass

from django.utils import timezone

from core.models import Level
from core.registry import WorkSection
from core.templatetags.workhub import display_name

from . import selectors, services
from .models import ReviewRequest

LIMIT = 5
S = ReviewRequest.Status


@dataclass
class Entry:
    """One row of a box: the request plus, in "to_review", whom the user stands in for."""

    review: ReviewRequest
    on_behalf_of: str | None = None


def _days_since(moment) -> int:
    return max(0, (timezone.now() - moment).days) if moment else 0


def work_item(entry) -> dict:
    """One request as shown in a "งานของฉัน" box (used by /api/me/work)."""
    if isinstance(entry, ReviewRequest):
        entry = Entry(entry)
    review = entry.review
    steps = services.ordered_steps(review)
    active = next((s for s in steps if s.status == "active"), None)
    waiting = review.status == S.IN_REVIEW and active is not None
    return {
        "number": review.number,
        "title": review.title,
        "status": review.status,
        "current_step": active.name if active else None,
        "waiting_on": (
            [display_name(a.reviewer) for a in active.assignments.all() if a.decision == "pending"] if waiting else []
        ),
        "waiting_days": _days_since(active.started_at) if waiting else 0,
        "due_date": review.due_date.isoformat() if review.due_date else None,
        "is_overdue": review.is_overdue,
        "on_behalf_of": entry.on_behalf_of,
        "url": review.get_absolute_url(),
    }


def _section(qs, key, more_query, wrap=Entry, **kwargs):
    count = qs.count()
    return WorkSection(
        title=kwargs.pop("title"),
        items=[wrap(r) if wrap else r for r in qs[:LIMIT]],
        count=count,
        more_url=f"/reviews/?{more_query}" if count > LIMIT else None,
        key=key,
        **kwargs,
    )


def my_work(user, level):
    sections = []
    owners = services.owner_ids(user)

    to_review_qs = selectors.request_list(user, box="to_me")
    count = to_review_qs.count()
    entries = []
    for review in to_review_qs[:LIMIT]:
        options = services.turn_options(user, review, owners)
        on_behalf = options[0]["on_behalf_of"] if options and options[0]["on_behalf_of"] else None
        entries.append(Entry(review, on_behalf["name"] if on_behalf else None))
    sections.append(
        WorkSection(
            title="รอฉันรีวิว",
            items=entries,
            count=count,
            more_url="/reviews/?box=to_me" if count > LIMIT else None,
            tone="attention",
            empty_text="ไม่มีเรื่องรอรีวิว",
            help_text="เปิดดูไฟล์แล้วกด อนุมัติ / ให้แก้ไข / ไม่อนุมัติ (รวมเรื่องที่คุณทำแทนคนอื่น)",
            key="to_review",
        )
    )
    if level >= Level.USE:
        base = selectors.request_queryset().filter(submitter=user)
        sections.append(
            _section(
                base.filter(status=S.CHANGES).order_by("updated_at"),
                "changes_needed",
                "box=mine&status=changes",
                title="ถูกส่งกลับให้แก้ไข",
                tone="danger",
                empty_text="ไม่มีเรื่องที่ต้องแก้",
                help_text="ผู้รีวิวขอให้แก้ไข แก้แล้วกด 'ส่งเวอร์ชันใหม่'",
            )
        )
        sections.append(
            _section(
                base.filter(status=S.IN_REVIEW).order_by("created_at"),
                "my_waiting",
                "box=mine&status=in_review",
                title="เรื่องของฉันที่รอรีวิว",
                tone="info",
                empty_text="ไม่มีเรื่องที่รออยู่",
            )
        )
    if level >= Level.MANAGE:
        stuck_ids = services.stuck_assignments().values_list("step__request_id", flat=True)
        qs = (
            selectors.request_queryset()
            .filter(pk__in=stuck_ids)
            .annotate(waiting_since=selectors.waiting_since_expr())
            .order_by("waiting_since")
        )
        sections.append(
            _section(
                qs,
                "stuck",
                "box=all&status=in_review",
                title="ค้างที่ผู้รีวิวนานเกินกำหนด",
                tone="danger",
                empty_text="ไม่มีเรื่องค้างนาน",
            )
        )
    return sections
