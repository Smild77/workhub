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


SIDE_SCRIPT = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function boot(store, wide) {
  const attrs = {};
  const media = { matches: wide, addEventListener(_e, fn) { this.fn = fn; } };
  const win = {
    localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
    matchMedia: () => media,
  };
  const root = { setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: (k) => attrs[k] };
  new Function("window", "document", src)(win, { documentElement: root });
  return { side: win.whSide, now: () => attrs["data-side"], resize(w) { media.matches = w; media.fn(); } };
}
const out = {};
const store = {};
let page = boot(store, true);
out.first = page.now();
page.side.toggle();
out.collapsed = [page.now(), store["wh-side"]];
out.nextPage = boot(store, true).now();
page.resize(false); page.side.toggle();
out.narrowOpen = [page.now(), page.side.isOver(), store["wh-side"]];
page.side.close(); page.resize(true);
out.wideAgain = page.now();
out.narrowStart = boot({ "wh-side": "open" }, false).now();
console.log(JSON.stringify(out));
"""


@skipUnless(shutil.which("node"), "node is not installed")
class SideMenuJsTests(SimpleTestCase):
    def test_choice_is_kept_on_wide_screens_only(self):
        js = Path(settings.BASE_DIR) / "frontend/assets/js/sidebar.js"
        out = subprocess.run(["node", "-e", SIDE_SCRIPT, str(js)], capture_output=True, text=True, timeout=30, check=True).stdout
        self.assertEqual(json.loads(out), {
            "first": "open",
            "collapsed": ["closed", "closed"],
            "nextPage": "closed",
            "narrowOpen": ["open", True, "closed"],
            "wideAgain": "closed",
            "narrowStart": "closed",
        })


I18N_SCRIPT = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
const late = { textContent: "My work", getAttribute: () => "nav.my_work" }; // further down the page
const found = [];
const waiting = [];
const doc = {
  readyState: "loading",
  documentElement: { classList: { add() {}, remove() {} }, lang: "" },
  addEventListener: (name, fn) => { if (name === "readystatechange") waiting.push(fn); },
  querySelectorAll: (q) => (q === "[data-i18n]" ? found : []),
};
const win = { localStorage: { getItem: () => null, setItem() {} } };
const fetch = async () => ({ ok: true, json: async () => ({ nav: { my_work: "งานของฉัน" } }) });
new Function("window", "document", "fetch", "setTimeout", "clearTimeout", src)(win, doc, fetch, () => 0, () => {});
setImmediate(() => { // the translations are here, the rest of the page arrives now
  found.push(late);
  doc.readyState = "interactive";
  waiting.forEach((fn) => fn());
  setImmediate(() => console.log(late.textContent));
});
"""


@skipUnless(shutil.which("node"), "node is not installed")
class TranslationOrderTests(SimpleTestCase):
    def test_elements_read_after_the_translations_are_translated_too(self):
        js = Path(settings.BASE_DIR) / "frontend/assets/js/i18n.js"
        out = subprocess.run(["node", "-e", I18N_SCRIPT, str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "งานของฉัน", out.stderr)
