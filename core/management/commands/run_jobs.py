"""
Run scheduled jobs (see core/jobs.py).

    python manage.py run_jobs                 run what is due, once, then exit
    python manage.py run_jobs --loop          keep running (the scheduler container)
    python manage.py run_jobs --list          show jobs and their last result
    python manage.py run_jobs --force NAME    run that job now, even if not due
"""

import signal
import threading

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from core import jobs
from core.models import JobRun


class Command(BaseCommand):
    help = "Run scheduled jobs"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="run due jobs once and exit (default)")
        parser.add_argument("--loop", action="store_true", help="run forever, until SIGTERM/Ctrl+C")
        parser.add_argument("--interval", type=int, default=300, help="seconds between rounds with --loop")
        parser.add_argument("--list", action="store_true", help="list jobs and exit")
        parser.add_argument("--force", action="append", metavar="NAME", help="run this job now (repeatable)")

    def handle(self, *args, **opts):
        jobs.autodiscover()
        if opts["list"]:
            return self._list()
        force = opts["force"] or []
        unknown = [n for n in force if n not in jobs.REGISTRY]
        if unknown:
            raise CommandError("Unknown job: " + ", ".join(unknown))

        if not opts["loop"]:
            self._round(force)
            return

        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        self.stdout.write(f"Scheduler started, checking every {opts['interval']} s")
        while not stop.is_set():
            # Drop connections that died (database restarted) so the round starts on a fresh one;
            # a long-running process outside the request cycle must do this itself.
            close_old_connections()
            try:
                self._round(force)
            except Exception as exc:  # noqa: BLE001 - e.g. database restarting; try again next round
                self.stderr.write(f"Round failed: {exc}")
            finally:
                close_old_connections()
            force = []  # --force only applies to the first round
            stop.wait(opts["interval"])
        self.stdout.write("Scheduler stopped")

    def _round(self, force):
        for r in jobs.run_due(force=force):
            self.stdout.write(f"{r['name']}: {r['status']}")

    def _list(self):
        runs = {r.name: r for r in JobRun.objects.all()}
        for name, j in sorted(jobs.REGISTRY.items()):
            r = runs.get(name)
            last = r.last_finished_at.isoformat(timespec="seconds") if r and r.last_finished_at else "never"
            status = r.last_status if r else "-"
            self.stdout.write(f"{name}  every {j.every_minutes} min  last: {last}  status: {status}")
