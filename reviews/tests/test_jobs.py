from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from core import jobs
from core.models import JobRun, Notification
from reviews import services
from reviews.models import ReviewAssignment, ReviewRequest

from .base import Base


class ReminderTests(Base):
    def age(self, review, days, order=1):
        step = review.steps.get(order=order)
        step.started_at = timezone.now() - timedelta(days=days)
        step.save()

    def reminders(self, user):
        return Notification.objects.filter(recipient=user, code="review.reminder")

    def test_waits_for_the_configured_number_of_days(self):
        review = self.submit()
        self.age(review, 1)
        self.assertEqual(services.send_reminders(), 0)
        self.age(review, 2)
        self.assertEqual(services.send_reminders(), 1)
        n = self.reminders(self.sup).get()
        self.assertEqual((n.params["number"], n.params["title"], n.params["days"]), (review.number, "ขอซื้อลูกปืน", 2))
        self.assertTrue(n.url.endswith(review.number))
        self.assertEqual(self.reminders(self.submitter).count(), 0)

    @override_settings(WORKHUB_REVIEW_REMIND_DAYS=5)
    def test_setting_is_respected(self):
        review = self.submit()
        self.age(review, 4)
        self.assertEqual(services.send_reminders(), 0)
        self.age(review, 5)
        self.assertEqual(services.send_reminders(), 1)

    def test_once_per_24_hours(self):
        review = self.submit()
        self.age(review, 3)
        self.assertEqual(services.send_reminders(), 1)
        self.assertEqual(services.send_reminders(), 0)  # straight away: nothing new
        self.assertEqual(services.send_reminders(now=timezone.now() + timedelta(hours=23)), 0)
        self.assertEqual(services.send_reminders(now=timezone.now() + timedelta(hours=25)), 1)
        self.assertEqual(self.reminders(self.sup).count(), 2)
        a = ReviewAssignment.objects.get(step__request=review, reviewer=self.sup)
        self.assertIsNotNone(a.last_reminded_at)

    def test_includes_the_delegate_who_is_effective_today(self):
        review = self.submit()
        self.delegate(self.sup, self.other)
        self.delegate(self.sup, self.acc1, start=10, end=12)  # not yet
        self.age(review, 3)
        self.assertEqual(services.send_reminders(), 1)  # one assignment reminded
        self.assertEqual(self.reminders(self.sup).count(), 1)
        n = self.reminders(self.other).get()
        self.assertEqual(n.params["on_behalf_of"], "Sup")
        self.assertEqual(self.reminders(self.acc1).count(), 0)

    def test_only_pending_people_of_the_active_step_of_requests_in_review(self):
        review = self.submit()
        self.age(review, 3)
        self.age(review, 3, order=2)  # waiting steps are not nagged even if they look old
        self.decide(self.sup, review)  # step 2 starts now (fresh)
        self.age(review, 3, order=2)
        self.assertEqual(services.send_reminders(), 2)  # acc1 and acc2
        self.assertEqual(self.reminders(self.sup).count(), 0)
        self.decide(self.acc1, review, "changes")
        Notification.objects.all().delete()
        ReviewAssignment.objects.update(last_reminded_at=None)
        self.assertEqual(services.send_reminders(), 0)  # sent back: the submitter is on the move

    def test_finished_requests_are_left_alone(self):
        review = self.submit()
        self.age(review, 5)
        services.cancel(self.submitter, review)
        self.assertEqual(services.send_reminders(), 0)
        self.assertEqual(ReviewRequest.objects.get().status, "cancelled")

    def test_resubmit_restarts_the_clock(self):
        review = self.submit()
        self.age(review, 5)
        self.decide(self.sup, review, "changes")
        services.resubmit(self.submitter, review, note="x", version=1)
        self.assertEqual(services.send_reminders(), 0)

    def test_registered_job_runs_through_core_jobs(self):
        review = self.submit()
        self.age(review, 3)
        jobs.autodiscover()
        self.assertIn("reviews.remind", jobs.REGISTRY)
        self.assertEqual(jobs.REGISTRY["reviews.remind"].every_minutes, 60)
        with mock.patch.object(jobs, "autodiscover"):
            result = jobs.run_due(force=["reviews.remind"])
        self.assertEqual([(r["name"], r["status"]) for r in result], [("reviews.remind", "ok")])
        self.assertEqual(self.reminders(self.sup).count(), 1)
        self.assertEqual(JobRun.objects.get(name="reviews.remind").last_status, JobRun.OK)
