"""Scheduled jobs of the review module (picked up by core.jobs.autodiscover)."""

import logging

from core.jobs import job

from . import services

log = logging.getLogger(__name__)


@job("reviews.remind", every_minutes=60)
def remind():
    """Nudge reviewers who have held a request for WORKHUB_REVIEW_REMIND_DAYS
    days (and their delegates), then again every 24 hours."""
    sent = services.send_reminders()
    log.info("Sent %s review reminders", sent)
