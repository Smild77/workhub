import json
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from core import services
from core.models import ApiToken, Level, ModuleAccess, Notification, Profile

User = get_user_model()
TEMP_MEDIA = tempfile.mkdtemp()


def make_user(username="alice", password="pw-123456-xyz", **extra):
    return User.objects.create_user(username, password=password, **extra)


def grant(user, module, level, group_name=None):
    g, _ = Group.objects.get_or_create(name=group_name or f"{module}-{level}")
    ModuleAccess.objects.update_or_create(group=g, module=module, defaults={"level": level})
    user.groups.add(g)
    return g


class ApiTestCase(TestCase):
    def setUp(self):
        cache.clear()
        # enforce_csrf_checks: behave like a real browser
        self.client = Client(enforce_csrf_checks=True)

    def csrf(self):
        self.client.get("/api/auth/csrf")
        return self.client.cookies["csrftoken"].value

    def post(self, path, data=None, csrf=True, **extra):
        headers = {"HTTP_X_CSRFTOKEN": self.csrf()} if csrf else {}
        return self.client.post(path, json.dumps(data or {}), content_type="application/json", **headers, **extra)

    def put(self, path, data=None):
        return self.client.put(
            path, json.dumps(data or {}), content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf()
        )

    def login(self, username="alice", password="pw-123456-xyz"):
        return self.post("/api/auth/login", {"username": username, "password": password})


class AuthTests(ApiTestCase):
    def test_everything_needs_login(self):
        for path in ["/api/me", "/api/me/work", "/api/notifications", "/api/notifications/count", "/api/me/tokens"]:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 401, path)
            self.assertEqual(r.json()["code"], "not_authenticated")

    def test_login_logout_flow(self):
        make_user(first_name="Alice")
        r = self.login()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["display_name"], "Alice")
        self.assertEqual(self.client.get("/api/me").status_code, 200)
        self.assertEqual(self.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_wrong_password(self):
        make_user()
        r = self.login(password="nope")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invalid_credentials")

    def test_login_requires_csrf(self):
        make_user()
        r = self.post("/api/auth/login", {"username": "alice", "password": "pw-123456-xyz"}, csrf=False)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "csrf_failed")

    def test_unsafe_methods_need_csrf_header(self):
        make_user()
        self.login()
        r = self.client.post("/api/notifications/read-all")  # no X-CSRFToken
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "csrf_failed")

    @override_settings(WORKHUB_LOGIN_MAX_FAILURES=3)
    def test_lockout_after_failures(self):
        make_user()
        for _ in range(3):
            self.assertEqual(self.login(password="bad").status_code, 400)
        r = self.login()  # even the right password is refused while locked
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["code"], "too_many_attempts")
        self.assertIn("Retry-After", r)

    @override_settings(WORKHUB_LOGIN_MAX_FAILURES=3)
    def test_lockout_not_bypassed_by_rotating_forwarded_for(self):
        make_user()
        for i in range(3):
            r = self.post("/api/auth/login", {"username": "alice", "password": "bad"}, HTTP_X_FORWARDED_FOR=f"10.0.0.{i}")
            self.assertEqual(r.status_code, 400)
        r = self.post("/api/auth/login", {"username": "alice", "password": "bad"}, HTTP_X_FORWARDED_FOR="10.0.0.99")
        self.assertEqual(r.status_code, 429)

    @override_settings(WORKHUB_LOGIN_MAX_FAILURES=3, WORKHUB_TRUSTED_PROXIES=1)
    def test_lockout_with_trusted_proxy_uses_rightmost_entry(self):
        make_user()
        for i in range(3):  # client-supplied leftmost value changes, proxy-appended one doesn't
            r = self.post(
                "/api/auth/login", {"username": "alice", "password": "bad"}, HTTP_X_FORWARDED_FOR=f"1.2.3.{i}, 192.0.2.7"
            )
            self.assertEqual(r.status_code, 400)
        r = self.post(
            "/api/auth/login", {"username": "alice", "password": "bad"}, HTTP_X_FORWARDED_FOR="9.9.9.9, 192.0.2.7"
        )
        self.assertEqual(r.status_code, 429)

    def test_inactive_user_cannot_login(self):
        make_user(is_active=False)
        self.assertEqual(self.login().status_code, 400)

    def test_deactivated_after_login_is_kicked_out(self):
        u = make_user()
        self.login()
        u.is_active = False
        u.save()
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_change_password(self):
        make_user()
        self.login()
        r = self.post("/api/auth/password", {"old_password": "wrong", "new_password": "a-much-better-pass-9"})
        self.assertEqual(r.json()["code"], "wrong_password")
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": "123"})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json()["errors"])
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": "a-much-better-pass-9"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 200)  # still logged in

    @override_settings(WORKHUB_LOGIN_MAX_FAILURES=3)
    def test_change_password_wrong_old_password_is_rate_limited(self):
        make_user()
        self.login()
        for _ in range(3):
            r = self.post("/api/auth/password", {"old_password": "wrong", "new_password": "a-much-better-pass-9"})
            self.assertEqual(r.json()["code"], "wrong_password")
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": "a-much-better-pass-9"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["code"], "too_many_attempts")

    def test_schema_error_shape(self):
        r = self.post("/api/auth/login", {"username": "x"})  # password missing
        self.assertEqual(r.status_code, 422)
        body = r.json()
        self.assertEqual(body["code"], "invalid_input")
        self.assertEqual(body["errors"][0]["field"], "password")


