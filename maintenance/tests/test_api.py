import io
import json
import shutil
from datetime import timedelta

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.utils import timezone
from PIL import Image

from core.models import AuditLog, Notification
from maintenance import services
from maintenance.models import Machine, Ticket

from .base import PASSWORD, TEMP_MEDIA, Base

S = Ticket.Status
API = "/api/maintenance"

TICKET_ITEM_KEYS = {
    "number", "title", "place", "machine_code", "status", "priority", "assignee", "reporter", "due_date",
    "created_at", "is_overdue", "is_active", "age_days", "reopen_count", "actions",
}
DETAIL_EXTRA_KEYS = {
    "description", "location", "machine", "accepted_at", "started_at", "done_at", "closed_at", "report",
    "files", "events",
}


def photo(name="p.jpg", size=(800, 600), fmt="JPEG"):
    out = io.BytesIO()
    Image.new("RGB", size, (30, 120, 200)).save(out, fmt)
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/jpeg")


class ApiBase(Base):
    """Base with a browser-like client: session cookie + CSRF header on writes."""

    def setUp(self):
        super().setUp()
        self.client = Client(enforce_csrf_checks=True)

    def login(self, user):
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/api/auth/csrf")
        r = self.client.post(
            "/api/auth/login",
            json.dumps({"username": user.username, "password": PASSWORD}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )
        assert r.status_code == 200, r.content
        return self

    def _csrf(self):
        if "csrftoken" not in self.client.cookies:
            self.client.get("/api/auth/csrf")
        return self.client.cookies["csrftoken"].value

    def get(self, path, **params):
        return self.client.get(API + path, params)

    def post(self, path, data=None):
        return self.client.post(
            API + path, json.dumps(data or {}), content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf()
        )

    def patch(self, path, data):
        return self.client.patch(
            API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf()
        )

    def form(self, path, data=None, files=None):
        """multipart POST; files = list of uploaded files (field "files")."""
        payload = dict(data or {})
        if files:
            payload["files"] = files
        return self.client.post(API + path, payload, HTTP_X_CSRFTOKEN=self._csrf())

    def as_(self, user):
        return self.login(user)

    def actions(self, user, ticket):
        self.login(user)
        r = self.get(f"/tickets/{ticket.number}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["actions"]


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ApiCase(ApiBase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)


class AccessTests(ApiCase):
    """Anonymous 401, too little level 403, for every endpoint."""

    def endpoints(self, t):
        n, c = t.number, "CNC-01"
        return [
            # (method, path, needed level name)
            ("get", "/dashboard", "view"),
            ("get", "/board", "view"),
            ("get", "/tickets", "view"),
            ("post", "/tickets", "use"),
            ("get", f"/tickets/{n}", "view"),
            ("patch", f"/tickets/{n}", "use"),
            ("post", f"/tickets/{n}/actions/accept", "use"),
            ("post", f"/tickets/{n}/complete", "use"),
            ("post", f"/tickets/{n}/assign", "manage"),
            ("post", f"/tickets/{n}/comments", "use"),
            ("get", "/people", "view"),
            ("get", "/machines", "view"),
            ("post", "/machines", "manage"),
            ("get", f"/machines/{c}", "view"),
            ("patch", f"/machines/{c}", "manage"),
            ("get", f"/machines/{c}/tickets", "view"),
            ("get", f"/machines/{c}/qr.svg", "view"),
        ]

    def call(self, method, path):
        if method == "get":
            return self.get(path)
        if method == "patch":
            return self.patch(path, {})
        return self.post(path, {})

    def test_anonymous_gets_401(self):
        t = self.ticket()
        for method, path, _ in self.endpoints(t):
            r = self.call(method, path)
            self.assertEqual(r.status_code, 401, (method, path))
            self.assertEqual(r.json()["code"], "not_authenticated")

    def test_no_access_at_all_gets_403(self):
        t = self.ticket()
        self.login(self.nobody)
        for method, path, _ in self.endpoints(t):
            r = self.call(method, path)
            self.assertEqual(r.status_code, 403, (method, path))
            self.assertEqual(r.json()["code"], "forbidden")

    def test_view_level_cannot_write(self):
        t = self.ticket()
        self.login(self.boss)
        for method, path, level in self.endpoints(t):
            r = self.call(method, path)
            if level == "view":
                self.assertEqual(r.status_code, 200, (method, path, r.content))
            else:
                self.assertEqual(r.status_code, 403, (method, path))

    def test_use_level_cannot_manage(self):
        t = self.ticket()
        self.login(self.tech)
        for method, path, level in self.endpoints(t):
            if level == "manage":
                self.assertEqual(self.call(method, path).status_code, 403, (method, path))

    def test_writes_need_csrf(self):
        self.ticket()
        self.login(self.reporter)
        r = self.client.post(API + "/tickets", {"title": "x", "location": "y"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "csrf_failed")

    def test_bearer_token_works(self):
        from core.models import ApiToken

        _, raw = ApiToken.issue(self.reporter, "t")
        r = Client().get(API + "/tickets", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.status_code, 200)

    def test_unknown_ticket_and_machine_404(self):
        self.login(self.chief)
        for path in ["/tickets/MR-0000-0000", "/machines/NOPE", "/machines/NOPE/tickets", "/machines/NOPE/qr.svg"]:
            r = self.get(path)
            self.assertEqual((r.status_code, r.json()["code"]), (404, "not_found"), path)
        for r in [
            self.patch("/tickets/MR-0-0", {"title": "x"}),
            self.post("/tickets/MR-0-0/actions/accept"),
            self.post("/tickets/MR-0-0/assign", {"assignee_id": None}),
            self.patch("/machines/NOPE", {"name": "x"}),
        ]:
            self.assertEqual((r.status_code, r.json()["code"]), (404, "not_found"))


class TicketShapeTests(ApiCase):
    def test_item_and_detail_shape(self):
        t = self.ticket(description="d", due_date=timezone.localdate() + timedelta(days=2))
        services.assign(t, self.chief, self.tech)
        self.login(self.boss)
        item = self.get("/tickets").json()["items"][0]
        self.assertEqual(set(item), TICKET_ITEM_KEYS)
        self.assertEqual(item["number"], t.number)
        self.assertEqual(item["place"], "CNC-01 · CNC")
        self.assertEqual(item["machine_code"], "CNC-01")
        self.assertEqual(item["status"], "new")
        self.assertEqual(item["assignee"], {"id": self.tech.pk, "name": "Tech"})
        self.assertEqual(item["reporter"], {"id": self.reporter.pk, "name": "Reporter"})
        self.assertEqual(item["actions"], [])
        self.assertFalse(item["is_overdue"])
        d = self.get(f"/tickets/{t.number}").json()
        self.assertEqual(set(d), TICKET_ITEM_KEYS | DETAIL_EXTRA_KEYS)
        self.assertEqual(d["machine"], {"code": "CNC-01", "name": "CNC", "location": "Line A"})
        self.assertIsNone(d["report"])
        self.assertEqual([e["code"] for e in d["events"]], ["created", "assigned"])
        self.assertEqual(
            set(d["events"][1]),
            {"id", "kind", "code", "params", "actor", "from_status", "to_status", "note", "text", "created_at"},
        )
        self.assertEqual(d["events"][1]["params"], {"assignee": "Tech"})
        self.assertEqual(d["events"][1]["actor"], "Chief")
        self.assertRegex(d["created_at"], r"^\d{4}-\d\d-\d\dT.*(Z|[+-]\d\d:\d\d)$")

    def test_ticket_without_machine(self):
        t = self.ticket(machine=None, location="ห้องน้ำ ชั้น 2")
        self.login(self.boss)
        d = self.get(f"/tickets/{t.number}").json()
        self.assertEqual((d["place"], d["machine_code"], d["machine"], d["location"]), ("ห้องน้ำ ชั้น 2", None, None, "ห้องน้ำ ชั้น 2"))

    def test_report_appears_with_action_taken(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        services.complete(
            t, self.tech, {"cause": "c", "action_taken": "a", "parts_used": "p", "work_minutes": 30}
        )
        self.login(self.boss)
        d = self.get(f"/tickets/{t.number}").json()
        self.assertEqual(d["report"], {"cause": "c", "action_taken": "a", "parts_used": "p", "work_minutes": 30})
        self.assertEqual(d["status"], "done")
        self.assertIsNotNone(d["done_at"])
        self.assertIsNotNone(d["accepted_at"])


class TabsAndFilterTests(ApiCase):
    def setUp(self):
        super().setUp()
        self.other_machine = Machine.objects.create(code="PKG-01", name="Packer")
        self.t_new = self.ticket(title="alpha belt")
        self.t_work = self.ticket(title="beta", priority=Ticket.Priority.HIGH)
        services.perform(self.t_work, self.tech, "accept")
        self.t_done = self.ticket(title="gamma", machine=self.other_machine)
        for step in ("accept", "start"):
            services.perform(self.t_done, self.tech, step)
        services.complete(self.t_done, self.tech, {"action_taken": "x"})
        self.t_closed = self.ticket(title="delta")
        for step in ("accept", "start"):
            services.perform(self.t_closed, self.tech2, step)
        services.complete(self.t_closed, self.tech2, {"action_taken": "x"})
        services.perform(self.t_closed, self.reporter, "verify")
        self.t_overdue = self.ticket(title="epsilon", due_date=timezone.localdate() - timedelta(days=2))
        self.login(self.boss)

    def numbers(self, **params):
        r = self.get("/tickets", **params)
        self.assertEqual(r.status_code, 200, r.content)
        return {i["title"] for i in r.json()["items"]}

    def test_tabs(self):
        self.assertEqual(self.numbers(), {"alpha belt", "beta", "gamma", "epsilon"})  # active is the default
        self.assertEqual(self.numbers(tab="bogus"), self.numbers(tab="active"))
        self.assertEqual(self.numbers(tab="new"), {"alpha belt", "epsilon"})
        self.assertEqual(self.numbers(tab="working"), {"beta"})
        self.assertEqual(self.numbers(tab="done"), {"gamma"})
        self.assertEqual(self.numbers(tab="overdue"), {"epsilon"})
        self.assertEqual(self.numbers(tab="closed"), {"delta"})
        self.assertEqual(self.numbers(tab="open"), {"alpha belt", "beta", "epsilon"})
        self.assertEqual(len(self.numbers(tab="all")), 5)

    def test_order_priority_first_for_open_tabs(self):
        items = self.get("/tickets", tab="active").json()["items"]
        self.assertEqual(items[0]["title"], "beta")  # priority 3 first
        newest_first = self.get("/tickets", tab="all").json()["items"]
        self.assertEqual(newest_first[0]["title"], "epsilon")

    def test_filters(self):
        self.assertEqual(self.numbers(tab="all", q="belt"), {"alpha belt"})
        self.assertEqual(self.numbers(tab="all", q=self.t_done.number), {"gamma"})
        self.assertEqual(self.numbers(tab="all", q="packer"), {"gamma"})  # machine name
        self.assertEqual(self.numbers(tab="all", machine="PKG-01"), {"gamma"})
        self.assertEqual(self.numbers(tab="all", machine="pkg-01"), {"gamma"})
        self.assertEqual(self.numbers(tab="all", assignee=self.tech2.pk), {"delta"})
        self.assertEqual(self.numbers(tab="all", priority=3), {"beta"})
        self.assertEqual(self.numbers(tab="all", mine=1), set())  # boss reported nothing
        self.login(self.reporter)
        self.assertEqual(len(self.numbers(tab="all", mine=1)), 5)

    def test_pagination_envelope(self):
        body = self.get("/tickets", tab="all", size=2, page=2).json()
        self.assertEqual((body["count"], body["page"], body["pages"], len(body["items"])), (5, 2, 3, 2))
        body = self.get("/tickets", tab="all", size=2, page=99).json()
        self.assertEqual(body["page"], 3)

    def test_machine_tickets(self):
        r = self.get("/machines/PKG-01/tickets")
        self.assertEqual([i["title"] for i in r.json()["items"]], ["gamma"])
        self.assertEqual(set(r.json()["items"][0]), TICKET_ITEM_KEYS)
        self.assertEqual(self.get("/machines/CNC-01/tickets").json()["count"], 4)


class CreateTests(ApiCase):
    def test_create_with_photo(self):
        self.login(self.reporter)
        r = self.form(
            "/tickets",
            {"title": "มีเสียงดัง", "description": "d", "machine": "cnc-01", "priority": "3", "due_date": "2031-05-06"},
            files=[photo("a.jpg"), photo("b.jpg")],
        )
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertRegex(d["number"], r"^MR-\d{4}-0001$")
        self.assertEqual((d["status"], d["priority"], d["due_date"], d["machine_code"]), ("new", 3, "2031-05-06", "CNC-01"))
        self.assertEqual([f["kind"] for f in d["files"]], ["before", "before"])
        f = d["files"][0]
        self.assertEqual(set(f), {"id", "name", "size", "kind", "is_image", "url", "uploaded_by", "created_at"})
        self.assertEqual((f["url"], f["is_image"], f["uploaded_by"]), (f"/api/files/{f['id']}", True, "Reporter"))
        self.assertEqual(self.client.get(f["url"]).status_code, 200)
        self.assertEqual(d["events"][0]["code"], "created")
        self.assertIn("accept", self.actions(self.tech, Ticket.objects.get()))

    def test_create_without_optional_fields_and_blank_due_date(self):
        self.login(self.reporter)
        r = self.form("/tickets", {"title": "x", "location": "หน้าโรงงาน", "due_date": "", "machine": ""})
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["priority"], d["due_date"], d["machine"]), (2, None, None))

    def test_place_required(self):
        self.login(self.reporter)
        r = self.form("/tickets", {"title": "x"})
        self.assertEqual(r.status_code, 400)
        body = r.json()
        self.assertEqual(body["code"], "place_required")
        self.assertEqual(body["errors"][0]["field"], "location")
        self.assertFalse(Ticket.objects.exists())

    def test_unknown_machine_and_bad_values(self):
        self.login(self.reporter)
        self.assertEqual(self.form("/tickets", {"title": "x", "machine": "NOPE"}).json()["code"], "machine_not_found")
        self.assertEqual(self.form("/tickets", {"title": "", "location": "x"}).json()["code"], "required")
        self.assertEqual(self.form("/tickets", {"title": "x", "location": "x", "priority": "9"}).json()["code"], "invalid_choice")
        r = self.form("/tickets", {"title": "x", "location": "x", "due_date": "not-a-date"})
        self.assertEqual((r.status_code, r.json()["code"]), (422, "invalid_input"))

    def test_bad_file_types_and_sizes(self):
        self.login(self.reporter)
        bad = SimpleUploadedFile("run.exe", b"MZ")
        r = self.form("/tickets", {"title": "x", "location": "y"}, files=[bad])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invalid_file_type")
        self.assertEqual(r.json()["errors"][0]["field"], "files")
        self.assertFalse(Ticket.objects.exists())  # nothing half-created
        with override_settings(WORKHUB_MAX_UPLOAD_MB=1):
            big = SimpleUploadedFile("big.pdf", b"0" * (1024 * 1024 + 1))
            r = self.form("/tickets", {"title": "x", "location": "y"}, files=[big])
        self.assertEqual(r.json()["code"], "file_too_large")

    def test_big_photo_is_shrunk(self):
        self.login(self.reporter)
        r = self.form("/tickets", {"title": "x", "location": "y"}, files=[photo("big.jpg", (3200, 2400))])
        f = r.json()["files"][0]
        resp = self.client.get(f["url"])
        img = Image.open(io.BytesIO(b"".join(resp.streaming_content)))
        self.assertEqual(max(img.size), 1600)
        self.assertEqual(f["name"], "big.jpg")


class EditTests(ApiCase):
    def test_patch(self):
        t = self.ticket()
        self.login(self.reporter)
        r = self.patch(f"/tickets/{t.number}", {"title": "ใหม่", "priority": 4, "machine": None, "location": "ลาน", "due_date": "2031-01-01"})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["title"], d["priority"], d["machine"], d["location"], d["due_date"]), ("ใหม่", 4, None, "ลาน", "2031-01-01"))
        self.assertEqual(d["events"][-1]["code"], "edited")
        self.assertEqual(set(d["events"][-1]["params"]["fields"]), {"title", "priority", "machine", "location", "due_date"})
        r = self.patch(f"/tickets/{t.number}", {"due_date": None, "machine": "cnc-01"})
        self.assertEqual((r.json()["due_date"], r.json()["machine_code"]), (None, "CNC-01"))

    def test_patch_only_given_keys(self):
        t = self.ticket(description="keep")
        self.login(self.reporter)
        d = self.patch(f"/tickets/{t.number}", {"title": "only"}).json()
        self.assertEqual((d["title"], d["description"], d["machine_code"]), ("only", "keep", "CNC-01"))

    def test_patch_errors(self):
        t = self.ticket()
        self.login(self.reporter)
        self.assertEqual(self.patch(f"/tickets/{t.number}", {"machine": None}).json()["code"], "place_required")
        self.assertEqual(self.patch(f"/tickets/{t.number}", {"machine": "NOPE"}).json()["code"], "machine_not_found")
        self.assertEqual(self.patch(f"/tickets/{t.number}", {"title": " "}).json()["code"], "required")

    def test_patch_permissions_and_state(self):
        t = self.ticket()
        self.login(self.other)
        self.assertEqual(self.patch(f"/tickets/{t.number}", {"title": "x"}).status_code, 403)
        services.perform(t, self.tech, "accept")
        self.login(self.reporter)
        r = self.patch(f"/tickets/{t.number}", {"title": "x"})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))
        self.login(self.chief)
        self.assertEqual(self.patch(f"/tickets/{t.number}", {"title": "x"}).status_code, 200)


