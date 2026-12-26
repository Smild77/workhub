"""Work recorded after the fact (the log form), the cost field and the machine record sheet."""

import io
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib import admin
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.errors import Conflict
from core.models import Attachment, AuditLog, Notification
from maintenance import selectors, services, work
from maintenance.models import LogSheetHeading, Machine, Ticket, TicketEvent

from .base import Base
from .test_api import API, ApiBase, photo

S = Ticket.Status


class LogBase(Base):
    def data(self, **kw):
        data = {
            "machine": self.machine,
            "location": "",
            "work_date": timezone.localdate(),
            "title": "ครบระยะเปลี่ยนไส้กรอง",
            "action_taken": "เปลี่ยนไส้กรอง 1 ชิ้น",
            "cost": "100",
        }
        data.update(kw)
        return data

    def log(self, user=None, **kw):
        return services.log_repair(user or self.tech, self.data(**kw))

    def codes(self, user):
        return [n.code for n in self.notifications_for(user)]

    def assertInvalid(self, code, field, func, *args, **kw):
        with self.assertRaises(ValidationError) as ctx:
            func(*args, **kw)
        self.assertEqual((ctx.exception.code, ctx.exception.params["field"]), (code, field))


class LogServiceTests(LogBase):
    def test_log_starts_at_done(self):
        t = self.log(work_date=timezone.localdate() - timedelta(days=3))
        t.refresh_from_db()
        self.assertEqual((t.status, t.reporter, t.assignee, t.priority), (S.DONE, self.tech, self.tech, 2))
        self.assertTrue(t.is_log)
        self.assertEqual(t.cost, Decimal("100.00"))
        self.assertIsNotNone(t.done_at)
        self.assertEqual((t.accepted_at, t.started_at, t.closed_at), (None, None, None))
        self.assertEqual(timezone.localdate(t.created_at), timezone.localdate())
        self.assertRegex(t.number, r"^MR-\d{4}-0001$")
        event = t.events.get()
        self.assertEqual((event.kind, event.code, event.to_status), ("created", "logged", "done"))
        self.assertTrue(AuditLog.objects.filter(action="ticket_log").exists())
        self.assertEqual(self.codes(self.chief), ["maintenance.logged"])
        self.assertEqual(
            self.notifications_for(self.chief)[0].params,
            {"number": t.number, "title": t.title, "place": "CNC-01 · CNC", "actor": "Tech"},
        )
        self.assertEqual(self.codes(self.tech), [])
        self.assertEqual(self.codes(self.tech2), [])

    def test_who_can_log(self):
        for user in (self.reporter, self.boss, self.nobody):
            with self.assertRaises(PermissionDenied):
                self.log(user)
        self.assertFalse(Ticket.objects.exists())
        self.log(self.tech)
        self.log(self.chief)

    def test_validation_writes_nothing(self):
        today = timezone.localdate()
        cases = [
            ("required", "work_date", {"work_date": None}),
            ("work_date_future", "work_date", {"work_date": today + timedelta(days=1)}),
            ("invalid_date", "work_date", {"work_date": date(1999, 12, 31)}),
            ("required", "title", {"title": " \n "}),
            ("too_long", "title", {"title": "x" * 151}),
            ("action_taken_required", "action_taken", {"action_taken": "  "}),
            ("too_long", "action_taken", {"action_taken": "x" * 2001}),
            ("invalid_number", "cost", {"cost": "abc"}),
            ("too_large", "cost", {"cost": "10000000000"}),
            ("place_required", "location", {"machine": None}),
        ]
        for code, field, change in cases:
            self.assertInvalid(code, field, self.log, **change)
        self.assertFalse(Ticket.objects.exists())
        self.assertFalse(Notification.objects.exists())
        self.log(work_date=date(2000, 1, 1), action_taken="x" * 2000, title="x" * 150)
        self.assertRegex(Ticket.objects.get().number, r"-0001$")  # no number was used up

    def test_today_is_the_local_date(self):
        # 00:30 in Bangkok is still the day before in UTC.
        now = timezone.make_aware(datetime(2026, 3, 10, 0, 30))
        with mock.patch("django.utils.timezone.now", return_value=now):
            t = self.log(work_date=date(2026, 3, 10))
            self.assertInvalid("work_date_future", "work_date", self.log, work_date=date(2026, 3, 11))
        row = selectors.machine_log(self.machine, self.tech)["rows"][0]
        self.assertEqual((row["number"], row["date"]), (t.number, date(2026, 3, 10)))

    def test_cost_parsing(self):
        good = {
            "": None, "  ": None, None: None, "0": "0.00", "5": "5.00", "2,345.50": "2345.50",
            " 2 345.5 ": "2345.50", "๒,๓๔๕.๕๐": "2345.50", "9,999,999,999.99": "9999999999.99",
        }
        for text, expected in good.items():
            value = services._clean_cost(text)
            self.assertEqual(None if value is None else str(value), expected, repr(text))
        for text in ["-1", "+1", "1e5", "nan", "inf", "1.234", ".5", "5.", "1.2.3", "12บาท", "²"]:
            self.assertInvalid("invalid_number", "cost", services._clean_cost, text)
        for text in ["10000000000", "9" * 60]:
            self.assertInvalid("too_large", "cost", services._clean_cost, text)

    def test_text_is_tidied(self):
        t = self.log(title="  ปั๊ม \n  ดัง ", action_taken="ข้อ 1\r\nข้อ 2\r\n", machine=None, location=" โรง 2 ")
        self.assertEqual((t.title, t.action_taken, t.location), ("ปั๊ม ดัง", "ข้อ 1\nข้อ 2", "โรง 2"))

    def test_notification_falls_back_to_superusers(self):
        admin = self.user("root")
        admin.is_superuser = True
        admin.save()
        self.log(self.tech)
        self.assertEqual(self.codes(admin), [])  # there is a manager
        self.log(self.chief)  # the only manager is the author
        self.assertEqual(self.codes(admin), ["maintenance.logged"])
        self.assertEqual(self.codes(self.chief), ["maintenance.logged"])  # only the first one

    def test_rules(self):
        t = self.log()
        self.assertEqual(services.action_keys(self.tech, t), ["cancel", "edit", "comment", "upload"])
        self.assertEqual(services.action_keys(self.chief, t), ["verify", "reject", "cancel", "edit", "comment", "upload"])
        for user in (self.tech, self.chief):
            for key in ("accept", "start", "wait_parts", "complete"):
                with self.assertRaises(PermissionDenied):
                    services.perform(t, user, key, report={"action_taken": "x"})
        with self.assertRaises(PermissionDenied):
            services.assign(t, self.chief, self.tech2)
        with self.assertRaises(PermissionDenied):
            services.update_ticket(t, self.chief, {"title": "x"})
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.tech, "verify")
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.tech2, "cancel", note="x")

    def test_a_managers_own_log_needs_another_checker(self):
        t = self.log(self.chief)
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.chief, "verify")
        Ticket.objects.filter(pk=t.pk).update(assignee=self.tech)  # changed in the admin
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.chief, "verify")

    def test_verify(self):
        t = self.log()
        t = services.perform(t, self.chief, "verify")
        self.assertEqual(t.status, S.CLOSED)
        event = t.events.last()
        self.assertEqual((event.code, event.params), ("verify", {}))
        self.assertEqual(self.codes(self.tech), ["maintenance.log_checked"])
        note = self.notifications_for(self.tech)[0]
        self.assertEqual(set(note.params), {"number", "title", "actor"})
        self.assertIn("Chief ตรวจ", note.message)
        with self.assertRaises(Conflict):
            services.update_log(t, self.tech, self.data())
        with self.assertRaises(Conflict):
            services.perform(t, self.tech, "cancel", note="x")

    def test_sent_back_edited_and_sent_again(self):
        t = self.log()
        t = services.perform(t, self.chief, "reject", note="ยอดไม่ตรง")
        self.assertEqual((t.status, t.done_at), (S.IN_PROGRESS, None))
        self.assertEqual(t.events.last().params, {"log": True})
        self.assertEqual(self.codes(self.tech), ["maintenance.rejected"])
        self.assertEqual(services.action_keys(self.tech, t), ["cancel", "edit", "comment", "upload"])

        t = services.update_log(t, self.tech, self.data(cost="200"))
        self.assertEqual((t.status, t.cost, t.reopen_count), (S.DONE, Decimal("200.00"), 1))
        self.assertIsNotNone(t.done_at)
        edited, resent = list(t.events.order_by("id"))[-2:]
        self.assertEqual((edited.code, edited.params), ("edited", {"fields": ["cost"]}))
        self.assertEqual(
            (resent.kind, resent.code, resent.from_status, resent.to_status),
            ("status", "log_resent", "in_progress", "done"),
        )
        self.assertEqual(self.codes(self.chief), ["maintenance.logged", "maintenance.logged"])

    def test_resend_without_changes(self):
        t = services.perform(self.log(), self.chief, "reject", note="ดูใหม่")
        t = services.update_log(t, self.tech, self.data())
        self.assertEqual(t.status, S.DONE)
        self.assertEqual(t.events.last().code, "log_resent")
        self.assertFalse(t.events.filter(code="edited").exists())

    def test_unchanged_save_writes_nothing(self):
        t = self.log()
        before = (t.events.count(), AuditLog.objects.count(), Ticket.objects.get().updated_at)
        services.update_log(t, self.tech, self.data(cost="100.00"))
        self.assertEqual(before, (t.events.count(), AuditLog.objects.count(), Ticket.objects.get().updated_at))

    def test_update_fields_and_roles(self):
        t = self.log()
        with self.assertRaises(PermissionDenied):
            services.update_log(t, self.tech2, self.data())
        yesterday = timezone.localdate() - timedelta(days=1)
        t = services.update_log(
            t, self.chief, self.data(work_date=yesterday, action_taken="ใหม่", cost="", title="อื่น", location="x")
        )
        self.assertEqual(t.events.last().params["fields"], ["title", "location", "work_date", "action_taken", "cost"])
        self.assertIsNone(t.cost)
        self.assertEqual(t.assignee, self.tech)
        with self.assertRaises(PermissionDenied):
            services.update_log(self.ticket(), self.chief, self.data())

    def test_cancel(self):
        t = self.log()
        self.assertInvalid("note_required", "note", services.perform, t, self.tech, "cancel")
        t = services.perform(t, self.tech, "cancel", note="บันทึกซ้ำ")
        self.assertEqual(t.status, S.CANCELLED)
        self.assertEqual(selectors.machine_log(self.machine, self.tech)["rows"], [])
        with self.assertRaises(Conflict):
            services.update_log(t, self.tech, self.data())

    def test_cancel_after_sent_back(self):
        t = services.perform(self.log(), self.chief, "reject", note="x")
        self.assertEqual(services.perform(t, self.chief, "cancel", note="x").status, S.CANCELLED)

    def test_machine_action(self):
        self.assertIn("log", services.machine_action_keys(self.tech, self.machine))
        self.assertIn("log", services.machine_action_keys(self.chief, self.machine))
        self.assertNotIn("log", services.machine_action_keys(self.reporter, self.machine))
        self.machine.is_active = False
        self.assertNotIn("log", services.machine_action_keys(self.chief, self.machine))

    def test_complete_stores_cost(self):
        t = self.ticket()
        for step in ("accept", "start"):
            t = services.perform(t, self.tech, step)
        self.assertInvalid("invalid_number", "cost", services.complete, t, self.tech, {"action_taken": "x", "cost": "?"})
        t.refresh_from_db()
        self.assertEqual(t.status, S.IN_PROGRESS)
        t = services.complete(t, self.tech, {"action_taken": "x", "cost": "1,000"})
        self.assertEqual(t.cost, Decimal("1000.00"))
        t = services.perform(t, self.reporter, "reject", note="x")
        t = services.complete(t, self.tech, {"action_taken": "x"})
        self.assertIsNone(t.cost)


