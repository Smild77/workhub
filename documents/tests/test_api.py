import io
import json
from datetime import timedelta
from decimal import Decimal

import docx
from django.test import Client
from django.utils import timezone

from core.models import Notification
from documents import examples, services
from documents.models import Document, FormTemplate

from .base import PASSWORD, Base, upload
from .files import docx_bytes, docx_text, xlsx_bytes

API = "/api/documents"
ITEM_KEYS = {
    "number", "title", "status", "category", "template", "requester", "department", "doc_date", "amount", "review",
    "waiting", "created_at", "updated_at", "submitted_at", "actions",
}
DETAIL_EXTRA_KEYS = {"data", "review", "created_by", "events"}
S = Document.Status


class ApiBase(Base):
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
        return self.client.post(API + path, json.dumps(data or {}), content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf())

    def patch(self, path, data):
        return self.client.patch(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf())

    def delete(self, path):
        return self.client.delete(API + path, HTTP_X_CSRFTOKEN=self._csrf())

    def form(self, path, data=None):
        return self.client.post(API + path, data or {}, HTTP_X_CSRFTOKEN=self._csrf())

    def create_as(self, user, **kw):
        self.login(user)
        return self.create(**kw)

    def create(self, **kw):
        body = {"template_id": self.tpl.pk, "title": "เบิกค่าอะไหล่", "data": dict(self.VALUES)}
        body.update(kw)
        r = self.post("/documents", body)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def assert_error(self, r, status, code, field=None):
        self.assertEqual(r.status_code, status, r.content)
        body = r.json()
        self.assertEqual(body["code"], code, body)
        if field:
            self.assertEqual(body["errors"][0]["field"], field, body)


class EveryEndpointTests(ApiBase):
    """Anonymous 401, no level 403, allowed 200/201/204 for each endpoint."""

    def endpoints(self):
        doc = self.draft()
        sent = self.submit(self.draft())
        draft_tpl = services.import_template(self.manager, category=self.fn, code="FN-31", name="ร่าง", file=upload("a.docx", docx_bytes(["{{ a }}"])))
        spare = services.create_category(self.manager, {"name": "เพิ่ม", "prefix": "SP"})
        n = doc.number
        D = lambda: {"updated_at": self.fresh(doc).updated_at.isoformat()}  # noqa: E731
        # (name, method, path, body, user who may, status when allowed, who lacks the level)
        return [
            ("dashboard", "get", "/dashboard", None, self.viewer, 200, self.nobody),
            ("list", "get", "/documents", None, self.viewer, 200, self.nobody),
            ("create", "post", "/documents", lambda: {"template_id": self.tpl.pk, "title": "ใหม่"}, self.maker, 201, self.viewer),
            ("detail", "get", f"/documents/{n}", None, self.maker, 200, self.nobody),
            ("patch", "patch", f"/documents/{n}", lambda: {**D(), "title": "แก้"}, self.maker, 200, self.viewer),
            ("submit", "post", f"/documents/{n}/submit", lambda: {**D(), "note": ""}, self.maker, 200, self.viewer),
            ("cancel", "post", f"/documents/{sent.number}/cancel", {"note": "x"}, self.maker, 200, self.viewer),
            ("delete", "delete", f"/documents/{self.draft().number}", None, self.maker, 204, self.viewer),
            ("file", "get", f"/documents/{n}/file", None, self.maker, 200, self.nobody),
            ("templates", "get", "/templates", None, self.maker, 200, self.nobody),
            ("template_import", "post", "/templates", "import", self.manager, 201, self.maker),
            ("template_get", "get", f"/templates/{self.tpl.pk}", None, self.maker, 200, self.nobody),
            ("template_patch", "patch", f"/templates/{draft_tpl.pk}", {"name": "ใหม่"}, self.manager, 200, self.maker),
            ("template_activate", "post", f"/templates/{draft_tpl.pk}/activate", None, self.manager, 200, self.maker),
            ("template_retire", "post", f"/templates/{draft_tpl.pk}/retire", None, self.manager, 200, self.maker),
            ("template_test", "post", f"/templates/{self.tpl.pk}/test", {"values": {}}, self.manager, 200, self.maker),
            ("template_source", "get", f"/templates/{self.tpl.pk}/source", None, self.manager, 200, self.maker),
            ("categories", "get", "/categories", None, self.viewer, 200, self.nobody),
            ("category_create", "post", "/categories", {"name": "ใหม่", "prefix": "NW"}, self.manager, 201, self.maker),
            ("category_patch", "patch", f"/categories/{spare.pk}", {"name": "เปลี่ยน"}, self.manager, 200, self.maker),
        ]

    def send(self, method, path, body):
        if body == "import":
            return self.form(path, {"category_id": self.fn.pk, "code": "FN-40", "name": "นำเข้า", "file": upload("t.docx", docx_bytes(["{{ a }}"]))})
        body = body() if callable(body) else body
        if method == "get":
            return self.get(path)
        if method == "delete":
            return self.delete(path)
        return getattr(self, method)(path, body) if method != "post" or body is not None else self.post(path)

    def test_anonymous_gets_401_everywhere(self):
        for name, method, path, body, _, _, _ in self.endpoints():
            with self.subTest(endpoint=name):
                self.client = Client(enforce_csrf_checks=True)
                r = self.send(method, path, body)
                self.assertEqual(r.status_code, 401, r.content)
                self.assertEqual(r.json()["code"], "not_authenticated")

    def test_without_the_level_gets_403(self):
        for name, method, path, body, _, _, lacking in self.endpoints():
            with self.subTest(endpoint=name, user=lacking.username):
                self.login(lacking)
                r = self.send(method, path, body)
                self.assertEqual(r.status_code, 403, r.content)
                self.assertEqual(r.json()["code"], "forbidden")

    def test_allowed_users_get_through(self):
        for name, method, path, body, user, status, _ in self.endpoints():
            with self.subTest(endpoint=name):
                self.login(user)
                r = self.send(method, path, body)
                self.assertEqual(r.status_code, status, getattr(r, "content", b"") if not r.streaming else r.status_code)


