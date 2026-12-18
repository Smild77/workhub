from django.conf import settings
from django.contrib import admin
from django.http import HttpResponsePermanentRedirect
from django.urls import path, re_path

from core.frontend import serve_frontend

from .api import api

admin.site.site_header = "WorkHub · ตั้งค่าระบบ"
admin.site.site_title = "WorkHub admin"
admin.site.index_title = "ผู้ใช้ กลุ่ม สิทธิ์ และข้อมูลหลัก"


def old_report_redirect(request):
    """Old QR stickers pointed at /maintenance/new/?machine=CODE."""
    query = request.META.get("QUERY_STRING", "")
    return HttpResponsePermanentRedirect("/maintenance/new.html" + (f"?{query}" if query else ""))


urlpatterns = [
    path("api/", api.urls),
    path("admin/", admin.site.urls),
]


# Local mode (no nginx): Django serves frontend/ itself. In production nginx
# does this and WORKHUB_SERVE_FRONTEND is off. Must stay LAST (catch-all).
if settings.WORKHUB_SERVE_FRONTEND:
    urlpatterns += [
        path("maintenance/new/", old_report_redirect),
        re_path(r"^(?P<path>(?!api/|admin/|print/|static/|media/).*)$", serve_frontend),
    ]
