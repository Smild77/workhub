from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

admin.site.site_header = "WorkHub · ตั้งค่าระบบ"
admin.site.site_title = "WorkHub admin"
admin.site.index_title = "ผู้ใช้ กลุ่ม สิทธิ์ และข้อมูลหลัก"

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "password/",
        auth_views.PasswordChangeView.as_view(success_url="/password/done/"),
        name="password_change",
    ),
    path("password/done/", auth_views.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("admin/", admin.site.urls),
    path("maintenance/", include("maintenance.urls")),
    path("", include("core.urls")),
]