class CompleteValidationTests(ApiCase):
    def test_work_minutes_must_be_a_sane_number(self):
        t = services.perform(self.ticket(), self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        self.login(self.tech)
        for bad in ("-5", "10081", "99999999999999"):
            r = self.form(f"/tickets/{t.number}/complete", {"action_taken": "x", "work_minutes": bad})
            self.assertEqual(r.status_code, 422, (bad, r.content))
            self.assertTrue(r.json()["errors"][0]["field"].endswith("work_minutes"))
        r = self.form(f"/tickets/{t.number}/complete", {"action_taken": "x", "work_minutes": "10080"})
        self.assertEqual(r.status_code, 200, r.content)


class FullFlowTests(ApiCase):
    def test_whole_life_of_a_ticket_over_http(self):
        # reporter creates with a photo
        self.login(self.reporter)
        d = self.form("/tickets", {"title": "สายพานไม่หมุน", "machine": "CNC-01", "priority": "3"}, files=[photo()]).json()
        no = d["number"]
        self.assertEqual(d["actions"], ["cancel", "edit", "comment", "upload"])

        def act(user, action, note=None):
            self.login(user)
            body = {"note": note} if note is not None else None
            return self.post(f"/tickets/{no}/actions/{action}", body)

        r = act(self.tech, "accept")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["assignee"]["name"]), ("accepted", "Tech"))
        self.assertEqual(r.json()["actions"], ["start", "comment", "upload"])
        r = act(self.tech, "start")
        self.assertEqual(r.json()["status"], "in_progress")
        self.assertEqual(act(self.tech, "wait_parts").json()["code"], "note_required")
        r = act(self.tech, "wait_parts", "รอลูกปืน")
        self.assertEqual(r.json()["status"], "waiting_parts")
        self.assertEqual(r.json()["events"][-1]["note"], "รอลูกปืน")
        self.assertEqual(act(self.tech, "start").json()["status"], "in_progress")

        # complete: missing action_taken, then with an "after" photo
        self.login(self.tech)
        r = self.form(f"/tickets/{no}/complete", {"cause": "ลูกปืน", "action_taken": ""})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "action_taken_required"))
        r = self.form(
            f"/tickets/{no}/complete",
            {"cause": "ลูกปืนแตก", "action_taken": "เปลี่ยนลูกปืน", "parts_used": "6205", "work_minutes": "45", "note": "เรียบร้อย"},
            files=[photo("after.jpg")],
        )
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["status"], "done")
        self.assertEqual(d["report"], {"cause": "ลูกปืนแตก", "action_taken": "เปลี่ยนลูกปืน", "parts_used": "6205", "work_minutes": 45})
        self.assertEqual([f["kind"] for f in d["files"]], ["before", "after"])
        self.assertEqual(d["events"][-1]["note"], "เรียบร้อย")

        # reporter rejects, tech completes again, reporter verifies
        r = act(self.reporter, "reject", "ยังไม่หาย")
        self.assertEqual((r.json()["status"], r.json()["reopen_count"]), ("in_progress", 1))
        self.login(self.tech)
        r = self.form(f"/tickets/{no}/complete", {"action_taken": "ปรับตั้งเพิ่ม", "work_minutes": ""})
        self.assertEqual(r.json()["status"], "done")
        self.assertIsNone(r.json()["report"]["work_minutes"])
        r = act(self.reporter, "verify")
        d = r.json()
        self.assertEqual((d["status"], d["is_active"], d["actions"]), ("closed", False, ["comment", "upload"]))
        self.assertIsNotNone(d["closed_at"])
        self.assertEqual(
            [e["code"] for e in d["events"] if e["kind"] == "status"],
            ["accept", "start", "wait_parts", "start", "complete", "reject", "complete", "verify"],
        )
        # audit trail exists for each step
        self.assertTrue(AuditLog.objects.filter(action="ticket_verify").exists())

    def test_action_without_body_and_unknown_action(self):
        t = self.ticket()
        self.login(self.tech)
        self.assertEqual(self.client.post(API + f"/tickets/{t.number}/actions/accept", "", content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf()).status_code, 200)
        r = self.post(f"/tickets/{t.number}/actions/explode")
        self.assertEqual((r.status_code, r.json()["code"]), (404, "not_found"))

    def test_complete_through_actions_endpoint_is_refused(self):
        t = self.ticket()
        self.login(self.tech)
        r = self.post(f"/tickets/{t.number}/actions/complete")
        self.assertEqual((r.status_code, r.json()["code"]), (400, "use_complete_endpoint"))

    def test_stale_double_accept_is_409(self):
        t = self.ticket()
        self.login(self.tech)
        self.assertEqual(self.post(f"/tickets/{t.number}/actions/accept").status_code, 200)
        self.login(self.tech2)
        r = self.post(f"/tickets/{t.number}/actions/accept")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))
        self.assertEqual(Ticket.objects.get().assignee, self.tech)

    def test_wrong_role_is_403_not_409(self):
        t = self.ticket()
        self.login(self.other)
        self.assertEqual(self.post(f"/tickets/{t.number}/actions/accept").status_code, 403)
        self.login(self.reporter)
        self.assertEqual(self.post(f"/tickets/{t.number}/actions/verify").status_code, 409)  # reporter, wrong status

    def test_reject_note_required_error_shape(self):
        t = self.ticket()
        for step in ("accept", "start"):
            services.perform(t, self.tech, step)
        services.complete(t, self.tech, {"action_taken": "x"})
        self.login(self.reporter)
        r = self.post(f"/tickets/{t.number}/actions/reject", {"note": "  "})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "note_required")
        self.assertEqual(r.json()["errors"], [{"field": "note", "code": "note_required", "message": r.json()["message"]}])


