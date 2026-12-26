"""
/api/maintenance/* - repair tickets and machines. Thin: parse input, call
services (writes) or selectors (reads), return schemas. Every ticket carries
`actions`, the keys of what the current user may do with it right now.
"""

from django.http import Http404, HttpResponse
from ninja import Form, Query, Router

from core.api_utils import paginate
from core.errors import AppError
from core.models import Level
from core.permissions import get_level, require_level

from . import selectors, services
from .models import MODULE
from .qr import qr_svg
from .schemas import (
    AssignIn,
    BoardOut,
    CommentIn,
    CompleteIn,
    DashboardOut,
    HeadingIn,
    HeadingOut,
    LogIn,
    LogOptionsOut,
    MachineDetail,
    MachineIn,
    MachineLogOut,
    MachinePage,
    MachinePatchIn,
    NoteIn,
    PersonChoiceOut,
    TicketCreateIn,
    TicketDetail,
    TicketPage,
    TicketPatchIn,
)

router = Router(tags=["maintenance"])

VIEW, USE, MANAGE = Level.VIEW, Level.USE, Level.MANAGE


def _detail(request, number: str) -> dict:
    return selectors.ticket_detail(selectors.get_ticket(number), request.user)


def _files(request) -> list:
    """Uploaded files of a multipart request (field name "files", repeated)."""
    return request.FILES.getlist("files")


# --- Dashboard / board ------------------------------------------------------------------


@router.get("/dashboard", response=DashboardOut)
@require_level(MODULE, VIEW)
def dashboard(request):
    return selectors.dashboard()


@router.get("/board", response=BoardOut)
@require_level(MODULE, VIEW)
def board(request):
    return selectors.board(request.user)


# --- Tickets ----------------------------------------------------------------------------


@router.get("/tickets", response=TicketPage)
@require_level(MODULE, VIEW)
def list_tickets(
    request,
    tab: str = "active",
    q: str = "",
    machine: str = "",
    assignee: int | None = None,
    priority: int | None = None,
    mine: int = 0,
    page: int = 1,
    size: int = 25,
):
    qs = selectors.ticket_list(
        request.user, tab=tab, q=q, machine=machine, assignee=assignee, priority=priority, mine=bool(mine)
    )
    return paginate(qs, page, size, lambda t: selectors.ticket_item(t, request.user))


@router.post("/tickets", response={201: TicketDetail})
@require_level(MODULE, USE)
def create_ticket(request, payload: Form[TicketCreateIn]):
    data = payload.dict()
    data["machine"] = services.resolve_machine(data["machine"])
    ticket = services.create_ticket(request.user, data, files=_files(request), request=request)
    return 201, _detail(request, ticket.number)


@router.get("/tickets/{number}", response=TicketDetail)
@require_level(MODULE, VIEW)
def get_ticket(request, number: str):
    return _detail(request, number)


@router.patch("/tickets/{number}", response=TicketDetail)
@require_level(MODULE, USE)
def edit_ticket(request, number: str, payload: TicketPatchIn):
    ticket = selectors.get_ticket(number)
    data = payload.dict(exclude_unset=True)
    if "machine" in data:
        data["machine"] = services.resolve_machine(data["machine"], current=ticket.machine)
    for name in ("title", "priority"):  # null is not a value for these
        if name in data and data[name] is None:
            del data[name]
    services.update_ticket(ticket, request.user, data, request=request)
    return _detail(request, number)


@router.post("/tickets/{number}/actions/{action}", response=TicketDetail)
@require_level(MODULE, USE)
def ticket_action(request, number: str, action: str, payload: NoteIn | None = None):
    if action not in services.ACTIONS:
        raise Http404
    if action == "complete":
        raise AppError("use_complete_endpoint", "Use POST /tickets/{number}/complete for this action")
    ticket = selectors.get_ticket(number)
    payload = payload or NoteIn()
    services.perform(
        ticket,
        request.user,
        action,
        note=payload.note,
        request=request,
        seen=payload.updated_at,
        require_seen=True,  # a browser or token client must say what it signs
    )
    return _detail(request, number)


@router.post("/tickets/{number}/complete", response=TicketDetail)
@require_level(MODULE, USE)
def complete_ticket(request, number: str, payload: Form[CompleteIn]):
    ticket = selectors.get_ticket(number)
    services.complete(ticket, request.user, payload.dict(), files=_files(request), request=request)
    return _detail(request, number)