class NumbersTests(LogBase):
    def test_kpi_and_stats(self):
        old = timezone.localdate() - timedelta(days=200)
        self.log()
        closed = services.perform(self.log(work_date=old), self.chief, "verify")
        kpi = selectors._kpi()
        self.assertEqual((kpi["today"], kpi["avg_repair_hours"]), (0, None))
        self.assertEqual((kpi["waiting_verify"], kpi["closed_today"]), (1, 1))
        self.assertEqual(selectors._dashboard()["top_machines"], [])
        stats = selectors.machine_stats(self.machine)
        self.assertEqual((stats["total"], stats["last_90"]), (2, 1))  # by the date of work
        self.ticket()
        self.assertEqual(selectors._kpi()["today"], 1)
        self.assertEqual(selectors._dashboard()["top_machines"][0]["count"], 1)
        self.assertEqual(selectors.machine_stats(self.machine)["last_90"], 2)
        self.assertTrue(closed.pk)

    def test_dashboard_cache_is_cleared(self):
        cache.set(selectors.DASHBOARD_KEY, "stale")
        t = self.log()
        self.assertIsNone(cache.get(selectors.DASHBOARD_KEY))
        cache.set(selectors.DASHBOARD_KEY, "stale")
        services.update_log(t, self.tech, self.data(cost="1"))
        self.assertIsNone(cache.get(selectors.DASHBOARD_KEY))

    def sections(self, user, level):
        return {s.key: [t.number for t in s.items] for s in work.my_work(user, level)}

    def test_my_work(self):
        mine = self.log(self.tech)
        chiefs = self.log(self.chief)
        sent_back = services.perform(self.log(self.tech), self.chief, "reject", note="x")
        own_report = self.ticket()
        for step in ("accept", "start"):
            own_report = services.perform(own_report, self.tech2, step)
        services.complete(own_report, self.tech2, {"action_taken": "x"})

        tech = self.sections(self.tech, 2)
        self.assertEqual(tech["to_verify"], [])
        self.assertEqual(tech["assigned_to_me"], [sent_back.number])
        self.assertEqual(tech["reported_by_me"], [])
        chief = self.sections(self.chief, 3)
        self.assertEqual(chief["to_verify"], [mine.number])  # not their own, not other people's reports
        self.assertNotIn(chiefs.number, chief["to_verify"])
        self.assertEqual(self.sections(self.reporter, 2)["to_verify"], [own_report.number])
        self.assertTrue(work.work_item(mine)["is_log"])
        self.assertFalse(work.work_item(own_report)["is_log"])