class ActionsFieldTests(ApiCase):
    """`actions` is everything the UI needs to decide what to show."""

    def test_new_ticket(self):
        t = self.ticket()
        self.assertEqual(self.actions(self.reporter, t), ["cancel", "edit", "comment", "upload"])
        self.assertEqual(self.actions(self.other, t), ["comment"])
        self.assertEqual(self.actions(self.tech, t), ["accept", "comment", "upload"])
        self.assertEqual(self.actions(self.chief, t), ["accept", "cancel", "edit", "assign", "comment", "upload"])
        self.assertEqual(self.actions(self.boss, t), [])

    def test_assigned_but_not_accepted(self):
        t = self.ticket()
        services.assign(t, self.chief, self.tech)
        self.assertEqual(self.actions(self.tech, t), ["accept", "comment", "upload"])
        self.assertEqual(self.actions(self.tech2, t), ["comment", "upload"])  # technician but not the assignee
        self.assertEqual(self.actions(self.chief, t), ["cancel", "edit", "assign", "comment", "upload"])

    def test_in_progress(self):
        t = self.ticket()
        for step in ("accept", "start"):
            services.perform(t, self.tech, step)
        self.assertEqual(self.actions(self.tech, t), ["wait_parts", "complete", "comment", "upload"])
        self.assertEqual(self.actions(self.reporter, t), ["comment", "upload"])
        self.assertEqual(self.actions(self.chief, t), ["wait_parts", "complete", "edit", "assign", "comment", "upload"])
        self.assertEqual(self.actions(self.tech2, t), ["comment", "upload"])

    def test_waiting_parts(self):
        t = self.ticket()
        for step in ("accept", "start"):
            services.perform(t, self.tech, step)
        services.perform(t, self.tech, "wait_parts", note="x")
        self.assertEqual(self.actions(self.tech, t), ["start", "comment", "upload"])

    def test_done_waits_for_reporter(self):
        t = self.ticket()
        for step in ("accept", "start"):
            services.perform(t, self.tech, step)
        services.complete(t, self.tech, {"action_taken": "x"})
        self.assertEqual(self.actions(self.reporter, t), ["verify", "reject", "comment", "upload"])
        self.assertEqual(self.actions(self.tech, t), ["comment", "upload"])
        self.assertEqual(self.actions(self.other, t), ["comment"])
        self.assertEqual(self.actions(self.chief, t), ["verify", "reject", "edit", "comment", "upload"])

    def test_closed_and_cancelled(self):
        t = self.ticket()
        services.perform(t, self.reporter, "cancel", note="x")
        self.assertEqual(self.actions(self.reporter, t), ["comment", "upload"])
        self.assertEqual(self.actions(self.chief, t), ["comment", "upload"])


