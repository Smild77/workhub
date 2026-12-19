import json
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from core.models import Notification
from reviews import services
from reviews.models import ReviewDelegate, ReviewRequest

from .base import PASSWORD, Base, pdf

S = ReviewRequest.Status
API = "/api/reviews"

ITEM_KEYS = {
    "number", "title", "status", "submitter", "route", "current_step", "waiting_on", "waiting_since", "due_date",
    "is_overdue", "version", "created_at", "updated_at", "my_turn", "actions",
}
DETAIL_EXTRA_KEYS = {
    "description", "finished_at", "source", "steps", "versions", "comment_files", "events", "turn_options",
}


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

    def detail(self, user, review):
        self.login(user)
        r = self.get(f"/requests/{review.number}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def assert_error(self, r, status, code, field=None):
        self.assertEqual(r.status_code, status, r.content)
        body = r.json()
        self.assertEqual(body["code"], code, body)
        if field:
            self.assertEqual(body["errors"][0]["field"], field, body)


class AccessTests(ApiBase):
    """Anonymous 401, too little level 403, enough level 200/201 - for every endpoint."""

    def endpoints(self, review):
        n = review.number
        a = review.steps.get(order=1).assignments.get().pk
        # (method, path, needed level, body)
        return [
            ("get", "/dashboard", "view", None),
            ("get", "/requests", "view", None),
            ("post", "/requests", "use", {}),
            ("get", f"/requests/{n}", "view", None),
            ("post", f"/requests/{n}/decide", "view", {"decision": "approve", "version": 1}),
            ("post", f"/requests/{n}/resubmit", "use", {"version": 1}),
            ("post", f"/requests/{n}/cancel", "use", {}),
            ("post", f"/requests/{n}/comments", "view", {}),
            ("post", f"/requests/{n}/assignments/{a}/replace", "manage", {"user_id": self.other.pk}),
            ("get", "/routes", "view", None),
            ("post", "/routes", "manage", {}),
            ("get", f"/routes/{self.route.pk}", "view", None),
            ("patch", f"/routes/{self.route.pk}", "manage", {}),
            ("get", "/people", "view", None),
            ("get", "/groups", "use", None),
            ("get", "/delegations", "view", None),
            ("post", "/delegations", "view", {"delegate_id": self.other.pk, "start_date": "2030-01-01", "end_date": "2030-01-02"}),
            ("post", "/delegations/1/cancel", "view", {}),
        ]

    def call(self, method, path, body):
        if method == "get":
            return self.get(path)
        if method == "patch":
            return self.patch(path, body)
        if path.endswith(("/resubmit", "/comments")) or path == "/requests":
            return self.form(path, body)  # multipart endpoints
        return self.post(path, body)

    def test_anonymous_gets_401(self):
        review = self.submit()
        for method, path, _, body in self.endpoints(review):
            r = self.call(method, path, body)
            self.assertEqual(r.status_code, 401, (method, path))
            self.assertEqual(r.json()["code"], "not_authenticated")

    def test_no_access_at_all_gets_403(self):
        review = self.submit()
        self.login(self.nobody)
        for method, path, _, body in self.endpoints(review):
            r = self.call(method, path, body)
            self.assertEqual(r.status_code, 403, (method, path))
            self.assertEqual(r.json()["code"], "forbidden")

    def test_view_level_is_not_enough_for_use_and_manage_endpoints(self):
        review = self.submit()
        self.login(self.mgr)  # VIEW
        for method, path, level, body in self.endpoints(review):
            r = self.call(method, path, body)
            if level in ("use", "manage"):
                self.assertEqual(r.status_code, 403, (method, path))
            elif not path.endswith("/decide"):  # (mgr is not up yet: the service says 403, not the level)
                self.assertNotEqual(r.status_code, 403, (method, path, r.content))

    def test_use_level_is_not_enough_for_manage_endpoints(self):
        review = self.submit()
        self.login(self.submitter)  # USE
        for method, path, level, body in self.endpoints(review):
            r = self.call(method, path, body)
            if level == "manage":
                self.assertEqual(r.status_code, 403, (method, path))

    def test_allowed_gets_200_or_201(self):
        review = self.submit()
        self.login(self.manager)
        route_id = self.route.pk
        steps = json.dumps([{"name": "A", "reviewer_ids": [self.sup.pk]}])
        ok = [
            (self.get("/dashboard"), 200),
            (self.get("/requests", box="all"), 200),
            (self.form("/requests", {"title": "ใหม่", "steps": steps}), 201),
            (self.get(f"/requests/{review.number}"), 200),
            (self.form(f"/requests/{review.number}/comments", {"text": "ดูแล้ว"}), 200),
            (self.get("/routes"), 200),
            (self.post("/routes", {"name": "ใหม่", "steps": [{"name": "A", "reviewer_ids": [self.sup.pk]}]}), 201),
            (self.get(f"/routes/{route_id}"), 200),
            (self.patch(f"/routes/{route_id}", {"description": "x"}), 200),
            (self.get("/people"), 200),
            (self.get("/groups"), 200),
            (self.get("/delegations"), 200),
        ]
        for r, status in ok:
            self.assertEqual(r.status_code, status, r.content)


class CreateTests(ApiBase):
    def test_create_from_route_with_files(self):
        self.login(self.submitter)
        r = self.form(
            "/requests",
            {"title": "ขอซื้อลูกปืน", "description": "20 ตัว", "due_date": "2030-01-31", "route_id": self.route.pk},
            files=[pdf("a.pdf"), pdf("b.pdf")],
        )
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(set(d), ITEM_KEYS | DETAIL_EXTRA_KEYS)
        self.assertRegex(d["number"], r"^RV-\d{4}-0001$")
        self.assertEqual((d["status"], d["version"], d["due_date"], d["description"]), ("in_review", 1, "2030-01-31", "20 ตัว"))
        self.assertEqual(d["route"], {"id": self.route.pk, "name": "ซื้อ"})
        self.assertEqual(d["current_step"], {"order": 1, "name": "หัวหน้างาน"})
        self.assertEqual(d["waiting_on"], ["Sup"])
        self.assertEqual(d["actions"], ["cancel", "comment"])
        self.assertEqual([len(v["files"]) for v in d["versions"]], [2])
        self.assertEqual(d["versions"][0]["files"][0]["url"].startswith("/api/files/"), True)
        self.assertEqual(set(d["versions"][0]["files"][0]), {"id", "name", "size", "kind", "is_image", "url", "uploaded_by", "created_at"})
        self.assertEqual([s["status"] for s in d["steps"]], ["active", "waiting", "waiting"])
        self.assertEqual(d["steps"][0]["assignments"][0]["decision"], "pending")

    def test_create_with_custom_steps(self):
        self.login(self.submitter)
        steps = [{"name": "ตรวจ", "rule": "any", "reviewer_ids": [self.sup.pk, self.acc1.pk]}]
        r = self.form("/requests", {"title": "เอกสาร", "steps": json.dumps(steps)})
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertIsNone(d["route"])
        self.assertEqual(sorted(d["waiting_on"]), ["Acc1", "Sup"])

    def test_errors(self):
        self.login(self.submitter)
        self.assert_error(self.form("/requests", {"title": "x"}), 400, "route_or_steps_required", "route")
        self.assert_error(self.form("/requests", {"title": "", "route_id": self.route.pk}), 400, "required", "title")
        self.assert_error(self.form("/requests", {"title": "x", "steps": "not json"}), 400, "invalid_steps", "steps")
        self.assert_error(self.form("/requests", {"title": "x", "route_id": 9999}), 400, "route_not_found", "route_id")
        self.assert_error(
            self.form("/requests", {"title": "x", "steps": json.dumps([{"name": "A", "reviewer_ids": [self.submitter.pk]}])}),
            400, "cannot_review_own", "steps",
        )
        bad = pdf("virus.html")
        self.assert_error(self.form("/requests", {"title": "x", "route_id": self.route.pk}, files=[bad]), 400, "invalid_file_type", "files")
        self.assertEqual(ReviewRequest.objects.count(), 0)

    def test_blank_form_values_mean_not_given(self):
        self.login(self.submitter)
        r = self.form("/requests", {"title": "x", "route_id": self.route.pk, "due_date": "", "steps": ""})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["due_date"])

    def test_viewer_cannot_create(self):
        self.login(self.mgr)
        self.assertEqual(self.form("/requests", {"title": "x", "route_id": self.route.pk}).status_code, 403)

    def test_source_cannot_be_set_through_the_api(self):
        self.login(self.submitter)
        r = self.form("/requests", {"title": "x", "route_id": self.route.pk, "source_module": "documents"})
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.json()["source"])