class SheetTests(LogBase):
    def test_rows(self):
        today = timezone.localdate()
        last_year = date(today.year - 1, 6, 1)
        old = services.perform(self.log(work_date=last_year, cost="0.50"), self.chief, "verify")
        waiting = self.log(cost=None)
        repair = self.ticket()
        for step in ("accept", "start"):
            repair = services.perform(repair, self.tech2, step)
        repair = services.complete(repair, self.tech2, {"action_taken": "a", "cause": "c", "parts_used": "p", "cost": "20"})
        services.perform(self.log(), self.tech, "cancel", note="x")
        self.ticket()  # unfinished
        self.log(machine=None, location="ลาน")
        Attachment.objects.create(
            content_object=waiting, module="maintenance", original_name="a.pdf", size=1, file="a.pdf"
        )

        data = selectors.machine_log(self.machine, self.chief)
        self.assertEqual([r["number"] for r in data["rows"]], [old.number, waiting.number, repair.number])
        self.assertEqual(data["total_cost"], "20.50")
        self.assertEqual(data["years"], [today.year, today.year - 1])
        first, second, third = data["rows"]
        self.assertEqual((first["worker"], first["checker"], first["cost"]), ("Tech", "Chief", "0.50"))
        self.assertIsNotNone(first["checked_at"])
        self.assertEqual((second["checker"], second["checked_at"], second["cost"], second["files"]), ("", None, None, 1))
        self.assertIn("verify", second["actions"])
        self.assertEqual((third["date"], third["cause"], third["parts_used"], third["is_log"]), (today, "c", "p", False))
        self.assertEqual(third["worker"], "Tech2")

        one = selectors.machine_log(self.machine, self.chief, today.year - 1)
        self.assertEqual(([r["number"] for r in one["rows"]], one["total_cost"]), ([old.number], "0.50"))
        self.assertEqual(one["years"], data["years"])
        empty = selectors.machine_log(self.machine, self.chief, 1990)
        self.assertEqual((empty["rows"], empty["total_cost"], empty["year"]), ([], "0.00", 1990))

    def test_total_and_count_ignore_the_row_limit(self):
        year = timezone.localdate().year
        for cost in ("10", "20.25", None):
            t = self.log(cost=cost)
        Attachment.objects.bulk_create(  # two files must not count an amount twice
            Attachment(content_object=t, module="maintenance", original_name=n, size=1, file=n)
            for n in ("a.pdf", "b.pdf")
        )
        self.log(cost="5", work_date=date(year - 1, 6, 1))
        with mock.patch.object(selectors, "SHEET_MAX_ROWS", 2):
            every = selectors.machine_log(self.machine, self.chief)
            one = selectors.machine_log(self.machine, self.chief, year)
        self.assertEqual((len(every["rows"]), every["count"], every["total_cost"]), (2, 4, "35.25"))
        self.assertEqual((len(one["rows"]), one["count"], one["total_cost"]), (2, 3, "30.25"))
        none = selectors.machine_log(self.machine, self.chief, 1990)
        self.assertEqual((none["count"], none["total_cost"]), (0, "0.00"))

    def test_suggestions_skip_texts_too_long_to_save(self):
        self.log(title="ยาว", action_taken="ใช้ได้", work_date=timezone.localdate() - timedelta(days=1))
        for number, title, text in [("X-1", "ยาว", "x" * 2001), ("X-2", "ยาวอย่างเดียว", "x" * 2001),
                                    ("X-3", "พอดี", "y\r\n" * 999 + "yy")]:
            Ticket.objects.create(
                number=number, title=title, action_taken=text, machine=self.machine, reporter=self.tech,
                status=S.CLOSED, done_at=timezone.now(),
            )
        found = {s["title"]: s["action_taken"] for s in selectors.suggestions("CNC-01")}
        self.assertEqual(set(found), {"ยาว", "พอดี"})
        self.assertEqual(found["ยาว"], "ใช้ได้")
        self.assertEqual(len(found["พอดี"]), 2000)

    def test_nobody_assigned_and_no_full_name(self):
        nameless = self.user("plain", *self.chief.groups.all())
        nameless.first_name = ""
        nameless.save()
        t = services.perform(self.log(), nameless, "verify")
        Ticket.objects.filter(pk=t.pk).update(assignee=None)
        row = selectors.machine_log(self.machine, self.chief)["rows"][0]
        self.assertEqual((row["worker"], row["checker"]), ("", "plain"))

    def test_query_count_does_not_grow(self):
        def make(n):
            for _ in range(n):
                services.perform(self.log(), self.chief, "verify")
                self.log()

        def count():
            user = type(self.chief).objects.get(pk=self.chief.pk)  # no cached levels
            with CaptureQueriesContext(connection) as ctx:
                selectors.machine_log(self.machine, user)
            return len(ctx.captured_queries)

        make(3)
        Ticket.objects.filter(pk=Ticket.objects.last().pk).delete()  # 5 rows
        few = count()
        make(10)
        self.assertEqual(len(selectors.machine_log(self.machine, self.chief)["rows"]), 25)
        self.assertEqual(count(), few)

    def test_suggestions(self):
        day = timezone.localdate()
        for i, (title, action) in enumerate(
            [("Filter", "old"), ("filter ", "new"), ("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")]
        ):
            self.log(title=title, action_taken=action, work_date=day - timedelta(days=10 - i))
        self.log(title="FILTER", action_taken="older still", work_date=day - timedelta(days=100))
        Ticket.objects.create(number="X-1", title="E", machine=self.machine, reporter=self.tech, status=S.CLOSED)
        self.ticket(title="unfinished")
        with self.assertNumQueries(1):
            found = selectors.suggestions("cnc-01")
        self.assertEqual([s["title"] for s in found], ["filter", "D", "C", "B"])
        self.assertEqual(found[0]["action_taken"], "new")
        self.assertEqual((selectors.suggestions(""), selectors.suggestions("NOPE")), ([], []))