class AssignAndPeopleTests(ApiCase):
    def test_people_lists_technicians_first_level(self):
        self.login(self.boss)
        r = self.get("/people")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(),
            [{"id": self.tech.pk, "name": "Tech", "is_technician": True}, {"id": self.tech2.pk, "name": "Tech2", "is_technician": True}],
        )

    def test_assign_and_unassign(self):
        t = self.ticket()
        self.login(self.chief)
        r = self.post(f"/tickets/{t.number}/assign", {"assignee_id": self.tech.pk})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["assignee"], {"id": self.tech.pk, "name": "Tech"})
        self.assertEqual(d["events"][-1]["code"], "assigned")
        self.assertEqual(d["events"][-1]["params"], {"assignee": "Tech"})
        self.assertTrue(Notification.objects.filter(recipient=self.tech, code="maintenance.assigned").exists())
        d = self.post(f"/tickets/{t.number}/assign", {"assignee_id": None}).json()
        self.assertIsNone(d["assignee"])
        self.assertEqual(d["events"][-1]["code"], "unassigned")

    def test_assign_errors(self):
        t = self.ticket()
        self.login(self.chief)
        r = self.post(f"/tickets/{t.number}/assign", {"assignee_id": self.nobody.pk})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "assignee_not_allowed"))
        self.assertEqual(r.json()["errors"][0]["field"], "assignee_id")
        self.assertEqual(self.post(f"/tickets/{t.number}/assign", {"assignee_id": 99999}).json()["code"], "assignee_not_found")
        self.assertEqual(self.post(f"/tickets/{t.number}/assign", {}).status_code, 200)  # no assignee = unassign
        for step in ("accept",):
            services.perform(t, self.tech, step)
        services.perform(t, self.tech, "start")
        services.complete(t, self.tech, {"action_taken": "x"})
        r = self.post(f"/tickets/{t.number}/assign", {"assignee_id": self.tech2.pk})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))


