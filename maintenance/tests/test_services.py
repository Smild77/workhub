from datetime import date, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.errors import Conflict
from core.models import AuditLog, Notification
from maintenance import services
from maintenance.models import Machine, Ticket, TicketEvent

from .base import Base

S = Ticket.Status


def code_of(exc_info):
    e = exc_info.exception
    return e.code, (e.params or {}).get("field")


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
        events = list(t.events.all())
        self.assertEqual(events[0].kind, "created")
        self.assertEqual([e.kind for e in events].count("status"), 6)
        self.assertEqual(
            [e.code for e in events],
            ["created", "accept", "start", "wait_parts", "start", "complete", "verify"],
        )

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
        with self.assertRaises(ValidationError) as cm:
            services.perform(t, self.reporter, "cancel", note="  ")
        self.assertEqual(code_of(cm), ("note_required", "note"))
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        with self.assertRaises(ValidationError) as cm:
            services.perform(t, self.tech, "wait_parts", note="")
        self.assertEqual(code_of(cm), ("note_required", "note"))
        t = services.complete(t, self.tech, {"action_taken": "x"})
        with self.assertRaises(ValidationError) as cm:
            services.perform(t, self.reporter, "reject", note="")
        self.assertEqual(code_of(cm), ("note_required", "note"))
        self.assertEqual(Ticket.objects.get(pk=t.pk).status, S.DONE)  # nothing changed

    def test_complete_requires_action_taken(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        t = services.perform(t, self.tech, "start")
        with self.assertRaises(ValidationError) as cm:
            services.complete(t, self.tech, {"action_taken": " "})
        self.assertEqual(code_of(cm), ("action_taken_required", "action_taken"))
        self.assertEqual(Ticket.objects.get(pk=t.pk).status, S.IN_PROGRESS)

    def test_wrong_role_is_forbidden_wrong_state_is_conflict(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.tech2, "start")  # not the assignee, never allowed
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.reporter, "start")
        with self.assertRaises(PermissionDenied):
            services.perform(t, self.tech, "verify")  # technician is not the reporter
        with self.assertRaises(Conflict) as cm:
            services.perform(t, self.tech, "complete", note="")  # right person, wrong status
        self.assertEqual(cm.exception.code, "status_changed")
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

    def test_assignee_can_never_inspect_their_own_job(self):
        # a manager who took the job
        t = self.ticket()
        t = services.perform(t, self.chief, "accept")
        t = services.perform(t, self.chief, "start")
        t = services.complete(t, self.chief, {"action_taken": "x"})
        for key in ("verify", "reject"):
            self.assertFalse(services.can(self.chief, t, key))
            with self.assertRaises(PermissionDenied):
                services.perform(t, self.chief, key, note="n")
        # the reporter fixed it himself (reporter == assignee)
        t2 = self.ticket()
        t2 = services.assign(t2, self.chief, self.reporter)
        t2 = services.perform(t2, self.reporter, "accept")
        t2 = services.perform(t2, self.reporter, "start")
        t2 = services.complete(t2, self.reporter, {"action_taken": "x"})
        self.assertFalse(services.can(self.reporter, t2, "verify"))
        # somebody else's job: the manager may step in, and the timeline says for whom
        t3 = self.ticket()
        t3 = services.perform(t3, self.tech, "accept")
        t3 = services.perform(t3, self.tech, "start")
        t3 = services.complete(t3, self.tech, {"action_taken": "x"})
        services.perform(t3, self.chief, "reject", note="ยังไม่หาย")
        t3 = services.complete(Ticket.objects.get(pk=t3.pk), self.tech, {"action_taken": "y"})
        services.perform(t3, self.reporter, "reject", note="อีกที")
        t3 = services.complete(Ticket.objects.get(pk=t3.pk), self.tech, {"action_taken": "z"})
        services.perform(t3, self.chief, "verify")
        events = {(e.code, e.actor.username): e.params for e in t3.events.filter(code__in=["verify", "reject"])}
        self.assertEqual(events[("reject", "chief")], {"on_behalf_of": "Reporter"})
        self.assertEqual(events[("reject", "reporter")], {})
        self.assertEqual(events[("verify", "chief")], {"on_behalf_of": "Reporter"})

    def test_view_level_can_do_nothing(self):
        t = self.ticket()
        self.assertEqual(services.available_actions(self.boss, t), [])
        self.assertEqual(services.action_keys(self.boss, t), [])
        with self.assertRaises(PermissionDenied):
            services.create_ticket(self.boss, {"title": "x", "location": "y"})

    def test_cancel_only_before_work_starts(self):
        t = self.ticket()
        t = services.perform(t, self.tech, "accept")
        self.assertTrue(services.can(self.reporter, t, "cancel"))
        t = services.perform(t, self.tech, "start")
        self.assertFalse(services.can(self.reporter, t, "cancel"))
        with self.assertRaises(Conflict):
            services.perform(t, self.reporter, "cancel", note="x")

    def test_status_changed_by_someone_else_is_conflict(self):
        t = self.ticket()
        stale = Ticket.objects.get(pk=t.pk)
        services.perform(t, self.tech, "accept")
        with self.assertRaises(Conflict) as cm:
            services.perform(stale, self.tech2, "accept")  # already taken
        self.assertEqual((cm.exception.code, cm.exception.status), ("status_changed", 409))
        with self.assertRaises(Conflict):
            services.perform(stale, self.tech, "accept")  # even the same person: already accepted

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
        self.assertEqual(
            [(e.code, e.params) for e in t.events.filter(kind="assigned")],
            [("assigned", {"assignee": "Tech"}), ("assigned", {"assignee": "Tech2"})],
        )
        services.assign(t, self.chief, None)
        self.assertEqual(t.events.filter(kind="assigned").last().code, "unassigned")

    def test_assignee_needs_use_level(self):
        t = self.ticket()
        for who in (self.boss, self.nobody):
            with self.assertRaises(ValidationError) as cm:
                services.assign(t, self.chief, who)
            self.assertEqual(code_of(cm), ("assignee_not_allowed", "assignee_id"))

    def test_only_manager_can_assign(self):
        t = self.ticket()
        with self.assertRaises(PermissionDenied):
            services.assign(t, self.tech, self.tech2)
        services.perform(t, self.tech, "accept")
        t.refresh_from_db()
        services.perform(t, self.tech, "start")
        services.complete(t, self.tech, {"action_taken": "x"})
        t.refresh_from_db()
        with self.assertRaises(Conflict):  # DONE tickets can no longer be reassigned
            services.assign(t, self.chief, self.tech2)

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

    def test_comment_needs_text_or_files(self):
        t = self.ticket()
        with self.assertRaises(ValidationError) as cm:
            services.add_comment(t, self.reporter, "   ")
        self.assertEqual(code_of(cm), ("comment_empty", "text"))


