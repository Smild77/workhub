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
            "maintenance/qr-sheet.html", "maintenance/board.html", "maintenance/log.html", "maintenance/machine-log.html",
            "audit.html",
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

    def test_documents_pages_are_served_with_partials_inlined(self):
        pages = {
            "documents/index.html": "documentsIndexPage", "documents/new.html": "documentsNewPage",
            "documents/fill.html": "documentsFillPage", "documents/doc.html": "documentsDocPage",
            "documents/templates.html": "documentsTemplatesPage", "documents/template.html": "documentsTemplatePage",
            "documents/categories.html": "documentsCategoriesPage",
        }
        for page, component in pages.items():
            r = self.client.get("/" + page)
            self.assertEqual(r.status_code, 200, page)
            html = r.content.decode()
            self.assertNotIn("<!--# include", html, page)
            self.assertIn(component, html, page)
            self.assertIn('<header class="topbar"', html, page)
        self.assertIn("documentsIndexPage", self.client.get("/documents/").content.decode())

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
            *(f"maintenance.action_log.{k}" for k in "verify reject cancel".split()),
            *(f"maintenance.note_label_log.{k}" for k in "reject".split()),
            *(f"maintenance.next.{k}" for k in "log_done log_in_progress".split()),
            *(f"maintenance.event.{k}" for k in "logged log_resent log_reject".split()),
            *(f"maintenance.field.{k}" for k in "work_date action_taken cost".split()),
            *(f"notifications.maintenance.{k}" for k in "logged log_checked".split()),
            "maintenance.step.logged", "errors.work_date_future", "errors.entry_changed",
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

    def test_documents_key_families_exist(self):
        from documents.models import Document, FormTemplate

        th = load_locale("th")
        wanted = [
            *(f"documents.status.{v}" for v in Document.Status.values),
            *(f"documents.templates.status.{v}" for v in FormTemplate.Status.values),
            *(f"documents.type.{k}" for k in "text longtext number money date select check sum".split()),
            *(f"documents.range.{k}" for k in "all today week month custom".split()),
            *(f"documents.event.{k}" for k in "created edited submitted submitted_plain resubmitted review_changes review_approved review_rejected review_cancelled done cancelled downloaded".split()),
            *(f"documents.import_code.{k}" for k in "bad_tag unclosed_tag bad_name unknown_type reserved_name type_conflict statement_not_allowed no_fields too_many_fields bad_sum invalid_file".split()),
            *(f"documents.work.{k}" for k in "changes_needed my_drafts in_review".split()),
            *(f"documents.work_empty.{k}" for k in "changes_needed my_drafts in_review".split()),
            *(f"notifications.documents.{k}" for k in "changes approved rejected cancelled".split()),
            *(f"errors.{k}" for k in (
                "required too_long invalid_number invalid_choice invalid_date invalid_value in_future template_invalid template_inactive "
                "template_locked render_failed template_file_missing code_invalid category_not_found prefix_invalid prefix_taken "
                "prefix_reserved prefix_locked name_taken status_changed route_inactive route_not_found group_not_found invalid_file_type file_too_large"
            ).split()),
        ]
        for key in wanted:
            self.assertIn(key, th)


class ThemeCssTests(TestCase):
    """app.css is token-driven: colour literals live only in blocks that define --custom-properties."""

    LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")

    def css(self):
        text = (FRONTEND / "assets/css/app.css").read_text(encoding="utf-8")
        return re.sub(r"/\*.*?\*/", "", text, flags=re.S)

    def blocks(self, css):
        # innermost { ... } blocks: (selector, body)
        return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]*)\{([^{}]*)\}", css)]

    def test_no_colour_literals_outside_token_blocks(self):
        bad = []
        for selector, body in self.blocks(self.css()):
            for decl in filter(None, (d.strip() for d in body.split(";"))):
                name = decl.split(":", 1)[0].strip()
                if name.startswith("--") or name == "color-scheme":
                    continue
                if self.LITERAL.search(decl):
                    bad.append(f"{selector}: {decl}")
        self.assertEqual(bad, [])

    def test_page_stylesheets_use_tokens_only(self):
        for name in ["machine-log.css"]:
            css = re.sub(r"/\*.*?\*/", "", (FRONTEND / "assets/css" / name).read_text(encoding="utf-8"), flags=re.S)
            self.assertIsNone(self.LITERAL.search(css), name)
            used = set(re.findall(r"var\((--[\w-]+)", css))
            self.assertEqual(sorted(used - set(re.findall(r"(--[\w-]+)\s*:", self.css()))), [], name)

    def tokens_of(self, selector_part):
        out = []
        for selector, body in self.blocks(self.css()):
            if selector_part in selector:
                out.append({d.split(":", 1)[0].strip(): d.split(":", 1)[1].strip() for d in body.split(";") if d.strip().startswith("--")})
        return out

    def test_dark_palette_copies_are_identical(self):
        dark = [t for t in self.tokens_of(':root[data-theme="dark"], .board-body') if len(t) > 20]
        fallback = [t for t in self.tokens_of(":root:not([data-theme])") if len(t) > 20]
        self.assertEqual(len(dark), 1)
        self.assertEqual(len(fallback), 2)  # prefers-color-scheme fallback + print (light) block
        dark_fallback = next(t for t in fallback if t["--bg"] == dark[0]["--bg"])
        self.assertEqual(dark[0], dark_fallback)

    def test_print_block_is_the_light_palette(self):
        light = [t for t in self.tokens_of(':root[data-theme="light"]') if len(t) > 20]
        print_block = [t for t in self.tokens_of(':root[data-theme="dark"], :root:not([data-theme])') if len(t) > 20]
        self.assertEqual(len(light), 1)
        self.assertEqual(len(print_block), 1)
        self.assertEqual(light[0], print_block[0])

    def test_every_token_is_defined_in_both_themes(self):
        css = self.css()
        used = set(re.findall(r"var\((--[\w-]+)", css))
        light = next(t for t in self.tokens_of(':root[data-theme="light"]') if len(t) > 20)
        dark = next(t for t in self.tokens_of(':root[data-theme="dark"], .board-body') if len(t) > 20)
        fixed = {k for t in self.tokens_of(":root") for k in t}
        inside_one_component = {"--st", "--pie", "--b2", "--b3", "--swatch"}  # set by the rule or the page that uses them
        defined = set(light) | fixed | inside_one_component
        self.assertEqual(sorted(used - defined - set(k for t in self.tokens_of(".board-body") for k in t)), [])
        self.assertEqual(sorted(set(light) - set(dark)), [], "token missing in the dark palette")
