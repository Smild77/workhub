from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.errors import Conflict
from core.models import AuditLog, Notification
from reviews import services
from reviews.models import ReviewAssignment, ReviewDelegate, ReviewEvent, ReviewRequest, ReviewRoute
from reviews.signals import changes_requested, review_finished

from .base import Base, pdf

S = ReviewRequest.Status
D = ReviewAssignment.Decision


def code_of(exc_info):
    e = exc_info.exception
    return e.code, (e.params or {}).get("field")


class SubmitTests(Base):
    def test_route_is_copied_into_the_request(self):
        review = self.submit(files=[pdf()])
        self.assertRegex(review.number, r"^RV-\d{4}-0001$")
        self.assertEqual((review.status, review.version, review.current_step), (S.IN_REVIEW, 1, 1))
        self.assertEqual(review.route, self.route)
        steps = list(review.steps.order_by("order"))
        self.assertEqual([(s.name, s.rule, s.status) for s in steps], [
            ("หัวหน้างาน", "all", "active"),
            ("บัญชี", "any", "waiting"),
            ("ผู้จัดการ", "all", "waiting"),
        ])
        self.assertEqual(self.decisions(review, 1), {"sup": "pending"})
        self.assertEqual(self.decisions(review, 2), {"acc1": "pending", "acc2": "pending"})
        self.assertEqual(review.attachments.get().kind, "v1")
        self.assertEqual([e.code for e in review.events.all()], ["submitted", "step_started"])

    def test_editing_the_route_later_does_not_change_the_request(self):
        review = self.submit()
        services.update_route(
            self.manager,
            self.route,
            {"name": "ซื้อ (ใหม่)", "steps": [{"name": "คนอื่น", "reviewer_ids": [self.other.pk]}]},
        )
        steps = list(review.steps.order_by("order"))
        self.assertEqual([s.name for s in steps], ["หัวหน้างาน", "บัญชี", "ผู้จัดการ"])
        self.assertEqual(self.decisions(review, 1), {"sup": "pending"})
        # ... and it still runs to the end on the old chain
        self.decide(self.sup, review)
        self.assertEqual(self.reload(review).current_step, 2)

    def test_first_reviewer_is_told_the_submitter_is_not(self):
        self.submit()
        self.assertEqual(self.codes_for(self.sup), ["review.your_turn"])
        self.assertEqual(self.codes_for(self.submitter), [])
        n = self.notifications_for(self.sup)[0]
        self.assertEqual((n.params["number"], n.params["title"]), ("RV-%s-0001" % n.params["number"][3:7], "ขอซื้อลูกปืน"))
        self.assertTrue(n.url.startswith("/reviews/request.html?no=RV-"))
        self.assertEqual(n.module, "review")

    def test_submitter_is_excluded_and_an_empty_step_is_skipped(self):
        review = self.submit(user=self.sup)  # sup is the only reviewer of step 1
        steps = {s.order: s for s in review.steps.all()}
        self.assertEqual(steps[1].status, "skipped")
        self.assertEqual(steps[1].assignments.count(), 0)
        self.assertEqual(steps[2].status, "active")
        self.assertEqual(review.current_step, 2)
        self.assertIn("step_skipped", [e.code for e in review.events.all()])
        self.assertEqual(self.codes_for(self.acc1), ["review.your_turn"])
        # the skipped step is passed over for good
        self.decide(self.acc1, review)
        self.decide(self.mgr, review)
        self.assertEqual(self.reload(review).status, S.APPROVED)

    def test_group_members_lose_inactive_and_the_submitter(self):
        self.acc2.is_active = False
        self.acc2.save()
        review = self.submit(user=self.acc1)  # acc1 is in the accounting group
        self.assertEqual(self.step(review, 2).status, "skipped")  # only acc1 was left, and that is the submitter
        review2 = self.submit()
        self.assertEqual(self.decisions(review2, 2), {"acc1": "pending"})

    def test_all_steps_skipped_is_an_error(self):
        route = services.create_route(
            self.manager, {"name": "ตัวเอง", "steps": [{"name": "ตัวเอง", "reviewer_ids": [self.sup.pk]}]}
        )
        with self.assertRaises(ValidationError) as cm:
            self.submit(user=self.sup, route=route)
        self.assertEqual(code_of(cm), ("no_reviewers", "steps"))
        self.assertEqual(ReviewRequest.objects.count(), 0)

    def test_custom_steps(self):
        review = self.custom(
            [
                {"name": "A", "rule": "all", "reviewer_ids": [self.sup.pk, self.acc1.pk]},
                {"name": "B", "rule": "any", "group_id": self.accounting.pk},
            ]
        )
        self.assertIsNone(review.route)
        self.assertEqual(self.decisions(review, 1), {"sup": "pending", "acc1": "pending"})
        self.assertEqual(self.decisions(review, 2), {"acc1": "pending", "acc2": "pending"})

    def test_custom_steps_cannot_name_the_submitter(self):
        with self.assertRaises(ValidationError) as cm:
            self.custom([{"name": "A", "reviewer_ids": [self.submitter.pk, self.sup.pk]}])
        self.assertEqual(code_of(cm), ("cannot_review_own", "steps"))

    def test_validation_errors(self):
        def err(**kw):
            with self.assertRaises(ValidationError) as cm:
                services.submit(self.submitter, **{"title": "x", **kw})
            return code_of(cm)

        step = {"name": "A", "reviewer_ids": [self.sup.pk]}
        self.assertEqual(err(), ("route_or_steps_required", "route"))
        self.assertEqual(err(route=self.route, steps=[step]), ("route_or_steps_required", "route"))
        self.assertEqual(err(title=" ", route=self.route), ("required", "title"))
        self.assertEqual(err(title="x" * 201, route=self.route), ("too_long", "title"))
        self.assertEqual(err(steps=[]), ("required", "steps"))
        self.assertEqual(err(steps=[step] * 11), ("too_many_steps", "steps"))
        self.assertEqual(err(steps=[{"name": "", "reviewer_ids": [self.sup.pk]}]), ("required", "steps"))
        self.assertEqual(err(steps=[{"name": "x" * 81, "reviewer_ids": [self.sup.pk]}]), ("too_long", "steps"))
        self.assertEqual(err(steps=[{"name": "A"}]), ("step_no_reviewers", "steps"))
        self.assertEqual(err(steps=[{"name": "A", "reviewer_ids": [self.nobody.pk]}]), ("reviewer_not_allowed", "steps"))
        self.assertEqual(err(steps=[{"name": "A", "reviewer_ids": [9999]}]), ("reviewer_not_allowed", "steps"))
        self.assertEqual(err(steps=[{"name": "A", "group_id": 9999}]), ("group_not_found", "steps"))
        self.assertEqual(err(steps=[{"name": "A", "rule": "most", "reviewer_ids": [self.sup.pk]}]), ("invalid_choice", "steps"))
        self.assertEqual(err(steps="nope"), ("invalid_steps", "steps"))
        self.route.is_active = False
        self.route.save()
        self.assertEqual(err(route=self.route), ("route_inactive", "route"))

    def test_needs_use_level(self):
        for u in (self.mgr, self.nobody):
            with self.assertRaises(PermissionDenied):
                self.submit(user=u)

    def test_numbers_count_up(self):
        a, b = self.submit(), self.submit()
        self.assertTrue(a.number.endswith("-0001") and b.number.endswith("-0002"))

    def test_source_from_another_module(self):
        review = self.submit(source=self.route, source_module="documents")
        review.refresh_from_db()
        self.assertEqual((review.source, review.source_module), (self.route, "documents"))

    def test_audit(self):
        review = self.submit()
        self.assertTrue(AuditLog.objects.filter(module="review", action="review_submit", object_id=review.pk).exists())


