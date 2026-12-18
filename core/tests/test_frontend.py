import json
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase

FRONTEND = Path(settings.FRONTEND_DIR)


def flatten(obj, prefix=""):
    out = {}
    for key, value in obj.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(flatten(value, full))
        else:
            out[full] = value
    return out


def load_locale(lang):
    return flatten(json.loads((FRONTEND / "assets" / "locales" / f"{lang}.json").read_text(encoding="utf-8")))


class ServeFrontendTests(TestCase):
    def test_home_has_partials_inlined(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(r["Cache-Control"], "no-cache")
        html = r.content.decode()
        self.assertNotIn("<!--# include", html)
        self.assertIn('<header class="topbar"', html)  # header.html
        self.assertIn("/assets/vendor/alpine.min.js", html)  # head.html

    def test_login_page(self):
        r = self.client.get("/login.html")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("<!--# include", r.content.decode())

    def test_every_page_renders_without_leftover_includes(self):
        for page in FRONTEND.glob("*.html"):
            r = self.client.get("/" + page.name)
            self.assertIn(r.status_code, (200, 404))
            self.assertNotIn("<!--# include", r.content.decode(), page.name)

    def test_maintenance_pages_are_served_with_partials_inlined(self):
        pages = [
            "maintenance/index.html", "maintenance/new.html", "maintenance/ticket.html", "maintenance/complete.html",
            "maintenance/machines.html", "maintenance/machine.html", "maintenance/machine-edit.html",
            "maintenance/qr-sheet.html", "maintenance/board.html", "audit.html",
        ]
        for page in pages:
            self.assertTrue((FRONTEND / page).is_file(), page)
            r = self.client.get("/" + page)
            self.assertEqual(r.status_code, 200, page)
            html = r.content.decode()
            self.assertNotIn("<!--# include", html, page)
            self.assertIn("/assets/vendor/alpine.min.js", html, page)  # head.html
            if page != "maintenance/board.html":
                self.assertIn('<header class="topbar"', html, page)  # header.html
        # the module path serves the overview, the old QR url redirects
        self.assertIn("maintIndexPage", self.client.get("/maintenance/").content.decode())
        r = self.client.get("/maintenance/new/?machine=CNV-03")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r["Location"], "/maintenance/new.html?machine=CNV-03")

    def test_review_pages_are_served_with_partials_inlined(self):
        pages = {
            "reviews/index.html": "reviewIndexPage", "reviews/new.html": "reviewNewPage",
            "reviews/request.html": "reviewRequestPage", "reviews/routes.html": "reviewRoutesPage",
            "reviews/route-edit.html": "reviewRouteEditPage", "reviews/delegations.html": "reviewDelegationsPage",
        }
        for page, component in pages.items():
            r = self.client.get("/" + page)
            self.assertEqual(r.status_code, 200, page)
            html = r.content.decode()
            self.assertNotIn("<!--# include", html, page)
            self.assertIn(component, html, page)
            self.assertIn('<header class="topbar"', html, page)
        self.assertIn("reviewIndexPage", self.client.get("/reviews/").content.decode())

    def test_missing_file_uses_404_page(self):
        r = self.client.get("/nope.html")
        self.assertEqual(r.status_code, 404)
        self.assertIn("notfound.title", r.content.decode())
        self.assertNotIn("<!--# include", r.content.decode())

    def test_path_traversal_is_refused(self):
        for path in [
            "/../config/settings.py",
            "/assets/../../manage.py",
            "/assets/..%2f..%2fmanage.py",
            "/%2e%2e/config/settings.py",
            "/assets/js/../../../manage.py",
        ]:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 404, path)
            self.assertNotIn(b"INSTALLED_APPS", r.content, path)
            self.assertNotIn(b"manage.py", r.content[:200], path)

    def test_static_file_types(self):
        r = self.client.get("/assets/js/api.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r["Content-Type"])
        self.assertEqual(r["Cache-Control"], "max-age=3600")
        r.close()
        r = self.client.get("/assets/locales/th.json")
        self.assertIn("application/json", r["Content-Type"])
        r.close()
        r = self.client.get("/assets/img/favicon.svg")
        self.assertIn("image/svg+xml", r["Content-Type"])
        r.close()

    def test_directory_url_is_not_a_file(self):
        self.assertEqual(self.client.get("/assets/").status_code, 404)

    def test_api_and_admin_are_not_swallowed(self):
        r = self.client.get("/api/me")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["code"], "not_authenticated")
        r = self.client.get("/admin/")
        self.assertEqual(r.status_code, 302)  # to the admin login
        self.assertIn("/admin/login/", r["Location"])


