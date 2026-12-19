"""
Health endpoints.

/api/health/live  no login; "is the app answering?" (Docker + start scripts)
/api/health       staff only; database, disk, last backup, scheduled jobs
"""

import os
import shutil
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.utils import timezone
from ninja import Router

from . import jobs
from .models import JobRun

router = Router(tags=["health"])

BACKUP_MAX_AGE_HOURS = 36


@router.get("/live", auth=None)
def live(request):
    return {"ok": True}


def _database() -> dict:
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        return {"ok": True}
    except Exception:  # noqa: BLE001
        return {"ok": False}


def _disk() -> dict:
    path = Path(settings.MEDIA_ROOT)
    if not path.exists():
        path = Path(settings.BASE_DIR)
    usage = shutil.disk_usage(path)
    gb = 1024**3
    return {
        "path": str(path),
        "free_gb": round(usage.free / gb, 1),
        "total_gb": round(usage.total / gb, 1),
        "free_percent": round(usage.free * 100 / usage.total, 1) if usage.total else 0,
    }


def _backup() -> dict:
    folder = Path(getattr(settings, "WORKHUB_BACKUP_DIR", Path(settings.BASE_DIR) / "backups"))
    newest = None
    try:
        for f in folder.glob("db-*.sql.gz"):
            m = f.stat().st_mtime
            if newest is None or m > newest:
                newest = m
    except OSError:
        newest = None
    if newest is None:
        return {"last_at": None, "age_hours": None, "ok": False}
    last = datetime.fromtimestamp(newest, tz=dt_timezone.utc)
    age = (timezone.now() - last).total_seconds() / 3600
    return {
        "last_at": last.isoformat(),
        "age_hours": round(age, 1),
        "ok": age <= BACKUP_MAX_AGE_HOURS,
    }


def _jobs() -> list[dict]:
    jobs.autodiscover()
    runs = {r.name: r for r in JobRun.objects.all()}
    out = []
    for name, j in sorted(jobs.REGISTRY.items()):
        r = runs.get(name)
        out.append(
            {
                "name": name,
                "every_minutes": j.every_minutes,
                "last_finished_at": r.last_finished_at.isoformat() if r and r.last_finished_at else None,
                "last_status": r.last_status if r else "",
                "last_error": (r.last_error[:300] if r else ""),
            }
        )
    return out


@router.get("")
def health(request):
    if not request.user.is_staff:
        raise PermissionDenied("forbidden")
    db = _database()
    backup = _backup()
    job_list = _jobs()
    jobs_ok = not any(j["last_status"] == JobRun.ERROR for j in job_list)
    return {
        "ok": bool(db["ok"] and backup["ok"] and jobs_ok),
        "version": settings.WORKHUB_VERSION,
        "build": settings.WORKHUB_BUILD,
        "database": db,
        "disk": _disk(),
        "backup": backup,
        "jobs": job_list,
    }
