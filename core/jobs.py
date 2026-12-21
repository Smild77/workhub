"""
Scheduled jobs.

A job is a plain function registered with @job. The `run_jobs` command (the
`scheduler` container) calls run_due() every few minutes; a job runs only when
it is due. Each app can add its own jobs in `<app>/jobs.py`.

    from core.jobs import job

    @job("maintenance.something", every_minutes=60)
    def something():
        ...

State (when it last ran, whether it failed) lives in the JobRun table, so it
survives restarts and is visible on the health page / in admin.
"""

import logging
import traceback
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.module_loading import autodiscover_modules

log = logging.getLogger(__name__)

MAX_ERROR_CHARS = 4000


@dataclass
class Job:
    name: str
    every_minutes: int
    func: callable


REGISTRY: dict[str, Job] = {}


def job(name: str, every_minutes: int):
    """Decorator: register `func` to run every `every_minutes` minutes."""

    def wrap(func):
        REGISTRY[name] = Job(name, every_minutes, func)
        return func

    return wrap


def autodiscover():
    """Import `jobs.py` of every installed app so their @job calls run."""
    autodiscover_modules("jobs")


def _claim(j: Job, now, force: bool):
    """
    Mark the job as running if it is due. Returns True if THIS process may run it.

    The row is locked (select_for_update skip_locked) so two scheduler
    processes can't both claim the same job: the second one skips it.
    (SQLite ignores row locks; it only has one writer anyway.)
    """
    from .models import JobRun

    JobRun.objects.get_or_create(name=j.name)
    with transaction.atomic():
        row = JobRun.objects.select_for_update(skip_locked=True).filter(name=j.name).first()
        if row is None:
            return False  # someone else holds the row right now
        due = (
            row.last_started_at is None
            or row.last_started_at + timedelta(minutes=j.every_minutes) <= now
        )
        if row.last_status == JobRun.RUNNING and not force:
            # A crashed scheduler can leave "running" behind; treat it as stale
            # after two intervals (or an hour, whichever is longer).
            stale_after = timedelta(minutes=max(60, j.every_minutes * 2))
            if row.last_started_at and now - row.last_started_at < stale_after:
                return False
        if not (due or force):
            return False
        row.last_started_at = now
        row.last_status = JobRun.RUNNING
        row.last_error = ""
        row.save(update_fields=["last_started_at", "last_status", "last_error"])
        return True


def _finish(j: Job, error: str):
    from .models import JobRun

    JobRun.objects.filter(name=j.name).update(
        last_finished_at=timezone.now(),
        last_status=JobRun.ERROR if error else JobRun.OK,
        last_error=error[:MAX_ERROR_CHARS],
        run_count=F("run_count") + 1,
    )


def run_due(now=None, force=None) -> list[dict]:
    """
    Run every job that is due (or only the names in `force`, regardless of
    schedule). Returns [{"name", "status", "error"}] for the jobs that ran.
    One job crashing never stops the others.
    """
    autodiscover()
    now = now or timezone.now()
    force = set(force or [])
    results = []
    for j in sorted(REGISTRY.values(), key=lambda x: x.name):
        if force and j.name not in force:
            continue
        if not _claim(j, now, force=j.name in force):
            continue
        error = ""
        try:
            j.func()
        except Exception:  # noqa: BLE001 - a bad job must not stop the others
            error = traceback.format_exc()
            log.exception("Job %s failed", j.name)
        _finish(j, error)
        results.append({"name": j.name, "status": "error" if error else "ok", "error": error})
    return results


# --- Built-in jobs -------------------------------------------------------------


@job("core.cleanup_notifications", every_minutes=24 * 60)
def cleanup_notifications():
    """Delete READ notifications older than WORKHUB_NOTIFICATION_RETENTION_DAYS."""
    from .models import Notification

    cutoff = timezone.now() - timedelta(days=settings.WORKHUB_NOTIFICATION_RETENTION_DAYS)
    deleted, _ = Notification.objects.filter(is_read=True, created_at__lt=cutoff).delete()
    log.info("Deleted %s old read notifications", deleted)


@job("core.cleanup_tokens", every_minutes=24 * 60)
def cleanup_tokens():
    """Delete API tokens that were revoked or expired more than 30 days ago."""
    from django.db.models import Q

    from .models import ApiToken

    cutoff = timezone.now() - timedelta(days=30)
    # A revoked token has no "revoked at" time, so use its expiry if it has one,
    # otherwise its creation time (a conservative stand-in).
    revoked_old = Q(revoked=True) & (
        Q(expires_at__lt=cutoff) | Q(expires_at__isnull=True, created_at__lt=cutoff)
    )
    expired_old = Q(expires_at__lt=cutoff)
    deleted, _ = ApiToken.objects.filter(revoked_old | expired_old).delete()
    log.info("Deleted %s old API tokens", deleted)
