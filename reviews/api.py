"""
/api/reviews/* - review requests, routes and delegations. Thin: parse input,
call services (writes) or selectors (reads), return schemas. Every request
carries `actions`, the keys of what the current user may do with it right now.
"""

import json

from django.core.exceptions import ValidationError
from django.http import Http404
from ninja import Form, Router

from core.api_utils import paginate
from core.models import Level
from core.permissions import require_level

from . import selectors, services
from .models import MODULE
from .schemas import (
    CancelIn,
    CommentIn,
    DashboardOut,
    DecideIn,
    DelegationIn,
    DelegationOut,
    GroupOut,
    PersonChoiceOut,
    ReplaceIn,
    RequestCreateIn,
    RequestDetail,
    RequestPage,
    ResubmitIn,
    RouteIn,
    RouteOut,
    RoutePatchIn,
)

router = Router(tags=["reviews"])

VIEW, USE, MANAGE = Level.VIEW, Level.USE, Level.MANAGE


def _detail(request, number: str) -> dict:
    return selectors.request_detail(selectors.get_request(number), request.user)


def _visible(request, number: str):
    return selectors.get_visible_request(number, request.user)


def _files(request) -> list:
    """Uploaded files of a multipart request (field name "files", repeated)."""
    return request.FILES.getlist("files")


def _steps_from_json(raw: str | None):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise ValidationError("steps is not valid JSON", code="invalid_steps", params={"field": "steps"})


# --- Dashboard ----------------------------------------------------------------------------------


@router.get("/dashboard", response=DashboardOut)
@require_level(MODULE, VIEW)
def dashboard(request):
    return selectors.dashboard(request.user)


# --- Requests -------------------------------------------------------------------------------------


@router.get("/requests", response=RequestPage)
@require_level(MODULE, VIEW)
def list_requests(
    request,
    box: str = "to_me",
    status: str = "",
    q: str = "",
    route: int | None = None,
    overdue: int = 0,
    page: int = 1,
    size: int = 25,
):
    qs = selectors.request_list(request.user, box=box, status=status, q=q, route=route, overdue=bool(overdue))
    owners = services.owner_ids(request.user)
    return paginate(qs, page, size, lambda r: selectors.request_item(r, request.user, owners))


@router.post("/requests", response={201: RequestDetail})
@require_level(MODULE, USE)
def create_request(request, payload: Form[RequestCreateIn]):
    route = None
    if payload.route_id is not None:
        route = selectors.route_queryset().filter(pk=payload.route_id).first()
        if route is None:
            raise ValidationError("Unknown route", code="route_not_found", params={"field": "route_id"})
    review = services.submit(
        request.user,
        title=payload.title,
        description=payload.description,
        due_date=payload.due_date,
        route=route,
        steps=_steps_from_json(payload.steps),
        files=_files(request),
        http_request=request,
    )
    return 201, _detail(request, review.number)


@router.get("/requests/{number}", response=RequestDetail)
@require_level(MODULE, VIEW)
def get_request(request, number: str):
    return selectors.request_detail(_visible(request, number), request.user)


@router.post("/requests/{number}/decide", response=RequestDetail)
@require_level(MODULE, VIEW)
def decide(request, number: str, payload: DecideIn):
    review = _visible(request, number)
    services.decide(
        request.user,
        review,
        decision=payload.decision,
        comment=payload.comment,
        version=payload.version,
        on_behalf_of=payload.on_behalf_of,
        http_request=request,
    )
    return _detail(request, number)


@router.post("/requests/{number}/resubmit", response=RequestDetail)
@require_level(MODULE, USE)
def resubmit(request, number: str, payload: Form[ResubmitIn]):
    review = _visible(request, number)
    services.resubmit(
        request.user, review, note=payload.note, files=_files(request), version=payload.version, http_request=request
    )
    return _detail(request, number)


@router.post("/requests/{number}/cancel", response=RequestDetail)
@require_level(MODULE, USE)
def cancel(request, number: str, payload: CancelIn | None = None):
    review = _visible(request, number)
    services.cancel(request.user, review, note=payload.note if payload else "", http_request=request)
    return _detail(request, number)


