"""Runs small pieces of frontend JS in node (skipped when node is not installed)."""

import json
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from unittest import skipUnless

from django.test import SimpleTestCase

SCRIPT = """
const fs = require("fs");
global.window = global;
global.location = { origin: "https://wh.example", search: "" };
global.document = { addEventListener() {} };
new Function(fs.readFileSync(process.argv[1], "utf8"))();
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map((c) => sameSitePath(c, "/"))));
console.log(JSON.stringify(cases.map((c) => safeUrl(c))));
"""


@skipUnless(shutil.which("node"), "node is not installed")
class SameSiteTests(SimpleTestCase):
    def run_js(self, cases):
        ui = Path(settings.BASE_DIR) / "frontend/assets/js/ui.js"
        out = subprocess.run(
            ["node", "-e", SCRIPT, str(ui), json.dumps(cases)], capture_output=True, text=True, timeout=30, check=True
        ).stdout.splitlines()
        return json.loads(out[0]), json.loads(out[1])

    def test_only_own_origin_is_accepted(self):
        bad = ["//evil.com", "/\t/evil.com", "/\\evil.com", "/\n/evil.com", "https://evil.com/x", "javascript:alert(1)", "", None, "\\\\evil.com"]
        good = ["/maintenance/ticket.html?no=MR-1#top", "/", "https://wh.example/a?b=1"]
        paths, urls = self.run_js(bad + good)
        self.assertEqual(paths[: len(bad)], ["/"] * len(bad))
        self.assertEqual(urls[: len(bad)], ["#"] * len(bad))
        self.assertEqual(paths[len(bad) :], ["/maintenance/ticket.html?no=MR-1#top", "/", "/a?b=1"])