class DocumentApiTests(ApiBase):
    def test_create_and_detail_shape(self):
        self.login(self.maker)
        d = self.create(department="ผลิต")
        self.assertEqual(set(d), ITEM_KEYS | DETAIL_EXTRA_KEYS)
        self.assertEqual((d["status"], d["department"], d["review"]), ("draft", "ผลิต", None))
        self.assertEqual(d["amount"], "1250.50")
        self.assertIsInstance(d["amount"], str)
        self.assertEqual(d["actions"], ["edit", "submit", "cancel", "delete", "download"])
        self.assertEqual(d["category"], {"id": self.fn.pk, "name": "การเงิน", "prefix": "FN"})
        self.assertEqual(d["template"]["code"], "FN-01")
        self.assertEqual({f["name"] for f in d["template"]["fields"]} >= {"pay_to", "item_5", "total"}, True)
        self.assertEqual(set(d["template"]["fields"][0]), {"name", "type", "options", "label", "required", "help", "row_group", "row", "column", "order"})
        self.assertEqual(d["data"]["amount_1"], "1200.00")
        self.assertEqual([e["code"] for e in d["events"]], ["created"])
        self.assertEqual(d["requester"]["name"], "Maker")
        r = self.get(f"/documents/{d['number']}")
        self.assertEqual(r.json()["number"], d["number"])

    def test_validation_errors_use_the_standard_shape(self):
        self.login(self.maker)
        r = self.post("/documents", {"template_id": self.tpl.pk, "title": "", "data": {"amount_1": "x", "pay_method": "ผี"}})
        self.assertEqual(r.status_code, 400)
        body = r.json()
        self.assertEqual(body["code"], "validation")
        self.assertEqual(sorted((e["field"], e["code"]) for e in body["errors"]), [("data.amount_1", "invalid_number"), ("data.pay_method", "invalid_choice"), ("title", "required")])
        self.assert_error(self.post("/documents", {"template_id": 99999, "title": "x"}), 400, "template_inactive", "template_id")
        self.assertEqual(self.post("/documents", {"title": "x"}).status_code, 422)
        self.assert_error(self.post("/documents", {"template_id": self.tpl.pk, "title": "x", "doc_date": "2999-01-01"}), 400, "in_future", "doc_date")

    def test_patch_and_conflict(self):
        self.login(self.maker)
        d = self.create()
        r = self.patch(f"/documents/{d['number']}", {"updated_at": d["updated_at"], "title": "ใหม่", "data": {"item_3": "น็อต"}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["title"], r.json()["data"]["item_3"], r.json()["data"]["item_1"]), ("ใหม่", "น็อต", "ลูกปืน"))
        self.assertNotEqual(r.json()["updated_at"], d["updated_at"])
        stale = self.patch(f"/documents/{d['number']}", {"updated_at": d["updated_at"], "title": "ช้าไป"})
        self.assert_error(stale, 409, "status_changed")
        self.assert_error(self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]}), 409, "status_changed")
        self.assertEqual(self.patch(f"/documents/{d['number']}", {"title": "no stamp"}).status_code, 422)

    def test_submit_review_and_download(self):
        self.login(self.maker)
        d = self.create()
        r = self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"], "note": "ด่วน"})
        self.assertEqual(r.status_code, 200, r.content)
        sent = r.json()
        self.assertEqual(sent["status"], "in_review")
        self.assertEqual(sent["actions"], ["cancel", "download"])
        self.assertEqual((sent["review"]["status"], sent["review"]["current_step"]["name"], sent["review"]["waiting_on"]), ("in_review", "หัวหน้างาน", ["Sup"]))
        self.assertTrue(sent["review"]["url"].startswith("/reviews/request.html?no=RV-"))
        # the reviewer decides in the review module; the document follows
        review = self.review_of(self.fresh(Document.objects.get(number=d["number"])))
        self.decide(self.sup, Document.objects.get(number=d["number"]), "changes", comment="แก้นะ")
        again = self.get(f"/documents/{d['number']}").json()
        self.assertEqual((again["status"], again["actions"]), ("changes", ["edit", "submit", "cancel", "download"]))
        self.assertEqual([e["code"] for e in again["events"]], ["created", "submitted", "review_changes"])
        self.assertEqual(again["events"][-1]["note"], "แก้นะ")
        r = self.get(f"/documents/{d['number']}/file")
        self.assertEqual(r.status_code, 200)
        self.assertIn(f"{d['number']}.docx", r["Content-Disposition"])
        self.assertTrue(r["Content-Disposition"].startswith("attachment"))
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertIn("ร้านวัสดุ", docx_text(b"".join(r.streaming_content) if r.streaming else r.content))
        self.assertEqual(self.get(f"/documents/{d['number']}").json()["events"][-1]["code"], "downloaded")
        self.assertEqual(review.pk, self.review_of(Document.objects.get(number=d["number"])).pk)

    def test_cancel_and_delete(self):
        self.login(self.maker)
        d = self.create()
        r = self.delete(f"/documents/{d['number']}")
        self.assertEqual((r.status_code, r.content), (204, b""))
        self.assert_error(self.get(f"/documents/{d['number']}"), 404, "not_found")
        d = self.create()
        sent = self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]}).json()
        self.assert_error(self.delete(f"/documents/{d['number']}"), 409, "status_changed")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(f"/documents/{d['number']}/cancel", {"note": "ยกเลิก"})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["actions"]), (200, "cancelled", ["download"]))
        self.assert_error(self.post(f"/documents/{d['number']}/cancel", {}), 409, "status_changed")
        self.assertEqual(sent["status"], "in_review")

    def test_not_visible_means_404_everywhere(self):
        d = self.create_as(self.maker)
        self.login(self.other)
        for method, path, body in (
            ("get", f"/documents/{d['number']}", None),
            ("get", f"/documents/{d['number']}/file", None),
            ("patch", f"/documents/{d['number']}", {"updated_at": d["updated_at"], "title": "x"}),
            ("post", f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]}),
            ("post", f"/documents/{d['number']}/cancel", {}),
            ("delete", f"/documents/{d['number']}", None),
        ):
            with self.subTest(path=path, method=method):
                r = getattr(self, method)(path, *([body] if body is not None else [])) if method in ("post", "patch") else getattr(self, method)(path)
                self.assert_error(r, 404, "not_found")
        self.assert_error(self.get("/documents/FN-0000-0000"), 404, "not_found")

    def test_visible_but_not_yours_is_403_for_writes(self):
        d = self.create_as(self.maker)
        self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]})
        self.login(self.acc1)  # sees every sent FN document through the category group
        self.assertEqual(self.get(f"/documents/{d['number']}").status_code, 200)
        self.assertEqual(self.get(f"/documents/{d['number']}").json()["actions"], ["download"])
        self.assert_error(self.patch(f"/documents/{d['number']}", {"updated_at": d["updated_at"], "title": "x"}), 403, "forbidden")
        self.assert_error(self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]}), 403, "forbidden")
        self.assert_error(self.post(f"/documents/{d['number']}/cancel", {}), 403, "forbidden")
        self.assert_error(self.delete(f"/documents/{d['number']}"), 403, "forbidden")
        self.assertEqual(self.get(f"/documents/{d['number']}/file").status_code, 200)

    def test_a_reviewer_with_view_access_opens_the_document(self):
        d = self.create_as(self.maker)
        self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]})
        self.login(self.sup)
        r = self.get(f"/documents/{d['number']}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["actions"], ["download"])
        self.login(self.reviewer_only)  # reviews yes, documents no: the review page is where he works
        self.assert_error(self.get(f"/documents/{d['number']}"), 403, "forbidden")

    def test_list_says_who_an_in_review_document_waits_on(self):
        doc = self.draft()
        self.login(self.maker)
        self.assertIsNone(self.get("/documents").json()["items"][0]["waiting"])  # a draft waits on nobody
        self.submit(doc)
        item = self.get("/documents").json()["items"][0]
        self.assertEqual(item["waiting"]["waiting_on"], ["Sup"])
        self.assertEqual(item["waiting"]["current_step"]["name"], "หัวหน้างาน")
        self.assertIsNotNone(item["waiting"]["waiting_since"])
        self.assertIsNone(self.get(f"/documents/{doc.number}").json()["waiting"])  # the detail has its own review summary
        self.decide(self.sup, doc, "changes")
        self.assertIsNone(self.get("/documents").json()["items"][0]["waiting"])  # sent back: waiting on its maker, not a reviewer

    def test_list_scopes_and_filters(self):
        self.login(self.maker)
        old = self.create(title="เก่า", doc_date=(timezone.localdate() - timedelta(days=30)).isoformat())
        new = self.create(title="ใหม่ซื้อน็อต")
        memo = self.create(template_id=self.memo.pk, title="บันทึก", data={})
        r = self.get("/documents").json()
        self.assertEqual((r["count"], r["page"], r["pages"]), (3, 1, 1))
        self.assertEqual(set(r["items"][0]), ITEM_KEYS)
        self.assertEqual([i["number"] for i in r["items"]][0:2], sorted([new["number"], memo["number"]], reverse=True))  # newest date first, then number
        self.assertEqual(r["items"][-1]["number"], old["number"])
        for params, expected in (
            ({"status": "draft"}, 3),
            ({"status": "done"}, 0),
            ({"category": self.gn.pk}, 1),
            ({"template": "fn-01"}, 2),
            ({"template": "GN-01"}, 1),
            ({"q": "น็อต"}, 1),
            ({"q": new["number"]}, 1),
            ({"q": "maker"}, 3),
            ({"q": "ไม่มีแน่นอน"}, 0),
            ({"date_from": (timezone.localdate() - timedelta(days=7)).isoformat()}, 2),
            ({"date_to": (timezone.localdate() - timedelta(days=7)).isoformat()}, 1),
            ({"size": 2}, 3),
        ):
            with self.subTest(params=params):
                self.assertEqual(self.get("/documents", **params).json()["count"], expected)
        self.assertEqual(len(self.get("/documents", size=2).json()["items"]), 2)
        self.assertEqual(self.get("/documents", size=2, page=2).json()["page"], 2)
        for bad, field in (({"scope": "x"}, "scope"), ({"status": "x"}, "status"), ({"date_from": "yesterday"}, "date_from")):
            self.assert_error(self.get("/documents", **bad), 400, "invalid_choice" if field != "date_from" else "invalid_date", field)

    def test_scope_all_follows_visibility(self):
        draft = self.create_as(self.maker)
        mine = self.create_as(self.maker2, title="ของคนอื่น")
        self.post(f"/documents/{mine['number']}/submit", {"updated_at": mine["updated_at"]})
        self.login(self.maker)
        self.assertEqual(self.get("/documents", scope="all").json()["count"], 1)  # only his own
        self.login(self.acc1)
        self.assertEqual(self.get("/documents", scope="all").json()["count"], 1)  # the category group sees every SENT FN document...
        self.assertEqual(self.get(f"/documents/{draft['number']}").status_code, 404)  # ...but not somebody's draft
        self.assertEqual(self.get(f"/documents/{mine['number']}").status_code, 200)
        self.assertEqual(self.get("/documents").json()["count"], 0)  # "mine" is his own
        self.login(self.manager)
        self.assertEqual(self.get("/documents", scope="all").json()["count"], 2)
        self.login(self.other)
        self.assertEqual(self.get("/documents", scope="all").json()["count"], 0)
        self.login(self.viewer)
        self.assertEqual(self.get("/documents", scope="all").json()["count"], 0)
        self.assertEqual(mine["requester"]["name"], "Maker2")

    def test_reviewers_find_their_documents_in_all(self):
        d = self.create_as(self.maker)
        self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]})
        self.login(self.sup)
        self.assertEqual([i["number"] for i in self.get("/documents", scope="all").json()["items"]], [d["number"]])

    def test_dashboard(self):
        self.login(self.maker)
        a = self.create()
        b = self.create()
        c = self.create()
        self.post(f"/documents/{b['number']}/submit", {"updated_at": b["updated_at"]})
        doc = Document.objects.get(number=c["number"])
        doc = self.submit(doc)
        self.decide(self.sup, doc, "changes")
        done = self.draft(template=self.memo, data={}, title="ทั่วไป")
        self.submit(done)
        r = self.get("/dashboard").json()
        self.assertEqual(r, {"today": timezone.localdate().isoformat(), "my_drafts": 1, "my_changes": 1, "in_review": 1, "approved_this_month": 1, "amount_this_month": "0.00"})
        # an approved document with an amount counts toward the month
        e = self.submit(self.draft())
        self.approve_all(e)
        self.assertEqual(self.get("/dashboard").json()["amount_this_month"], "1250.50")
        self.assertEqual(self.get("/dashboard").json()["approved_this_month"], 2)
        self.login(self.acc1)  # a category group member sees the whole category
        r = self.get("/dashboard").json()
        self.assertEqual((r["my_drafts"], r["in_review"], r["amount_this_month"]), (0, 1, "1250.50"))
        self.assertNotIn(a["number"], [i["number"] for i in self.get("/documents", scope="all", status="draft").json()["items"]])  # not others' drafts


