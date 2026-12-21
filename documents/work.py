"""What the documents module puts on the "งานของฉัน" page."""

from __future__ import annotations

from django.utils import timezone

from core.models import Level
from core.registry import WorkSection

from . import selectors
from .models import Document

LIMIT = 5
S = Document.Status


def work_item(doc: Document) -> dict:
    """One document as shown in a "งานของฉัน" box (used by /api/me/work)."""
    review = selectors.review_summary(doc.review) if doc.status == S.IN_REVIEW and doc.review_id else None
    since = review["waiting_since"] if review else None
    return {
        "number": doc.number,
        "title": doc.title,
        "status": doc.status,
        "template": doc.template.name,
        "doc_date": doc.doc_date.isoformat(),
        "amount": selectors._money(doc.amount),
        "current_step": review["current_step"]["name"] if review and review["current_step"] else None,
        "waiting_on": review["waiting_on"] if review else [],
        "waiting_days": max(0, (timezone.now() - since).days) if since else 0,
        "url": doc.get_absolute_url(),
    }


def _section(qs, key, query, **kwargs):
    count = qs.count()
    return WorkSection(
        title=kwargs.pop("title"),
        items=list(qs[:LIMIT]),
        count=count,
        more_url=f"/documents/?{query}" if count > LIMIT else None,
        key=key,
        **kwargs,
    )


def my_work(user, level):
    if level < Level.USE:
        return []
    mine = selectors.document_queryset().filter(requester=user)
    return [
        _section(
            mine.filter(status=S.CHANGES).order_by("updated_at"),
            "changes_needed",
            "scope=mine&status=changes",
            title="เอกสารที่ถูกส่งกลับให้แก้ไข",
            tone="danger",
            empty_text="ไม่มีเอกสารที่ต้องแก้",
            help_text="ผู้รีวิวขอให้แก้ไข แก้แล้วกดส่งใหม่",
        ),
        _section(
            mine.filter(status=S.DRAFT).order_by("updated_at"),
            "my_drafts",
            "scope=mine&status=draft",
            title="ร่างที่ยังไม่ได้ส่ง",
            tone="attention",
            empty_text="ไม่มีร่างค้าง",
        ),
        _section(
            mine.filter(status=S.IN_REVIEW).order_by("submitted_at"),
            "in_review",
            "scope=mine&status=in_review",
            title="เอกสารของฉันที่รอรีวิว",
            tone="info",
            empty_text="ไม่มีเอกสารที่รออยู่",
        ),
    ]
