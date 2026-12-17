from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import Level
from core.permissions import module_required
from core.services import audit

from . import services
from .forms import AssignForm, CommentForm, CompleteForm, MachineForm, NoteForm, TicketFilterForm, TicketForm
from .models import MODULE, Machine, Ticket
from .qr import qr_svg

S = Ticket.Status

# key -> (label shown on the tab, filter). Tabs with label None are reachable by
# link only (used from the "งานของฉัน" page).
TABS = {
    "active": ("ยังไม่ปิด", lambda: Q(status__in=Ticket.ACTIVE)),
    "new": ("รอรับงาน", lambda: Q(status=S.NEW)),
    "working": ("กำลังซ่อม", lambda: Q(status__in=[S.ACCEPTED, S.IN_PROGRESS, S.WAITING_PARTS])),
    "done": ("รอตรวจรับ", lambda: Q(status=S.DONE)),
    "overdue": ("เกินกำหนด", lambda: Q(status__in=Ticket.OPEN, due_date__lt=timezone.localdate())),
    "closed": ("ปิดแล้ว", lambda: Q(status=S.CLOSED)),
    "all": ("ทั้งหมด", lambda: Q()),
    "open": (None, lambda: Q(status__in=Ticket.OPEN)),
}


def _ticket_qs():
    return Ticket.objects.select_related("machine", "reporter", "assignee")


def _get_ticket(number):
    return get_object_or_404(_ticket_qs(), number=number)


def _form_errors(exc: ValidationError) -> str:
    return " ".join(exc.messages)


# --- Dashboard + list ------------------------------------------------------------


def _kpis():
    today = timezone.localdate()
    now = timezone.now()
    base = Ticket.objects.all()
    open_qs = base.filter(status__in=Ticket.OPEN)
    oldest = open_qs.order_by("created_at").values_list("created_at", flat=True).first()

    month_ago = now - timedelta(days=30)
    finished = base.filter(done_at__gte=month_ago).values_list("created_at", "done_at")
    hours = [(done - created).total_seconds() / 3600 for created, done in finished if done and created]
    avg_hours = sum(hours) / len(hours) if hours else None
    if avg_hours is None:
        avg_repair = None
    elif avg_hours >= 48:
        avg_repair = (f"{avg_hours / 24:.1f}", "วัน")
    else:
        avg_repair = (f"{avg_hours:.1f}", "ชม.")

    return {
        "today": base.filter(created_at__date=today).count(),
        "open": open_qs.count(),
        "unassigned": open_qs.filter(status=S.NEW, assignee__isnull=True).count(),
        "waiting_verify": base.filter(status=S.DONE).count(),
        "overdue": open_qs.filter(due_date__lt=today).count(),
        "closed_today": base.filter(closed_at__date=today, status=S.CLOSED).count(),
        "oldest_days": (today - timezone.localdate(oldest)).days if oldest else None,
        "avg_repair": avg_repair,
    }