class TemplateApiTests(ApiBase):
    def import_(self, data=None, filename="t.docx", **kw):
        body = {"category_id": self.fn.pk, "code": "FN-50", "name": "ใบทดสอบ", "file": upload(filename, data if data is not None else docx_bytes(["{{ a }} {{ b:money }}"]))}
        body.update(kw)
        return self.form("/templates", body)

    def test_import_activate_retire_flow(self):
        self.login(self.manager)
        r = self.import_()
        self.assertEqual(r.status_code, 201, r.content)
        t = r.json()
        self.assertEqual((t["code"], t["revision"], t["status"], t["kind"], t["field_count"]), ("FN-50", 1, "draft", "docx", 2))
        self.assertEqual([f["name"] for f in t["fields"]], ["a", "b"])
        self.assertEqual(t["amount_field"], "b")
        r = self.patch(f"/templates/{t['id']}", {"name": "ชื่อใหม่", "amount_field": "b", "fields": [{"name": "a", "label": "ชื่อ", "required": True}]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["name"], r.json()["fields"][0]["label"], r.json()["fields"][0]["required"]), ("ชื่อใหม่", "ชื่อ", True))
        self.assertEqual(self.post(f"/templates/{t['id']}/activate").json()["status"], "active")
        self.assert_error(self.post(f"/templates/{t['id']}/activate"), 409, "status_changed")
        self.assert_error(self.patch(f"/templates/{t['id']}", {"fields": [{"name": "a", "label": "x"}]}), 400, "template_locked", "fields")
        self.assertEqual(self.patch(f"/templates/{t['id']}", {"name": "ยังแก้ชื่อได้"}).status_code, 200)
        self.assertEqual(self.post(f"/templates/{t['id']}/retire").json()["status"], "retired")
        self.assert_error(self.post(f"/templates/{t['id']}/retire"), 409, "status_changed")
        self.assert_error(self.get("/templates/99999"), 404, "not_found")

    def test_import_errors(self):
        self.login(self.manager)
        r = self.import_(docx_bytes(["{{ Bad }} {% x %} {{ t:wat }}"]))
        self.assertEqual(r.status_code, 400)
        body = r.json()
        self.assertEqual(body["code"], "template_invalid")
        self.assertEqual(sorted(e["code"] for e in body["errors"]), ["bad_name", "statement_not_allowed", "unknown_type"])
        self.assertTrue(all(e["field"] == "file" and e["message"].startswith("body:") for e in body["errors"]))
        self.assert_error(self.import_(filename="t.docm"), 400, "invalid_file_type", "file")
        self.assert_error(self.import_(b"not a zip"), 400, "invalid_file", "file")
        self.assert_error(self.import_(xlsx_bytes({"s": {"A1": "{{ a }}"}})), 400, "invalid_file", "file")  # an .xlsx named .docx
        self.assert_error(self.import_(code=""), 400, "required", "code")
        self.assert_error(self.import_(category_id=99999), 400, "category_not_found", "category_id")
        r = self.form("/templates", {"category_id": self.fn.pk, "code": "X-1", "name": "x"})  # no file
        self.assert_error(r, 400, "required", "file")
        self.assertFalse(FormTemplate.objects.filter(code__in=["FN-50", "X-1"]).exists())

    def test_excel_import_with_warning(self):
        self.login(self.manager)
        r = self.import_(examples.build_purchase_xlsx(), filename="p.xlsx", code="PO-01")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["kind"], r.json()["field_count"], r.json()["warnings"]), ("xlsx", 26, []))

    def test_list_groups_by_category(self):
        self.login(self.maker)
        groups = self.get("/templates").json()
        self.assertEqual([(g["category"]["prefix"], [t["code"] for t in g["templates"]]) for g in groups], [("FN", ["FN-01"]), ("GN", ["GN-01"])])
        self.assertEqual(set(groups[0]["templates"][0]), {"id", "category", "code", "name", "revision", "kind", "status", "amount_field", "field_count", "warnings", "created_by", "created_at", "activated_at"})
        draft = services.import_template(self.manager, category=self.fn, code="FN-60", name="ร่าง", file=upload("a.docx", docx_bytes(["{{ a }}"])))
        self.assertEqual(sum(len(g["templates"]) for g in self.get("/templates").json()), 2)  # drafts are not offered
        self.assertEqual(sum(len(g["templates"]) for g in self.get("/templates", all=1).json()), 2)  # all=1 means nothing for USE
        self.login(self.viewer)
        self.assertEqual(self.get("/templates").json(), [])  # VIEW cannot start documents
        self.login(self.manager)
        everything = self.get("/templates", all=1).json()
        self.assertEqual(sum(len(g["templates"]) for g in everything), 3)
        services.update_category(self.manager, self.gn, {"is_active": False})
        self.login(self.maker)
        self.assertEqual([g["category"]["prefix"] for g in self.get("/templates").json()], ["FN"])
        self.assertEqual(draft.status, "draft")

    def test_get_template_visibility(self):
        draft = services.import_template(self.manager, category=self.fn, code="FN-61", name="ร่าง", file=upload("a.docx", docx_bytes(["{{ a }}"])))
        self.login(self.viewer)
        self.assertEqual(self.get(f"/templates/{self.tpl.pk}").status_code, 200)  # active
        self.assert_error(self.get(f"/templates/{draft.pk}"), 404, "not_found")
        old = self.draft()  # made by maker with the active Rev 1
        rev2 = services.import_template(self.manager, category=self.fn, code="FN-01", name="v2", file=upload("a.docx", docx_bytes(["{{ a }}"])))
        services.activate(self.manager, rev2)
        self.login(self.viewer)
        self.assert_error(self.get(f"/templates/{self.tpl.pk}"), 404, "not_found")  # retired, and none of his documents use it
        self.login(self.maker)
        self.assertEqual(self.get(f"/templates/{self.tpl.pk}").status_code, 200)  # ... but his own document does
        self.assertEqual(old.template, self.tpl)

    def test_test_file_and_source_download(self):
        self.login(self.manager)
        r = self.post(f"/templates/{self.tpl.pk}/test", {"values": {"pay_to": "ทดลอง"}})
        self.assertEqual(r.status_code, 200)
        self.assertIn("FN-TEST.docx", r["Content-Disposition"])
        self.assertIn("ทดลอง", docx_text(r.content))
        r = self.post(f"/templates/{self.tpl.pk}/test")  # no body
        self.assertEqual(r.status_code, 200)
        self.assert_error(self.post(f"/templates/{self.tpl.pk}/test", {"values": {"amount_1": "x"}}), 400, "invalid_number", "values.amount_1")
        r = self.get(f"/templates/{self.tpl.pk}/source")
        self.assertEqual(r.status_code, 200)
        self.assertIn("FN-01-rev1.docx", r["Content-Disposition"])
        self.assertTrue(r["Content-Disposition"].startswith("attachment"))
        body = b"".join(r.streaming_content)
        self.assertEqual(body, self.tpl.read_source())
        self.login(self.maker)
        self.assert_error(self.get(f"/templates/{self.tpl.pk}/source"), 403, "forbidden")

    def test_source_behind_nginx_is_internal_only(self):
        from django.test import override_settings

        self.login(self.manager)
        with override_settings(WORKHUB_X_ACCEL=True):
            r = self.get(f"/templates/{self.tpl.pk}/source")
        self.assertTrue(r["X-Accel-Redirect"].startswith("/protected/templates/"))