@router.post("/tickets/{number}/assign", response=TicketDetail)
@require_level(MODULE, MANAGE)
def assign_ticket(request, number: str, payload: AssignIn):
    ticket = selectors.get_ticket(number)
    assignee = services.resolve_assignee(payload.assignee_id)
    services.assign(ticket, request.user, assignee, request=request)
    return _detail(request, number)


@router.post("/tickets/{number}/comments", response=TicketDetail)
@require_level(MODULE, USE)
def comment_ticket(request, number: str, payload: Form[CommentIn]):
    ticket = selectors.get_ticket(number)
    services.add_comment(ticket, request.user, payload.text, files=_files(request), request=request)
    return _detail(request, number)


@router.get("/people", response=list[PersonChoiceOut])
@require_level(MODULE, VIEW)
def people(request):
    return selectors.people()


# --- Log of finished work ---------------------------------------------------------------
# The fixed paths come before /logs/{number}: Django takes the first matching path.


@router.get("/logs/options", response=LogOptionsOut)
@require_level(MODULE, VIEW)
def log_options(request, machine: str = ""):
    return {
        "can_log": services.can_log(request.user),
        "can_edit_heading": get_level(request.user, MODULE) >= MANAGE,
        "heading": selectors.heading(),
        "suggestions": selectors.suggestions(machine),
    }


@router.put("/logs/heading", response=HeadingOut)
@require_level(MODULE, MANAGE)
def save_heading(request, payload: HeadingIn):
    return services.save_heading(request.user, payload.dict(), request=request)


@router.post("/logs", response={201: TicketDetail})
@require_level(MODULE, USE)
def create_log(request, payload: Form[LogIn]):
    data = payload.dict()
    data["machine"] = services.resolve_machine(data["machine"])
    ticket = services.log_repair(request.user, data, files=_files(request), request=request)
    return 201, _detail(request, ticket.number)


@router.post("/logs/{number}", response=TicketDetail)
@require_level(MODULE, USE)
def edit_log(request, number: str, payload: Form[LogIn]):
    ticket = selectors.get_ticket(number)
    data = payload.dict()
    data["machine"] = services.resolve_machine(data["machine"], current=ticket.machine)
    services.update_log(ticket, request.user, data, files=_files(request), request=request)
    return _detail(request, number)


# --- Machines ---------------------------------------------------------------------------


def _machine_detail(request, machine) -> dict:
    report_url = request.build_absolute_uri(machine.report_url())
    return selectors.machine_detail(machine, request.user, report_url)


@router.get("/machines", response=MachinePage)
@require_level(MODULE, VIEW)
def list_machines(request, q: str = "", inactive: int = 0, page: int = 1, size: int = 25):
    return paginate(selectors.machine_list(q, include_inactive=bool(inactive)), page, size, selectors.machine_item)


@router.post("/machines", response={201: MachineDetail})
@require_level(MODULE, MANAGE)
def create_machine(request, payload: MachineIn):
    machine = services.create_machine(request.user, payload.dict(), request=request)
    return 201, _machine_detail(request, machine)


@router.get("/machines/{code}", response=MachineDetail)
@require_level(MODULE, VIEW)
def get_machine(request, code: str):
    return _machine_detail(request, selectors.get_machine(code))


@router.patch("/machines/{code}", response=MachineDetail)
@require_level(MODULE, MANAGE)
def edit_machine(request, code: str, payload: MachinePatchIn):
    machine = selectors.get_machine(code)
    data = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
    services.update_machine(machine, request.user, data, request=request)
    return _machine_detail(request, machine)


@router.get("/machines/{code}/tickets", response=TicketPage)
@require_level(MODULE, VIEW)
def machine_tickets(request, code: str, page: int = 1, size: int = 25):
    machine = selectors.get_machine(code)
    return paginate(selectors.machine_tickets(machine), page, size, lambda t: selectors.ticket_item(t, request.user))


@router.get("/machines/{code}/log", response=MachineLogOut)
@require_level(MODULE, VIEW)
def machine_log(request, code: str, year: int | None = Query(None, ge=1, le=9999)):
    return selectors.machine_log(selectors.get_machine(code), request.user, year)


@router.get("/machines/{code}/qr.svg")
@require_level(MODULE, VIEW)
def machine_qr(request, code: str):
    machine = selectors.get_machine(code)
    svg = qr_svg(request.build_absolute_uri(machine.report_url()))
    response = HttpResponse(svg, content_type="image/svg+xml")
    response["Cache-Control"] = "private, max-age=3600"
    return response
