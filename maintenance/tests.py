import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Level, ModuleAccess, Notification
from maintenance import services
from maintenance.models import MODULE, Machine, Ticket

User = get_user_model()
S = Ticket.Status
TEMP_MEDIA = tempfile.mkdtemp()


def group(name, level):
    g, _ = Group.objects.get_or_create(name=name)
    ModuleAccess.objects.update_or_create(group=g, module=MODULE, defaults={"level": level})
    return g


class Base(TestCase):
    def setUp(self):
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
        self.machine = Machine.objects.create(code="CNC-01", name="CNC", location="Line A")

    def user(self, username, *groups):
        u = User.objects.create_user(username, password="pw-123456", first_name=username.title())
        u.groups.add(*groups)
        return u

    def ticket(self, **kw):
        data = {"title": "สายพานไม่หมุน", "machine": self.machine, "priority": Ticket.Priority.NORMAL}
        data.update(kw)
        return services.create_ticket(self.reporter, data)

    def notes_for(self, user):
        return list(Notification.objects.filter(recipient=user).values_list("message", flat=True))


class WorkflowTests(Base):
    def test_happy_path(self):
        t = self.ticket()
        self.assertEqual(t.status, S.NEW)
        self.assertRegex(t.number, r"^MR-\d{4}-0001$")
        # all technicians hear about it, the reporter does not
        self.assertEqual(len(self.notes_for(self.tech)), 1)
        self.assertEqual(len(self.notes_for(self.tech2)), 1)
        self.assertEqual(self.notes_for(self.reporter), [])

        t = services.perform(t, self.tech, "accept")
        self.assertEqual((t.status, t.assignee), (S.ACCEPTED, self.tech))
        t = services.perform(t, self.tech, "start")
        t = services.perform(t, self.tech, "wait_parts", note="รอลูกปืน")
        self.assertEqual(t.status, S.WAITING_PARTS)
        t = services.perform(t, self.tech, "start")
        t = services.complete(t, self.tech, {"cause": "ลูกปืนแตก", "action_taken": "เปลี่ยนลูกปืน", "work_minutes": 40})
        self.assertEqual(t.status, S.DONE)
        self.assertIsNotNone(t.done_at)
        self.assertTrue(any("รอคุณตรวจรับ" in m for m in self.notes_for(self.reporter)))

        t = services.perform(t, self.reporter, "verify")
        self.assertEqual(t.status, S.CLOSED)
        self.assertIsNotNone(t.closed_at)
        self.assertTrue(any("ปิดงาน" in m for m in self.notes_for(self.tech)))
        kinds = list(t.events.values_list("kind", flat=True))
        self.assertEqual(kinds[0], "created")
        self.assertEqual(kinds.count("status"), 6)

    def test_reject_sends_back_to_same_technician(self):
        t = self.ticket()
        for step in ["accept", "start"]:
            t = services.perform(t, self.tech, step)
        t = services.complete(t, self.tech, {"action_taken": "ปรับตั้ง"})
        t = services.perform(t, self.reporter, "reject", note="ยังไม่หาย")
        self.assertEqual((t.status, t.assignee, t.reopen_count), (S.IN_PROGRESS, self.tech, 1))
        self.assertIsNone(t.done_at)
        self.assertTrue(any("ยังไม่หาย" in m for m in self.notes_for(self.tech)))

    def test_note_required_for_reject_wait_cancel(self):
        t = self.ticket()
        with self.assertRaises(ValidationError):
            services.perform(t, self.reporter, "cancel", note="  ")

    def test_complete_requires_action_taken(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        with self.assertRaises(ValidationError):
            services.complete(t, self.tech, {"action_taken": ""})

    def test_only_assignee_or_manager_can_work_the_job(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.tech2, "start")
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.reporter, "start")
        services.perform(t, self.chief, "start")  # manager may step in

    def test_reporter_cannot_accept_and_tech_cannot_verify(self):
        t = self.ticket()
        self.assertFalse(services.can(self.reporter, t, "accept"))
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        t = services.complete(t, self.tech, {"action_taken": "x"})
        self.assertFalse(services.can(self.tech, t, "verify"))
        self.assertFalse(services.can(self.other, t, "verify"))
        self.assertTrue(services.can(self.chief, t, "verify"))

    def test_view_level_can_do_nothing(self):
        t = self.ticket()
        self.assertEqual(services.available_actions(self.boss, t), [])
        with self.assertRaises(PermissionDenied):
            services.create_ticket(self.boss, {"title": "x", "location": "y"})

    def test_cancel_only_before_work_starts(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        self.assertFalse(services.can(self.reporter, t, "cancel"))

    def test_status_changed_by_someone_else_is_rejected(self):
        t = self.ticket()
        stale = Ticket.objects.get(pk=t.pk)
        services.perform(t, self.tech, "accept")
        with self.assertRaises(PermissionDenied):
            services.perform(stale, self.tech2, "accept")  # already taken

    def test_assign_and_reassign_notifies_both(self):
        t = self.ticket()
        services.assign(t, self.chief, self.tech)
        services.assign(t, self.chief, self.tech2)
        t.refresh_from_db()
        self.assertEqual(t.assignee, self.tech2)
        self.assertTrue(any("ย้ายไปให้คนอื่น" in m for m in self.notes_for(self.tech)))
        self.assertTrue(any("มอบหมาย" in m for m in self.notes_for(self.tech2)))
        # assigned technician still has to accept
        self.assertEqual(t.status, S.NEW)
        self.assertFalse(services.can(self.tech, t, "accept"))
        self.assertTrue(services.can(self.tech2, t, "accept"))

    def test_only_manager_can_assign(self):
        t = self.ticket()
        with self.assertRaises(PermissionDenied):
            services.assign(t, self.tech, self.tech2)

    def test_urgent_also_notifies_managers(self):
        self.ticket()
        self.assertEqual(self.notes_for(self.chief), [])
        self.ticket(priority=Ticket.Priority.URGENT)
        self.assertEqual(len(self.notes_for(self.chief)), 1)

    def test_overdue_and_age(self):
        t = self.ticket(due_date=timezone.localdate() - timedelta(days=1))
        self.assertTrue(t.is_overdue)
        Ticket.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(days=4))
        t.refresh_from_db()
        self.assertEqual(t.age_days, 4)

    def test_comment_notifies_reporter_and_assignee(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        Notification.objects.all().delete()
        services.add_comment(t, self.other, "ช่วยดูด่วนครับ")
        self.assertEqual(len(self.notes_for(self.reporter)), 1)
        self.assertEqual(len(self.notes_for(self.tech)), 1)
        self.assertEqual(self.notes_for(self.other), [])


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ViewTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def test_create_with_photo_via_form(self):
        self.client.force_login(self.reporter)
        photo = SimpleUploadedFile("a.jpg", b"\xff\xd8\xff fake", content_type="image/jpeg")
        r = self.client.post(
            reverse("maintenance:ticket_create"),
            {"machine": self.machine.pk, "title": "มีเสียงดัง", "priority": 2, "files": [photo]},
        )
        t = Ticket.objects.get()
        self.assertRedirects(r, t.get_absolute_url())
        self.assertEqual(t.attachments.count(), 1)
        self.assertEqual(t.attachments.get().kind, "before")

    def test_machine_or_location_required(self):
        self.client.force_login(self.reporter)
        r = self.client.post(reverse("maintenance:ticket_create"), {"title": "x", "priority": 2})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Ticket.objects.exists())

    def test_qr_link_preselects_machine(self):
        self.client.force_login(self.reporter)
        r = self.client.get(reverse("maintenance:ticket_create") + "?machine=cnc-01")
        self.assertEqual(r.context["form"].initial["machine"], self.machine)

    def test_action_buttons_via_http(self):
        t = self.ticket()
        self.client.force_login(self.tech)
        self.client.post(reverse("maintenance:ticket_action", args=[t.number, "accept"]))
        self.client.post(reverse("maintenance:ticket_action", args=[t.number, "start"]))
        r = self.client.post(
            reverse("maintenance:ticket_complete", args=[t.number]),
            {"action_taken": "เปลี่ยนสายพาน", "work_minutes": 30},
        )
        self.assertRedirects(r, t.get_absolute_url())
        t.refresh_from_db()
        self.assertEqual(t.status, S.DONE)

        self.client.force_login(self.reporter)
        self.client.post(reverse("maintenance:ticket_action", args=[t.number, "reject"]), {"note": ""})
        t.refresh_from_db()
        self.assertEqual(t.status, S.DONE)  # empty note -> refused
        self.client.post(reverse("maintenance:ticket_action", args=[t.number, "verify"]))
        t.refresh_from_db()
        self.assertEqual(t.status, S.CLOSED)

    def test_get_on_action_not_allowed(self):
        t = self.ticket()
        self.client.force_login(self.tech)
        r = self.client.get(reverse("maintenance:ticket_action", args=[t.number, "accept"]))
        self.assertEqual(r.status_code, 405)

    def test_dashboard_tabs_and_htmx_fragment(self):
        self.ticket()
        self.client.force_login(self.boss)
        for tab in ["active", "new", "working", "done", "overdue", "closed", "all", "open", "bogus"]:
            self.assertEqual(self.client.get(reverse("maintenance:dashboard"), {"tab": tab}).status_code, 200)
        r = self.client.get(reverse("maintenance:dashboard"), {"tab": "new"}, HTTP_HX_REQUEST="true")
        self.assertContains(r, 'id="ticket-list"')
        self.assertNotContains(r, "<html")

    def test_home_shows_my_work(self):
        t = self.ticket()
        services.perform(t, self.tech, "accept")
        self.client.force_login(self.tech)
        r = self.client.get(reverse("core:home"))
        self.assertContains(r, "งานซ่อมที่มอบให้ฉัน")
        self.assertContains(r, t.number)

    def test_machine_pages_and_qr(self):
        self.client.force_login(self.chief)
        self.assertContains(self.client.get(self.machine.get_absolute_url()), "<svg")
        self.assertContains(self.client.get(reverse("maintenance:machine_qr_sheet")), "CNC-01")
        r = self.client.post(reverse("maintenance:machine_create"), {"code": "pk-01", "name": "แพ็ค", "is_active": "on"})
        self.assertRedirects(r, reverse("maintenance:machine_detail", args=["PK-01"]))
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(reverse("maintenance:machine_create")).status_code, 403)

    def test_board_renders(self):
        self.ticket(priority=Ticket.Priority.URGENT)
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("maintenance:board")), "รอรับงาน")