class CategoryApiTests(ApiBase):
    def test_list_hides_manager_details_from_others(self):
        self.login(self.maker)
        rows = self.get("/categories").json()
        self.assertEqual([(c["prefix"], c["review_route"], c["groups"], c["has_documents"]) for c in rows], [("FN", None, [], False), ("GN", None, [], False)])
        self.assertEqual([(c["needs_review"], c["review_route_name"]) for c in rows], [(True, "ซื้อ"), (False, "")])  # only the name; the steps and ids stay hidden
        self.login(self.manager)
        fn = self.get("/categories").json()[0]
        self.assertTrue(fn["needs_review"])
        self.assertEqual((fn["review_route"], [g["name"] for g in fn["groups"]], fn["has_documents"]), ({"id": self.route.pk, "name": "ซื้อ"}, ["ฝ่ายบัญชี"], False))
        self.draft()
        self.assertTrue(self.get("/categories").json()[0]["has_documents"])
        services.update_category(self.manager, self.gn, {"is_active": False})
        self.assertEqual(len(self.get("/categories").json()), 1)
        self.assertEqual(len(self.get("/categories", all=1).json()), 2)
        self.login(self.maker)
        self.assertEqual(len(self.get("/categories", all=1).json()), 1)  # all=1 only for managers

    def test_category_options_for_a_documents_manager_without_review_access(self):
        from core.models import Level
        from .base import access

        docs_admin = self.user("docs_admin", access("ธุรการเอกสาร", docs=Level.MANAGE))
        self.login(docs_admin)
        self.assertEqual(self.get("/categories", all=1).status_code, 200)
        self.assertEqual(self.client.get("/api/reviews/routes").status_code, 403)  # no review access at all
        r = self.get("/category-options")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertIn("ฝ่ายบัญชี", [g["name"] for g in body["groups"]])
        self.assertEqual([(x["id"], x["name"], x["is_active"]) for x in body["routes"]], [(self.route.pk, "ซื้อ", True)])
        self.login(self.maker)  # USE is not enough
        self.assert_error(self.get("/category-options"), 403, "forbidden")
        self.client.logout()
        self.assertEqual(self.get("/category-options").status_code, 401)

    def test_create_and_patch_errors(self):
        self.login(self.manager)
        r = self.post("/categories", {"name": "จัดซื้อ", "prefix": "PO", "group_ids": [self.accounting.pk], "review_route_id": self.route.pk, "order": 3})
        self.assertEqual(r.status_code, 201, r.content)
        c = r.json()
        self.assertEqual((c["prefix"], c["order"], c["review_route"]["id"], c["is_active"]), ("PO", 3, self.route.pk, True))
        self.assert_error(self.post("/categories", {"name": "จัดซื้อ", "prefix": "XX"}), 400, "name_taken", "name")
        self.assert_error(self.post("/categories", {"name": "x", "prefix": "po"}), 400, "prefix_invalid", "prefix")
        self.assert_error(self.post("/categories", {"name": "x", "prefix": "PO"}), 400, "prefix_taken", "prefix")
        self.assert_error(self.post("/categories", {"name": "x", "prefix": "MR"}), 400, "prefix_reserved", "prefix")
        r = self.patch(f"/categories/{c['id']}", {"prefix": "PX", "review_route_id": None, "is_active": False})
        self.assertEqual((r.json()["prefix"], r.json()["review_route"], r.json()["is_active"]), ("PX", None, False))
        self.draft()
        self.assert_error(self.patch(f"/categories/{self.fn.pk}", {"prefix": "ZZ"}), 400, "prefix_locked", "prefix")
        self.assert_error(self.patch("/categories/99999", {"name": "x"}), 404, "not_found")