@module_required(MODULE, Level.VIEW)
def dashboard(request):
    tab = request.GET.get("tab", "active")
    if tab not in TABS:
        tab = "active"
    users = services.assignable_users()
    filter_form = TicketFilterForm(request.GET or None, users=users)

    qs = _ticket_qs().filter(TABS[tab][1]())
    if filter_form.is_valid():
        data = filter_form.cleaned_data
        if data.get("q"):
            q = data["q"]
            qs = qs.filter(
                Q(number__icontains=q)
                | Q(title__icontains=q)
                | Q(description__icontains=q)
                | Q(location__icontains=q)
                | Q(machine__name__icontains=q)
                | Q(machine__code__icontains=q)
            )
        if data.get("machine"):
            qs = qs.filter(machine=data["machine"])
        if data.get("assignee"):
            qs = qs.filter(assignee=data["assignee"])
        if data.get("priority"):
            qs = qs.filter(priority=data["priority"])
    elif request.GET.get("assignee", "").isdigit():
        # Link from "งานของฉัน" for someone who is not in the technician list:
        # the form rejects the id, but the filter should still apply.
        qs = qs.filter(assignee_id=int(request.GET["assignee"]))
    if request.GET.get("mine") == "1":
        qs = qs.filter(reporter=request.user)

    if tab in {"closed", "all"}:
        qs = qs.order_by("-created_at")
    else:
        qs = qs.order_by("-priority", "created_at")

    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    ctx = {
        "tab": tab,
        "tabs": [(key, label) for key, (label, _) in TABS.items() if label],
        "page": page,
        "filter_form": filter_form,
        "level": request.module_level,
        "can_create": request.module_level >= Level.USE,
    }
    if request.headers.get("HX-Request"):
        return render(request, "maintenance/_ticket_table.html", ctx)

    month_ago = timezone.now() - timedelta(days=30)
    workload = (
        Ticket.objects.filter(status__in=Ticket.OPEN, assignee__isnull=False)
        .values("assignee__id", "assignee__first_name", "assignee__last_name", "assignee__username")
        .annotate(n=Count("id"))
        .order_by("-n")
    )
    top_machines = (
        Machine.objects.filter(tickets__created_at__gte=month_ago)
        .annotate(n=Count("tickets"))
        .order_by("-n")[:5]
    )
    ctx.update({"kpi": _kpis(), "workload": workload, "top_machines": top_machines})
    return render(request, "maintenance/dashboard.html", ctx)


@module_required(MODULE, Level.VIEW)
def board(request):
    """Big-screen view for a TV in the maintenance room. Refreshes itself."""
    qs = _ticket_qs().filter(status__in=Ticket.ACTIVE).order_by("-priority", "created_at")
    columns = [
        ("รอรับงาน", [t for t in qs if t.status == S.NEW], "new"),
        ("กำลังซ่อม", [t for t in qs if t.status in (S.ACCEPTED, S.IN_PROGRESS, S.WAITING_PARTS)], "working"),
        ("รอตรวจรับ", [t for t in qs if t.status == S.DONE], "done"),
    ]
    ctx = {"columns": columns, "kpi": _kpis(), "now": timezone.now()}
    template = "maintenance/_board_body.html" if request.headers.get("HX-Request") else "maintenance/board.html"
    return render(request, template, ctx)


# --- Create / detail / edit ------------------------------------------------------


@module_required(MODULE, Level.USE)
def ticket_create(request):
    initial = {}
    machine_code = request.GET.get("machine")
    machine = None
    if machine_code:
        machine = Machine.objects.filter(code=machine_code.upper(), is_active=True).first()
        if machine:
            initial["machine"] = machine
        else:
            messages.warning(request, f"ไม่พบเครื่องรหัส {machine_code} ในระบบ เลือกเองหรือใส่พื้นที่แทนได้")

    if request.method == "POST":
        form = TicketForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                ticket = services.create_ticket(
                    request.user, form.cleaned_data, files=form.cleaned_data.get("files"), request=request
                )
            except ValidationError as exc:
                form.add_error(None, _form_errors(exc))
            else:
                messages.success(request, f"แจ้งซ่อมแล้ว เลขที่ {ticket.number} ระบบแจ้งช่างให้แล้ว")
                return redirect(ticket)
    else:
        form = TicketForm(initial=initial)
    recent = None
    if machine:
        recent = machine.tickets.filter(status__in=Ticket.ACTIVE).order_by("-created_at")[:3]
    return render(request, "maintenance/ticket_form.html", {"form": form, "machine": machine, "recent_open": recent})


