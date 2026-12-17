from django.urls import path

from . import views

app_name = "maintenance"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("board/", views.board, name="board"),
    path("new/", views.ticket_create, name="ticket_create"),
    path("t/<str:number>/", views.ticket_detail, name="ticket_detail"),
    path("t/<str:number>/edit/", views.ticket_edit, name="ticket_edit"),
    path("t/<str:number>/do/<slug:key>/", views.ticket_action, name="ticket_action"),
    path("t/<str:number>/complete/", views.ticket_complete, name="ticket_complete"),
    path("t/<str:number>/assign/", views.ticket_assign, name="ticket_assign"),
    path("t/<str:number>/comment/", views.ticket_comment, name="ticket_comment"),
    path("machines/", views.machine_list, name="machine_list"),
    path("machines/new/", views.machine_edit, name="machine_create"),
    path("machines/qr/", views.machine_qr_sheet, name="machine_qr_sheet"),
    path("machines/<str:code>/", views.machine_detail, name="machine_detail"),
    path("machines/<str:code>/edit/", views.machine_edit, name="machine_edit"),
]