class IntegrationWithCoreTests(ApiBase):
    def test_me_lists_the_module_and_the_department(self):
        self.login(self.maker)
        me = self.client.get("/api/me").json()
        mods = {m["key"]: m for m in me["modules"]}
        self.assertEqual((mods["documents"]["path"], mods["documents"]["level"], mods["documents"]["ready"]), ("/documents/", 2, True))
        self.assertIn("department", me)
        self.login(self.nobody)
        self.assertNotIn("documents", {m["key"] for m in self.client.get("/api/me").json()["modules"]})

    def test_my_work_boxes(self):
        d = self.create_as(self.maker)
        sent = self.create()
        self.post(f"/documents/{sent['number']}/submit", {"updated_at": sent["updated_at"]})
        back = self.create()
        self.post(f"/documents/{back['number']}/submit", {"updated_at": back["updated_at"]})
        self.decide(self.sup, Document.objects.get(number=back["number"]), "changes", comment="แก้")
        sections = {s["key"]: s for s in self.client.get("/api/me/work").json() if s["module"] == "documents"}
        self.assertEqual({k: s["count"] for k, s in sections.items()}, {"changes_needed": 1, "my_drafts": 1, "in_review": 1})
        self.assertEqual(sections["changes_needed"]["tone"], "danger")
        self.assertEqual(sections["my_drafts"]["items"][0]["number"], d["number"])
        item = sections["in_review"]["items"][0]
        self.assertEqual((item["number"], item["current_step"], item["waiting_on"], item["url"]), (sent["number"], "หัวหน้างาน", ["Sup"], f"/documents/doc.html?no={sent['number']}"))
        self.login(self.viewer)  # VIEW only: nothing to do here
        self.assertEqual([s for s in self.client.get("/api/me/work").json() if s["module"] == "documents"], [])

    def test_notification_points_to_the_document_page(self):
        d = self.create_as(self.maker)
        self.post(f"/documents/{d['number']}/submit", {"updated_at": d["updated_at"]})
        self.decide(self.sup, Document.objects.get(number=d["number"]), "changes", comment="แก้ด้วย")
        self.login(self.maker)
        n = [x for x in self.client.get("/api/notifications").json()["items"] if x["module"] == "documents"][0]
        self.assertEqual((n["code"], n["url"], n["params"]["number"], n["params"]["note"]), ("documents.changes", f"/documents/doc.html?no={d['number']}", d["number"], "แก้ด้วย"))
        self.assertEqual(Notification.objects.filter(module="documents").count(), 1)

    def test_amount_goes_through_json_as_text(self):
        self.login(self.maker)
        d = self.create(data={"amount_1": "1234567.891"})
        self.assertEqual((d["amount"], d["data"]["amount_1"]), ("1234567.89", "1234567.89"))
        self.assertEqual(Document.objects.get(number=d["number"]).amount, Decimal("1234567.89"))