class CommentTests(ApiCase):
    def test_comment_text_and_file(self):
        t = self.ticket()
        services.perform(t, self.tech, "accept")
        Notification.objects.all().delete()
        self.login(self.reporter)
        r = self.form(f"/tickets/{t.number}/comments", {"text": "ดูรูปครับ"}, files=[photo("c.jpg")])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        e = d["events"][-1]
        self.assertEqual((e["kind"], e["code"], e["params"], e["note"]), ("comment", "comment", {"files": 1}, "ดูรูปครับ"))
        self.assertEqual(d["files"][-1]["kind"], "comment")
        n = Notification.objects.get(recipient=self.tech)
        self.assertEqual((n.code, n.params["actor"]), ("maintenance.comment", "Reporter"))

    def test_empty_comment(self):
        t = self.ticket()
        self.login(self.reporter)
        r = self.form(f"/tickets/{t.number}/comments", {"text": "  "})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "comment_empty"))
        self.assertEqual(r.json()["errors"][0]["field"], "text")

    def test_stranger_may_comment_but_not_upload(self):
        t = self.ticket()
        self.login(self.other)
        self.assertEqual(self.form(f"/tickets/{t.number}/comments", {"text": "hi"}).status_code, 200)
        r = self.form(f"/tickets/{t.number}/comments", {"text": "hi"}, files=[photo()])
        self.assertEqual(r.status_code, 403)

    def test_view_level_cannot_comment(self):
        t = self.ticket()
        self.login(self.boss)
        self.assertEqual(self.form(f"/tickets/{t.number}/comments", {"text": "hi"}).status_code, 403)