class DueDateTests(Base):
    def test_a_due_date_in_the_past_is_refused_today_is_fine(self):
        today = timezone.localdate()
        with self.assertRaises(ValidationError) as cm:
            self.submit(due_date=today - timedelta(days=1))
        self.assertEqual((cm.exception.code, cm.exception.params["field"]), ("in_past", "due_date"))
        self.assertEqual(ReviewRequest.objects.count(), 0)
        self.assertEqual(self.submit(due_date=today).due_date, today)


class DecideTests(Base):
    def test_full_route_happy_path(self):
        review = self.submit()
        self.decide(self.sup, review)
        review = self.reload(review)
        self.assertEqual((review.current_step, review.status), (2, S.IN_REVIEW))
        self.assertEqual(self.step(review, 1).status, "done")
        self.assertEqual(self.codes_for(self.acc1), ["review.your_turn"])
        self.assertEqual(self.codes_for(self.acc2), ["review.your_turn"])
        self.decide(self.acc2, review)
        self.decide(self.mgr, review)
        review = self.reload(review)
        self.assertEqual(review.status, S.APPROVED)
        self.assertIsNotNone(review.finished_at)
        self.assertEqual(self.codes_for(self.submitter), ["review.step_passed", "review.step_passed", "review.approved"])
        passed = self.notifications_for(self.submitter, "review.step_passed")
        self.assertEqual((passed[0].params["step"], passed[0].params["next_step"]), ("หัวหน้างาน", "บัญชี"))
        self.assertEqual(
            [e.code for e in review.events.all()],
            ["submitted", "step_started", "approved", "step_passed", "step_started", "approved", "step_passed",
             "step_started", "approved", "step_passed", "finished"],
        )

    def test_all_rule_needs_everyone(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.sup.pk, self.acc1.pk]}])
        self.decide(self.sup, review)
        review = self.reload(review)
        self.assertEqual((review.status, self.step(review, 1).status), (S.IN_REVIEW, "active"))
        self.assertEqual(self.decisions(review, 1), {"sup": "approved", "acc1": "pending"})
        self.decide(self.acc1, review)
        self.assertEqual(self.reload(review).status, S.APPROVED)

    def test_any_rule_first_approval_wins_and_the_rest_are_not_needed(self):
        review = self.submit()
        self.decide(self.sup, review)
        self.decide(self.acc1, review)
        review = self.reload(review)
        self.assertEqual(self.decisions(review, 2), {"acc1": "approved", "acc2": "not_needed"})
        self.assertEqual((review.current_step, self.step(review, 2).status), (3, "done"))
        with self.assertRaises(Conflict):  # acc2 is too late
            self.decide(self.acc2, review)

    def test_not_for_the_wrong_people(self):
        review = self.submit()
        for u in (self.other, self.nobody, self.manager, self.mgr, self.acc1, self.submitter):
            with self.assertRaises(PermissionDenied, msg=u.username):
                self.decide(u, review)
        self.assertEqual(self.decisions(review, 1), {"sup": "pending"})

    def test_someone_who_already_passed_gets_a_conflict_not_a_403(self):
        review = self.submit()
        self.decide(self.sup, review)
        with self.assertRaises(Conflict) as cm:
            self.decide(self.sup, review)
        self.assertEqual(cm.exception.code, "status_changed")

    def test_double_decide_in_an_all_step_is_a_conflict(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.sup.pk, self.acc1.pk]}])
        self.decide(self.sup, review)
        with self.assertRaises(Conflict):
            self.decide(self.sup, review)

    def test_comment_is_required_for_changes_and_reject(self):
        review = self.submit()
        for decision in ("changes", "reject"):
            with self.assertRaises(ValidationError) as cm:
                self.decide(self.sup, review, decision, comment="  ")
            self.assertEqual(code_of(cm), ("comment_required", "comment"))
        with self.assertRaises(ValidationError) as cm:
            self.decide(self.sup, review, "maybe")
        self.assertEqual(code_of(cm), ("invalid_choice", "decision"))
        self.assertEqual(self.reload(review).status, S.IN_REVIEW)

    def test_stale_version_is_a_conflict(self):
        review = self.submit()
        with self.assertRaises(Conflict) as cm:
            services.decide(self.sup, review, decision="approve", version=5)
        self.assertEqual(cm.exception.code, "status_changed")
        # the reviewer had version 1 open while the submitter sent version 2
        self.decide(self.sup, review, "changes")
        services.resubmit(self.submitter, review, note="แก้แล้ว", version=1)
        with self.assertRaises(Conflict):
            services.decide(self.sup, review, decision="approve", version=1)
        services.decide(self.sup, review, decision="approve", version=2)
        self.assertEqual(self.reload(review).current_step, 2)

    def test_decide_needs_an_in_review_request(self):
        review = self.submit()
        self.decide(self.sup, review, "changes")
        with self.assertRaises(Conflict):
            self.decide(self.sup, review)

    def test_changes_sends_it_back_and_tells_the_submitter(self):
        review = self.submit()
        self.decide(self.sup, review, "changes", comment="ใบเสนอราคาไม่ครบ")
        review = self.reload(review)
        self.assertEqual(review.status, S.CHANGES)
        n = self.notifications_for(self.submitter, "review.changes")[0]
        self.assertEqual(n.params["note"], "ใบเสนอราคาไม่ครบ")
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        self.assertEqual((a.decision, a.comment, a.decided_by, a.version_seen), ("changes", "ใบเสนอราคาไม่ครบ", self.sup, 1))

    def test_reject_is_final(self):
        review = self.submit()
        self.decide(self.sup, review)
        self.decide(self.acc1, review, "reject", comment="งบไม่พอ")
        review = self.reload(review)
        self.assertEqual(review.status, S.REJECTED)
        self.assertIsNotNone(review.finished_at)
        self.assertEqual(self.decisions(review, 2), {"acc1": "rejected", "acc2": "not_needed"})
        self.assertEqual(self.decisions(review, 3), {"mgr": "not_needed"})
        self.assertEqual(self.codes_for(self.submitter)[-1], "review.rejected")
        stopped = review.steps.get(order=2)
        self.assertEqual(stopped.status, "active")  # status stays, but the step is closed
        self.assertIsNotNone(stopped.finished_at)
        self.assertIsNone(review.steps.get(order=3).finished_at)
        with self.assertRaises(Conflict):
            self.decide(self.acc2, review)
        with self.assertRaises(Conflict):
            services.resubmit(self.submitter, review, note="อีกที", version=review.version)
        with self.assertRaises(Conflict):
            services.cancel(self.submitter, review)

    def test_decision_event_records_who_and_why(self):
        review = self.submit()
        self.decide(self.sup, review, "changes", comment="แก้ราคา")
        e = review.events.get(code="changes")
        self.assertEqual((e.kind, e.actor, e.note, e.version), ("decision", self.sup, "แก้ราคา", 1))
        self.assertEqual(e.params, {"step": "หัวหน้างาน", "order": 1})