class DetailAndVisibilityTests(ApiBase):
    def test_detail_shape_and_content(self):
        review = self.submit(files=[pdf("v1.pdf")], description="รายละเอียด")
        self.decide(self.sup, review, "changes", comment="แก้ราคา")
        services.resubmit(self.submitter, review, note="แก้แล้ว", files=[pdf("v2.pdf")], version=1)
        services.comment(self.sup, review, text="โอเค", files=[pdf("c.pdf")])
        d = self.detail(self.submitter, review)
        self.assertEqual(set(d), ITEM_KEYS | DETAIL_EXTRA_KEYS)
        self.assertEqual([v["version"] for v in d["versions"]], [2, 1])  # newest first
        self.assertEqual([[f["name"] for f in v["files"]] for v in d["versions"]], [["v2.pdf"], ["v1.pdf"]])
        self.assertEqual(d["versions"][0]["note"], "แก้แล้ว")
        self.assertEqual([f["name"] for f in d["comment_files"]], ["c.pdf"])
        self.assertEqual(
            [e["code"] for e in d["events"]],
            ["submitted", "step_started", "changes", "resubmitted", "comment"],
        )
        ev = d["events"][2]
        self.assertEqual((ev["kind"], ev["actor"], ev["note"], ev["version"]), ("decision", "Sup", "แก้ราคา", 1))
        self.assertEqual(set(ev), {"id", "kind", "code", "params", "actor", "note", "version", "created_at"})
        step = d["steps"][0]
        self.assertEqual(set(step), {"order", "name", "rule", "status", "started_at", "finished_at", "assignments"})
        a = step["assignments"][0]
        self.assertEqual(set(a), {"id", "reviewer", "decision", "decided_by", "decided_at", "version_seen", "comment"})
        self.assertEqual((a["decision"], a["reviewer"]["name"], a["decided_by"], a["version_seen"]), ("pending", "Sup", None, None))
        self.assertEqual(d["waiting_on"], ["Sup"])
        self.assertIsNotNone(d["waiting_since"])
        self.assertEqual(d["turn_options"], [])  # submitter

    def test_turn_options_and_actions_for_the_reviewer(self):
        review = self.submit()
        d = self.detail(self.sup, review)
        a = review.steps.get(order=1).assignments.get()
        self.assertEqual(d["turn_options"], [{"assignment_id": a.pk, "on_behalf_of": None}])
        self.assertEqual((d["actions"], d["my_turn"]), (["decide", "comment"], True))

    def test_not_involved_gets_404_and_unknown_number_looks_the_same(self):
        review = self.submit()
        for u in (self.other, self.submitter2):
            self.login(u)
            r = self.get(f"/requests/{review.number}")
            self.assert_error(r, 404, "not_found")
        self.assert_error(self.get("/requests/RV-0000-9999"), 404, "not_found")
        for u in (self.submitter, self.sup, self.acc1, self.mgr, self.manager):
            self.login(u)
            self.assertEqual(self.get(f"/requests/{review.number}").status_code, 200, u.username)

    def test_writes_on_a_request_you_cannot_see_are_404_too(self):
        review = self.submit()
        self.login(self.other)
        for path, body in (("decide", {"decision": "approve", "version": 1}), ("cancel", {})):
            self.assert_error(self.post(f"/requests/{review.number}/{path}", body), 404, "not_found")
        self.assert_error(self.form(f"/requests/{review.number}/comments", {"text": "x"}), 404, "not_found")
        self.assertEqual(self.reload(review).status, S.IN_REVIEW)

    def test_delegate_sees_it_only_while_effective(self):
        review = self.submit()
        self.delegate(self.sup, self.other, start=1, end=3)
        self.login(self.other)
        self.assertEqual(self.get(f"/requests/{review.number}").status_code, 404)
        ReviewDelegate.objects.update(start_date=timezone.localdate())
        self.assertEqual(self.get(f"/requests/{review.number}").status_code, 200)
        d = self.get(f"/requests/{review.number}").json()
        self.assertEqual(d["turn_options"][0]["on_behalf_of"], {"id": self.sup.pk, "name": "Sup"})