class MachineApiTests(ApiCase):
    def test_list_and_filters(self):
        Machine.objects.create(code="OLD-01", name="Old one", is_active=False)
        Machine.objects.create(code="PKG-01", name="Packer", location="Pack")
        t = self.ticket()
        self.login(self.boss)
        body = self.get("/machines").json()
        self.assertEqual([m["code"] for m in body["items"]], ["CNC-01", "PKG-01"])
        self.assertEqual(set(body["items"][0]), {"code", "name", "location", "is_active", "open_count"})
        self.assertEqual((body["items"][0]["open_count"], body["items"][1]["open_count"]), (1, 0))
        self.assertEqual({"count", "page", "pages"} <= set(body), True)
        self.assertEqual(self.get("/machines", inactive=1).json()["count"], 3)
        self.assertEqual([m["code"] for m in self.get("/machines", q="pack").json()["items"]], ["PKG-01"])
        self.assertEqual(t.machine.code, "CNC-01")

    def test_detail_shape_and_actions(self):
        t = self.ticket()
        services.perform(t, self.tech, "accept")
        self.login(self.boss)
        d = self.get("/machines/cnc-01").json()
        self.assertEqual(set(d), {"code", "name", "location", "note", "is_active", "report_url", "stats", "actions"})
        self.assertEqual(d["report_url"], "http://testserver/maintenance/new.html?machine=CNC-01")
        self.assertEqual(d["stats"], {"total": 1, "last_90": 1, "active": 1, "minutes_year": 0})
        self.assertEqual(d["actions"], [])
        self.login(self.reporter)
        self.assertEqual(self.get("/machines/CNC-01").json()["actions"], ["report"])
        self.login(self.chief)
        self.assertEqual(self.get("/machines/CNC-01").json()["actions"], ["edit", "report"])
        Machine.objects.filter(code="CNC-01").update(is_active=False)
        self.assertEqual(self.get("/machines/CNC-01").json()["actions"], ["edit"])

    def test_stats_minutes(self):
        t = self.ticket()
        for step in ("accept", "start"):
            services.perform(t, self.tech, step)
        services.complete(t, self.tech, {"action_taken": "x", "work_minutes": 75})
        self.login(self.boss)
        self.assertEqual(self.get("/machines/CNC-01").json()["stats"]["minutes_year"], 75)

    def test_create_and_patch(self):
        self.login(self.chief)
        r = self.post("/machines", {"code": " pk-02 ", "name": "แพ็ค", "location": "A", "note": "n"})
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["code"], d["name"], d["is_active"], d["note"]), ("PK-02", "แพ็ค", True, "n"))
        r = self.patch("/machines/pk-02", {"name": "ใหม่", "is_active": False})
        self.assertEqual((r.status_code, r.json()["name"], r.json()["is_active"], r.json()["location"]), (200, "ใหม่", False, "A"))

    def test_create_errors(self):
        self.login(self.chief)
        r = self.post("/machines", {"code": "bad code!", "name": "x"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "invalid_code"))
        self.assertEqual(r.json()["errors"][0]["field"], "code")
        r = self.post("/machines", {"code": "cnc-01", "name": "x"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "code_taken"))
        r = self.post("/machines", {"name": "x"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "invalid_code"))
        r = self.post("/machines", {"code": "OK-1"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "required"))
        self.assertEqual(r.json()["errors"][0]["field"], "name")
        r = self.post("/machines", {"code": 5, "name": "x"})
        self.assertEqual(r.status_code, 422)

    def test_qr_svg(self):
        self.login(self.boss)
        r = self.client.get(API + "/machines/CNC-01/qr.svg")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/svg+xml")
        body = r.content.decode()
        self.assertTrue(body.startswith("<svg"))
        self.assertIn("xmlns", body)
        self.assertNotIn("<?xml", body)


