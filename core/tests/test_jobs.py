from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from core import jobs
from core.models import ApiToken, JobRun, Notification

User = get_user_model()


class JobTestCase(TestCase):
    """Runs against a private registry so real jobs don't interfere."""

    def setUp(self):
        patcher = mock.patch.dict(jobs.REGISTRY, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # autodiscover would re-import nothing new (modules already imported) but
        # keep the test registry exactly as we set it.
        p2 = mock.patch.object(jobs, "autodiscover")
        p2.start()
        self.addCleanup(p2.stop)
        self.calls = []

    def add(self, name, every=10, fail=False):
        def func():
            self.calls.append(name)
            if fail:
                raise RuntimeError("boom " + name)

        jobs.job(name, every_minutes=every)(func)


class RunDueTests(JobTestCase):
    def test_never_run_job_is_due_then_waits(self):
        self.add("a", every=10)
        now = timezone.now()
        self.assertEqual([r["name"] for r in jobs.run_due(now=now)], ["a"])
        self.assertEqual(jobs.run_due(now=now + timedelta(minutes=5)), [])
        self.assertEqual([r["name"] for r in jobs.run_due(now=now + timedelta(minutes=10))], ["a"])
        run = JobRun.objects.get(name="a")
        self.assertEqual((run.last_status, run.run_count), ("ok", 2))
        self.assertIsNotNone(run.last_finished_at)

    def test_force_runs_only_named_job_even_if_not_due(self):
        self.add("a")
        self.add("b")
        now = timezone.now()
        jobs.run_due(now=now)
        self.calls.clear()
        jobs.run_due(now=now, force=["b"])
        self.assertEqual(self.calls, ["b"])

    def test_failure_is_recorded_and_others_still_run(self):
        self.add("a_bad", fail=True)
        self.add("b_good")
        results = {r["name"]: r for r in jobs.run_due()}
        self.assertEqual(results["a_bad"]["status"], "error")
        self.assertEqual(results["b_good"]["status"], "ok")
        bad = JobRun.objects.get(name="a_bad")
        self.assertEqual(bad.last_status, "error")
        self.assertIn("boom a_bad", bad.last_error)
        self.assertIn("Traceback", bad.last_error)

    def test_running_job_is_not_started_twice(self):
        self.add("a")
        now = timezone.now()
        JobRun.objects.create(name="a", last_started_at=now - timedelta(minutes=11), last_status="running")
        self.assertEqual(jobs.run_due(now=now), [])  # another process is on it
        self.assertEqual(self.calls, [])


class CleanupJobTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="x")

    def note(self, days_old, is_read):
        n = Notification.objects.create(recipient=self.user, message="m", is_read=is_read)
        Notification.objects.filter(pk=n.pk).update(created_at=timezone.now() - timedelta(days=days_old))
        return n.pk

    @override_settings(WORKHUB_NOTIFICATION_RETENTION_DAYS=180)
    def test_cleanup_notifications_only_old_read(self):
        old_read = self.note(200, True)
        old_unread = self.note(200, False)
        new_read = self.note(10, True)
        jobs.cleanup_notifications()
        left = set(Notification.objects.values_list("pk", flat=True))
        self.assertEqual(left, {old_unread, new_read})
        self.assertNotIn(old_read, left)

    def test_cleanup_tokens(self):
        now = timezone.now()

        def token(name, revoked=False, expires=None, created_days_ago=0):
            t, _ = ApiToken.issue(self.user, name, expires)
            ApiToken.objects.filter(pk=t.pk).update(
                revoked=revoked, created_at=now - timedelta(days=created_days_ago)
            )
            return name

        token("expired_long_ago", expires=now - timedelta(days=40))
        token("revoked_long_ago", revoked=True, created_days_ago=40)
        token("revoked_recently", revoked=True, created_days_ago=2)
        token("expired_recently", expires=now - timedelta(days=3))
        token("active_old", created_days_ago=400)
        token("active_future", expires=now + timedelta(days=5))
        jobs.cleanup_tokens()
        self.assertEqual(
            set(ApiToken.objects.values_list("name", flat=True)),
            {"revoked_recently", "expired_recently", "active_old", "active_future"},
        )

    def test_builtin_jobs_are_registered(self):
        self.assertIn("core.cleanup_notifications", jobs.REGISTRY)
        self.assertIn("core.cleanup_tokens", jobs.REGISTRY)


class RunJobsCommandTests(JobTestCase):
    def test_list(self):
        self.add("a")
        out = StringIO()
        call_command("run_jobs", "--list", stdout=out)
        self.assertIn("a  every 10 min", out.getvalue())

    def test_once_and_force(self):
        self.add("a")
        out = StringIO()
        call_command("run_jobs", "--once", stdout=out)
        self.assertIn("a: ok", out.getvalue())
        out = StringIO()
        call_command("run_jobs", stdout=out)  # not due again
        self.assertEqual(out.getvalue(), "")
        out = StringIO()
        call_command("run_jobs", "--force", "a", stdout=out)
        self.assertIn("a: ok", out.getvalue())

    def test_loop_refreshes_database_connections_around_every_round(self):
        import os
        import signal
        from unittest import mock

        calls = []

        def fake_round(self_, force):
            calls.append("round")
            os.kill(os.getpid(), signal.SIGTERM)  # the loop stops after this round

        old = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch("core.management.commands.run_jobs.close_old_connections", side_effect=lambda: calls.append("close")), mock.patch(
                "core.management.commands.run_jobs.Command._round", fake_round
            ):
                call_command("run_jobs", "--loop", "--interval", "1", stdout=StringIO())
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)
        self.assertEqual(calls, ["close", "round", "close"])

    def test_force_unknown_name(self):
        with self.assertRaises(CommandError):
            call_command("run_jobs", "--force", "nope")