@router.post("/requests/{number}/comments", response=RequestDetail)
@require_level(MODULE, VIEW)
def add_comment(request, number: str, payload: Form[CommentIn]):
    review = _visible(request, number)
    services.comment(request.user, review, text=payload.text, files=_files(request), http_request=request)
    return _detail(request, number)


@router.post("/requests/{number}/assignments/{assignment_id}/replace", response=RequestDetail)
@require_level(MODULE, MANAGE)
def replace_reviewer(request, number: str, assignment_id: int, payload: ReplaceIn):
    review = _visible(request, number)
    assignment = selectors.get_assignment(review, assignment_id)
    new_user = services.resolve_user(payload.user_id, "user_id")
    services.replace_reviewer(request.user, assignment, new_user, http_request=request)
    return _detail(request, number)


# --- Routes ------------------------------------------------------------------------------------------


@router.get("/routes", response=list[RouteOut])
@require_level(MODULE, VIEW)
def list_routes(request, all: int = 0):
    return [selectors.route_out(r, request.user) for r in selectors.route_list(request.user, bool(all))]


@router.post("/routes", response={201: RouteOut})
@require_level(MODULE, MANAGE)
def create_route(request, payload: RouteIn):
    route = services.create_route(request.user, payload.dict(), http_request=request)
    return 201, selectors.route_out(selectors.get_route(route.pk), request.user)


@router.get("/routes/{route_id}", response=RouteOut)
@require_level(MODULE, VIEW)
def get_route(request, route_id: int):
    route = selectors.get_route(route_id)
    if not route.is_active and request.module_level < MANAGE:
        raise Http404
    return selectors.route_out(route, request.user)


@router.patch("/routes/{route_id}", response=RouteOut)
@require_level(MODULE, MANAGE)
def edit_route(request, route_id: int, payload: RoutePatchIn):
    route = selectors.get_route(route_id)
    data = payload.dict(exclude_unset=True)
    for name in ("name", "is_active", "steps"):  # null is not a value for these
        if name in data and data[name] is None:
            del data[name]
    services.update_route(request.user, route, data, http_request=request)
    return selectors.route_out(selectors.get_route(route_id), request.user)


# --- People / groups ---------------------------------------------------------------------------------------


@router.get("/people", response=list[PersonChoiceOut])
@require_level(MODULE, VIEW)
def people(request, q: str = ""):
    return selectors.people(q)


@router.get("/groups", response=list[GroupOut])
@require_level(MODULE, USE)
def groups(request):
    return selectors.groups()


# --- Delegations -------------------------------------------------------------------------------------------------


@router.get("/delegations", response=list[DelegationOut])
@require_level(MODULE, VIEW)
def list_delegations(request, scope: str = "mine", past: int = 0):
    return [selectors.delegation_out(d, request.user) for d in selectors.delegation_list(request.user, scope, bool(past))]


@router.post("/delegations", response={201: DelegationOut})
@require_level(MODULE, VIEW)
def create_delegation(request, payload: DelegationIn):
    delegate = services.resolve_user(payload.delegate_id, "delegate_id")
    for_user = services.resolve_user(payload.user_id, "user_id") if payload.user_id else None
    d = services.create_delegation(
        request.user,
        delegate=delegate,
        start_date=payload.start_date,
        end_date=payload.end_date,
        note=payload.note,
        for_user=for_user,
        http_request=request,
    )
    return 201, selectors.delegation_out(selectors.get_delegation(d.pk), request.user)


@router.post("/delegations/{delegation_id}/cancel", response=DelegationOut)
@require_level(MODULE, VIEW)
def cancel_delegation(request, delegation_id: int):
    d = selectors.get_delegation(delegation_id)
    if request.module_level < MANAGE and request.user.pk not in (d.user_id, d.created_by_id, d.delegate_id):
        raise Http404
    services.cancel_delegation(request.user, d, http_request=request)
    return selectors.delegation_out(selectors.get_delegation(delegation_id), request.user)