class DashboardAndBoardTests(ApiCase):
    def test_dashboard_shape_and_numbers(self):
        a = self.ticket(due_date=timezone.localdate() - timedelta(days=1))
        services.assign(a, self.chief, self.tech)
        b = self.ticket()
        for step in ("accept", "start"):
            services.perform(b, self.tech2, step)
        services.complete(b, self.tech2, {"action_taken": "x"})
        self.ticket(machine=None, location="x")
        self.login(self.boss)
        d = self.get("/dashboard").json()
        self.assertEqual(set(d), {"kpi", "workload", "top_machines"})
        self.assertEqual(
            set(d["kpi"]),
            {"today", "open", "unassigned", "waiting_verify", "overdue", "closed_today", "oldest_days", "avg_repair_hours"},
        )
        k = d["kpi"]
        self.assertEqual((k["today"], k["open"], k["unassigned"], k["waiting_verify"], k["overdue"], k["closed_today"]), (3, 2, 1, 1, 1, 0))
        self.assertEqual(k["oldest_days"], 0)
        self.assertIsInstance(k["avg_repair_hours"], float)
        self.assertEqual(d["workload"], [{"user_id": self.tech.pk, "name": "Tech", "open": 1}])
        self.assertEqual(d["top_machines"], [{"code": "CNC-01", "name": "CNC", "count": 2}])

    def test_empty_dashboard(self):
        self.login(self.boss)
        d = self.get("/dashboard").json()
        self.assertEqual((d["kpi"]["oldest_days"], d["kpi"]["avg_repair_hours"], d["workload"], d["top_machines"]), (None, None, [], []))

    def test_dashboard_is_cached_and_writes_clear_it(self):
        self.login(self.boss)
        self.assertEqual(self.get("/dashboard").json()["kpi"]["open"], 0)
        Ticket.objects.create(number="MR-X", title="direct", reporter=self.reporter, location="x")  # bypasses services
        self.assertEqual(self.get("/dashboard").json()["kpi"]["open"], 0)  # still cached
        self.ticket()  # a real write forgets it
        self.assertEqual(self.get("/dashboard").json()["kpi"]["open"], 2)

    def test_board(self):
        new = self.ticket(title="n", priority=Ticket.Priority.URGENT)
        work = self.ticket(title="w")
        services.perform(work, self.tech, "accept")
        done = self.ticket(title="d")
        for step in ("accept", "start"):
            services.perform(done, self.tech, step)
        services.complete(done, self.tech, {"action_taken": "x"})
        closed = self.ticket(title="c")
        services.perform(closed, self.reporter, "cancel", note="x")
        self.login(self.tech)
        d = self.get("/board").json()
        self.assertEqual(set(d), {"kpi", "columns", "generated_at"})
        self.assertEqual(set(d["columns"]), {"new", "working", "done"})
        self.assertEqual([t["title"] for t in d["columns"]["new"]], ["n"])
        self.assertEqual([t["title"] for t in d["columns"]["working"]], ["w"])
        self.assertEqual([t["title"] for t in d["columns"]["done"]], ["d"])
        self.assertEqual(set(d["columns"]["new"][0]), TICKET_ITEM_KEYS)
        self.assertEqual(d["kpi"]["open"], 2)
        self.assertEqual(new.status, S.NEW)

    def test_board_actions_are_per_user_even_when_cached(self):
        t = self.ticket()
        self.login(self.tech)
        self.assertIn("accept", self.get("/board").json()["columns"]["new"][0]["actions"])
        self.login(self.boss)
        self.assertEqual(self.get("/board").json()["columns"]["new"][0]["actions"], [])
        self.login(self.reporter)
        self.assertIn("cancel", self.get("/board").json()["columns"]["new"][0]["actions"])
        services.perform(t, self.tech, "accept")
        self.assertEqual(len(self.get("/board").json()["columns"]["working"]), 1)  # write cleared the cache