class ChangesAndResubmitTests(Base):
    def test_resubmit_continues_from_the_step_that_sent_it_back(self):
        review = self.submit()
        self.decide(self.sup, review)  # step 1 passed
        self.decide(self.acc1, review, "changes", comment="ขอใบเสนอราคาที่ 2")
        self.assertEqual(self.reload(review).status, S.CHANGES)

        services.resubmit(self.submitter, review, note="แนบใบเสนอราคาแล้ว", files=[pdf("q2.pdf")], version=1)
        review = self.reload(review)
        self.assertEqual((review.status, review.version, review.current_step), (S.IN_REVIEW, 2, 2))
        # earlier step keeps its result, nobody has to approve it again
        self.assertEqual((self.step(review, 1).status, self.decisions(review, 1)), ("done", {"sup": "approved"}))
        # the current step starts over, including the one who had asked for changes
        self.assertEqual(self.step(review, 2).status, "active")
        self.assertEqual(self.decisions(review, 2), {"acc1": "pending", "acc2": "pending"})
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.acc1)
        self.assertEqual((a.decided_by, a.decided_at, a.version_seen, a.comment), (None, None, None, ""))
        self.assertEqual(review.attachments.get().kind, "v2")
        e = review.events.get(code="resubmitted")
        self.assertEqual((e.version, e.note), (2, "แนบใบเสนอราคาแล้ว"))
        self.assertEqual(self.codes_for(self.acc2)[-1], "review.resubmitted")
        self.assertEqual(self.codes_for(self.acc1)[-1], "review.resubmitted")
        self.assertEqual(self.codes_for(self.sup)[-1:], ["review.your_turn"])  # nothing new for step 1
        # the second round runs to the end
        self.decide(self.acc2, review)
        self.decide(self.mgr, review)
        self.assertEqual(self.reload(review).status, S.APPROVED)

    def test_in_an_all_step_everybody_decides_again(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.sup.pk, self.acc1.pk]}])
        self.decide(self.sup, review)
        self.decide(self.acc1, review, "changes")
        services.resubmit(self.submitter, review, note="ok", version=1)
        self.assertEqual(self.decisions(review, 1), {"sup": "pending", "acc1": "pending"})
        self.decide(self.sup, review)
        self.assertEqual(self.reload(review).status, S.IN_REVIEW)  # acc1 still has to say yes

    def test_resubmit_rules(self):
        review = self.submit()
        with self.assertRaises(Conflict):  # not sent back yet
            services.resubmit(self.submitter, review, note="x", version=1)
        self.decide(self.sup, review, "changes")
        for u in (self.other, self.sup, self.manager):
            with self.assertRaises(PermissionDenied):
                services.resubmit(u, review, note="x", version=1)
        with self.assertRaises(Conflict):
            services.resubmit(self.submitter, review, note="x", version=7)
        with self.assertRaises(ValidationError) as cm:
            services.resubmit(self.submitter, review, note="  ", version=1)
        self.assertEqual(code_of(cm), ("resubmit_empty", "note"))
        # a file alone is enough
        services.resubmit(self.submitter, review, files=[pdf()], version=1)
        self.assertEqual(self.reload(review).version, 2)

    def test_changes_requested_by_a_delegate_is_the_same_flow(self):
        review = self.submit()
        self.delegate(self.sup, self.other)
        self.decide(self.other, review, "changes")
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        self.assertEqual((a.decision, a.decided_by), ("changes", self.other))


