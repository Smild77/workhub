import json

from django.test import Client, override_settings

from core.models import ApiToken, AuditLog, Profile
from maintenance.models import Ticket
from maintenance.tests.base import PASSWORD, Base, User
from reviews.tests.base import Base as ReviewBase


class ViewAsMixin:
    """A browser-like client (session + CSRF) logged in as the superuser "boss_admin"."""

    def login_admin(self, username="boss_admin"):
        self.admin = User.objects.filter(username=username).first() or User.objects.create_superuser(
            username, "", PASSWORD, first_name="Admin"
        )
        self.client = self.browser(self.admin)

    def browser(self, user):
        client = Client(enforce_csrf_checks=True)
        client.get("/api/auth/csrf")
        r = client.post(
            "/api/auth/login",
            json.dumps({"username": user.username, "password": PASSWORD}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
        assert r.status_code == 200, r.content
        return client

    def call(self, method, path, data=None, as_user=None, multipart=False):
        headers = {"HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value}
        if as_user is not None:
            headers["HTTP_X_WORKHUB_AS"] = str(getattr(as_user, "pk", as_user))
        if data is not None and not multipart:
            return getattr(self.client, method)(path, json.dumps(data), content_type="application/json", **headers)
        return getattr(self.client, method)(path, data or {}, **headers)


@override_settings(WORKHUB_ALLOW_VIEW_AS=False)
class DisabledTests(ViewAsMixin, Base):
    def test_header_is_refused_and_flag_is_false(self):
        self.login_admin()
        r = self.call("get", "/api/me", as_user=self.reporter)
        self.assertEqual((r.status_code, r.json()["code"]), (403, "view_as_not_allowed"))
        me = self.call("get", "/api/me").json()
        self.assertFalse(me["view_as_enabled"])
        self.assertIsNone(me["acting_as"])


@override_settings(WORKHUB_ALLOW_VIEW_AS=True)
class ViewAsTests(ViewAsMixin, Base):
    def setUp(self):
        super().setUp()
        self.login_admin()

    def test_only_superusers(self):
        staff = self.user("staffer")
        staff.is_staff = True
        staff.save()
        for user in (self.chief, staff):
            self.client = self.browser(user)
            r = self.call("get", "/api/me", as_user=self.reporter)
            self.assertEqual((r.status_code, r.json()["code"]), (403, "view_as_not_allowed"), user.username)
            self.assertFalse(self.call("get", "/api/me").json()["view_as_enabled"])

    def test_target_must_be_active_and_not_a_superuser(self):
        other_admin = User.objects.create_superuser("admin2", "", PASSWORD)
        self.other.is_active = False
        self.other.save()
        for target in (other_admin, self.admin, self.other, 999999, "abc", "-1", "", "9" * 30):
            r = self.call("get", "/api/me", as_user=target)
            self.assertEqual((r.status_code, r.json()["code"]), (403, "view_as_target_not_allowed"), str(target))

    def test_me_is_the_target(self):
        me = self.call("get", "/api/me", as_user=self.reporter).json()
        self.assertEqual(me["username"], "reporter")
        self.assertFalse(me["is_superuser"])
        self.assertTrue(me["view_as_enabled"])
        self.assertEqual(me["acting_as"], {"real_user": {"id": self.admin.pk, "name": "Admin"}})
        # The session itself did not change.
        me = self.call("get", "/api/me").json()
        self.assertEqual((me["username"], me["acting_as"]), ("boss_admin", None))

    def test_report_is_recorded_as_target_with_the_admin_beside_it(self):
        r = self.call("post", "/api/maintenance/tickets", {"title": "x", "location": "y"}, self.reporter, multipart=True)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Ticket.objects.get().reporter, self.reporter)
        entry = AuditLog.objects.get(action="ticket_create")
        self.assertEqual((entry.actor, entry.acting_admin, entry.acting_admin_username), (self.reporter, self.admin, "boss_admin"))
        row = self.call("get", "/api/audit?action=ticket_create").json()["items"][0]
        self.assertEqual((row["actor_username"], row["acting_admin"]), ("reporter", "boss_admin"))
        self.assertEqual(self.call("get", "/api/audit?q=boss_adm&action=ticket_create").json()["count"], 1)

    def test_nothing_leaks_into_later_requests(self):
        self.call("post", "/api/maintenance/tickets", {"title": "x", "location": "y"}, self.reporter, multipart=True)
        self.ticket()  # outside any request
        self.client = self.browser(self.reporter)
        self.call("post", "/api/maintenance/tickets", {"title": "own", "location": "y"}, multipart=True)
        flagged = AuditLog.objects.filter(action="ticket_create").order_by("id")
        self.assertEqual([e.acting_admin_username for e in flagged], ["boss_admin", "", ""])

    def test_csrf_still_applies(self):
        r = self.client.post("/api/maintenance/tickets", {"title": "x", "location": "y"},
                             HTTP_X_WORKHUB_AS=str(self.reporter.pk))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Ticket.objects.exists())

    def test_password_change_flag(self):
        Profile.objects.update_or_create(user=self.reporter, defaults={"must_change_password": True})
        self.assertEqual(self.call("get", "/api/maintenance/tickets", as_user=self.reporter).status_code, 200)
        self.assertFalse(self.call("get", "/api/me", as_user=self.reporter).json()["must_change_password"])
        # The administrator's own flag still applies.
        Profile.objects.update_or_create(user=self.admin, defaults={"must_change_password": True})
        r = self.call("get", "/api/maintenance/tickets", as_user=self.reporter)
        self.assertEqual(r.json()["code"], "password_change_required")

    def test_credentials_are_blocked(self):
        for method, path, data in (
            ("post", "/api/auth/password", {"old_password": PASSWORD, "new_password": "Another-pass-99"}),
            ("post", "/api/me/tokens", {"name": "t"}),
            ("delete", "/api/me/tokens/1", None),
        ):
            r = self.call(method, path, data, self.reporter)
            self.assertEqual((r.status_code, r.json()["code"]), (403, "view_as_blocked"), path)
        self.assertFalse(ApiToken.objects.exists())

    def test_logout_logs_out_the_administrator(self):
        self.assertEqual(self.call("post", "/api/auth/logout", {}, self.reporter).status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 401)
        self.assertEqual(AuditLog.objects.filter(action="logout", actor=self.reporter).count(), 0)

    def test_resetting_the_targets_own_password_keeps_the_admin_logged_in(self):
        self.reporter.is_staff = True
        self.reporter.save()
        r = self.call("post", f"/api/admin/users/{self.reporter.pk}/reset-password",
                      {"password": "Another-pass-99", "must_change_password": False}, self.reporter)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.call("get", "/api/me").json()["username"], "boss_admin")

    def test_tokens_ignore_the_header(self):
        raw = self.call("post", "/api/me/tokens", {"name": "t"}).json()["token"]
        r = Client().get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}", HTTP_X_WORKHUB_AS=str(self.reporter.pk))
        self.assertEqual((r.json()["username"], r.json()["acting_as"]), ("boss_admin", None))

    def test_only_our_own_pages_may_frame(self):
        for path in ("/", "/api/config"):
            r = self.client.get(path)
            self.assertEqual(r["X-Frame-Options"], "SAMEORIGIN", path)
            self.assertEqual(r["Content-Security-Policy"], "frame-ancestors 'self'", path)


@override_settings(WORKHUB_ALLOW_VIEW_AS=True)
class ReviewStepTests(ViewAsMixin, ReviewBase):
    def test_approval_is_recorded_as_target_with_the_admin_beside_it(self):
        review = self.submit()
        self.login_admin()
        r = self.call("post", f"/api/reviews/requests/{review.number}/decide",
                      {"decision": "approve", "version": review.version}, self.sup)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.decisions(review, 1), {"sup": "approved"})
        entry = AuditLog.objects.filter(action__startswith="review_", actor=self.sup).latest("id")
        self.assertEqual((entry.acting_admin, entry.acting_admin_username), (self.admin, "boss_admin"))