@module_required(MODULE, Level.VIEW)
def ticket_detail(request, number):
    ticket = _get_ticket(number)
    user = request.user
    actions = services.available_actions(user, ticket)
    note_actions = [a for a in actions if a.needs_note]
    simple_actions = [a for a in actions if not a.needs_note and a.key != "complete"]
    attachments = list(ticket.attachments.select_related("uploaded_by"))
    ctx = {
        "ticket": ticket,
        "events": ticket.events.select_related("actor"),
        "simple_actions": simple_actions,
        "note_actions": note_actions,
        "can_complete": any(a.key == "complete" for a in actions),
        "can_edit": services.can(user, ticket, "edit"),
        "can_assign": services.can(user, ticket, "assign"),
        "can_comment": services.can(user, ticket, "comment"),
        "can_upload": services.can(user, ticket, "upload"),
        "assign_form": AssignForm(users=services.assignable_users(), initial={"assignee": ticket.assignee_id}),
        "comment_form": CommentForm(),
        "files_before": [a for a in attachments if a.kind == "before"],
        "files_after": [a for a in attachments if a.kind == "after"],
        "files_other": [a for a in attachments if a.kind not in ("before", "after")],
        "level": request.module_level,
        "status_steps": _status_steps(ticket),
    }
    return render(request, "maintenance/ticket_detail.html", ctx)


def _status_steps(ticket):
    """Progress bar: แจ้ง → รับงาน → ซ่อม → ตรวจรับ → ปิด"""
    order = [S.NEW, S.ACCEPTED, S.IN_PROGRESS, S.DONE, S.CLOSED]
    labels = ["แจ้งแล้ว", "รับงาน", "ซ่อม", "ตรวจรับ", "ปิดงาน"]
    current = S.IN_PROGRESS if ticket.status == S.WAITING_PARTS else ticket.status
    if current == S.CANCELLED:
        return []
    idx = order.index(current)
    return [
        {"label": label, "state": "done" if i < idx or current == S.CLOSED else ("current" if i == idx else "todo")}
        for i, label in enumerate(labels)
    ]


@module_required(MODULE, Level.USE)
def ticket_edit(request, number):
    ticket = _get_ticket(number)
    if not services.can(request.user, ticket, "edit"):
        raise PermissionDenied("แก้ไขใบแจ้งนี้ไม่ได้แล้ว")
    form = TicketForm(request.POST or None, instance=ticket, include_files=False)
    if request.method == "POST" and form.is_valid():
        services.update_ticket(ticket, request.user, form, request=request)
        messages.success(request, "บันทึกการแก้ไขแล้ว")
        return redirect(ticket)
    return render(request, "maintenance/ticket_form.html", {"form": form, "ticket": ticket})


# --- Workflow actions ------------------------------------------------------------


