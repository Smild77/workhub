from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("notifications/", views.notification_list, name="notifications"),
    path("notifications/bell/", views.notification_bell, name="bell"),
    path("notifications/read-all/", views.notification_read_all, name="notifications_read_all"),
    path("notifications/<int:pk>/go/", views.notification_go, name="notification_go"),
    path("files/<int:pk>/", views.attachment_download, name="attachment"),
    path("help/", views.help_page, name="help"),
    path("audit/", views.audit_log, name="audit"),
]