class CancelTests(Base):
    def test_submitter_can_cancel(self):
        review = self.submit()
        services.cancel(self.submitter, review, note="ไม่ซื้อแล้ว")
        review = self.reload(review)
        self.assertEqual(review.status, S.CANCELLED)
        self.assertIsNotNone(review.finished_at)
        self.assertEqual(self.decisions(review, 1), {"sup": "not_needed"})
        self.assertEqual(self.decisions(review, 2), {"acc1": "not_needed", "acc2": "not_needed"})
        self.assertEqual(self.codes_for(self.sup), ["review.your_turn", "review.cancelled"])
        self.assertEqual(self.codes_for(self.acc1), [])  # not their turn yet
        self.assertEqual(review.events.get(code="cancelled").note, "ไม่ซื้อแล้ว")
        stopped = review.steps.get(order=1)
        self.assertEqual(stopped.status, "active")
        self.assertIsNotNone(stopped.finished_at)
        self.assertIsNone(review.steps.get(order=2).finished_at)

    def test_manager_can_cancel_somebody_elses(self):
        review = self.submit()
        services.cancel(self.manager, review)
        self.assertEqual(self.reload(review).status, S.CANCELLED)
        self.assertIn("review.cancelled", self.codes_for(self.sup))

    def test_others_cannot_cancel(self):
        review = self.submit()
        for u in (self.other, self.sup, self.acc1, self.mgr, self.nobody, self.submitter2):
            with self.assertRaises(PermissionDenied, msg=u.username):
                services.cancel(u, review)
        self.assertEqual(self.reload(review).status, S.IN_REVIEW)

    def test_cancel_when_sent_back_and_not_twice(self):
        review = self.submit()
        self.decide(self.sup, review, "changes")
        services.cancel(self.submitter, review)
        self.assertEqual(self.reload(review).status, S.CANCELLED)
        with self.assertRaises(Conflict):
            services.cancel(self.submitter, review)
        with self.assertRaises(Conflict):
            services.cancel(self.manager, review)