@require_POST
@module_required(MODULE, Level.USE)
def ticket_action(request, number, key):
    ticket = _get_ticket(number)
    if key not in services.ACTIONS or key == "complete":
        raise Http404()
    action = services.ACTIONS[key]
    note = ""
    if action.needs_note:
        form = NoteForm(request.POST)
        note = form.data.get("note", "")
    try:
        services.perform(ticket, request.user, key, note=note, request=request)
    except ValidationError as exc:
        messages.error(request, _form_errors(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{action.label} เรียบร้อย")
    return redirect(ticket)


@module_required(MODULE, Level.USE)
def ticket_complete(request, number):
    ticket = _get_ticket(number)
    if not services.can(request.user, ticket, "complete"):
        messages.error(request, "ยังกดซ่อมเสร็จไม่ได้ (ต้องอยู่สถานะ 'กำลังซ่อม' และเป็นช่างผู้รับผิดชอบ)")
        return redirect(ticket)
    form = CompleteForm(request.POST or None, request.FILES or None, initial={
        "cause": ticket.cause, "action_taken": ticket.action_taken,
        "parts_used": ticket.parts_used, "work_minutes": ticket.work_minutes,
    })
    if request.method == "POST" and form.is_valid():
        try:
            services.complete(ticket, request.user, form.cleaned_data, files=form.cleaned_data["files"], request=request)
        except ValidationError as exc:
            form.add_error(None, _form_errors(exc))
        else:
            messages.success(request, "บันทึกรายงานแล้ว ระบบส่งให้ผู้แจ้งตรวจรับ")
            return redirect(ticket)
    return render(request, "maintenance/ticket_complete.html", {"ticket": ticket, "form": form})


@require_POST
@module_required(MODULE, Level.MANAGE)
def ticket_assign(request, number):
    ticket = _get_ticket(number)
    form = AssignForm(request.POST, users=services.assignable_users())
    if form.is_valid():
        try:
            services.assign(ticket, request.user, form.cleaned_data["assignee"], request=request)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        else:
            messages.success(request, "บันทึกการมอบหมายแล้ว")
    else:
        messages.error(request, "เลือกคนที่จะมอบหมายไม่ถูกต้อง")
    return redirect(ticket)


@require_POST
@module_required(MODULE, Level.USE)
def ticket_comment(request, number):
    ticket = _get_ticket(number)
    form = CommentForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            services.add_comment(
                ticket, request.user, form.cleaned_data["text"], files=form.cleaned_data["files"], request=request
            )
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        else:
            messages.success(request, "ส่งความคิดเห็นแล้ว")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(f"{ticket.get_absolute_url()}#timeline")


# --- Machines --------------------------------------------------------------------


@module_required(MODULE, Level.VIEW)
def machine_list(request):
    q = request.GET.get("q", "").strip()
    qs = Machine.objects.annotate(open_count=Count("tickets", filter=Q(tickets__status__in=Ticket.ACTIVE)))
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(location__icontains=q))
    if request.GET.get("inactive") != "1":
        qs = qs.filter(is_active=True)
    return render(
        request,
        "maintenance/machine_list.html",
        {"machines": qs, "q": q, "can_manage": request.module_level >= Level.MANAGE},
    )


@module_required(MODULE, Level.VIEW)
def machine_detail(request, code):
    machine = get_object_or_404(Machine, code=code)
    tickets = machine.tickets.select_related("reporter", "assignee").order_by("-created_at")
    year_ago = timezone.now() - timedelta(days=365)
    stats = {
        "total": tickets.count(),
        "last_90": tickets.filter(created_at__gte=timezone.now() - timedelta(days=90)).count(),
        "active": tickets.filter(status__in=Ticket.ACTIVE).count(),
        "minutes_year": sum(
            m for m in tickets.filter(done_at__gte=year_ago).values_list("work_minutes", flat=True) if m
        ),
    }
    page = Paginator(tickets, 20).get_page(request.GET.get("page"))
    report_url = request.build_absolute_uri(machine.report_url())
    return render(
        request,
        "maintenance/machine_detail.html",
        {
            "machine": machine,
            "page": page,
            "stats": stats,
            "qr": qr_svg(report_url),
            "report_url": report_url,
            "can_manage": request.module_level >= Level.MANAGE,
            "can_report": request.module_level >= Level.USE,
        },
    )


@module_required(MODULE, Level.MANAGE)
def machine_edit(request, code=None):
    machine = get_object_or_404(Machine, code=code) if code else None
    form = MachineForm(request.POST or None, instance=machine)
    if request.method == "POST" and form.is_valid():
        machine = form.save()
        audit(request.user, MODULE, "machine_save", f"บันทึกข้อมูลเครื่อง {machine}", machine, request)
        messages.success(request, f"บันทึกเครื่อง {machine.code} แล้ว")
        return redirect(machine)
    return render(request, "maintenance/machine_form.html", {"form": form, "machine": machine})


@module_required(MODULE, Level.MANAGE)
def machine_qr_sheet(request):
    """Printable sheet of QR stickers. ?code=A&code=B for selected machines."""
    codes = request.GET.getlist("code")
    qs = Machine.objects.filter(is_active=True)
    if codes:
        qs = qs.filter(code__in=codes)
    cards = [
        {"machine": m, "qr": qr_svg(request.build_absolute_uri(m.report_url()))}
        for m in qs
    ]
    return render(request, "maintenance/machine_qr_sheet.html", {"cards": cards})

