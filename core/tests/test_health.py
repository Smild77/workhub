import os
import tempfile
import time
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

User = get_user_model()


class HealthTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user("boss", password="pw-123456", is_staff=True)
        self.user = User.objects.create_user("worker", password="pw-123456")

    def test_live_needs_no_login(self):
        r = self.client.get("/api/health/live")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ok": True})

    def test_anonymous_gets_401(self):
        self.assertEqual(self.client.get("/api/health").status_code, 401)

    def test_non_staff_gets_403(self):
        self.client.force_login(self.user)
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "forbidden")

    def test_staff_gets_report(self):
        self.client.force_login(self.staff)
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        for key in ("ok", "version", "build", "database", "disk", "backup", "jobs"):
            self.assertIn(key, data)
        from pathlib import Path
        from django.conf import settings
        self.assertEqual(data["version"], (Path(settings.BASE_DIR) / "VERSION").read_text().strip())
        self.assertTrue(data["database"]["ok"])
        for key in ("path", "free_gb", "total_gb", "free_percent"):
            self.assertIn(key, data["disk"])
        self.assertEqual(set(data["backup"]), {"last_at", "age_hours", "ok"})
        names = {j["name"] for j in data["jobs"]}
        self.assertIn("core.cleanup_notifications", names)
        self.assertEqual(
            set(data["jobs"][0]), {"name", "every_minutes", "last_finished_at", "last_status", "last_error"}
        )

    def test_no_backup_means_not_ok(self):
        self.client.force_login(self.staff)
        with tempfile.TemporaryDirectory() as d, override_settings(WORKHUB_BACKUP_DIR=Path(d)):
            data = self.client.get("/api/health").json()
        self.assertEqual(data["backup"], {"last_at": None, "age_hours": None, "ok": False})
        self.assertFalse(data["ok"])

    def test_backup_age_from_newest_file(self):
        self.client.force_login(self.staff)
        with tempfile.TemporaryDirectory() as d, override_settings(WORKHUB_BACKUP_DIR=Path(d)):
            old = Path(d, "db-20260101-0000.sql.gz")
            new = Path(d, "db-20260102-0000.sql.gz")
            old.write_bytes(b"x")
            new.write_bytes(b"x")
            Path(d, "media-1.tar.gz").write_bytes(b"x")  # ignored
            now = time.time()
            os.utime(old, (now - 100 * 3600, now - 100 * 3600))
            os.utime(new, (now - 3 * 3600, now - 3 * 3600))
            data = self.client.get("/api/health").json()
            self.assertAlmostEqual(data["backup"]["age_hours"], 3.0, delta=0.2)
            self.assertTrue(data["backup"]["ok"])
            os.utime(new, (now - 40 * 3600, now - 40 * 3600))
            data = self.client.get("/api/health").json()
            self.assertFalse(data["backup"]["ok"])