class DelegateDecisionTests(Base):
    def test_delegate_inside_the_dates_decides_for_the_owner(self):
        review = self.submit()
        self.delegate(self.sup, self.other, start=-1, end=1)
        self.assertEqual(self.codes_for(self.other), ["review.delegated"])
        self.decide(self.other, review)
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        self.assertEqual((a.decision, a.decided_by), ("approved", self.other))
        self.assertEqual(self.reload(review).current_step, 2)
        self.assertEqual(review.events.get(code="approved").params["on_behalf_of"], "Sup")

    def test_delegate_outside_the_dates_cannot(self):
        review = self.submit()
        self.delegate(self.sup, self.other, start=1, end=4)  # starts tomorrow
        with self.assertRaises(PermissionDenied):
            self.decide(self.other, review)
        d = ReviewDelegate.objects.get()
        today = timezone.localdate()
        ReviewDelegate.objects.filter(pk=d.pk).update(start_date=today - timedelta(days=5), end_date=today - timedelta(days=1))
        with self.assertRaises(PermissionDenied):  # ended yesterday
            self.decide(self.other, review)
        ReviewDelegate.objects.filter(pk=d.pk).update(start_date=today, end_date=today)
        self.decide(self.other, review)  # the last day counts
        self.assertEqual(self.reload(review).current_step, 2)

    def test_a_cancelled_delegation_no_longer_works(self):
        review = self.submit()
        d = self.delegate(self.sup, self.other)
        services.cancel_delegation(self.sup, d)
        with self.assertRaises(PermissionDenied):
            self.decide(self.other, review)

    def test_delegation_made_after_submit_still_applies(self):
        review = self.submit()
        self.delegate(self.sup, self.other)
        self.assertTrue(services.turn_options(self.other, review))

    def test_delegate_is_told_when_the_turn_starts(self):
        self.delegate(self.sup, self.other)
        self.submit()
        n = self.notifications_for(self.other, "review.your_turn_delegate")[0]
        self.assertEqual(n.params["on_behalf_of"], "Sup")
        self.assertEqual(self.codes_for(self.sup), ["review.your_turn"])

    def test_a_submitter_never_decides_on_their_own_request(self):
        self.delegate(self.sup, self.submitter2)
        review = self.submit(user=self.submitter2)
        with self.assertRaises(PermissionDenied):
            self.decide(self.submitter2, review)
        self.assertEqual(services.turn_options(self.submitter2, review), [])
        self.assertNotIn("decide", services.action_keys(self.submitter2, review))
        self.assertEqual(self.codes_for(self.submitter2), ["review.delegated"])  # no "your turn" for the own request
        self.decide(self.sup, review)  # sup himself can

    def test_choose_on_behalf_when_delegate_for_two_people(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc1, self.sup)
        self.delegate(self.acc2, self.sup)
        self.assertEqual(len(services.turn_options(self.sup, review)), 2)
        with self.assertRaises(ValidationError) as cm:
            self.decide(self.sup, review)
        self.assertEqual(code_of(cm), ("choose_on_behalf", "on_behalf_of"))
        self.decide(self.sup, review, on_behalf_of=self.acc2.pk)
        self.assertEqual(self.decisions(review, 1), {"acc1": "pending", "acc2": "approved"})

    def test_one_person_one_vote_per_step(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc1, self.sup)
        self.delegate(self.acc2, self.sup)
        self.decide(self.sup, review, on_behalf_of=self.acc1.pk)
        with self.assertRaises(ValidationError) as cm:
            self.decide(self.sup, review, on_behalf_of=self.acc2.pk)
        self.assertEqual(code_of(cm), ("already_decided", "decision"))
        self.assertEqual(services.turn_options(self.sup, review), [])
        self.assertEqual(self.decisions(review, 1), {"acc1": "approved", "acc2": "pending"})
        self.decide(self.acc2, review)  # the real person still can
        self.assertEqual(self.reload(review).status, S.APPROVED)

    def test_own_and_delegated_assignments_in_the_same_step(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc2, self.acc1)
        self.assertEqual(len(services.turn_options(self.acc1, review)), 1)  # own turn only
        with self.assertRaises(ValidationError) as cm:
            self.decide(self.acc1, review, on_behalf_of=self.acc2.pk)
        self.assertEqual(code_of(cm), ("decide_own_first", "on_behalf_of"))
        self.decide(self.acc1, review)  # no on_behalf_of: his own
        self.assertEqual(self.decisions(review, 1), {"acc1": "approved", "acc2": "pending"})
        with self.assertRaises(ValidationError) as cm:
            self.decide(self.acc1, review, on_behalf_of=self.acc2.pk)
        self.assertEqual(code_of(cm), ("already_decided", "decision"))
        self.decide(self.acc2, review)  # acc2 can still decide for himself: no deadlock
        self.assertEqual(self.reload(review).status, S.APPROVED)

    def test_on_behalf_of_somebody_you_do_not_stand_in_for(self):
        review = self.submit()
        with self.assertRaises(PermissionDenied):
            self.decide(self.other, review, on_behalf_of=self.sup.pk)

    def test_delegation_is_not_transitive(self):
        review = self.submit()
        self.delegate(self.sup, self.other)        # other stands in for sup
        self.delegate(self.other, self.acc1)       # acc1 stands in for other, NOT for sup
        self.assertEqual(services.owner_ids(self.acc1), {self.other.pk})
        self.assertEqual(services.turn_options(self.acc1, review), [])
        with self.assertRaises(PermissionDenied):
            self.decide(self.acc1, review, on_behalf_of=self.sup.pk)
        with self.assertRaises(PermissionDenied):
            self.decide(self.acc1, review)

    def test_turn_options_shape(self):
        review = self.submit()
        self.delegate(self.sup, self.other)
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        self.assertEqual(
            services.turn_options(self.other, review),
            [{"assignment_id": a.pk, "on_behalf_of": {"id": self.sup.pk, "name": "Sup"}}],
        )
        self.assertEqual(services.turn_options(self.sup, review), [{"assignment_id": a.pk, "on_behalf_of": None}])