class ListTests(ApiBase):
    def setUp(self):
        super().setUp()
        self.r1 = self.submit(title="ลูกปืน")                           # waits for sup
        self.r2 = self.submit(user=self.submitter2, title="น้ำมัน")     # waits for sup
        self.decide(self.sup, self.r2)                                  # r2 now waits for accounting
        self.r3 = self.submit(user=self.submitter2, title="ยางรถ")
        ReviewRequest.objects.filter(pk=self.r3.pk).update(due_date=timezone.localdate() - timedelta(days=1))

    def numbers(self, user, **params):
        self.login(user)
        r = self.get("/requests", **params)
        self.assertEqual(r.status_code, 200, r.content)
        return [i["number"] for i in r.json()["items"]]

    def test_to_me_is_the_default_and_oldest_first(self):
        self.assertEqual(self.numbers(self.sup), [self.r1.number, self.r3.number])
        self.assertEqual(self.numbers(self.acc1), [self.r2.number])
        self.assertEqual(self.numbers(self.submitter), [])
        self.assertEqual(self.numbers(self.mgr), [])

    def test_to_me_includes_delegated_work(self):
        self.delegate(self.sup, self.other)
        self.assertEqual(self.numbers(self.other), [self.r1.number, self.r3.number])
        self.login(self.other)
        items = self.get("/requests").json()["items"]
        self.assertTrue(all(i["my_turn"] for i in items))

    def test_mine_and_involved(self):
        self.assertEqual(sorted(self.numbers(self.submitter, box="mine")), [self.r1.number])
        self.assertEqual(sorted(self.numbers(self.submitter2, box="mine")), sorted([self.r2.number, self.r3.number]))
        self.assertEqual(sorted(self.numbers(self.sup, box="involved")), sorted([self.r1.number, self.r2.number, self.r3.number]))
        self.assertEqual(len(self.numbers(self.acc1, box="involved")), 3)  # waiting steps count as involved
        self.assertEqual(self.numbers(self.other, box="involved"), [])
        self.assertEqual(self.numbers(self.other, box="mine"), [])

    def test_all_needs_manage(self):
        self.login(self.submitter)
        self.assert_error(self.get("/requests", box="all"), 403, "forbidden")
        self.login(self.mgr)
        self.assert_error(self.get("/requests", box="all"), 403, "forbidden")
        self.assertEqual(len(self.numbers(self.manager, box="all")), 3)

    def test_filters(self):
        self.assertEqual(self.numbers(self.manager, box="all", q="ยาง"), [self.r3.number])
        self.assertEqual(self.numbers(self.manager, box="all", q=self.r2.number), [self.r2.number])
        self.assertEqual(sorted(self.numbers(self.manager, box="all", q="submitter2")), sorted([self.r2.number, self.r3.number]))
        self.assertEqual(self.numbers(self.manager, box="all", overdue=1), [self.r3.number])
        self.assertEqual(len(self.numbers(self.manager, box="all", route=self.route.pk)), 3)
        self.assertEqual(self.numbers(self.manager, box="all", route=9999), [])
        services.cancel(self.submitter, self.r1)
        self.assertEqual(self.numbers(self.manager, box="all", status="cancelled"), [self.r1.number])
        self.assertEqual(len(self.numbers(self.manager, box="all", status="in_review")), 2)

    def test_bad_params(self):
        self.login(self.sup)
        self.assert_error(self.get("/requests", box="everything"), 400, "invalid_choice", "box")
        self.assert_error(self.get("/requests", status="nope"), 400, "invalid_choice", "status")

    def test_envelope_item_shape_and_paging(self):
        self.login(self.manager)
        body = self.get("/requests", box="all", size=2, page=2).json()
        self.assertEqual((body["count"], body["page"], body["pages"], len(body["items"])), (3, 2, 2, 1))
        item = body["items"][0]
        self.assertEqual(set(item), ITEM_KEYS)
        self.login(self.sup)
        item = self.get("/requests").json()["items"][0]
        self.assertEqual(item["waiting_on"], ["Sup"])
        self.assertEqual(item["current_step"], {"order": 1, "name": "หัวหน้างาน"})
        self.assertEqual(item["submitter"], {"id": self.submitter.pk, "name": "Submitter"})
        self.assertRegex(item["waiting_since"], r"^\d{4}-\d\d-\d\dT[\d:.]+(Z|[+-]\d\d:\d\d)$")  # ISO with timezone


