"""
Reads for the review API: visibility, filtered lists, dashboard numbers and
the dicts the API returns (`actions` / `turn_options` come from services).
"""

from __future__ import annotations

from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, Subquery
from django.shortcuts import get_object_or_404
from django.http import Http404
from django.utils import timezone

from core.models import Level
from core.permissions import get_level
from core.templatetags.workhub import display_name

from . import services
from .models import MODULE, ReviewAssignment, ReviewDelegate, ReviewRequest, ReviewRoute, ReviewStep

S = ReviewRequest.Status
SS = ReviewStep.Status
D = ReviewAssignment.Decision

BOXES = ("to_me", "mine", "involved", "all")


def _invalid(message, code, field):
    return ValidationError(message, code=code, params={"field": field})


def _person(user) -> dict | None:
    return {"id": user.pk, "name": display_name(user)} if user else None


# --- Fetching -----------------------------------------------------------------------------------------


def request_queryset():
    assignments = ReviewAssignment.objects.select_related("reviewer", "decided_by").order_by("id")
    steps = ReviewStep.objects.order_by("order").prefetch_related(Prefetch("assignments", queryset=assignments))
    return ReviewRequest.objects.select_related("submitter", "route").prefetch_related(Prefetch("steps", queryset=steps))


def get_request(number: str) -> ReviewRequest:
    return get_object_or_404(request_queryset(), number=number)


def get_visible_request(number: str, user) -> ReviewRequest:
    """404 (not 403) when the user is not involved: never confirm that a number exists."""
    review = get_request(number)
    if not services.can_view(user, review):
        raise Http404
    return review


def get_assignment(review: ReviewRequest, assignment_id: int) -> ReviewAssignment:
    return get_object_or_404(ReviewAssignment.objects.select_related("step"), pk=assignment_id, step__request=review)


# --- Lists -----------------------------------------------------------------------------------------------


def waiting_since_expr():
    return Subquery(
        ReviewStep.objects.filter(request=OuterRef("pk"), status=SS.ACTIVE).values("started_at")[:1]
    )


def _involved_q(user, ids: set[int]) -> Q:
    return Q(submitter=user) | Q(pk__in=ReviewAssignment.objects.filter(reviewer_id__in=ids).values("step__request_id"))


def visible_queryset(user):
    """Everything this user may open: all for MANAGE, otherwise involved ones."""
    qs = request_queryset()
    if get_level(user, MODULE) >= Level.MANAGE:
        return qs
    return qs.filter(_involved_q(user, {user.pk} | services.owner_ids(user)))


def to_me_queryset(user, owners: set[int] | None = None):
    owners = services.owner_ids(user) if owners is None else owners
    waiting_for_me = ReviewAssignment.objects.filter(
        step__request_id=OuterRef("pk"),
        step__status=SS.ACTIVE,
        decision=D.PENDING,
        reviewer_id__in={user.pk} | owners,
    )
    already_voted = ReviewAssignment.objects.filter(
        step__request_id=OuterRef("pk"), step__status=SS.ACTIVE, decided_by=user
    )
    return (
        request_queryset()
        .filter(status=S.IN_REVIEW)
        .filter(Exists(waiting_for_me))
        .exclude(Exists(already_voted))
        .exclude(submitter=user)
    )


def request_list(user, *, box="to_me", status="", q="", route=None, overdue=False):
    level = get_level(user, MODULE)
    owners = services.owner_ids(user)
    if box not in BOXES:
        raise _invalid("box must be to_me, mine, involved or all", "invalid_choice", "box")
    if box == "all":
        if level < Level.MANAGE:
            raise PermissionDenied("forbidden")
        qs = request_queryset()
    elif box == "mine":
        qs = request_queryset().filter(submitter=user)
    elif box == "involved":
        qs = request_queryset().filter(_involved_q(user, {user.pk} | owners))
    else:
        qs = to_me_queryset(user, owners)

    if status:
        if status not in S.values:
            raise _invalid("Unknown status", "invalid_choice", "status")
        qs = qs.filter(status=status)
    for token in (q or "").split():
        qs = qs.filter(
            Q(number__icontains=token)
            | Q(title__icontains=token)
            | Q(submitter__first_name__icontains=token)
            | Q(submitter__last_name__icontains=token)
            | Q(submitter__username__icontains=token)
        )
    if route:
        qs = qs.filter(route_id=route)
    if overdue:
        qs = qs.filter(status__in=ReviewRequest.ACTIVE, due_date__lt=timezone.localdate())
    if box == "to_me":
        return qs.annotate(waiting_since=waiting_since_expr()).order_by("waiting_since", "created_at", "id")
    return qs.order_by("-updated_at", "-id")