class DelegationTests(Base):
    def make(self, user=None, **kw):
        today = timezone.localdate()
        data = {"delegate": self.other, "start_date": today, "end_date": today + timedelta(days=2)}
        data.update(kw)
        return services.create_delegation(user or self.sup, **data)

    def err(self, user=None, **kw):
        with self.assertRaises(ValidationError) as cm:
            self.make(user, **kw)
        return code_of(cm)

    def test_create_and_notify(self):
        d = self.make(note="ลาพักร้อน")
        self.assertEqual((d.user, d.delegate, d.created_by, d.note), (self.sup, self.other, self.sup, "ลาพักร้อน"))
        self.assertTrue(d.is_effective())
        n = self.notifications_for(self.other)[0]
        self.assertEqual(n.code, "review.delegated")
        self.assertEqual((n.params["user"], n.url), ("Sup", "/reviews/delegations.html"))
        self.assertEqual(n.params["end"], (timezone.localdate() + timedelta(days=2)).isoformat())
        self.assertTrue(AuditLog.objects.filter(action="delegation_create").exists())

    def test_viewer_may_delegate_but_a_user_without_access_may_not(self):
        self.make(user=self.mgr)
        with self.assertRaises(PermissionDenied):
            self.make(user=self.nobody)

    def test_validation(self):
        today = timezone.localdate()
        self.assertEqual(self.err(delegate=self.sup), ("delegate_self", "delegate_id"))
        self.assertEqual(self.err(delegate=self.nobody), ("reviewer_not_allowed", "delegate_id"))
        self.assertEqual(self.err(start_date=today + timedelta(days=3)), ("invalid_range", "end_date"))
        self.assertEqual(self.err(end_date=today + timedelta(days=90)), ("range_too_long", "end_date"))
        self.assertEqual(
            self.err(start_date=today - timedelta(days=10), end_date=today - timedelta(days=2)), ("in_past", "end_date")
        )
        self.make()
        self.assertEqual(self.err(delegate=self.acc1, start_date=today + timedelta(days=2), end_date=today + timedelta(days=5)),
                         ("delegation_overlap", "start_date"))
        self.assertEqual(ReviewDelegate.objects.count(), 1)

    def test_ninety_days_is_allowed_and_a_started_period_may_end_today(self):
        today = timezone.localdate()
        self.make(end_date=today + timedelta(days=89))
        self.make(user=self.acc1, start_date=today - timedelta(days=10), end_date=today)

    def test_touching_periods_overlap_but_a_cancelled_one_does_not(self):
        today = timezone.localdate()
        d = self.make()
        self.assertEqual(
            self.err(start_date=today + timedelta(days=2), end_date=today + timedelta(days=4))[0], "delegation_overlap"
        )
        services.cancel_delegation(self.sup, d)
        self.make(start_date=today + timedelta(days=2), end_date=today + timedelta(days=4))
        self.make(start_date=today + timedelta(days=5), end_date=today + timedelta(days=6))  # next to it is fine

    def test_for_user_needs_manage(self):
        with self.assertRaises(PermissionDenied):
            self.make(user=self.other, for_user=self.sup, delegate=self.acc1)
        d = self.make(user=self.manager, for_user=self.sup)
        self.assertEqual((d.user, d.created_by), (self.sup, self.manager))
        # for yourself is always fine
        self.make(user=self.acc1, for_user=self.acc1, delegate=self.acc2)

    def test_cancel_by_owner_creator_or_manager_only(self):
        d = self.make(user=self.manager, for_user=self.sup)
        for u in (self.other, self.acc1):  # the delegate himself cannot end it
            with self.assertRaises(PermissionDenied):
                services.cancel_delegation(u, d)
        services.cancel_delegation(self.sup, d)  # owner
        d.refresh_from_db()
        self.assertIsNotNone(d.cancelled_at)
        self.assertEqual(self.codes_for(self.other), ["review.delegated", "review.delegation_cancelled"])
        with self.assertRaises(Conflict):
            services.cancel_delegation(self.sup, d)
        d2 = self.make(user=self.acc1, delegate=self.acc2)
        services.cancel_delegation(self.manager, d2)  # manager
        d3 = self.make(user=self.manager, for_user=self.sup, start_date=timezone.localdate() + timedelta(days=20), end_date=timezone.localdate() + timedelta(days=22))
        services.cancel_delegation(self.manager, d3)  # creator
        self.assertEqual(AuditLog.objects.filter(action="delegation_cancel").count(), 3)


class ReplaceReviewerTests(Base):
    def test_manager_replaces_a_pending_reviewer(self):
        review = self.submit()
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        services.replace_reviewer(self.manager, a, self.other)
        self.assertEqual(self.decisions(review, 1), {"other": "pending"})
        self.assertEqual(self.codes_for(self.other), ["review.your_turn"])
        e = review.events.get(code="reassigned")
        self.assertEqual((e.kind, e.params["from"], e.params["to"]), ("admin", "Sup", "Other"))
        with self.assertRaises(PermissionDenied):  # the old one is out
            self.decide(self.sup, review)
        self.decide(self.other, review)
        self.assertEqual(self.reload(review).current_step, 2)

    def test_waiting_step_is_allowed_without_telling_anyone_yet(self):
        review = self.submit()
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.mgr)
        services.replace_reviewer(self.manager, a, self.sup)
        self.assertEqual(self.decisions(review, 3), {"sup": "pending"})
        self.assertEqual(self.codes_for(self.sup), ["review.your_turn"])  # only the one from step 1

    def test_rules(self):
        review = self.submit()
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        with self.assertRaises(PermissionDenied):
            services.replace_reviewer(self.acc1, a, self.other)
        for bad, code in ((self.nobody, "reviewer_not_allowed"), (self.submitter, "reviewer_not_allowed"), (self.sup, "reviewer_in_step")):
            with self.assertRaises(ValidationError) as cm:
                services.replace_reviewer(self.manager, a, bad)
            self.assertEqual(code_of(cm), (code, "user_id"))
        self.decide(self.sup, review)
        with self.assertRaises(Conflict):  # already decided
            services.replace_reviewer(self.manager, a, self.other)
        services.cancel(self.submitter, review)
        b = ReviewAssignment.objects.get(step__request=review, reviewer=self.acc1)
        with self.assertRaises(Conflict):  # finished
            services.replace_reviewer(self.manager, b, self.other)


    def test_cannot_replace_with_somebody_who_already_voted_in_the_step(self):
        review = self.custom([{"name": "A", "rule": "all", "reviewer_ids": [self.acc1.pk, self.acc2.pk]}])
        self.delegate(self.acc1, self.sup)
        self.decide(self.sup, review, on_behalf_of=self.acc1.pk)  # sup used his one vote for acc1
        a2 = ReviewAssignment.objects.get(step__request=review, reviewer=self.acc2)
        with self.assertRaises(ValidationError) as cm:
            services.replace_reviewer(self.manager, a2, self.sup)  # his slot could never be decided
        self.assertEqual(code_of(cm), ("reviewer_in_step", "user_id"))
        self.assertEqual(self.decisions(review, 1), {"acc1": "approved", "acc2": "pending"})