class LogApiTests(ApiBase, LogBase):
    def payload(self, **kw):
        data = {
            "machine": "cnc-01",
            "location": "",
            "work_date": timezone.localdate().isoformat(),
            "title": "ครบระยะเปลี่ยนไส้กรอง",
            "action_taken": "เปลี่ยนไส้กรอง 1 ชิ้น",
            "cost": "2,345.50",
        }
        data.update(kw)
        return data

    def create(self, **kw):
        self.login(self.tech)
        r = self.form("/logs", self.payload(**kw))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def put(self, path, data):
        return self.client.put(
            API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self._csrf()
        )

    def test_access(self):
        t = self.log()
        calls = [
            ("get", "/logs/options", "view"),
            ("put", "/logs/heading", "manage"),
            ("post", "/logs", "use"),
            ("post", f"/logs/{t.number}", "use"),
            ("get", "/machines/CNC-01/log", "view"),
        ]

        def call(method, path):
            if method == "get":
                return self.get(path)
            return self.put(path, {}) if method == "put" else self.form(path, self.payload())

        for method, path, _ in calls:
            self.assertEqual(call(method, path).status_code, 401, path)
        self.login(self.nobody)
        for method, path, _ in calls:
            self.assertEqual(call(method, path).status_code, 403, path)
        self.login(self.boss)
        for method, path, level in calls:
            self.assertEqual(call(method, path).status_code, 200 if level == "view" else 403, path)
        self.login(self.reporter)  # production staff: USE, but not a technician
        for method, path, level in calls:
            if level != "view":
                self.assertEqual(call(method, path).status_code, 403, path)
        self.login(self.tech)
        self.assertEqual(call("put", "/logs/heading").status_code, 403)
        for user in (self.tech, self.chief):
            self.login(user)
            self.assertEqual(self.form("/logs", self.payload()).status_code, 201)

    def test_csrf(self):
        self.login(self.tech)
        r = self.client.post(API + "/logs", self.payload())
        self.assertEqual((r.status_code, r.json()["code"]), (403, "csrf_failed"))

    def test_create_and_shape(self):
        self.login(self.tech)
        r = self.form("/logs", self.payload(), files=[photo("receipt.jpg")])
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["status"], d["is_log"], d["work_date"]), ("done", True, timezone.localdate().isoformat()))
        self.assertEqual(
            d["report"],
            {"cause": "", "action_taken": "เปลี่ยนไส้กรอง 1 ชิ้น", "parts_used": "", "work_minutes": None, "cost": "2345.50"},
        )
        self.assertEqual([f["kind"] for f in d["files"]], ["after"])
        self.assertEqual(self.get("/tickets").json()["items"][0]["is_log"], True)

    def test_errors(self):
        self.login(self.tech)
        for change, code, field in [
            ({"work_date": ""}, "required", "work_date"),
            ({"cost": "1e5"}, "invalid_number", "cost"),
            ({"machine": "NOPE"}, "machine_not_found", "machine"),
            ({"machine": ""}, "place_required", "location"),
        ]:
            r = self.form("/logs", self.payload(**change))
            self.assertEqual((r.status_code, r.json()["code"], r.json()["errors"][0]["field"]), (400, code, field))
        r = self.form("/logs", self.payload(work_date="31/12/2026"))
        self.assertEqual((r.status_code, r.json()["code"]), (422, "invalid_input"))

    def test_bad_file_leaves_nothing(self):
        self.login(self.tech)
        r = self.form("/logs", self.payload(), files=[photo(), SimpleUploadedFile("run.exe", b"MZ")])
        self.assertEqual((r.status_code, r.json()["code"]), (400, "invalid_file_type"))
        self.assertFalse(Ticket.objects.exists())
        self.assertFalse(Attachment.objects.exists())
        t = services.perform(self.log(), self.chief, "reject", note="x")
        r = self.form(f"/logs/{t.number}", self.payload(), files=[SimpleUploadedFile("run.exe", b"MZ")])
        self.assertEqual(r.status_code, 400)
        t.refresh_from_db()
        self.assertEqual((t.status, t.cost), (S.IN_PROGRESS, Decimal("100.00")))
        with override_settings(WORKHUB_MAX_UPLOAD_MB=0):
            r = self.form(f"/logs/{t.number}", self.payload(), files=[photo()])
        self.assertEqual(r.json()["code"], "file_too_large")

    def test_edit_and_retired_machine(self):
        no = self.create()["number"]
        Machine.objects.filter(pk=self.machine.pk).update(is_active=False)
        r = self.form(f"/logs/{no}", self.payload(cost=""), files=[photo()])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["machine_code"], d["report"]["cost"], len(d["files"])), ("CNC-01", None, 1))
        self.assertEqual(d["events"][-1]["params"], {"fields": ["cost"]})
        r = self.form("/logs", self.payload())  # a new one cannot pick it
        self.assertEqual(r.json()["code"], "machine_not_found")

    def test_http_flow_and_refusals(self):
        no = self.create()["number"]
        r = self.patch(f"/tickets/{no}", {"title": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.form(f"/tickets/{no}/complete", {"action_taken": "x"}).status_code, 403)
        self.assertEqual(self.post(f"/tickets/{no}/actions/accept").status_code, 403)
        self.assertEqual(self.post(f"/tickets/{no}/actions/verify").status_code, 403)
        self.login(self.chief)
        stamp = {"updated_at": self.get(f"/tickets/{no}").json()["updated_at"]}
        self.assertEqual(self.post(f"/tickets/{no}/actions/verify", stamp).json()["status"], "closed")
        r = self.post(f"/tickets/{no}/actions/verify")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))
        r = self.form(f"/logs/{no}", self.payload())
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))
        self.assertEqual(self.form("/logs/MR-0-0", self.payload()).status_code, 404)
        normal = self.ticket()
        self.assertEqual(self.form(f"/logs/{normal.number}", self.payload()).status_code, 403)

    def test_checker_only_signs_what_was_seen(self):
        no = self.create()["number"]
        self.login(self.chief)
        row = self.get("/machines/CNC-01/log").json()["rows"][0]
        stale = row["updated_at"]
        self.assertEqual(self.get(f"/tickets/{no}").json()["updated_at"], stale)

        self.login(self.tech)
        self.assertEqual(self.form(f"/logs/{no}", self.payload(cost="9,000")).status_code, 200)
        self.login(self.chief)
        r = self.post(f"/tickets/{no}/actions/verify", {"updated_at": stale})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "entry_changed"))
        t = Ticket.objects.get(number=no)
        self.assertEqual((t.status, t.closed_at), (S.DONE, None))
        self.assertFalse(t.events.filter(code="verify").exists())
        self.assertNotIn("maintenance.log_checked", self.codes(self.tech))

        for body in (None, {}, {"updated_at": None}):
            r = self.post(f"/tickets/{no}/actions/verify", body)
            self.assertEqual(
                (r.status_code, r.json()["code"], r.json()["errors"][0]["field"]), (400, "required", "updated_at")
            )

        # A comment after loading changes nothing that gets signed.
        fresh = self.get(f"/tickets/{no}").json()["updated_at"]
        services.add_comment(Ticket.objects.get(number=no), self.tech, "แนบใบเสร็จแล้ว")
        r = self.post(f"/tickets/{no}/actions/verify", {"updated_at": fresh})
        self.assertEqual((r.status_code, r.json()["status"]), (200, "closed"), r.content)

    def test_missing_stamp_comes_after_role_and_state(self):
        no = self.create()["number"]
        self.assertEqual(self.post(f"/tickets/{no}/actions/verify").status_code, 403)  # the author
        services.perform(Ticket.objects.get(number=no), self.chief, "verify")  # no stamp: internal callers
        self.login(self.chief)
        r = self.post(f"/tickets/{no}/actions/verify")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "status_changed"))

    def test_normal_ticket_needs_no_stamp(self):
        t = self.ticket()
        for step in ("accept", "start"):
            t = services.perform(t, self.tech, step)
        services.complete(t, self.tech, {"action_taken": "x"})
        self.login(self.reporter)
        r = self.post(f"/tickets/{t.number}/actions/verify", {"updated_at": "2001-01-01T00:00:00+07:00"})
        self.assertEqual(r.json()["status"], "closed", r.content)

    def test_complete_cost(self):
        t = self.ticket()
        for step in ("accept", "start"):
            t = services.perform(t, self.tech, step)
        self.login(self.tech)
        r = self.form(f"/tickets/{t.number}/complete", {"action_taken": "x", "cost": "1,450"})
        self.assertEqual(r.json()["report"]["cost"], "1450.00")
        self.assertIsNone(r.json()["work_date"])

    def test_options_and_heading(self):
        self.login(self.boss)
        self.assertEqual(
            self.get("/logs/options").json(),
            {"can_log": False, "can_edit_heading": False, "heading": {"title": "", "form_no": ""}, "suggestions": []},
        )
        self.login(self.chief)
        r = self.put("/logs/heading", {"title": " บันทึกซ่อม ", "form_no": " FM-TEST-01 "})
        self.assertEqual(r.json(), {"title": "บันทึกซ่อม", "form_no": "FM-TEST-01"})
        self.put("/logs/heading", {"title": "ใหม่", "form_no": "FM-TEST-02"})
        self.assertEqual(LogSheetHeading.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action="log_heading").count(), 2)
        for field, size in (("title", 121), ("form_no", 41)):
            r = self.put("/logs/heading", {field: "x" * size})
            self.assertEqual((r.json()["code"], r.json()["errors"][0]["field"]), ("too_long", field))
        self.log()
        d = self.get("/logs/options", machine="CNC-01").json()
        self.assertEqual((d["can_log"], d["can_edit_heading"], d["heading"]["form_no"]), (True, True, "FM-TEST-02"))
        self.assertEqual(set(d["suggestions"][0]), {"title", "action_taken"})

    def test_sheet(self):
        self.log()
        self.login(self.boss)
        d = self.get("/machines/cnc-01/log").json()
        self.assertEqual(set(d), {"machine", "heading", "years", "year", "rows", "total_cost", "count", "actions"})
        self.assertEqual(
            set(d["rows"][0]),
            {"number", "date", "title", "cause", "action_taken", "parts_used", "cost", "worker", "checker",
             "checked_at", "status", "files", "is_log", "updated_at", "actions"},
        )
        self.assertEqual((d["year"], d["total_cost"], d["actions"]), (None, "100.00", []))
        self.assertEqual(self.get("/machines/CNC-01/log", year=timezone.localdate().year).json()["total_cost"], "100.00")
        self.assertEqual(self.get("/machines/CNC-01/log", year="abc").status_code, 422)
        self.assertEqual(self.get("/machines/CNC-01/log", year=100000).status_code, 422)
        self.assertEqual(self.get("/machines/NOPE/log").status_code, 404)
        self.login(self.tech)
        self.assertEqual(self.get("/machines/CNC-01/log").json()["actions"], ["report", "log"])