class LocaleTests(TestCase):
    def test_same_keys_in_both_languages(self):
        th, en = load_locale("th"), load_locale("en")
        self.assertEqual(sorted(set(th) - set(en)), [], "keys missing in en.json")
        self.assertEqual(sorted(set(en) - set(th)), [], "keys missing in th.json")

    def test_no_empty_texts(self):
        for lang in ("th", "en"):
            for key, value in load_locale(lang).items():
                self.assertTrue(str(value).strip(), f"{lang}:{key} is empty")

    def test_placeholders_match(self):
        th, en = load_locale("th"), load_locale("en")
        for key in th:
            self.assertEqual(
                set(re.findall(r"\{(\w+)\}", th[key])), set(re.findall(r"\{(\w+)\}", en[key])), f"placeholders of {key}"
            )

    def test_every_literal_key_used_in_the_frontend_exists(self):
        th = load_locale("th")
        attr = re.compile(r'data-i18n(?:-placeholder|-title|-aria-label)?="([^"]+)"')
        # t("a.b") / $t('a.b') / i18n.t("a.b"); keys built with + or `${}` are not matched on purpose
        call = re.compile(r"""(?<![\w])\$?t\(\s*["']([A-Za-z_]+(?:\.\w+)+)["']""")
        files = list(FRONTEND.glob("**/*.html")) + [
            p for p in FRONTEND.glob("assets/js/**/*.js") if "vendor" not in p.parts
        ]
        used = 0
        for f in files:
            text = f.read_text(encoding="utf-8")
            keys = attr.findall(text) + call.findall(text)
            for key in keys:
                used += 1
                self.assertIn(key, th, f"{f.relative_to(FRONTEND)} uses unknown key {key}")
        self.assertGreater(used, 50)  # the regexes really found something

    def test_dynamic_key_families_exist(self):
        th = load_locale("th")
        for lang_key in [
            *(f"maintenance.status.{s}" for s in "new accepted in_progress waiting_parts done closed cancelled".split()),
            *(f"maintenance.priority.{p}" for p in range(1, 5)),
            *(f"levels.{n}" for n in range(4)),
            *(f"maintenance.work.{k}" for k in "assigned_to_me to_verify unassigned overdue reported_by_me".split()),
            *(f"maintenance.work_empty.{k}" for k in "assigned_to_me to_verify unassigned overdue reported_by_me".split()),
            *(f"modules.{m}" for m in ("maintenance", "review", "documents")),
            *(f"maintenance.tab.{k}" for k in "active new working done overdue closed all open".split()),
            *(f"maintenance.step.{k}" for k in "new accepted in_progress done closed".split()),
            *(f"maintenance.action.{k}" for k in "accept start wait_parts complete verify reject cancel".split()),
            *(f"maintenance.toast.{k}" for k in "accept start wait_parts verify reject cancel".split()),
            *(f"maintenance.note_label.{k}" for k in "wait_parts reject cancel".split()),
            *(f"maintenance.event.{k}" for k in "created accept start wait_parts complete verify reject cancel assigned unassigned edited comment comment_files".split()),
            *(f"maintenance.field.{k}" for k in "title description machine location priority due_date assignee".split()),
            *(f"maintenance.board.col.{k}" for k in "new working done".split()),
            *(f"notifications.maintenance.{k}" for k in "new new_urgent assigned moved_away accepted started waiting_parts done verified rejected cancelled comment".split()),
            *(f"audit.modules.{k}" for k in "core maintenance review documents".split()),
            *(f"review.status.{s}" for s in "in_review changes approved rejected cancelled".split()),
            *(f"review.work.{k}" for k in "to_review changes_needed my_waiting stuck".split()),
            *(f"review.work_empty.{k}" for k in "to_review changes_needed my_waiting stuck".split()),
            *(f"review.box.{k}" for k in "to_me mine involved all".split()),
            *(f"review.empty.{k}" for k in "to_me mine involved all".split()),
            *(f"review.decision.{k}" for k in "approve changes reject".split()),
            *(f"review.decision_state.{k}" for k in "approved changes rejected pending not_needed".split()),
            *(f"review.toast.{k}" for k in "approve changes reject resubmit cancel replace comment".split()),
            *(f"review.delegations.status.{k}" for k in "active upcoming ended cancelled".split()),
            *(f"review.event.{k}" for k in "submitted submitted_custom step_started step_skipped step_passed finished_approved resubmitted cancelled approved approved_for changes changes_for rejected rejected_for comment comment_files reassigned".split()),
            *(f"notifications.review.{k}" for k in "your_turn your_turn_delegate step_passed approved changes rejected resubmitted cancelled comment reminder delegated delegation_cancelled".split()),
            *(f"errors.{k}" for k in "in_past comment_required resubmit_empty step_no_reviewers name_taken delegation_overlap already_decided choose_on_behalf".split()),
        ]:
            self.assertIn(lang_key, th)

    def test_status_labels_match_the_model(self):
        from maintenance.models import Ticket

        th = load_locale("th")
        for value, label in Ticket.Status.choices:
            self.assertEqual(th[f"maintenance.status.{value}"], label)
