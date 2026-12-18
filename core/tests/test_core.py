import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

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


class NotificationTests(TestCase):
    def test_actor_is_not_notified_and_duplicates_collapse(self):
        a, b = make_user("a"), make_user("b")
        n = services.notify([a, b, b, None], "hello", actor=a)
        self.assertEqual(n, 1)
        self.assertEqual(Notification.objects.get().recipient, b)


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
        self.assertEqual(self.att.get_absolute_url(), f"/api/files/{self.att.pk}")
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
        client = Client(enforce_csrf_checks=True)
        client.get("/api/auth/csrf")
        r = client.post(
            "/api/auth/login",
            '{"username": "a", "password": "pw-123456"}',
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(AuditLog.objects.filter(action="login").exists())


class ThaiDateTests(TestCase):
    def test_thai_date_filter(self):
        from datetime import date

        from core.templatetags.workhub import thdate

        self.assertEqual(thdate(date(2026, 12, 17)), "17 ธ.ค. 69")
        self.assertEqual(thdate(date(2026, 12, 17), "long"), "17 ธันวาคม 2569")
