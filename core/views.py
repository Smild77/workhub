import mimetypes

from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import registry
from .models import LEVEL_HELP, Attachment, AuditLog, Level, Notification
from .permissions import get_level, has_level, visible_modules
from .services import unread_count


@login_required
def home(request):
    """งานของฉัน: everything waiting for this user, from every module."""
    sections = []
    for spec, level in visible_modules(request.user):
        if spec.is_ready and spec.my_work and level >= Level.VIEW:
            for section in spec.my_work(request.user, level) or []:
                sections.append((spec, section))
    total = sum(section.count for _, section in sections if section.tone != "info")
    return render(
        request,
        "core/home.html",
        {"sections": sections, "total_waiting": total, "modules": visible_modules(request.user)},
    )


# --- Notifications -------------------------------------------------------------


@login_required
def notification_list(request):
    qs = Notification.objects.filter(recipient=request.user).select_related("actor")
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "core/notifications.html", {"page": page})


@login_required
def notification_go(request, pk):
    """Mark as read, then jump to the thing it is about."""
    n = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if not n.is_read:
        n.is_read = True
        n.save(update_fields=["is_read"])
    if n.url and url_has_allowed_host_and_scheme(n.url, allowed_hosts={request.get_host()}):
        return redirect(n.url)
    return redirect("core:notifications")


@login_required
@require_POST
def notification_read_all(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    return redirect(request.POST.get("next") or "core:notifications")


@login_required
def notification_bell(request):
    """Small fragment polled by htmx to keep the bell count fresh."""
    latest = Notification.objects.filter(recipient=request.user, is_read=False)[:5]
    return render(
        request,
        "core/_bell.html",
        {"unread_notifications": unread_count(request.user), "latest": latest},
    )


# --- Attachments ---------------------------------------------------------------


@login_required
def attachment_download(request, pk):
    att = get_object_or_404(Attachment, pk=pk)
    if not has_level(request.user, att.module, Level.VIEW):
        raise PermissionDenied("ไม่มีสิทธิ์เปิดไฟล์นี้")
    try:
        fh = att.file.open("rb")
    except FileNotFoundError as exc:
        raise Http404("ไม่พบไฟล์") from exc
    content_type, _ = mimetypes.guess_type(att.original_name)
    inline = att.is_image or att.extension == "pdf"
    return FileResponse(
        fh,
        as_attachment=not inline,
        filename=att.original_name,
        content_type=content_type or "application/octet-stream",
    )


# --- Help / manual -------------------------------------------------------------


@login_required
def help_page(request):
    levels = [(Level(value), label, LEVEL_HELP[Level(value)]) for value, label in Level.choices]
    my_levels = [(spec, Level(get_level(request.user, spec.key))) for spec in registry.all_modules()]
    return render(request, "core/help.html", {"levels": levels, "my_levels": my_levels})


# --- Audit log (staff only) ----------------------------------------------------


@staff_member_required
def audit_log(request):
    qs = AuditLog.objects.select_related("actor")
    q = request.GET.get("q", "").strip()
    module = request.GET.get("module", "")
    if q:
        qs = qs.filter(
            Q(message__icontains=q) | Q(object_repr__icontains=q) | Q(actor__username__icontains=q)
        )
    if module:
        qs = qs.filter(module=module)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    modules = [("core", "ส่วนกลาง")] + registry.module_choices()
    return render(request, "core/audit_log.html", {"page": page, "q": q, "module": module, "modules": modules})