class CreateAndEditTests(Base):
    def test_place_required(self):
        with self.assertRaises(ValidationError) as cm:
            services.create_ticket(self.reporter, {"title": "x", "machine": None, "location": "  "})
        self.assertEqual(code_of(cm), ("place_required", "location"))
        services.create_ticket(self.reporter, {"title": "x", "machine": None, "location": "ห้องน้ำ"})

    def test_title_required_and_priority_valid(self):
        with self.assertRaises(ValidationError) as cm:
            services.create_ticket(self.reporter, {"title": " ", "location": "x"})
        self.assertEqual(code_of(cm), ("required", "title"))
        with self.assertRaises(ValidationError) as cm:
            services.create_ticket(self.reporter, {"title": "x", "location": "x", "priority": 9})
        self.assertEqual(code_of(cm), ("invalid_choice", "priority"))

    def test_update_changes_only_given_keys_and_records_them(self):
        t = self.ticket(description="old")
        t = services.update_ticket(t, self.reporter, {"title": "ใหม่", "priority": 3, "description": "old"})
        self.assertEqual((t.title, t.priority, t.description), ("ใหม่", 3, "old"))
        self.assertEqual(t.machine, self.machine)  # untouched
        e = t.events.filter(kind="edited").get()
        self.assertEqual((e.code, e.params), ("edited", {"fields": ["title", "priority"]}))
        self.assertIn("แก้ไข", e.text)
        self.assertTrue(AuditLog.objects.filter(action="ticket_edit").exists())

    def test_update_without_change_writes_no_event(self):
        t = self.ticket()
        services.update_ticket(t, self.reporter, {"title": t.title})
        self.assertFalse(t.events.filter(kind="edited").exists())

    def test_update_place_rule(self):
        t = self.ticket()  # has machine, no location
        with self.assertRaises(ValidationError) as cm:
            services.update_ticket(t, self.reporter, {"machine": None})
        self.assertEqual(code_of(cm), ("place_required", "location"))
        services.update_ticket(t, self.reporter, {"machine": None, "location": "หน้าโรงงาน"})
        t.refresh_from_db()
        self.assertIsNone(t.machine)

    def test_update_due_date(self):
        t = self.ticket()
        t = services.update_ticket(t, self.reporter, {"due_date": date(2030, 1, 2)})
        self.assertEqual(t.due_date, date(2030, 1, 2))
        t = services.update_ticket(t, self.reporter, {"due_date": None})
        self.assertIsNone(t.due_date)

    def test_who_can_edit(self):
        t = self.ticket()
        with self.assertRaises(PermissionDenied):
            services.update_ticket(t, self.other, {"title": "x"})
        with self.assertRaises(PermissionDenied):
            services.update_ticket(t, self.tech, {"title": "x"})
        services.update_ticket(t, self.chief, {"title": "x"})
        services.perform(t, self.tech, "accept")
        t.refresh_from_db()
        with self.assertRaises(Conflict):  # reporter may only edit while NEW
            services.update_ticket(t, self.reporter, {"title": "y"})
        services.update_ticket(t, self.chief, {"title": "y"})  # manager can until closed

    def test_resolve_machine(self):
        self.assertEqual(services.resolve_machine("cnc-01"), self.machine)
        self.assertIsNone(services.resolve_machine(""))
        with self.assertRaises(ValidationError) as cm:
            services.resolve_machine("NOPE")
        self.assertEqual(code_of(cm), ("machine_not_found", "machine"))
        Machine.objects.filter(pk=self.machine.pk).update(is_active=False)
        with self.assertRaises(ValidationError):
            services.resolve_machine("CNC-01")
        self.assertEqual(services.resolve_machine("CNC-01", current=self.machine), self.machine)

    def test_urls_point_to_the_frontend(self):
        t = self.ticket()
        self.assertEqual(t.get_absolute_url(), f"/maintenance/ticket.html?no={t.number}")
        self.assertEqual(self.machine.get_absolute_url(), "/maintenance/machine.html?code=CNC-01")
        self.assertEqual(self.machine.report_url(), "/maintenance/new.html?machine=CNC-01")


