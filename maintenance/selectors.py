"""
Reads for the maintenance API: filtered ticket lists, KPI numbers, and the
dicts the API returns (the `actions` of each ticket come from services).
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from core.cache import cached
from core.templatetags.workhub import display_name

from . import services
from .models import Machine, Ticket

S = Ticket.Status

DASHBOARD_KEY = "maintenance:dashboard"
BOARD_KEY = "maintenance:board"
CACHE_KEYS = (DASHBOARD_KEY, BOARD_KEY)
CACHE_SECONDS = 30

# Tab key -> filter. "open" is reachable by link only (from "งานของฉัน").
TABS = {
    "active": lambda: Q(status__in=Ticket.ACTIVE),
    "new": lambda: Q(status=S.NEW),
    "working": lambda: Q(status__in=[S.ACCEPTED, S.IN_PROGRESS, S.WAITING_PARTS]),
    "done": lambda: Q(status=S.DONE),
    "overdue": lambda: Q(status__in=Ticket.OPEN, due_date__lt=timezone.localdate()),
    "closed": lambda: Q(status=S.CLOSED),
    "all": lambda: Q(),
    "open": lambda: Q(status__in=Ticket.OPEN),
}


def ticket_queryset():
    return Ticket.objects.select_related("machine", "reporter", "assignee")


def get_ticket(number: str) -> Ticket:
    return get_object_or_404(ticket_queryset(), number=number)


def get_machine(code: str) -> Machine:
    return get_object_or_404(Machine, code=(code or "").upper())


# --- Lists --------------------------------------------------------------------------


def ticket_list(user, tab="active", q="", machine="", assignee=None, priority=None, mine=False):
    if tab not in TABS:
        tab = "active"
    qs = ticket_queryset().filter(TABS[tab]())
    q = (q or "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(title__icontains=q)
            | Q(description__icontains=q)
            | Q(location__icontains=q)
            | Q(machine__name__icontains=q)
            | Q(machine__code__icontains=q)
        )
    if machine:
        qs = qs.filter(machine__code__iexact=machine)
    if assignee:
        qs = qs.filter(assignee_id=assignee)
    if priority:
        qs = qs.filter(priority=priority)
    if mine:
        qs = qs.filter(reporter=user)
    if tab in {"closed", "all"}:
        return qs.order_by("-created_at")
    return qs.order_by("-priority", "created_at")


def machine_tickets(machine: Machine):
    return ticket_queryset().filter(machine=machine).order_by("-created_at")


def machine_list(q="", include_inactive=False):
    qs = Machine.objects.annotate(open_count=Count("tickets", filter=Q(tickets__status__in=Ticket.ACTIVE)))
    q = (q or "").strip()
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(location__icontains=q))
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return qs.order_by("code")


def people() -> list[dict]:
    tech = services.technician_ids()
    return [
        {"id": u.pk, "name": display_name(u), "is_technician": u.pk in tech} for u in services.assignable_users()
    ]


# --- KPI / dashboard / board --------------------------------------------------------


def _kpi() -> dict:
    today = timezone.localdate()
    now = timezone.now()
    base = Ticket.objects.all()
    open_qs = base.filter(status__in=Ticket.OPEN)
    oldest = open_qs.order_by("created_at").values_list("created_at", flat=True).first()
    finished = base.filter(done_at__gte=now - timedelta(days=30)).values_list("created_at", "done_at")
    hours = [(done - created).total_seconds() / 3600 for created, done in finished if done and created]
    return {
        "today": base.filter(created_at__date=today).count(),
        "open": open_qs.count(),
        "unassigned": open_qs.filter(status=S.NEW, assignee__isnull=True).count(),
        "waiting_verify": base.filter(status=S.DONE).count(),
        "overdue": open_qs.filter(due_date__lt=today).count(),
        "closed_today": base.filter(closed_at__date=today, status=S.CLOSED).count(),
        "oldest_days": (today - timezone.localdate(oldest)).days if oldest else None,
        "avg_repair_hours": round(sum(hours) / len(hours), 1) if hours else None,
    }


def _dashboard() -> dict:
    month_ago = timezone.now() - timedelta(days=30)
    User = get_user_model()
    counts = dict(
        Ticket.objects.filter(status__in=Ticket.OPEN, assignee__isnull=False)
        .values_list("assignee_id")
        .annotate(n=Count("id"))
    )
    users = {u.pk: u for u in User.objects.filter(pk__in=counts)}
    workload = sorted(
        ({"user_id": uid, "name": display_name(users[uid]), "open": n} for uid, n in counts.items() if uid in users),
        key=lambda r: (-r["open"], r["name"]),
    )
    top = (
        Machine.objects.filter(tickets__created_at__gte=month_ago)
        .annotate(n=Count("tickets"))
        .order_by("-n", "code")[:5]
    )
    return {
        "kpi": _kpi(),
        "workload": workload,
        "top_machines": [{"code": m.code, "name": m.name, "count": m.n} for m in top],
    }


def dashboard() -> dict:
    """Same for everybody -> one shared cache entry for 30 s."""
    return cached(DASHBOARD_KEY, CACHE_SECONDS, _dashboard)


def _board_kpi() -> dict:
    return _kpi()


def board(user) -> dict:
    """KPI numbers are cached for 30 s (shared). The ticket rows are always read
    fresh (a few dozen rows at most) so a ticket moves column immediately, and
    only plain numbers ever go into the cache — never model objects, which could
    fail to load after an update changes the model."""
    kpi = cached(BOARD_KEY, CACHE_SECONDS, _board_kpi)
    columns = {"new": [], "working": [], "done": []}
    tickets = ticket_queryset().filter(status__in=Ticket.ACTIVE).order_by("-priority", "created_at")
    for t in tickets:
        if t.status == S.NEW:
            columns["new"].append(ticket_item(t, user))
        elif t.status == S.DONE:
            columns["done"].append(ticket_item(t, user))
        else:
            columns["working"].append(ticket_item(t, user))
    return {"kpi": kpi, "columns": columns, "generated_at": timezone.now()}


# --- Serializers ----------------------------------------------------------------------


def _person(user) -> dict | None:
    return {"id": user.pk, "name": display_name(user)} if user else None


def ticket_item(t: Ticket, user) -> dict:
    return {
        "number": t.number,
        "title": t.title,
        "place": t.place,
        "machine_code": t.machine.code if t.machine_id else None,
        "status": t.status,
        "priority": t.priority,
        "assignee": _person(t.assignee) if t.assignee_id else None,
        "reporter": _person(t.reporter),
        "due_date": t.due_date,
        "created_at": t.created_at,
        "is_overdue": t.is_overdue,
        "is_active": t.is_active,
        "age_days": t.age_days,
        "reopen_count": t.reopen_count,
        "actions": services.action_keys(user, t),
    }


def ticket_detail(t: Ticket, user) -> dict:
    data = ticket_item(t, user)
    report = None
    if (t.action_taken or "").strip():
        report = {
            "cause": t.cause,
            "action_taken": t.action_taken,
            "parts_used": t.parts_used,
            "work_minutes": t.work_minutes,
        }
    files = [
        {
            "id": a.pk,
            "name": a.original_name,
            "size": a.size,
            "kind": a.kind,
            "is_image": a.is_image,
            "url": f"/api/files/{a.pk}",
            "uploaded_by": display_name(a.uploaded_by) if a.uploaded_by_id else None,
            "created_at": a.created_at,
        }
        for a in t.attachments.select_related("uploaded_by")
    ]
    events = [
        {
            "id": e.pk,
            "kind": e.kind,
            "code": e.code,
            "params": e.params or {},
            "actor": display_name(e.actor) if e.actor_id else None,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "note": e.note,
            "text": e.text,
            "created_at": e.created_at,
        }
        for e in t.events.select_related("actor")
    ]
    data.update(
        {
            "description": t.description,
            "location": t.location,
            "machine": (
                {"code": t.machine.code, "name": t.machine.name, "location": t.machine.location}
                if t.machine_id
                else None
            ),
            "accepted_at": t.accepted_at,
            "started_at": t.started_at,
            "done_at": t.done_at,
            "closed_at": t.closed_at,
            "report": report,
            "files": files,
            "events": events,
        }
    )
    return data


def machine_item(m: Machine) -> dict:
    return {
        "code": m.code,
        "name": m.name,
        "location": m.location,
        "is_active": m.is_active,
        "open_count": m.open_count if hasattr(m, "open_count") else m.tickets.filter(status__in=Ticket.ACTIVE).count(),
    }


def machine_stats(m: Machine) -> dict:
    now = timezone.now()
    tickets = Ticket.objects.filter(machine=m)
    return {
        "total": tickets.count(),
        "last_90": tickets.filter(created_at__gte=now - timedelta(days=90)).count(),
        "active": tickets.filter(status__in=Ticket.ACTIVE).count(),
        "minutes_year": sum(
            v for v in tickets.filter(done_at__gte=now - timedelta(days=365)).values_list("work_minutes", flat=True) if v
        ),
    }


def machine_detail(m: Machine, user, report_url: str) -> dict:
    return {
        "code": m.code,
        "name": m.name,
        "location": m.location,
        "note": m.note,
        "is_active": m.is_active,
        "report_url": report_url,
        "stats": machine_stats(m),
        "actions": services.machine_action_keys(user, m),
    }
