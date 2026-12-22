from core.models import AuditLog
from core.services import audit

from .test_api import ApiTestCase, make_user


class AuditApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.staff = make_user("staff", first_name="Sam", is_staff=True)
        make_user("plain")
        audit(self.staff, "maintenance", "ticket_create", "แจ้งซ่อม MR-1 belt", request=None)
        audit(self.staff, "core", "login", "staff logged in")

    def test_anonymous_gets_401(self):
        r = self.client.get("/api/audit")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["code"], "not_authenticated")

    def test_non_staff_gets_403(self):
        self.login("plain")
        r = self.client.get("/api/audit")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "forbidden")

    def test_staff_lists_and_filters(self):
        self.login("staff")
        body = self.client.get("/api/audit").json()
        self.assertEqual(set(body), {"items", "count", "page", "pages"})
        self.assertEqual(body["count"], AuditLog.objects.count())
        self.assertEqual(
            set(body["items"][0]),
            {"id", "created_at", "actor", "module", "action", "message", "object_repr", "ip_address",
             "actor_username", "acting_admin"},
        )
        self.assertEqual(body["items"][0]["actor"], "Sam")
        self.assertEqual(self.client.get("/api/audit?module=maintenance").json()["count"], 1)
        self.assertEqual(self.client.get("/api/audit?action=login").json()["count"], 2)  # + the login above
        self.assertEqual(self.client.get("/api/audit?q=belt").json()["count"], 1)
        self.assertEqual(self.client.get("/api/audit?q=zzz").json()["count"], 0)
