"""What the documents module does when the review module says something happened.

The signals arrive after the review's own commit (send_robust). They may arrive
twice, late, or after the document already moved on (a person cancelled it on this
side first). So a handler acts only when the review request is really in the state
the signal names, and only when the document is still in a state the change makes
sense from (services.apply_review_result): the same signal twice changes nothing.
"""

from __future__ import annotations

from django.db import transaction
from django.dispatch import receiver

from reviews.models import ReviewEvent, ReviewRequest
from reviews.signals import changes_requested, review_finished

from . import services
from .models import MODULE, Document

S = Document.Status

OUTCOMES = {
    # outcome: (document status, event code, notification code, message, review event that tells who/why)
    "approved": (S.APPROVED, "review_approved", "documents.approved", "{label} อนุมัติแล้ว", "approved"),
    "rejected": (S.REJECTED, "review_rejected", "documents.rejected", "{label} ไม่ได้รับอนุมัติ: {note}", "rejected"),
    "cancelled": (S.CANCELLED, "review_cancelled", "documents.cancelled", "{label} ถูกยกเลิก", "cancelled"),
}


def _documents(review: ReviewRequest) -> list[Document]:
    if review.source_module != MODULE:
        return []
    return list(Document.objects.filter(review=review))


def _current(review: ReviewRequest) -> ReviewRequest:
    return ReviewRequest.objects.get(pk=review.pk)


def handle_changes_requested(review: ReviewRequest, by, comment: str) -> None:
    if _current(review).status != ReviewRequest.Status.CHANGES:
        return  # a late signal: the request has moved on (sent again, finished) since
    for doc in _documents(review):
        with transaction.atomic():
            services.apply_review_result(
                doc,
                status=S.CHANGES,
                actor=by,
                code="review_changes",
                note=comment or "",
                notify_code="documents.changes",
                message="{label} ถูกส่งกลับให้แก้ไข: {note}",
            )


def handle_review_finished(review: ReviewRequest, outcome: str) -> None:
    if outcome not in OUTCOMES or _current(review).status != outcome:
        return  # unknown, or a late / contradicting signal: the review's own state is the truth
    status, code, notify_code, message, event_code = OUTCOMES[outcome]
    event = ReviewEvent.objects.filter(request=review, code=event_code).select_related("actor").order_by("-id").first()
    actor = event.actor if event else None
    note = event.note if event and outcome in ("rejected", "cancelled") else ""
    for doc in _documents(review):
        with transaction.atomic():
            services.apply_review_result(
                doc, status=status, actor=actor, code=code, note=note, notify_code=notify_code, message=message
            )


@receiver(changes_requested, dispatch_uid="documents.changes_requested")
def on_changes_requested(sender, request, by, comment, **kwargs):
    handle_changes_requested(request, by, comment)


@receiver(review_finished, dispatch_uid="documents.review_finished")
def on_review_finished(sender, request, outcome, **kwargs):
    handle_review_finished(request, outcome)