class AdminTests(LogBase):
    def test_work_date_is_only_editable_on_a_log(self):
        model_admin = admin.site._registry[Ticket]
        request = RequestFactory().get("/")
        self.assertIn("work_date", model_admin.get_readonly_fields(request))
        self.assertIn("work_date", model_admin.get_readonly_fields(request, self.ticket()))
        self.assertNotIn("work_date", model_admin.get_readonly_fields(request, self.log()))
        self.assertIn("number", model_admin.get_readonly_fields(request, self.log()))


class SeedTests(Base):
    @override_settings(DEBUG=True)
    def test_seed_demo_has_logs(self):
        LogSheetHeading.objects.create(title="x")
        call_command("seed_demo", "--reset", stdout=io.StringIO())
        self.assertFalse(LogSheetHeading.objects.exists())
        logs = Ticket.objects.filter(work_date__isnull=False)
        self.assertGreaterEqual(logs.count(), 6)
        self.assertEqual(logs.filter(status=S.DONE).count(), 1)
        self.assertEqual(logs.filter(status=S.IN_PROGRESS).count(), 1)
        self.assertGreaterEqual(logs.filter(status=S.CLOSED).count(), 4)
        self.assertEqual({t.machine.code for t in logs}, {"CMP-01", "RO-01"})
        for t in logs:
            self.assertEqual(timezone.localdate(t.created_at), t.work_date)
            self.assertFalse(t.events.filter(created_at__gt=timezone.now()).exists())
        self.assertTrue(Ticket.objects.filter(work_date=None, cost__isnull=False).exists())
        self.assertTrue(Ticket.objects.filter(work_date=None, cost=None, action_taken__gt="").exists())
