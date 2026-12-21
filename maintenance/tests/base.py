from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase

from core.models import Level, ModuleAccess, Notification
from core.testing import IsolatedStorageMixin
from maintenance import services
from maintenance.models import MODULE, Machine, Ticket

User = get_user_model()
PASSWORD = "pw-123456-xyz"


def group(name, level):
    g, _ = Group.objects.get_or_create(name=name)
    ModuleAccess.objects.update_or_create(group=g, module=MODULE, defaults={"level": level})
    return g


class Base(IsolatedStorageMixin, TestCase):
    def setUp(self):
        cache.clear()
        prod = group("ฝ่ายผลิต", Level.USE)
        tech = group("ช่างซ่อมบำรุง", Level.USE)
        chief = group("หัวหน้าซ่อมบำรุง", Level.MANAGE)
        boss = group("ผู้บริหาร", Level.VIEW)
        self.reporter = self.user("reporter", prod)
        self.other = self.user("other", prod)
        self.tech = self.user("tech", tech)
        self.tech2 = self.user("tech2", tech)
        self.chief = self.user("chief", chief)
        self.boss = self.user("boss", boss)
        self.nobody = self.user("nobody")
        self.machine = Machine.objects.create(code="CNC-01", name="CNC", location="Line A")

    def user(self, username, *groups):
        u = User.objects.create_user(username, password=PASSWORD, first_name=username.title())
        u.groups.add(*groups)
        return u

    def ticket(self, **kw):
        data = {"title": "สายพานไม่หมุน", "machine": self.machine, "priority": Ticket.Priority.NORMAL}
        data.update(kw)
        return services.create_ticket(self.reporter, data)

    def notes_for(self, user):
        return list(Notification.objects.filter(recipient=user).values_list("message", flat=True))

    def notifications_for(self, user):
        return list(Notification.objects.filter(recipient=user).order_by("id"))