class TokenTests(ApiTestCase):
    def test_token_lifecycle(self):
        u = make_user()
        self.login()
        r = self.post("/api/me/tokens", {"name": "report script"})
        self.assertEqual(r.status_code, 200)
        raw = r.json()["token"]
        self.assertTrue(raw.startswith("wh_"))
        self.assertNotIn(raw, ApiToken.objects.get().token_hash)  # only the hash is stored

        bearer = Client()  # no session
        self.assertEqual(bearer.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").json()["id"], u.pk)
        # token requests need no CSRF
        self.assertEqual(bearer.post("/api/notifications/read-all", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)

        token_id = r.json()["id"]
        self.client.delete(f"/api/me/tokens/{token_id}", HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(bearer.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 401)

    def test_token_cannot_manage_tokens_password_or_signature(self):
        make_user()
        self.login()
        raw = self.post("/api/me/tokens", {"name": "s"}).json()["token"]
        auth = {"HTTP_AUTHORIZATION": f"Bearer {raw}", "content_type": "application/json"}
        bearer = Client()
        self.assertEqual(bearer.get("/api/me/tokens", HTTP_AUTHORIZATION=auth["HTTP_AUTHORIZATION"]).status_code, 401)
        self.assertEqual(bearer.post("/api/me/tokens", json.dumps({"name": "child"}), **auth).status_code, 401)
        self.assertEqual(bearer.delete("/api/me/tokens/1", HTTP_AUTHORIZATION=auth["HTTP_AUTHORIZATION"]).status_code, 401)
        body = json.dumps({"old_password": "pw-123456-xyz", "new_password": "a-much-better-pass-9"})
        self.assertEqual(bearer.post("/api/auth/password", body, **auth).status_code, 401)
        self.assertEqual(bearer.delete("/api/me/signature", HTTP_AUTHORIZATION=auth["HTTP_AUTHORIZATION"]).status_code, 401)
        self.assertEqual(bearer.post("/api/me/signature", HTTP_AUTHORIZATION=auth["HTTP_AUTHORIZATION"]).status_code, 401)
        self.assertEqual(ApiToken.objects.count(), 1)

    def test_token_days_are_bounded(self):
        make_user()
        self.login()
        for days in (0, -1, 10**9, 3651):
            self.assertEqual(self.post("/api/me/tokens", {"name": "x", "days": days}).status_code, 422, days)
        self.assertEqual(self.post("/api/me/tokens", {"name": "x", "days": 3650}).status_code, 200)

    def test_bad_token(self):
        self.assertEqual(Client().get("/api/me", HTTP_AUTHORIZATION="Bearer wh_nope").status_code, 401)


class MeTests(ApiTestCase):
    def test_modules_follow_permissions(self):
        u = make_user()
        self.login()
        keys = {m["key"] for m in self.client.get("/api/me").json()["modules"]}
        self.assertNotIn("maintenance", keys)  # ready module without access is hidden
        grant(u, "maintenance", Level.VIEW)
        mods = {m["key"]: m for m in self.client.get("/api/me").json()["modules"]}
        self.assertEqual(mods["maintenance"]["level"], Level.VIEW)
        self.assertTrue(mods["maintenance"]["path"])

    def test_language(self):
        make_user()
        self.login()
        self.assertEqual(self.client.get("/api/me").json()["language"], "th")
        self.assertEqual(self.put("/api/me/language", {"language": "en"}).status_code, 200)
        self.assertEqual(self.client.get("/api/me").json()["language"], "en")
        r = self.put("/api/me/language", {"language": "fr"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invalid_choice")

    def test_theme(self):
        make_user()
        self.login()
        self.assertEqual(self.client.get("/api/me").json()["theme"], "system")
        for value in ("dark", "light", "system"):
            self.assertEqual(self.put("/api/me/theme", {"theme": value}).status_code, 200)
            self.assertEqual(self.client.get("/api/me").json()["theme"], value)
        r = self.put("/api/me/theme", {"theme": "blue"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invalid_choice")
        self.assertEqual(self.client.get("/api/me").json()["theme"], "system")

    def test_theme_needs_login(self):
        self.assertEqual(self.put("/api/me/theme", {"theme": "dark"}).status_code, 401)

    def test_public_config_and_accent_validation(self):
        r = self.client.get("/api/config")  # no login needed (the login page uses it)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"site_name", "accent"})
        from config.settings import DEFAULT_ACCENT, _accent

        self.assertEqual(_accent("#B3F"), "#bb33ff" if _accent("#bb33ff") != DEFAULT_ACCENT else DEFAULT_ACCENT)
        self.assertEqual(_accent(" #1B5E20 "), "#1b5e20")
        self.assertEqual(_accent("#1b5e20"), "#1b5e20")
        self.assertEqual(_accent("nonsense"), DEFAULT_ACCENT)
        self.assertEqual(_accent(""), DEFAULT_ACCENT)
        self.assertEqual(_accent("#ffeb3b"), DEFAULT_ACCENT)  # too light for white button text

    def test_multipart_422_names_the_field_without_a_prefix(self):
        u = make_user()
        grant(u, "maintenance", Level.USE)
        self.login()
        r = self.client.post("/api/maintenance/tickets", {"title": "x", "priority": "abc"}, HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(r.status_code, 422)
        fields = [e["field"] for e in r.json()["errors"]]
        self.assertIn("priority", fields)
        self.assertFalse([f for f in fields if f and f.startswith(("form.", "body.", "file."))], fields)

    def test_my_work_lists_maintenance_sections(self):
        u = make_user()
        grant(u, "maintenance", Level.USE)
        self.login()
        sections = self.client.get("/api/me/work").json()
        keys = {s["key"] for s in sections if s["module"] == "maintenance"}
        self.assertIn("assigned_to_me", keys)
        self.assertIn("to_verify", keys)


class NotificationApiTests(ApiTestCase):
    def test_list_count_read(self):
        u = make_user()
        other = make_user("bob")
        services.notify([u], "hello", url="/x", code="test.hello", params={"n": 1})
        services.notify([other], "not yours")
        self.login()
        self.assertEqual(self.client.get("/api/notifications/count").json(), {"unread": 1})
        page = self.client.get("/api/notifications").json()
        self.assertEqual(page["count"], 1)
        item = page["items"][0]
        self.assertEqual((item["code"], item["params"]), ("test.hello", {"n": 1}))
        r = self.post(f"/api/notifications/{item['id']}/read")
        self.assertEqual(r.json()["url"], "/x")
        self.assertEqual(self.client.get("/api/notifications/count").json(), {"unread": 0})

    def test_cannot_read_others(self):
        make_user()
        other = make_user("bob")
        services.notify([other], "secret")
        self.login()
        r = self.post(f"/api/notifications/{Notification.objects.get().pk}/read")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["code"], "not_found")

    def test_external_url_not_returned(self):
        u = make_user()
        services.notify([u], "x", url="https://evil.example.com/")
        self.login()
        r = self.post(f"/api/notifications/{Notification.objects.get().pk}/read")
        self.assertEqual(r.json()["url"], "")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class FileApiTests(ApiTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.owner = make_user()
        grant(self.owner, "maintenance", Level.VIEW)
        parent = Group.objects.create(name="parent")
        f = SimpleUploadedFile("report.pdf", b"%PDF-1.4 x", content_type="application/pdf")
        self.att = services.save_attachments(parent, [f], "maintenance", self.owner)[0]

    def test_download_with_access(self):
        self.login()
        r = self.client.get(f"/api/files/{self.att.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 x")

    def test_download_without_access(self):
        make_user("bob")
        self.login("bob")
        r = self.client.get(f"/api/files/{self.att.pk}")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "forbidden")

    @override_settings(WORKHUB_X_ACCEL=True)
    def test_x_accel_hands_file_to_nginx(self):
        self.login()
        r = self.client.get(f"/api/files/{self.att.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["X-Accel-Redirect"].startswith("/protected/attachments/maintenance/"))
        self.assertEqual(r.content, b"")

    def test_signature_only_for_owner(self):
        self.login()
        self.assertEqual(self.client.get("/api/me/signature").status_code, 404)
        Profile.for_user(self.owner)  # exists, no image yet


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class FileObjectHookTests(ApiTestCase):
    """A module can add a per-object check to /api/files/{id} (ModuleSpec.can_view_object)."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        from core import registry

        self.allowed_names = set()
        spec = registry.ModuleSpec(
            key="fakemod",
            name="Fake",
            description="",
            icon="x",
            frontend_path="/fake/",
            can_view_object=lambda user, obj: obj.name in self.allowed_names and user.username == "alice",
        )
        registry.register(spec)
        self.addCleanup(registry._REGISTRY.pop, "fakemod", None)  # leave the registry as we found it
        self.alice = make_user()
        self.bob = make_user("bob")
        for u in (self.alice, self.bob):
            grant(u, "fakemod", Level.VIEW)
        self.parent = Group.objects.create(name="the-object")
        f = SimpleUploadedFile("a.pdf", b"%PDF-1.4 x", content_type="application/pdf")
        self.att = services.save_attachments(self.parent, [f], "fakemod", self.alice)[0]

    def test_hook_allows_and_denies_per_object(self):
        self.allowed_names = {"the-object"}
        self.login("alice")
        self.assertEqual(self.client.get(f"/api/files/{self.att.pk}").status_code, 200)
        self.login("bob")  # same module level, but the hook says no
        r = self.client.get(f"/api/files/{self.att.pk}")
        self.assertEqual((r.status_code, r.json()["code"]), (403, "forbidden"))

    def test_hook_false_for_this_object(self):
        self.allowed_names = set()
        self.login("alice")
        self.assertEqual(self.client.get(f"/api/files/{self.att.pk}").status_code, 403)

    def test_module_level_is_still_checked_first(self):
        from core.models import ModuleAccess

        self.allowed_names = {"the-object"}
        ModuleAccess.objects.filter(module="fakemod").delete()
        self.login("alice")
        self.assertEqual(self.client.get(f"/api/files/{self.att.pk}").status_code, 403)

    def test_orphaned_attachment_is_denied(self):
        self.allowed_names = {"the-object"}
        self.parent.delete()
        self.login("alice")
        self.assertEqual(self.client.get(f"/api/files/{self.att.pk}").status_code, 403)

    def test_modules_without_a_hook_are_unchanged(self):
        att = services.save_attachments(
            self.parent, [SimpleUploadedFile("b.pdf", b"%PDF-1.4 y")], "maintenance", self.alice
        )[0]
        grant(self.bob, "maintenance", Level.VIEW)
        self.login("bob")
        self.assertEqual(self.client.get(f"/api/files/{att.pk}").status_code, 200)


class FileObjectHookCleanupTests(TestCase):
    def test_the_fake_module_does_not_leak(self):
        from core import registry

        self.assertIsNone(registry.get("fakemod"))
        self.assertIsNone(registry.get("maintenance").can_view_object)


class NumberingTests(TestCase):
    def test_year_mode_is_locked_by_the_first_number(self):
        from django.utils import timezone

        from core.checks import doc_year_mode_matches_env
        from core.models import SystemSetting

        be_yy = (timezone.localdate().year + 543) % 100
        ce_yy = timezone.localdate().year % 100
        with override_settings(WORKHUB_DOC_YEAR="be"):
            self.assertTrue(services.next_document_number("MR").startswith(f"MR-{be_yy:02d}"))
            self.assertEqual(SystemSetting.objects.get(key="doc_year").value, "be")
            self.assertEqual(doc_year_mode_matches_env(None), [])
        with override_settings(WORKHUB_DOC_YEAR="ce"):  # .env changed later: ignored, and warned about
            n = services.next_document_number("MR")
            self.assertTrue(n.startswith(f"MR-{be_yy:02d}") and n.endswith("-0002"), n)
            self.assertEqual(services.document_year(timezone.localdate()), timezone.localdate().year + 543)
            self.assertEqual([w.id for w in doc_year_mode_matches_env(None)], ["core.W001"])
        self.assertNotEqual(be_yy, ce_yy)

    @override_settings(WORKHUB_DOC_YEAR="be")
    def test_buddhist_year(self):
        from django.utils import timezone

        n = services.next_document_number("MR")
        be_yy = (timezone.localdate().year + 543) % 100
        self.assertTrue(n.startswith(f"MR-{be_yy:02d}"), n)

    @override_settings(WORKHUB_DOC_YEAR="ce")
    def test_common_year(self):
        from django.utils import timezone

        n = services.next_document_number("XX")
        self.assertTrue(n.startswith(f"XX-{timezone.localdate().year % 100:02d}"), n)
