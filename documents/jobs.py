"""Scheduled jobs of the documents module (picked up by core.jobs.autodiscover)."""

import logging

from core.jobs import job
from reviews.models import ReviewRequest

from . import receivers
from .models import Document

log = logging.getLogger(__name__)

R = ReviewRequest.Status
S = Document.Status


def sync_with_reviews() -> int:
    """Bring documents back in line with their review when a signal was lost (a receiver failed
    after the review had committed). Uses the same idempotent handlers as the signals, which
    look at the review's real state. Returns how many documents were fixed."""
    fixed = 0
    stale = Document.objects.filter(
        review__isnull=False,
        status__in=[S.IN_REVIEW, S.CHANGES],
        review__status__in=[R.CHANGES, R.APPROVED, R.REJECTED, R.CANCELLED],
    ).select_related("review")
    for doc in stale:
        before = doc.status
        review = doc.review
        try:
            if review.status == R.CHANGES:
                if doc.status != S.IN_REVIEW:
                    continue  # the document is already waiting for its owner
                event = review.events.filter(code="changes").order_by("-id").select_related("actor").first()
                receivers.handle_changes_requested(
                    review, event.actor if event else None, event.note if event else ""
                )
            else:
                receivers.handle_review_finished(review, review.status)
        except Exception:  # noqa: BLE001 - one bad document must not stop the others
            log.exception("Could not sync document %s with review %s", doc.number, review.number)
            continue
        if Document.objects.filter(pk=doc.pk).exclude(status=before).exists():
            fixed += 1
    return fixed


@job("documents.sync_reviews", every_minutes=15)
def sync_reviews():
    """Fix documents whose status disagrees with their review (a lost signal)."""
    fixed = sync_with_reviews()
    log.info("Synced %s documents with their reviews", fixed)
