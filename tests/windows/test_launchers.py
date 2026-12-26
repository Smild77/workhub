"""Runs the real .cmd launchers the way a person would, answering through stdin.

    python -X utf8 tests/windows/test_launchers.py

Windows only, and meant for the CI machine: it adds, changes and removes firewall rules,
so it needs an administrator. The steps build on each other and run in order.
"""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = Path(tempfile.mkdtemp()) / "WorkHub ทดสอบ"  # a space and Thai, like many user folders
LOG = SITE.parent / "log.txt"
OFFLINE = {"PIP_INDEX_URL": "http://127.0.0.1:9", "PIP_RETRIES": "0"}
RULE = "WorkHub Pilot 8000"
SYSTEM = os.environ.get("SystemRoot", r"C:\Windows")


def powershell(script):
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, encoding="utf-8", errors="replace")
    return done.stdout.strip()


def answers(host="127.0.0.1"):
    try:
        with urllib.request.urlopen(f"http://{host}:8000/login.html", timeout=3) as page:
            return page.status == 200
    except OSError:
        return False


class Launcher:
    """One run of a launcher. `typed` is all the person types; after that nobody answers."""

    def __init__(self, *command, typed="", env=None):
        self.log = open(LOG, "w+", encoding="utf-8", errors="replace")
        self.process = subprocess.Popen(
            ["cmd", "/d", "/c", *command], cwd=SITE, env={**os.environ, **(env or {})},
            stdin=subprocess.PIPE, stdout=self.log, stderr=subprocess.STDOUT,
        )
        self.process.stdin.write(typed.replace("\n", "\r\n").encode())
        self.process.stdin.close()

    @property
    def output(self):
        return LOG.read_text(encoding="utf-8", errors="replace")

    def finish(self, seconds=300):
        try:
            return self.process.wait(seconds)
        finally:
            self.stop()

    def wait_for_site(self, seconds=300):
        end = time.time() + seconds
        while time.time() < end and self.process.poll() is None:
            if answers():
                return True
            time.sleep(1)
        return False

    def stop(self):
        subprocess.run(["taskkill", "/f", "/t", "/pid", str(self.process.pid)], capture_output=True)
        self.process.wait(30)
        self.log.close()
        print(f"\n--- {self._what()} ---\n{self.output}", flush=True)
        for _ in range(20):
            if not answers():
                return
            time.sleep(1)
        raise AssertionError("the site is still running")

    def _what(self):
        return " ".join(self.process.args[3:])


