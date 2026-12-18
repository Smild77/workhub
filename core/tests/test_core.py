import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core import permissions, services
from core.models import Attachment, AuditLog, Level, ModuleAccess, Notification

User = get_user_model()

TEMP_MEDIA = tempfile.mkdtemp()


def make_user(username, *groups, **extra):
    u = User.objects.create_user(username, password="pw-123456", **extra)
    for g in groups:
        u.groups.add(g)
    return u


def grant(group_name, module, level):
    g, _ = Group.objects.get_or_create(name=group_name)
    ModuleAccess.objects.update_or_create(group=g, module=module, defaults={"level": level})
    return g


class PermissionTests(TestCase):
    def test_highest_level_across_groups_wins(self):
        viewers = grant("viewers", "maintenance", Level.VIEW)
        users = grant("users", "maintenance", Level.USE)
        u = make_user("a", viewers, users)
        self.assertEqual(permissions.get_level(u, "maintenance"), Level.USE)

    def test_no_group_means_none(self):
        u = make_user("b")
        self.assertEqual(permissions.get_level(u, "maintenance"), Level.NONE)

    def test_superuser_is_manage_everywhere(self):
        u = User.objects.create_superuser("root", "", "pw")
        self.assertEqual(permissions.get_level(u, "forms"), Level.MANAGE)

    def test_inactive_user_is_none(self):
        g = grant("g", "maintenance", Level.MANAGE)
        u = make_user("c", g, is_active=False)
        self.assertEqual(permissions.get_level(u, "maintenance"), Level.NONE)

    def test_module_hidden_from_menu_without_access(self):
        u = make_user("d")
        self.client.force_login(u)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn(reverse("maintenance:dashboard"), html)
        self.assertEqual(self.client.get(reverse("maintenance:dashboard")).status_code, 403)

    def test_view_level_can_look_but_not_create(self):
        g = grant("boss", "maintenance", Level.VIEW)
        u = make_user("e", g)
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse("maintenance:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("maintenance:ticket_create")).status_code, 403)

    def test_login_required(self):
        r = self.client.get(reverse("core:home"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login.html", r["Location"])


class NotificationTests(TestCase):
    def test_actor_is_not_notified_and_duplicates_collapse(self):
        a, b = make_user("a"), make_user("b")
        n = services.notify([a, b, b, None], "hello", actor=a)
        self.assertEqual(n, 1)
        self.assertEqual(Notification.objects.get().recipient, b)

    def test_go_marks_read_and_redirects(self):
        a = make_user("a")
        services.notify([a], "x", url="/help/")
        n = Notification.objects.get()
        self.client.force_login(a)
        r = self.client.get(reverse("core:notification_go", args=[n.pk]))
        self.assertRedirects(r, "/help/", fetch_redirect_response=False)
        n.refresh_from_db()
        self.assertTrue(n.is_read)

    def test_go_refuses_external_urls(self):
        a = make_user("a")
        services.notify([a], "x", url="https://evil.example.com/")
        self.client.force_login(a)
        r = self.client.get(reverse("core:notification_go", args=[Notification.objects.get().pk]))
        self.assertEqual(r["Location"], reverse("core:notifications"))

    def test_cannot_open_someone_elses_notification(self):
        a, b = make_user("a"), make_user("b")
        services.notify([b], "secret", url="/")
        self.client.force_login(a)
        r = self.client.get(reverse("core:notification_go", args=[Notification.objects.get().pk]))
        self.assertEqual(r.status_code, 404)


class NumberingTests(TestCase):
    def test_numbers_run_per_prefix(self):
        first = services.next_document_number("MR")
        second = services.next_document_number("MR")
        other = services.next_document_number("FM")
        self.assertTrue(first.endswith("-0001"))
        self.assertTrue(second.endswith("-0002"))
        self.assertTrue(other.startswith("FM-") and other.endswith("-0001"))


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class AttachmentTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("owner", grant("users", "maintenance", Level.USE))
        # Any saved object works as the parent; use a Group for simplicity.
        self.parent = Group.objects.create(name="parent")
        f = SimpleUploadedFile("report.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        self.att = services.save_attachments(self.parent, [f], "maintenance", self.owner)[0]

    def test_user_with_access_can_download(self):
        self.client.force_login(self.owner)
        r = self.client.get(self.att.get_absolute_url())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 test")

    def test_user_without_access_gets_403(self):
        outsider = make_user("outsider")
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.att.get_absolute_url()).status_code, 403)

    def test_dangerous_extension_rejected(self):
        bad = SimpleUploadedFile("run.exe", b"MZ", content_type="application/octet-stream")
        with self.assertRaises(Exception):
            services.save_attachments(self.parent, [bad], "maintenance", self.owner)
        self.assertEqual(Attachment.objects.count(), 1)

    def test_no_executable_types_allowed(self):
        from django.conf import settings

        dangerous = {"html", "htm", "xhtml", "svg", "svgz", "xml", "js", "mjs", "swf", "exe", "bat", "cmd", "sh"}
        self.assertFalse(dangerous & set(settings.WORKHUB_ALLOWED_UPLOAD_EXTENSIONS))

    @override_settings(WORKHUB_MAX_UPLOAD_MB=1)
    def test_oversize_rejected(self):
        big = SimpleUploadedFile("big.jpg", b"0" * (1024 * 1024 + 1), content_type="image/jpeg")
        with self.assertRaises(Exception):
            services.save_attachments(self.parent, [big], "maintenance", self.owner)


class AuditTests(TestCase):
    def test_login_is_logged(self):
        make_user("a")
        self.client.post(reverse("login"), {"username": "a", "password": "pw-123456"})
        self.assertTrue(AuditLog.objects.filter(action="login").exists())

    def test_audit_page_staff_only(self):
        self.client.force_login(make_user("plain"))
        self.assertEqual(self.client.get(reverse("core:audit")).status_code, 302)
        self.client.force_login(make_user("staff", is_staff=True))
        self.assertEqual(self.client.get(reverse("core:audit")).status_code, 200)


class PageTests(TestCase):
    def test_help_and_notifications_render(self):
        self.client.force_login(make_user("a"))
        for name in ["core:home", "core:help", "core:notifications", "core:bell", "password_change"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_thai_date_filter(self):
        from datetime import date

        from core.templatetags.workhub import thdate

        self.assertEqual(thdate(date(2026, 12, 17)), "17 ธ.ค. 69")
        self.assertEqual(thdate(date(2026, 12, 17), "long"), "17 ธันวาคม 2569")