# --- Serializers ------------------------------------------------------------------------------------------


def request_item(review: ReviewRequest, user, owners: set[int] | None = None) -> dict:
    owners = services.owner_ids(user) if owners is None else owners
    steps = services.ordered_steps(review)
    active = next((s for s in steps if s.status == SS.ACTIVE), None)
    in_review = review.status == S.IN_REVIEW
    current = active if review.is_active else None
    return {
        "number": review.number,
        "title": review.title,
        "status": review.status,
        "submitter": _person(review.submitter),
        "route": {"id": review.route_id, "name": review.route.name} if review.route_id else None,
        "current_step": {"order": current.order, "name": current.name} if current else None,
        "waiting_on": (
            [display_name(a.reviewer) for a in active.assignments.all() if a.decision == D.PENDING]
            if in_review and active
            else []
        ),
        "waiting_since": active.started_at if in_review and active else None,
        "due_date": review.due_date,
        "is_overdue": review.is_overdue,
        "version": review.version,
        "created_at": review.created_at,
        "updated_at": review.updated_at,
        "my_turn": services.has_turn(user, review, owners) if in_review else False,
        "actions": services.action_keys(user, review, owners),
    }


def _file(a) -> dict:
    return {
        "id": a.pk,
        "name": a.original_name,
        "size": a.size,
        "kind": a.kind,
        "is_image": a.is_image,
        "url": f"/api/files/{a.pk}",
        "uploaded_by": display_name(a.uploaded_by) if a.uploaded_by_id else None,
        "created_at": a.created_at,
    }


def _source(review: ReviewRequest) -> dict | None:
    obj = review.source if review.source_type_id else None
    if obj is None and not review.source_module:
        return None
    url = obj.get_absolute_url() if obj is not None and hasattr(obj, "get_absolute_url") else ""
    return {"module": review.source_module, "label": str(obj) if obj is not None else "", "url": url}


def request_detail(review: ReviewRequest, user) -> dict:
    owners = services.owner_ids(user)
    data = request_item(review, user, owners)
    attachments = list(review.attachments.select_related("uploaded_by"))
    events = list(review.events.select_related("actor"))
    by_kind: dict[str, list] = {}
    for a in attachments:
        by_kind.setdefault(a.kind, []).append(_file(a))
    versions = [
        {
            "version": e.version,
            "note": e.note,
            "created_at": e.created_at,
            "files": by_kind.get(f"v{e.version}", []),
        }
        for e in events
        if e.code in ("submitted", "resubmitted")
    ]
    versions.sort(key=lambda v: -v["version"])
    steps = [
        {
            "order": s.order,
            "name": s.name,
            "rule": s.rule,
            "status": s.status,
            "started_at": s.started_at,
            "finished_at": s.finished_at,
            "assignments": [
                {
                    "id": a.pk,
                    "reviewer": _person(a.reviewer),
                    "decision": a.decision,
                    "decided_by": _person(a.decided_by) if a.decided_by_id else None,
                    "decided_at": a.decided_at,
                    "version_seen": a.version_seen,
                    "comment": a.comment,
                }
                for a in s.assignments.all()
            ],
        }
        for s in services.ordered_steps(review)
    ]
    data.update(
        {
            "description": review.description,
            "finished_at": review.finished_at,
            "source": _source(review),
            "steps": steps,
            "versions": versions,
            "comment_files": by_kind.get("comment", []),
            "events": [
                {
                    "id": e.pk,
                    "kind": e.kind,
                    "code": e.code,
                    "params": e.params or {},
                    "actor": display_name(e.actor) if e.actor_id else None,
                    "note": e.note,
                    "version": e.version,
                    "created_at": e.created_at,
                }
                for e in events
            ],
            "turn_options": services.turn_options(user, review, owners),
        }
    )
    return data


# --- Dashboard ------------------------------------------------------------------------------------------------


def dashboard(user) -> dict:
    owners = services.owner_ids(user)
    manage = get_level(user, MODULE) >= Level.MANAGE
    today = timezone.localdate()
    month_start = timezone.make_aware(datetime.combine(today.replace(day=1), time.min))
    scope = ReviewRequest.objects.all() if manage else ReviewRequest.objects.filter(_involved_q(user, {user.pk} | owners))
    mine = ReviewRequest.objects.filter(submitter=user)
    stuck = []
    if manage:
        rows = (
            request_queryset()
            .filter(status=S.IN_REVIEW)
            .annotate(waiting_since=waiting_since_expr())
            .order_by("waiting_since", "id")[:10]
        )
        stuck = [request_item(r, user, owners) for r in rows]
    return {
        "to_me": to_me_queryset(user, owners).count(),
        "mine_active": mine.filter(status=S.IN_REVIEW).count(),
        "mine_changes": mine.filter(status=S.CHANGES).count(),
        "overdue": scope.filter(status__in=ReviewRequest.ACTIVE, due_date__lt=today).count(),
        "approved_this_month": scope.filter(status=S.APPROVED, finished_at__gte=month_start).count(),
        "stuck": stuck,
    }