@unittest.skipUnless(os.name == "nt", "Windows only")
class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shutil.copytree(
            ROOT, SITE, ignore=shutil.ignore_patterns(".git", ".venv", ".cache", "__pycache__", "media", "db.sqlite3")
        )
        powershell(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue")

    def test_1_nothing_is_installed_without_a_yes(self):
        run = Launcher(r"scripts\check-pc.cmd")
        self.assertEqual(run.finish(), 1)
        self.assertIn("[ขาด]", run.output)
        self.assertIn("-m venv .venv", run.output)
        self.assertFalse((SITE / ".venv").exists())

    def test_2_local_installs_after_a_yes_and_starts(self):
        run = Launcher(r"scripts\local.cmd", typed="y\n")
        self.assertTrue(run.wait_for_site(), run.output)
        self.assertIn("admin / demo1234", run.output)
        second = subprocess.run(
            ["cmd", "/d", "/c", r"scripts\check-pc.cmd"], cwd=SITE, stdin=subprocess.DEVNULL, capture_output=True
        )
        run.stop()
        self.assertEqual(second.returncode, 1)
        self.assertRegex(second.stdout.decode("utf-8"), r"8000 ถูกใช้อยู่ โดย python\.exe \(PID \d+\)")

    def test_3_starts_without_questions_or_internet_once_all_is_there(self):
        run = Launcher(r"scripts\local.cmd", env=OFFLINE)
        up = run.wait_for_site()
        run.stop()
        self.assertTrue(up)
        self.assertNotIn("[ขาด]", run.output)

    def test_4_pilot_starts_for_the_lan_without_touching_the_firewall(self):
        run = Launcher(r"scripts\pilot.cmd", env=OFFLINE)
        up = run.wait_for_site()
        lan = socket.gethostbyname(socket.gethostname())
        reachable = answers(lan)
        run.stop()
        self.assertTrue(up)
        self.assertTrue(reachable, lan)
        self.assertIn(f"http://{lan}:8000/", run.output)
        self.assertIn("ยังไม่ให้มือถือเข้า", run.output)
        self.assertIn("admin / demo1234", run.output)  # not admin1234: local.cmd made this database
        self.assertEqual(powershell(f"@(Get-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue).Count"), "0")

    def test_5_firewall_opens_after_a_yes(self):
        # What pressing Cancel in the "Windows Security Alert" leaves behind.
        program = subprocess.run(
            [SITE / ".venv/Scripts/python.exe", "-c", "import sys; print(sys._base_executable)"], capture_output=True, text=True
        ).stdout.strip()
        blocked = f"TCP Query User{{WORKHUB-TEST}}{program}"
        powershell(f"New-NetFirewallRule -Name '{blocked}' -DisplayName 'python.exe' -Direction Inbound -Action Block -Program '{program}'")
        self.addCleanup(powershell, f"Remove-NetFirewallRule -Name '{blocked}'; Remove-NetFirewallRule -DisplayName '{RULE}'")

        run = Launcher(r"scripts\check-pc.cmd", "--phones", typed="y\n")
        self.assertEqual(run.finish(), 0)
        self.assertIn("Disable-NetFirewallRule", run.output)
        self.assertEqual(powershell(f"(Get-NetFirewallRule -DisplayName '{RULE}').Enabled"), "True")
        self.assertEqual(powershell(f"(Get-NetFirewallRule -Name '{blocked}').Enabled"), "False")

        run = Launcher(r"scripts\check-pc.cmd", "--phones")
        self.assertEqual(run.finish(), 0)
        self.assertIn("Windows Firewall ให้มือถือเข้าได้", run.output)

        # Pressing Allow in that alert is enough by itself.
        powershell(f"Remove-NetFirewallRule -DisplayName '{RULE}'; Set-NetFirewallRule -Name '{blocked}' -Action Allow -Enabled True")
        run = Launcher(r"scripts\check-pc.cmd", "--phones")
        self.assertEqual(run.finish(), 0)
        self.assertIn("Windows Firewall ให้มือถือเข้าได้", run.output)

    def test_6_broken_venv_is_made_again(self):
        config = SITE / ".venv" / "pyvenv.cfg"
        config.write_text("home = C:\\gone\nversion = 3.13.0\n")
        run = Launcher(r"scripts\check-pc.cmd", typed="y\n")
        self.assertEqual(run.finish(), 0)
        self.assertIn("-m venv --clear .venv", run.output)
        self.assertNotIn("gone", config.read_text())

    # A PC without Python: only Windows' own folders, and nothing in the usual install folders.
    NO_PYTHON = {
        "PATH": rf"{SYSTEM}\System32;{SYSTEM}\System32\WindowsPowerShell\v1.0;{os.environ.get('LocalAppData')}\Microsoft\WindowsApps",
        "ProgramFiles": r"C:\nothing here",
    }

    def test_7_says_how_to_get_python(self):
        run = Launcher(r"scripts\check-pc.cmd", env={**self.NO_PYTHON, "LocalAppData": r"C:\nothing here"})
        self.assertEqual(run.finish(), 1)
        self.assertIn("[MISSING]  Python 3.11 or newer", run.output)
        self.assertRegex(run.output, "winget install|https://www.python.org/downloads/windows/")

    @unittest.skipUnless(os.environ.get("WORKHUB_TEST_WINGET"), "installs Python for real")
    def test_8_installs_python_after_a_yes(self):
        run = Launcher(r"scripts\check-pc.cmd", typed="Y\ny\n", env=self.NO_PYTHON)
        code = run.finish(600)
        self.assertIn("[มี]   Python 3.13", run.output)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2, argv=[sys.argv[0], *sys.argv[1:]])