class MachineServiceTests(Base):
    def test_create_normalises_code_and_audits(self):
        m = services.create_machine(self.chief, {"code": " pk-01 ", "name": "แพ็ค", "location": "A"})
        self.assertEqual((m.code, m.name, m.is_active), ("PK-01", "แพ็ค", True))
        self.assertTrue(AuditLog.objects.filter(action="machine_create").exists())

    def test_invalid_and_duplicate_codes(self):
        for bad in ["", "-X", "a b", "ก-1", "x/y", "_a"]:
            with self.assertRaises(ValidationError, msg=bad) as cm:
                services.create_machine(self.chief, {"code": bad, "name": "n"})
            self.assertEqual(code_of(cm), ("invalid_code", "code"), bad)
        with self.assertRaises(ValidationError) as cm:
            services.create_machine(self.chief, {"code": "cnc-01", "name": "dup"})
        self.assertEqual(code_of(cm), ("code_taken", "code"))

    def test_manage_only(self):
        for who in (self.tech, self.boss, self.reporter):
            with self.assertRaises(PermissionDenied):
                services.create_machine(who, {"code": "X1", "name": "x"})
            with self.assertRaises(PermissionDenied):
                services.update_machine(self.machine, who, {"name": "x"})

    def test_update_partial(self):
        m = services.update_machine(self.machine, self.chief, {"name": "ใหม่", "is_active": False})
        self.assertEqual((m.code, m.name, m.location, m.is_active), ("CNC-01", "ใหม่", "Line A", False))
        with self.assertRaises(ValidationError) as cm:
            services.create_machine(self.chief, {"code": "AB", "name": "ab"})
            services.update_machine(m, self.chief, {"code": "ab"})
        self.assertEqual(code_of(cm), ("code_taken", "code"))
        services.update_machine(m, self.chief, {"code": "cnc-01"})  # own code is fine