class CommentTests(Base):
    def test_involved_people_can_comment_and_the_right_ones_are_told(self):
        review = self.submit()
        services.comment(self.sup, review, text="ราคานี้รวม VAT ไหม", files=[pdf("q.pdf")])
        e = review.events.get(code="comment")
        self.assertEqual((e.kind, e.note, e.params["files"]), ("comment", "ราคานี้รวม VAT ไหม", 1))
        self.assertEqual(e.params["file_ids"], [review.attachments.get(kind="comment").pk])
        self.assertEqual(self.codes_for(self.submitter), ["review.comment"])
        self.assertEqual(self.codes_for(self.sup), ["review.your_turn"])  # the author is not told
        self.assertEqual(self.codes_for(self.acc1), [])  # not their step yet
        services.comment(self.submitter, review, text="รวมแล้ว")
        self.assertEqual(self.codes_for(self.sup)[-1], "review.comment")

    def test_manager_and_delegate_may_comment_strangers_may_not(self):
        review = self.submit()
        services.comment(self.manager, review, text="ติดตามอยู่")
        self.delegate(self.sup, self.other)
        services.comment(self.other, review, text="ผมแทนคุณ sup")
        for u in (self.nobody, self.submitter2):
            with self.assertRaises(PermissionDenied, msg=u.username):
                services.comment(u, review, text="x")

    def test_after_the_request_is_finished_and_validation(self):
        review = self.submit()
        services.cancel(self.submitter, review)
        services.comment(self.sup, review, text="ขอบคุณ")
        with self.assertRaises(ValidationError) as cm:
            services.comment(self.sup, review, text=" ")
        self.assertEqual(code_of(cm), ("comment_empty", "text"))


class SignalTests(Base):
    def setUp(self):
        super().setUp()
        self.finished, self.changed = [], []
        self._f = lambda sender, request, outcome, **kw: self.finished.append((request.number, outcome))
        self._c = lambda sender, request, by, comment, **kw: self.changed.append((request.number, by, comment))
        review_finished.connect(self._f, weak=False)
        changes_requested.connect(self._c, weak=False)
        self.addCleanup(review_finished.disconnect, self._f)
        self.addCleanup(changes_requested.disconnect, self._c)

    def run_(self, func):
        with self.captureOnCommitCallbacks(execute=True):
            return func()

    def test_nothing_is_sent_before_the_commit(self):
        review = self.submit()
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.decide(self.sup, review, "reject", comment="ไม่")
        self.assertEqual(self.finished, [])
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        self.assertEqual(self.finished, [(review.number, "rejected")])

    def test_approved(self):
        review = self.submit()
        self.run_(lambda: self.decide(self.sup, review))
        self.run_(lambda: self.decide(self.acc1, review))
        self.assertEqual(self.finished, [])  # not finished yet
        self.run_(lambda: self.decide(self.mgr, review))
        self.assertEqual(self.finished, [(review.number, "approved")])

    def test_rejected_and_cancelled(self):
        a, b = self.submit(), self.submit()
        self.run_(lambda: self.decide(self.sup, a, "reject", comment="ไม่"))
        self.run_(lambda: services.cancel(self.submitter, b))
        self.assertEqual(self.finished, [(a.number, "rejected"), (b.number, "cancelled")])

    def test_changes_requested(self):
        review = self.submit()
        self.run_(lambda: self.decide(self.sup, review, "changes", comment="แก้"))
        self.assertEqual(self.changed, [(review.number, self.sup, "แก้")])
        self.assertEqual(self.finished, [])

    def test_a_failing_receiver_does_not_break_the_action(self):
        def boom(sender, **kw):
            raise RuntimeError("boom")

        review_finished.connect(boom, weak=False)
        self.addCleanup(review_finished.disconnect, boom)
        review = self.submit()
        with self.assertLogs("django.dispatch", level="ERROR"):
            self.run_(lambda: services.cancel(self.submitter, review))
        self.assertEqual(self.reload(review).status, S.CANCELLED)
        self.assertEqual(self.finished, [(review.number, "cancelled")])


class VisibilityAndActionsTests(Base):
    def test_can_view(self):
        review = self.submit()
        yes = [self.submitter, self.sup, self.acc1, self.acc2, self.mgr, self.manager]
        no = [self.other, self.nobody, self.submitter2]
        self.assertEqual([services.can_view(u, review) for u in yes], [True] * len(yes))
        self.assertEqual([services.can_view(u, review) for u in no], [False] * len(no))

    def test_a_delegate_sees_it_only_while_the_delegation_is_effective(self):
        review = self.submit()
        d = self.delegate(self.sup, self.other, start=1, end=3)
        self.assertFalse(services.can_view(self.other, review))
        today = timezone.localdate()
        ReviewDelegate.objects.filter(pk=d.pk).update(start_date=today)
        self.assertTrue(services.can_view(self.other, review))
        services.cancel_delegation(self.sup, d)
        self.assertFalse(services.can_view(self.other, review))

    def test_action_keys(self):
        review = self.submit()
        keys = lambda u: services.action_keys(u, self.reload_full(review))
        self.assertEqual(keys(self.submitter), ["cancel", "comment"])
        self.assertEqual(keys(self.sup), ["decide", "comment"])
        self.assertEqual(keys(self.acc1), ["comment"])
        self.assertEqual(keys(self.manager), ["cancel", "comment", "replace"])
        self.assertEqual(keys(self.other), [])
        self.assertEqual(keys(self.nobody), [])
        self.decide(self.sup, review, "changes")
        self.assertEqual(keys(self.submitter), ["resubmit", "cancel", "comment"])
        self.assertEqual(keys(self.sup), ["comment"])
        services.cancel(self.submitter, review)
        self.assertEqual(keys(self.submitter), ["comment"])
        self.assertEqual(keys(self.manager), ["comment"])

    def reload_full(self, review):
        return ReviewRequest.objects.get(pk=review.pk)