class ListQueryCountTests(ApiBase):
    """GET /documents costs the same number of queries for 5 rows as for 25 (no N+1)."""

    def _make(self, n):
        for i in range(n):
            self.submit(self.draft(self.maker if i % 2 else self.maker2, title=f"เอกสาร {i}"), user=self.maker if i % 2 else self.maker2)

    def _count(self, user, **params):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.login(user)
        self.get("/documents", scope="all", size=100)  # warm caches (content types, sessions...)
        with CaptureQueriesContext(connection) as ctx:
            r = self.get("/documents", scope="all", size=100, **params)
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx), r.json()

    def test_query_count_is_constant(self):
        for who in ("acc1", "sup", "viewer"):
            Document.objects.all().delete()
            self._make(5)
            user = getattr(self, who)
            small, body5 = self._count(user)
            self._make(20)
            big, body25 = self._count(user)
            if who != "viewer":  # a plain viewer sees nothing of other people's documents
                self.assertEqual((len(body5["items"]), len(body25["items"])), (5, 25), who)
                self.assertTrue(any(i["waiting"] for i in body25["items"]))
                self.assertTrue(all("download" in i["actions"] for i in body25["items"]))
            self.assertEqual(small, big, f"{who}: {small} queries for 5 rows, {big} for 25")
