"""Review: submit a request and approve it at every step of the demo route (3 steps)."""

from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect

ROUTE = "ขออนุมัติซื้อ/เบิกเงิน"


def approve(page, url):
    page.goto(url)
    page.get_by_role("button", name="Approve", exact=True).click()
    expect(page.get_by_text("Approved").first).to_be_visible()


def test_review_happy_path(users, base_url):
    s = users.as_user("somchai")
    s.goto(base_url + "/reviews/new.html")
    s.wait_for_selector("#n_title")
    s.fill("#n_title", "E2E: buy bearings")
    s.select_option("#n_route", label=ROUTE)
    s.get_by_role("button", name="Send for review").click()
    s.wait_for_url("**/reviews/request.html?no=*")
    number = parse_qs(urlparse(s.url).query)["no"][0]
    url = f"{base_url}/reviews/request.html?no={number}"
    expect(s.get_by_text("In review").first).to_be_visible()

    # step 1: prasert, step 2: anybody of accounting (nok), step 3: wipa
    for username in ("prasert", "nok", "wipa"):
        approve(users.as_user(username), url)

    s.goto(url)
    expect(s.locator(".badge.rs-approved").first).to_be_visible()
