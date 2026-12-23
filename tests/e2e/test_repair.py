"""Repair: report -> accept -> start -> complete (report) -> verify, each step by the right person."""

from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect


def test_repair_happy_path(users, base_url):
    # somchai (production) reports a broken machine
    p = users.as_user("somchai")
    p.goto(base_url + "/maintenance/new.html")
    p.wait_for_selector("#n_title")
    p.select_option("#n_machine", "MIX-01")
    p.fill("#n_title", "E2E: spindle makes noise")
    p.get_by_role("button", name="Send request").click()
    p.wait_for_url("**/maintenance/ticket.html?no=*")
    number = parse_qs(urlparse(p.url).query)["no"][0]
    ticket_url = f"{base_url}/maintenance/ticket.html?no={number}"
    expect(p.get_by_text("Waiting to be accepted").first).to_be_visible()

    # wichai (technician) accepts, starts and files the report
    t = users.as_user("wichai")
    t.goto(ticket_url)
    t.get_by_role("button", name="Accept job").click()
    t.get_by_role("button", name="Start repair").click()
    t.get_by_role("link", name="Repair finished").click()
    t.fill("#c_cause", "Worn bearing")
    t.fill("#c_action", "Replaced the bearing")
    t.fill("#c_minutes", "45")
    t.get_by_role("button", name="Save · send to the reporter for sign-off").click()
    t.wait_for_url("**completed=1")
    expect(t.get_by_text("Repaired, waiting for check").first).to_be_visible()

    # the reporter checks the work and closes the job
    p.goto(ticket_url)
    p.get_by_role("button", name="Signed off · close job").click()
    expect(p.get_by_text("Closed").first).to_be_visible()
    expect(p.get_by_text("Worn bearing").first).to_be_visible()
