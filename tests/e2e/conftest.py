"""Browser tests (Playwright). Not part of `manage.py test` (this folder is not a Python package).

    pip install -r requirements.txt -r requirements-dev.txt && playwright install chromium
    pytest tests/e2e

The session starts its own `runserver` on a free port with a fresh SQLite database filled by
`seed_demo`, so it never touches your real data. Every demo user has the password demo1234.
If the bundled Chromium cannot start, set E2E_CHROME_PATH=/usr/bin/google-chrome.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "demo1234"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url():
    work = Path(tempfile.mkdtemp(prefix="workhub-e2e-"))
    env = {
        **os.environ,
        "DJANGO_DEBUG": "1",
        "DATABASE_URL": f"sqlite:///{work / 'db.sqlite3'}",
        "WORKHUB_MEDIA_ROOT": str(work / "media"),
        "WORKHUB_CACHE_DIR": str(work / "cache"),
        "WORKHUB_BACKUP_DIR": str(work / "backups"),
        "PYTHONUNBUFFERED": "1",
        "WORKHUB_ALLOW_VIEW_AS": "1",
    }
    env.pop("DJANGO_ALLOWED_HOSTS", None)
    manage = [sys.executable, str(ROOT / "manage.py")]
    subprocess.run([*manage, "migrate", "--noinput", "-v", "0"], cwd=ROOT, env=env, check=True)
    subprocess.run([*manage, "seed_demo"], cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
    port = _free_port()
    log = open(work / "server.log", "w")
    server = subprocess.Popen(
        [*manage, "runserver", f"127.0.0.1:{port}", "--noreload"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError(f"runserver exited early, see {work / 'server.log'}")
            try:
                urllib.request.urlopen(url + "/api/health/live", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("runserver did not start")
        yield url
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw:
        try:
            br = pw.chromium.launch()
        except Exception:
            path = os.environ.get("E2E_CHROME_PATH") or "/usr/bin/google-chrome"
            br = pw.chromium.launch(executable_path=path)
        yield br
        br.close()


class Session:
    """One logged-in browser context per user (switched to English, so labels in the tests are English)."""

    def __init__(self, browser, base_url):
        self.browser, self.base_url, self._contexts = browser, base_url, []

    def as_user(self, username):
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        ctx.set_default_timeout(15000)
        self._contexts.append(ctx)
        page = ctx.new_page()
        page.goto(self.base_url + "/login.html")
        page.fill("#id_username", username)
        page.fill("#id_password", PASSWORD)
        page.click("form button[type=submit]")
        page.wait_for_url(lambda url: "login.html" not in url)
        # The user's saved language wins over localStorage: switch to English through the UI.
        page.get_by_role("button", name="EN", exact=True).click()
        page.wait_for_function("document.documentElement.lang === 'en'")
        page.base_url = self.base_url
        return page

    def close(self):
        for ctx in self._contexts:
            ctx.close()


@pytest.fixture
def users(browser, base_url):
    session = Session(browser, base_url)
    yield session
    session.close()
