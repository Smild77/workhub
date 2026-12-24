"""The scripts people start WorkHub with on their own PC (scripts/check_pc.py and friends).

Running the .cmd files for real needs Windows: see tests/windows/test_launchers.py.
"""

import io
import re
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from pilot.pilot_runner import ADMIN_PASSWORD
from scripts import check_pc

ROOT = Path(__file__).resolve().parents[2]


class CheckPcTests(SimpleTestCase):
    def test_every_local_package_is_pinned(self):
        self.assertEqual(check_pc.wanted()["Django"][:4], "5.2.")
        self.assertGreaterEqual(len(check_pc.wanted()), 10)

    def test_missing_packages(self):
        wanted = {"Django": "5.2.20", "dj-database-url": "3.1.2", "Pillow": "13.0.0", "openpyxl": "3.1.5"}
        installed = {"django": "5.2.20", "dj_database_url": "3.1.2", "pillow": "12.0.0"}
        self.assertEqual(check_pc.missing_packages(wanted, installed), ["Pillow", "openpyxl"])

    def test_only_a_yes_installs(self):
        for answer in ("y", "Y", " yes ", "ใช่", "ั"):  # the last one: Y typed on a Thai keyboard
            with mock.patch("builtins.input", return_value=answer):
                self.assertTrue(check_pc.ask("?"), answer)
        for answer in ("", "n", "no", "ไม่", "ื"):
            with mock.patch("builtins.input", return_value=answer):
                self.assertFalse(check_pc.ask("?"), answer)

    def test_nothing_runs_without_a_yes(self):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            mock.patch("builtins.input", side_effect=EOFError),
            mock.patch.object(check_pc.subprocess, "Popen") as popen,
        ):
            self.assertFalse(check_pc.install_packages(new_venv=True))
        popen.assert_not_called()
        # the commands are shown, for whoever wants to type them
        self.assertIn("-m venv", out.getvalue())
        self.assertIn("-m pip install -r requirements-local.txt", out.getvalue())

    def test_pip_errors_in_plain_words(self):
        # Without a connection pip ends with "No matching distribution" as well: the connection is the reason.
        offline = (
            "WARNING: Retrying (Retry(total=0)) after connection broken by 'NewConnectionError(...)'\n"
            "ERROR: No matching distribution found for Django==5.2.20"
        )
        self.assertIn("pypi.org ไม่ได้", check_pc.explain(offline))
        self.assertIn("ใบรับรอง", check_pc.explain("SSLError(SSLCertVerificationError('CERTIFICATE_VERIFY_FAILED'))"))
        self.assertIn("Python 3.13", check_pc.explain("ERROR: No matching distribution found for Pillow==13.0.0"))
        self.assertIn("ปิดหน้าต่าง", check_pc.explain("ERROR: [WinError 5] Access is denied: 'x.pyd'"))

    def firewall(self, *rules, networks=("Private",)):
        parsed = [(f"rule {i}", check_pc.parse_rule(f"v2.33|Active=TRUE|Dir=In|{rule}|")) for i, rule in enumerate(rules)]
        commands = check_pc.firewall_commands(r"C:\Py\python.exe", parsed, set(networks))
        return [re.sub(r"New-.*-LocalPort 8000", "open the port", command) for command in commands]

    def test_firewall_already_lets_phones_in(self):
        ours = r"Action=Allow|Protocol=6|LPort=8000|Name=WorkHub Pilot 8000"
        pressed_allow = r"Action=Allow|Protocol=6|Profile=Private|App=C:\py\python.exe|Name=python.exe"
        self.assertEqual(self.firewall(ours), [])
        self.assertEqual(self.firewall(pressed_allow), [])
        # ... which Windows remembers as "not on public networks"
        self.assertEqual(self.firewall(pressed_allow, r"Action=Block|Profile=Public|App=C:\py\python.exe"), [])
        self.assertEqual(self.firewall(pressed_allow, networks=["Public"]), ["open the port"])

    def test_firewall_needs_opening(self):
        self.assertEqual(self.firewall(), ["open the port"])
        self.assertEqual(
            self.firewall(
                r"Action=Allow|Protocol=17|LPort=8000|Name=UDP only",
                r"Action=Allow|Protocol=6|LPort=80|LPort=443|Name=other ports",
                r"Action=Allow|Protocol=6|App=C:\Other\python.exe|Name=another Python",
            ),
            ["open the port"],
        )

    def test_firewall_block_after_pressing_cancel(self):
        cancel = r"Action=Block|Protocol=6|App=C:\py\python.exe|Name=python.exe"
        ours = r"Action=Allow|Protocol=6|LPort=8000"
        self.assertEqual(self.firewall(cancel), ["Disable-NetFirewallRule -Name 'rule 0'", "open the port"])
        self.assertEqual(self.firewall(ours, cancel), ["Disable-NetFirewallRule -Name 'rule 1'"])

    def test_firewall_stays_closed_without_an_administrator(self):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            mock.patch("builtins.input", return_value="y"),
            mock.patch.object(check_pc, "powershell", return_value=mock.Mock(stdout="Private\n")) as powershell,
            mock.patch.object(check_pc, "firewall_rules", return_value=[]),
        ):
            check_pc.open_firewall("python.exe", ["New-NetFirewallRule -DisplayName 'x'"])
        self.assertIn("-Verb RunAs", powershell.call_args_list[0][0][0])
        self.assertIn("New-NetFirewallRule -DisplayName ''x''", powershell.call_args_list[0][0][0])
        self.assertIn("ส่งคำสั่งข้างบนให้ IT", out.getvalue())

    def test_same_oldest_python_everywhere(self):
        for name in ("scripts/check-pc.cmd", "scripts/pilot.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(f"sys.version_info >= {check_pc.OLDEST_PYTHON}", text, name)
        major, minor = check_pc.OLDEST_PYTHON
        self.assertIn(f"Python {major}.{minor} or newer", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_cmd_files_are_plain_ascii(self):
        # cmd.exe loses its place in a batch file with Thai in it. Thai belongs in check_pc.py.
        for path in (ROOT / "scripts").glob("*.cmd"):
            self.assertTrue(path.read_bytes().isascii(), path.name)


class DemoLoginTests(TestCase):
    def shown(self):
        out = io.StringIO()
        call_command("demo_login", stdout=out)
        return re.search(r"admin / (\S+)", out.getvalue())[1]

    def test_shows_the_password_that_works(self):
        admin = get_user_model().objects.create_superuser("admin", "", "demo1234")  # local.cmd
        self.assertEqual(self.shown(), "demo1234")
        admin.set_password(ADMIN_PASSWORD)  # pilot.cmd, first run
        admin.save()
        self.assertEqual(self.shown(), ADMIN_PASSWORD)
        admin.set_password("my-own-password")
        admin.save()
        self.assertEqual(self.shown(), "(รหัสที่เปลี่ยนไว้)")