class DecideApiTests(ApiBase):
    def test_approve_flow_over_http(self):
        review = self.submit()
        self.login(self.sup)
        r = self.post(f"/requests/{review.number}/decide", {"decision": "approve", "version": 1})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["current_step"]["order"], d["my_turn"], d["actions"]), (2, False, ["comment"]))
        self.assertEqual(d["steps"][0]["assignments"][0]["decision"], "approved")
        self.assertEqual(d["steps"][0]["assignments"][0]["decided_by"]["name"], "Sup")

    def test_errors(self):
        review = self.submit()
        self.login(self.sup)
        p = f"/requests/{review.number}/decide"
        self.assert_error(self.post(p, {"decision": "changes", "version": 1}), 400, "comment_required", "comment")
        self.assert_error(self.post(p, {"decision": "approve", "version": 9}), 409, "status_changed")
        self.assert_error(self.post(p, {"decision": "approve"}), 422, "invalid_input")
        self.assert_error(self.post(p, {"decision": "dance", "version": 1}), 400, "invalid_choice", "decision")
        self.login(self.acc1)  # involved (later step) but not his turn
        self.assert_error(self.post(p, {"decision": "approve", "version": 1}), 403, "forbidden")
        self.login(self.manager)
        self.assert_error(self.post(p, {"decision": "approve", "version": 1}), 403, "forbidden")

    def test_changes_then_stale_page_gets_409(self):
        review = self.submit()
        self.login(self.sup)
        self.assertEqual(self.post(f"/requests/{review.number}/decide", {"decision": "changes", "comment": "แก้", "version": 1}).status_code, 200)
        self.assert_error(self.post(f"/requests/{review.number}/decide", {"decision": "approve", "version": 1}), 409, "status_changed")

    def test_on_behalf_of_over_http(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc1, self.sup)
        self.delegate(self.acc2, self.sup)
        self.login(self.sup)
        p = f"/requests/{review.number}/decide"
        self.assert_error(self.post(p, {"decision": "approve", "version": 1}), 400, "choose_on_behalf", "on_behalf_of")
        r = self.post(p, {"decision": "approve", "version": 1, "on_behalf_of": self.acc1.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assert_error(self.post(p, {"decision": "approve", "version": 1, "on_behalf_of": self.acc2.pk}), 400, "already_decided", "decision")

    def test_reviewer_who_is_also_a_delegate_cannot_deadlock_an_all_step(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc1, self.acc2)  # acc2 is acc1's delegate and a reviewer himself
        d = self.detail(self.acc2, review)
        p = f"/requests/{review.number}/decide"
        self.assertEqual([o["on_behalf_of"] for o in d["turn_options"]], [None])
        self.assert_error(self.post(p, {"decision": "approve", "version": 1, "on_behalf_of": self.acc1.pk}), 400, "decide_own_first", "on_behalf_of")
        self.assertEqual(self.post(p, {"decision": "approve", "version": 1}).status_code, 200)
        self.login(self.acc1)
        self.assertEqual(self.post(p, {"decision": "approve", "version": 1}).status_code, 200)
        review.refresh_from_db()
        self.assertEqual(review.status, "approved")

    def test_resubmit(self):
        review = self.submit()
        self.decide(self.sup, review, "changes")
        p = f"/requests/{review.number}/resubmit"
        self.login(self.sup)
        self.assert_error(self.form(p, {"note": "x", "version": 1}), 403, "forbidden")
        self.login(self.submitter)
        self.assert_error(self.form(p, {"note": "", "version": 1}), 400, "resubmit_empty", "note")
        self.assert_error(self.form(p, {"note": "x", "version": 5}), 409, "status_changed")
        r = self.form(p, {"note": "แก้แล้ว", "version": 1}, files=[pdf("new.pdf")])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["version"], d["status"], d["actions"]), (2, "in_review", ["cancel", "comment"]))
        self.assertEqual(d["versions"][0]["files"][0]["name"], "new.pdf")

    def test_cancel(self):
        review = self.submit()
        p = f"/requests/{review.number}/cancel"
        self.login(self.sup)  # involved but only USE-level reviewer, not the submitter
        self.assert_error(self.post(p, {"note": "x"}), 403, "forbidden")
        self.login(self.mgr)  # VIEW level: blocked by the level
        self.assert_error(self.post(p), 403, "forbidden")
        self.login(self.submitter)
        r = self.post(p, {"note": "ไม่ซื้อแล้ว"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["actions"]), ("cancelled", ["comment"]))
        self.assert_error(self.post(p), 409, "status_changed")
        other = self.submit()
        self.login(self.manager)
        self.assertEqual(self.post(f"/requests/{other.number}/cancel").status_code, 200)  # body is optional

    def test_comments(self):
        review = self.submit()
        p = f"/requests/{review.number}/comments"
        self.login(self.sup)
        r = self.form(p, {"text": "ราคารวม VAT ไหม"}, files=[pdf("q.pdf")])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["events"][-1]["code"], "comment")
        self.assertEqual(d["events"][-1]["params"]["files"], 1)
        self.assertEqual([f["name"] for f in d["comment_files"]], ["q.pdf"])
        self.assertEqual(d["events"][-1]["params"]["file_ids"], [d["comment_files"][0]["id"]])
        self.assert_error(self.form(p, {"text": " "}), 400, "comment_empty", "text")
        self.login(self.mgr)  # VIEW level can comment on what they review
        self.assertEqual(self.form(p, {"text": "รับทราบ"}).status_code, 200)

    def test_replace_reviewer(self):
        review = self.submit()
        a = review.steps.get(order=1).assignments.get()
        p = f"/requests/{review.number}/assignments/{a.pk}/replace"
        self.login(self.manager)
        self.assert_error(self.post(p, {"user_id": self.nobody.pk}), 400, "reviewer_not_allowed", "user_id")
        self.assert_error(self.post(p, {"user_id": 9999}), 400, "user_not_found", "user_id")
        self.assert_error(self.post(p, {"user_id": self.sup.pk}), 400, "reviewer_in_step", "user_id")
        other = self.submit()
        self.assert_error(self.post(f"/requests/{other.number}/assignments/{a.pk}/replace", {"user_id": self.other.pk}), 404, "not_found")
        r = self.post(p, {"user_id": self.other.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["waiting_on"], ["Other"])
        self.assertEqual(r.json()["events"][-1]["code"], "reassigned")


class FileAccessTests(ApiBase):
    def setUp(self):
        super().setUp()
        self.review = self.submit(files=[pdf("secret.pdf")])
        self.att_id = self.review.attachments.get().pk

    def status(self, user):
        self.login(user)
        return self.client.get(f"/api/files/{self.att_id}").status_code

    def test_involved_can_download(self):
        for u in (self.submitter, self.sup, self.acc1, self.mgr, self.manager):
            self.assertEqual(self.status(u), 200, u.username)

    def test_not_involved_gets_403_even_with_review_access(self):
        for u in (self.other, self.submitter2):
            self.assertEqual(self.status(u), 403, u.username)

    def test_no_review_access_gets_403(self):
        self.assertEqual(self.status(self.nobody), 403)

    def test_anonymous_gets_401(self):
        self.assertEqual(self.client.get(f"/api/files/{self.att_id}").status_code, 401)

    def test_delegate_inside_the_dates_only(self):
        d = self.delegate(self.sup, self.other, start=1, end=3)
        self.assertEqual(self.status(self.other), 403)
        ReviewDelegate.objects.filter(pk=d.pk).update(start_date=timezone.localdate())
        self.assertEqual(self.status(self.other), 200)
        services.cancel_delegation(self.sup, d)
        self.assertEqual(self.status(self.other), 403)

    def test_comment_files_follow_the_same_rule(self):
        services.comment(self.sup, self.review, text="x", files=[pdf("c.pdf")])
        att = self.review.attachments.get(kind="comment")
        self.login(self.other)
        self.assertEqual(self.client.get(f"/api/files/{att.pk}").status_code, 403)
        self.login(self.submitter)
        self.assertEqual(self.client.get(f"/api/files/{att.pk}").status_code, 200)


class RouteApiTests(ApiBase):
    def test_list_by_level(self):
        inactive = services.create_route(
            self.manager, {"name": "เก่า", "is_active": False, "steps": [{"name": "A", "reviewer_ids": [self.sup.pk]}]}
        )
        self.login(self.submitter)
        r = self.get("/routes")
        self.assertEqual([x["name"] for x in r.json()], ["ซื้อ"])
        self.assertEqual([x["name"] for x in self.get("/routes", all=1).json()], ["ซื้อ"])  # all=1 is for managers only
        self.login(self.manager)
        self.assertEqual(sorted(x["name"] for x in self.get("/routes", all=1).json()), ["ซื้อ", "เก่า"])
        self.assertEqual([x["name"] for x in self.get("/routes").json()], ["ซื้อ"])
        self.login(self.mgr)  # VIEW: nothing to choose from
        self.assertEqual(self.get("/routes").json(), [])
        self.assertEqual(self.get(f"/routes/{self.route.pk}").status_code, 200)
        self.assertEqual(self.get(f"/routes/{inactive.pk}").status_code, 404)
        self.login(self.manager)
        self.assertEqual(self.get(f"/routes/{inactive.pk}").status_code, 200)

    def test_route_shape(self):
        self.login(self.manager)
        r = self.get(f"/routes/{self.route.pk}").json()
        self.assertEqual(set(r), {"id", "name", "description", "is_active", "steps", "actions"})
        self.assertEqual(r["actions"], ["edit"])
        self.assertEqual([s["order"] for s in r["steps"]], [1, 2, 3])
        self.assertEqual(r["steps"][0]["reviewers"], [{"id": self.sup.pk, "name": "Sup"}])
        self.assertEqual(r["steps"][1]["group"], {"id": self.accounting.pk, "name": "ฝ่ายบัญชี"})
        self.assertEqual(r["steps"][1]["rule"], "any")
        self.login(self.submitter)
        self.assertEqual(self.get(f"/routes/{self.route.pk}").json()["actions"], [])

    def test_create_patch_and_errors(self):
        self.login(self.manager)
        body = {"name": "ใหม่", "description": "d", "steps": [{"name": "A", "rule": "any", "reviewer_ids": [self.sup.pk, self.acc1.pk]}]}
        r = self.post("/routes", body)
        self.assertEqual(r.status_code, 201, r.content)
        rid = r.json()["id"]
        self.assert_error(self.post("/routes", body), 400, "name_taken", "name")
        self.assert_error(self.post("/routes", {**body, "name": "y", "steps": []}), 400, "required", "steps")
        self.assert_error(self.post("/routes", {**body, "name": "y", "steps": [{"name": "A"}]}), 400, "step_no_reviewers", "steps")
        r = self.patch(f"/routes/{rid}", {"is_active": False})
        self.assertEqual((r.status_code, r.json()["is_active"], len(r.json()["steps"])), (200, False, 1))
        r = self.patch(f"/routes/{rid}", {"steps": [{"name": "X", "reviewer_ids": [self.acc2.pk]}, {"name": "Y", "group_id": self.accounting.pk}]})
        self.assertEqual([s["name"] for s in r.json()["steps"]], ["X", "Y"])
        self.assertEqual(self.patch("/routes/9999", {}).status_code, 404)


class PeopleGroupsTests(ApiBase):
    def test_people_are_active_reviewers_only(self):
        self.acc2.is_active = False
        self.acc2.save()
        self.login(self.submitter)
        names = [p["name"] for p in self.get("/people").json()]
        self.assertIn("Sup", names)
        self.assertNotIn("Nobody", names)
        self.assertNotIn("Acc2", names)
        self.assertEqual(set(self.get("/people").json()[0]), {"id", "name", "username"})
        self.assertEqual([p["username"] for p in self.get("/people", q="sup").json()], ["sup"])
        self.assertEqual(self.get("/people", q="zzz").json(), [])

    def test_people_limit(self):
        for i in range(60):
            self.user(f"bulk{i}", self.accounting)
        self.login(self.submitter)
        self.assertEqual(len(self.get("/people").json()), 50)

    def test_groups(self):
        self.login(self.submitter)
        rows = {g["name"]: g for g in self.get("/groups").json()}
        self.assertEqual(rows["ฝ่ายบัญชี"]["member_count"], 2)
        self.assertEqual(rows["ฝ่ายบัญชี"]["reviewer_count"], 2)
        self.assertEqual(set(rows["ฝ่ายบัญชี"]), {"id", "name", "member_count", "reviewer_count"})


class DelegationApiTests(ApiBase):
    def body(self, **kw):
        today = timezone.localdate()
        data = {
            "delegate_id": self.other.pk,
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=3)).isoformat(),
            "note": "ลา",
        }
        data.update(kw)
        return data

    def test_create_list_and_cancel(self):
        self.login(self.sup)
        r = self.post("/delegations", self.body())
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(
            set(d),
            {"id", "user", "delegate", "start_date", "end_date", "note", "created_by", "created_at", "cancelled_at",
             "status", "is_effective", "actions"},
        )
        self.assertEqual((d["user"]["name"], d["delegate"]["name"], d["status"], d["is_effective"], d["actions"]), ("Sup", "Other", "active", True, ["cancel"]))
        # the delegate sees it too, but cannot cancel it
        self.login(self.other)
        rows = self.get("/delegations").json()
        self.assertEqual([x["id"] for x in rows], [d["id"]])
        self.assertEqual(rows[0]["actions"], [])
        self.assert_error(self.post(f"/delegations/{d['id']}/cancel"), 403, "forbidden")
        self.login(self.sup)
        r = self.post(f"/delegations/{d['id']}/cancel")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["actions"]), ("cancelled", []))
        self.assertEqual(self.get("/delegations").json(), [])
        self.assertEqual(len(self.get("/delegations", past=1).json()), 1)
        self.assert_error(self.post(f"/delegations/{d['id']}/cancel"), 409, "status_changed")

    def test_errors(self):
        self.login(self.sup)
        today = timezone.localdate()
        self.assert_error(self.post("/delegations", self.body(delegate_id=self.sup.pk)), 400, "delegate_self", "delegate_id")
        self.assert_error(self.post("/delegations", self.body(delegate_id=self.nobody.pk)), 400, "reviewer_not_allowed", "delegate_id")
        self.assert_error(self.post("/delegations", self.body(delegate_id=9999)), 400, "user_not_found", "delegate_id")
        self.assert_error(self.post("/delegations", self.body(end_date=(today - timedelta(days=1)).isoformat(), start_date=(today - timedelta(days=3)).isoformat())), 400, "in_past", "end_date")
        self.assert_error(self.post("/delegations", self.body(end_date=(today - timedelta(days=1)).isoformat())), 400, "invalid_range", "end_date")
        self.assert_error(self.post("/delegations", self.body(end_date=(today + timedelta(days=200)).isoformat())), 400, "range_too_long", "end_date")
        self.assertEqual(self.post("/delegations", self.body()).status_code, 201)
        self.assert_error(self.post("/delegations", self.body(delegate_id=self.acc1.pk)), 400, "delegation_overlap", "start_date")
        self.assertEqual(self.post("/delegations", {"delegate_id": 1}).status_code, 422)

    def test_for_user_needs_manage_and_scope_all_too(self):
        self.login(self.sup)
        self.assert_error(self.post("/delegations", self.body(user_id=self.acc1.pk)), 403, "forbidden")
        self.assert_error(self.get("/delegations", scope="all"), 403, "forbidden")
        self.assert_error(self.get("/delegations", scope="nope"), 400, "invalid_choice", "scope")
        self.login(self.manager)
        r = self.post("/delegations", self.body(user_id=self.acc1.pk))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["user"]["name"], r.json()["created_by"]["name"]), ("Acc1", "Manager"))
        self.assertEqual(len(self.get("/delegations", scope="all").json()), 1)
        self.assertEqual(self.get("/delegations").json(), [])  # none of them is the manager's own
        d_id = r.json()["id"]
        self.assertEqual(self.post(f"/delegations/{d_id}/cancel").status_code, 200)

    def test_cancel_by_a_stranger_is_404(self):
        d = self.delegate(self.sup, self.other)
        self.login(self.acc1)
        self.assert_error(self.post(f"/delegations/{d.pk}/cancel"), 404, "not_found")

    def test_viewer_can_set_up_their_own(self):
        self.login(self.mgr)
        self.assertEqual(self.post("/delegations", self.body()).status_code, 201)