class NotificationAndEventCodeTests(Base):
    def test_notification_codes_and_params(self):
        t = self.ticket(priority=Ticket.Priority.URGENT)
        n = self.notifications_for(self.tech)[0]
        self.assertEqual(n.code, "maintenance.new_urgent")
        self.assertEqual(
            n.params,
            {"number": t.number, "title": t.title, "place": t.place, "actor": "Reporter"},
        )
        self.assertEqual(self.notifications_for(self.chief)[0].code, "maintenance.new_urgent")
        self.assertEqual(n.url, f"/maintenance/ticket.html?no={t.number}")

    def test_new_normal(self):
        self.ticket()
        self.assertEqual(self.notifications_for(self.tech)[0].code, "maintenance.new")

    def test_status_codes(self):
        t = self.ticket()
        expect = []

        def step(user, key, target, code, **kw):
            Notification.objects.all().delete()
            services.perform(t, user, key, **kw)
            n = Notification.objects.get(recipient=target)
            expect.append(n.code)
            self.assertEqual(n.code, code)
            self.assertEqual(n.params["number"], t.number)
            self.assertEqual(n.params["title"], t.title)
            self.assertEqual(n.params["actor"], user.first_name)
            return n

        step(self.tech, "accept", self.reporter, "maintenance.accepted")
        step(self.tech, "start", self.reporter, "maintenance.started")
        n = step(self.tech, "wait_parts", self.reporter, "maintenance.waiting_parts", note="x" * 200)
        self.assertEqual(len(n.params["note"]), 80)
        step(self.tech, "start", self.reporter, "maintenance.started")
        Notification.objects.all().delete()
        services.complete(t, self.tech, {"action_taken": "a"})
        self.assertEqual(Notification.objects.get(recipient=self.reporter).code, "maintenance.done")
        n = step(self.reporter, "reject", self.tech, "maintenance.rejected", note="ยังไม่หาย")
        self.assertEqual(n.params["note"], "ยังไม่หาย")
        Notification.objects.all().delete()
        services.complete(t, self.tech, {"action_taken": "a"})
        step(self.reporter, "verify", self.tech, "maintenance.verified")
        self.assertNotIn("note", Notification.objects.get(recipient=self.tech).params)

    def test_cancel_code(self):
        t = self.ticket()
        services.perform(t, self.tech, "accept")
        Notification.objects.all().delete()
        services.perform(t, self.reporter, "cancel", note="เลิก")
        n = Notification.objects.get(recipient=self.tech)
        self.assertEqual((n.code, n.params["note"]), ("maintenance.cancelled", "เลิก"))

    def test_assign_and_comment_codes(self):
        t = self.ticket()
        services.assign(t, self.chief, self.tech)
        services.assign(t, self.chief, self.tech2)
        t.refresh_from_db()
        self.assertEqual(self.notifications_for(self.tech2)[-1].code, "maintenance.assigned")
        moved = self.notifications_for(self.tech)[-1]
        self.assertEqual(moved.code, "maintenance.moved_away")
        self.assertEqual(moved.params["actor"], "Chief")
        Notification.objects.all().delete()
        services.add_comment(t, self.reporter, "hi")
        n = Notification.objects.get(recipient=self.tech2)
        self.assertEqual((n.code, n.params["number"]), ("maintenance.comment", t.number))

    def test_comment_event_code(self):
        t = self.ticket()
        e = services.add_comment(t, self.reporter, "hello")
        self.assertEqual((e.kind, e.code, e.params, e.note), ("comment", "comment", {"files": 0}, "hello"))
        self.assertEqual(TicketEvent.objects.filter(ticket=t).first().code, "created")