class IntegrationWithCoreTests(ApiCase):
    def test_me_work_urls_point_to_frontend(self):
        t = self.ticket()
        services.perform(t, self.tech, "accept")
        self.login(self.tech)
        sections = self.client.get("/api/me/work").json()
        item = next(s for s in sections if s["key"] == "assigned_to_me")["items"][0]
        self.assertEqual(item["url"], f"/maintenance/ticket.html?no={t.number}")
        self.assertEqual(item["number"], t.number)

    def test_notification_url_points_to_frontend(self):
        t = self.ticket()
        self.login(self.tech)
        n = self.client.get("/api/notifications").json()["items"][0]
        self.assertEqual(n["url"], f"/maintenance/ticket.html?no={t.number}")
        self.assertEqual((n["code"], n["params"]["number"]), ("maintenance.new", t.number))

    def test_module_path_in_me(self):
        self.login(self.boss)
        mods = {m["key"]: m for m in self.client.get("/api/me").json()["modules"]}
        self.assertEqual(mods["maintenance"]["path"], "/maintenance/")
        self.assertNotIn("documents", mods)  # a ready module is hidden from people without access

    def test_old_qr_redirect(self):
        r = Client().get("/maintenance/new/?machine=CNC-01")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r["Location"], "/maintenance/new.html?machine=CNC-01")

    def test_classic_pages_are_gone(self):
        self.assertEqual(Client().get("/classic/maintenance/").status_code, 404)
