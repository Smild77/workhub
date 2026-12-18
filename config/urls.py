from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.urls import include, path, re_path

from core.frontend import serve_frontend

from .api import api

admin.site.site_header = "WorkHub · ตั้งค่าระบบ"
admin.site.site_title = "WorkHub admin"
admin.site.index_title = "ผู้ใช้ กลุ่ม สิทธิ์ และข้อมูลหลัก"

urlpatterns = [
    path("api/", api.urls),
    # --- Old server-rendered pages, kept under /classic/ until the new frontend
    # --- (frontend/) covers them. Then this block goes away.
    path("classic/login/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("classic/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "classic/password/",
        auth_views.PasswordChangeView.as_view(success_url="/classic/password/done/"),
        name="password_change",
    ),
    path("classic/password/done/", auth_views.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("classic/maintenance/", include("maintenance.urls")),
    path("classic/", include("core.urls")),
    path("admin/", admin.site.urls),
]


# Local mode (no nginx): Django serves frontend/ itself. In production nginx
# does this and WORKHUB_SERVE_FRONTEND is off. Must stay LAST (catch-all).
if settings.WORKHUB_SERVE_FRONTEND:
    urlpatterns += [
        re_path(r"^(?P<path>(?!api/|admin/|classic/|print/|static/|media/).*)$", serve_frontend),
    ]