class RouteTests(Base):
    def data(self, **kw):
        base = {"name": "สายใหม่", "steps": [{"name": "A", "reviewer_ids": [self.sup.pk]}]}
        base.update(kw)
        return base

    def err(self, **kw):
        with self.assertRaises(ValidationError) as cm:
            services.create_route(self.manager, self.data(**kw))
        return code_of(cm)

    def test_create_and_update(self):
        route = services.create_route(
            self.manager,
            self.data(steps=[{"name": "A", "rule": "any", "reviewer_ids": [self.sup.pk], "group_id": self.accounting.pk}]),
        )
        step = route.steps.get()
        self.assertEqual((step.order, step.rule, step.reviewer_group), (1, "any", self.accounting))
        self.assertEqual(list(step.reviewers.all()), [self.sup])
        services.update_route(self.manager, route, {"is_active": False})
        route.refresh_from_db()
        self.assertFalse(route.is_active)
        self.assertEqual(route.steps.count(), 1)  # untouched
        services.update_route(self.manager, route, {"steps": [{"name": "B", "reviewer_ids": [self.acc1.pk]}, {"name": "C", "group_id": self.accounting.pk}]})
        self.assertEqual([s.name for s in route.steps.order_by("order")], ["B", "C"])
        self.assertEqual(AuditLog.objects.filter(action__in=["route_create", "route_update"]).count(), 4)  # incl. the fixture route

    def test_validation(self):
        self.assertEqual(self.err(name=" "), ("required", "name"))
        self.assertEqual(self.err(name="x" * 121), ("too_long", "name"))
        self.assertEqual(self.err(name="ซื้อ"), ("name_taken", "name"))
        self.assertEqual(self.err(name="ซื้อ".upper()), ("name_taken", "name"))
        self.assertEqual(self.err(steps=[]), ("required", "steps"))
        self.assertEqual(self.err(steps=[{"name": "A", "reviewer_ids": [self.sup.pk]}] * 11), ("too_many_steps", "steps"))
        self.assertEqual(self.err(steps=[{"name": "A"}]), ("step_no_reviewers", "steps"))
        self.assertEqual(self.err(steps=[{"name": "A", "reviewer_ids": [self.nobody.pk]}]), ("reviewer_not_allowed", "steps"))
        self.assertEqual(self.err(steps=[{"name": "", "reviewer_ids": [self.sup.pk]}]), ("required", "steps"))
        self.assertEqual(ReviewRoute.objects.count(), 1)

    def test_rename_to_own_name_is_fine_but_not_to_anothers(self):
        other = services.create_route(self.manager, self.data())
        services.update_route(self.manager, other, {"name": "สายใหม่"})
        with self.assertRaises(ValidationError) as cm:
            services.update_route(self.manager, other, {"name": "ซื้อ"})
        self.assertEqual(code_of(cm), ("name_taken", "name"))

    def test_manage_only(self):
        for u in (self.sup, self.mgr, self.nobody):
            with self.assertRaises(PermissionDenied):
                services.create_route(u, self.data())
            with self.assertRaises(PermissionDenied):
                services.update_route(u, self.route, {"name": "x"})


class AuditAndNotificationCodeTests(Base):
    def test_every_write_is_audited(self):
        review = self.submit()
        self.decide(self.sup, review, "changes")
        services.resubmit(self.submitter, review, note="x", version=1)
        services.comment(self.sup, review, text="x")
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        services.replace_reviewer(self.manager, a, self.other)
        services.cancel(self.submitter, review)
        actions = set(AuditLog.objects.filter(module="review").values_list("action", flat=True))
        self.assertTrue(
            {"review_submit", "review_changes", "review_resubmit", "review_comment", "review_replace", "review_cancel",
             "route_create"} <= actions,
            actions,
        )

    def test_only_documented_codes_are_used(self):
        self.delegate(self.sup, self.other)
        review = self.submit()
        self.decide(self.other, review)
        self.decide(self.acc1, review, "changes")
        services.resubmit(self.submitter, review, note="x", version=1)
        services.comment(self.acc2, review, text="x")
        services.cancel(self.submitter, review)
        codes = set(Notification.objects.values_list("code", flat=True))
        allowed = {
            "review.your_turn", "review.your_turn_delegate", "review.step_passed", "review.approved", "review.changes",
            "review.rejected", "review.resubmitted", "review.cancelled", "review.comment", "review.reminder",
            "review.delegated", "review.delegation_cancelled",
        }
        self.assertTrue(codes <= allowed, codes - allowed)
        self.assertTrue({"review.your_turn_delegate", "review.step_passed", "review.changes", "review.resubmitted",
                         "review.comment", "review.cancelled", "review.delegated"} <= codes, codes)
        for n in Notification.objects.exclude(code__startswith="review.deleg"):
            self.assertIn("number", n.params, n.code)
            self.assertIn("title", n.params, n.code)
            self.assertTrue(n.message and n.url, n.code)