# --- Routes / people / groups ----------------------------------------------------------------------------------


def route_queryset():
    return ReviewRoute.objects.prefetch_related("steps__reviewers", "steps__reviewer_group")


def get_route(route_id: int) -> ReviewRoute:
    return get_object_or_404(route_queryset(), pk=route_id)


def route_list(user, include_inactive=False):
    level = get_level(user, MODULE)
    if level < Level.USE:
        return route_queryset().none()  # VIEW people never start requests
    qs = route_queryset().order_by("name")
    if include_inactive and level >= Level.MANAGE:
        return qs
    return qs.filter(is_active=True)


def route_out(route: ReviewRoute, user) -> dict:
    return {
        "id": route.pk,
        "name": route.name,
        "description": route.description,
        "is_active": route.is_active,
        "steps": [
            {
                "order": s.order,
                "name": s.name,
                "rule": s.rule,
                "reviewers": [_person(u) for u in sorted(s.reviewers.all(), key=lambda u: u.pk)],
                "group": {"id": s.reviewer_group_id, "name": s.reviewer_group.name} if s.reviewer_group_id else None,
            }
            for s in sorted(route.steps.all(), key=lambda s: s.order)
        ],
        "actions": ["edit"] if get_level(user, MODULE) >= Level.MANAGE else [],
    }


def people(q: str = "", limit: int = 50) -> list[dict]:
    qs = get_user_model().objects.filter(pk__in=services.eligible_reviewer_ids())
    for token in (q or "").split():
        qs = qs.filter(
            Q(first_name__icontains=token) | Q(last_name__icontains=token) | Q(username__icontains=token)
        )
    return [{"id": u.pk, "name": display_name(u), "username": u.get_username()} for u in qs.order_by("first_name", "last_name", "username")[:limit]]


def groups() -> list[dict]:
    members = dict(
        Group.objects.annotate(n=Count("user", filter=Q(user__is_active=True))).values_list("pk", "n")
    )
    through = get_user_model().groups.through
    reviewers = dict(
        through.objects.filter(user_id__in=services.eligible_reviewer_ids())
        .values_list("group_id")
        .annotate(n=Count("user_id"))
    )
    return [
        {"id": g.pk, "name": g.name, "member_count": members.get(g.pk, 0), "reviewer_count": reviewers.get(g.pk, 0)}
        for g in Group.objects.order_by("name")
    ]


# --- Delegations --------------------------------------------------------------------------------------------------


def delegation_list(user, scope="mine", include_past=False):
    qs = ReviewDelegate.objects.select_related("user", "delegate", "created_by")
    if scope == "all":
        if get_level(user, MODULE) < Level.MANAGE:
            raise PermissionDenied("forbidden")
    elif scope == "mine":
        qs = qs.filter(Q(user=user) | Q(delegate=user))
    else:
        raise _invalid("scope must be mine or all", "invalid_choice", "scope")
    if not include_past:
        qs = qs.filter(cancelled_at__isnull=True, end_date__gte=timezone.localdate())
    return qs.order_by("start_date", "id")[:200]


def get_delegation(delegation_id: int) -> ReviewDelegate:
    return get_object_or_404(ReviewDelegate.objects.select_related("user", "delegate", "created_by"), pk=delegation_id)


def delegation_out(d: ReviewDelegate, user) -> dict:
    today = timezone.localdate()
    if d.cancelled_at is not None:
        status = "cancelled"
    elif d.end_date < today:
        status = "ended"
    elif d.start_date > today:
        status = "upcoming"
    else:
        status = "active"
    return {
        "id": d.pk,
        "user": _person(d.user),
        "delegate": _person(d.delegate),
        "start_date": d.start_date,
        "end_date": d.end_date,
        "note": d.note,
        "created_by": _person(d.created_by) if d.created_by_id else None,
        "created_at": d.created_at,
        "cancelled_at": d.cancelled_at,
        "status": status,
        "is_effective": d.is_effective(today),
        "actions": services.delegation_action_keys(user, d),
    }