class DashboardAndWorkTests(ApiBase):
    def test_dashboard_numbers(self):
        self.submit()
        late = self.submit()
        ReviewRequest.objects.filter(pk=late.pk).update(due_date=timezone.localdate() - timedelta(days=2))
        c = self.submit(user=self.submitter2)
        self.decide(self.sup, c, "changes")
        for r in (self.submit(user=self.submitter2),):
            for u in (self.sup, self.acc1, self.mgr):
                self.decide(u, r)
        self.login(self.sup)
        d = self.get("/dashboard").json()
        self.assertEqual(set(d), {"to_me", "mine_active", "mine_changes", "overdue", "approved_this_month", "stuck"})
        self.assertEqual((d["to_me"], d["mine_active"], d["overdue"], d["approved_this_month"], d["stuck"]), (2, 0, 1, 1, []))
        self.login(self.submitter)
        d = self.get("/dashboard").json()
        self.assertEqual((d["to_me"], d["mine_active"], d["mine_changes"], d["overdue"], d["approved_this_month"]), (0, 2, 0, 1, 0))
        self.login(self.submitter2)
        d = self.get("/dashboard").json()
        self.assertEqual((d["mine_active"], d["mine_changes"], d["approved_this_month"]), (0, 1, 1))
        self.login(self.other)
        d = self.get("/dashboard").json()
        self.assertEqual((d["to_me"], d["mine_active"], d["overdue"], d["approved_this_month"]), (0, 0, 0, 0))

    def test_dashboard_stuck_is_for_managers(self):
        old = self.submit()
        self.submit()
        step = old.steps.get(order=1)
        step.started_at = timezone.now() - timedelta(days=6)
        step.save()
        self.login(self.manager)
        d = self.get("/dashboard").json()
        self.assertEqual([i["number"] for i in d["stuck"]][0], old.number)  # longest waiting first
        self.assertEqual(len(d["stuck"]), 2)
        self.assertEqual(set(d["stuck"][0]), ITEM_KEYS)
        self.login(self.sup)
        self.assertEqual(self.get("/dashboard").json()["stuck"], [])

    def test_my_work_sections(self):
        review = self.submit()
        self.delegate(self.acc1, self.sup)
        self.login(self.sup)
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "review"}
        self.assertEqual(set(sections), {"to_review", "changes_needed", "my_waiting"})
        self.assertEqual((sections["to_review"]["count"], sections["to_review"]["tone"]), (1, "attention"))
        item = sections["to_review"]["items"][0]
        self.assertEqual(
            set(item),
            {"number", "title", "status", "current_step", "waiting_on", "waiting_days", "due_date", "is_overdue",
             "on_behalf_of", "url"},
        )
        self.assertEqual((item["number"], item["current_step"], item["waiting_on"], item["on_behalf_of"]), (review.number, "หัวหน้างาน", ["Sup"], None))
        # the submitter
        self.login(self.submitter)
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "review"}
        self.assertEqual((sections["my_waiting"]["count"], sections["my_waiting"]["tone"], sections["to_review"]["count"]), (1, "info", 0))
        self.decide(self.sup, review, "changes")
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "review"}
        self.assertEqual((sections["changes_needed"]["count"], sections["changes_needed"]["tone"]), (1, "danger"))
        self.assertEqual(sections["changes_needed"]["items"][0]["status"], "changes")
        self.assertEqual(sections["my_waiting"]["count"], 0)

    def test_my_work_on_behalf_and_stuck(self):
        review = self.submit()
        self.delegate(self.sup, self.other)
        self.login(self.other)
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "review"}
        self.assertEqual(sections["to_review"]["items"][0]["on_behalf_of"], "Sup")
        self.assertNotIn("stuck", sections)  # managers only
        step = review.steps.get(order=1)
        step.started_at = timezone.now() - timedelta(days=5)
        step.save()
        self.login(self.manager)
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "review"}
        self.assertEqual((sections["stuck"]["count"], sections["stuck"]["tone"]), (1, "danger"))
        self.assertEqual(sections["stuck"]["items"][0]["waiting_days"], 5)

    def test_module_is_ready_in_me(self):
        self.login(self.sup)
        mods = {m["key"]: m for m in self.client.get("/api/me").json()["modules"]}
        self.assertEqual((mods["review"]["ready"], mods["review"]["path"]), (True, "/reviews/"))
        self.login(self.nobody)
        self.assertNotIn("review", {m["key"] for m in self.client.get("/api/me").json()["modules"]})

    def test_notifications_carry_codes(self):
        self.submit()
        self.login(self.sup)
        body = self.client.get("/api/notifications").json()
        n = body["items"][0]
        self.assertEqual((n["code"], n["module"]), ("review.your_turn", "review"))
        self.assertTrue(n["url"].startswith("/reviews/request.html?no=RV-"))
        self.assertEqual(Notification.objects.filter(recipient=self.sup).count(), 1)
