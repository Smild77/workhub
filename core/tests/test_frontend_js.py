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


THEME_SCRIPT = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function boot(store, osDark) {
  const attrs = {};
  const listeners = [];
  const win = {
    localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
    matchMedia: () => ({ get matches() { return osDark.v; }, addEventListener: (_e, fn) => listeners.push(fn) }),
    addEventListener() {},
  };
  const meta = { content: "", setAttribute(k, v) { this.content = v; } };
  const root = { style: { setProperty() {} }, setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: (k) => attrs[k] };
  const doc = { documentElement: root, querySelector: () => meta };
  new Function("window", "document", "localStorage", src)(win, doc, win.localStorage);
  return { whTheme: win.whTheme, attrs, listeners, meta };
}
const out = {};
const store = {};
const os = { v: false };
let t = boot(store, os);
out.default = [t.attrs["data-theme"], t.attrs["data-theme-pref"]];
t.whTheme.set("dark");
out.afterSet = [t.attrs["data-theme"], store["wh-theme"], t.meta.content];
t = boot(store, os); // "reload": same storage
out.afterReload = [t.attrs["data-theme"], t.attrs["data-theme-pref"]];
t.whTheme.fromProfile("light"); // this browser already chose: the profile must not win
out.profileIgnored = t.attrs["data-theme"];
const fresh = boot({}, os);
fresh.whTheme.fromProfile("dark"); // a new device takes the profile value
out.profileUsed = fresh.attrs["data-theme"];
const sys = boot({}, os);
os.v = true;
sys.listeners.forEach((fn) => fn());
out.systemFollowsOs = sys.attrs["data-theme"];
out.cycle = ["system", "light", "dark"].map((m) => { const x = boot({ "wh-theme": m }, { v: false }); return x.whTheme.next(); });
out.badStored = boot({ "wh-theme": "purple" }, { v: false }).attrs["data-theme-pref"];
console.log(JSON.stringify(out));
"""


@skipUnless(shutil.which("node"), "node is not installed")
class ThemeJsTests(SimpleTestCase):
    def test_theme_choice_persists_and_follows_the_os(self):
        theme = Path(settings.BASE_DIR) / "frontend/assets/js/theme.js"
        res = subprocess.run(["node", "-e", THEME_SCRIPT, str(theme)], capture_output=True, text=True, timeout=30, check=True)
        out = json.loads(res.stdout)
        self.assertEqual(out["default"], ["light", "system"])
        self.assertEqual(out["afterSet"], ["dark", "dark", "#172033"])
        self.assertEqual(out["afterReload"], ["dark", "dark"])
        self.assertEqual(out["profileIgnored"], "dark")
        self.assertEqual(out["profileUsed"], "dark")
        self.assertEqual(out["systemFollowsOs"], "dark")
        self.assertEqual(out["cycle"], ["light", "dark", "system"])
        self.assertEqual(out["badStored"], "system")
