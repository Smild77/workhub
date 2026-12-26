"""Record finished work -> the machine record sheet -> the lead checks it, and printing the sheet."""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect

SAVE = "Save · send to the lead to check"


def bangkok_today() -> str:
    return datetime.now(timezone(timedelta(hours=7))).date().isoformat()


def record(page, base_url, title, action="Changed the filter element", cost="", machine="CMP-01") -> str:
    """Fill in the log form and save; returns the number of the new entry."""
    page.goto(f"{base_url}/maintenance/log.html?machine={machine}")
    page.wait_for_selector("#l_title")
    page.fill("#l_title", title)
    page.fill("#l_action", action)
    page.fill("#l_cost", cost)
    with page.expect_navigation(url="**/machine-log.html?**"):
        page.get_by_role("button", name=SAVE).click()
    return page.locator("tr.entry", has_text=title).get_attribute("data-no")


def entry(page, number):
    return page.locator(f'tr[data-no="{number}"]')


def check(page, number):
    entry(page, number).get_by_role("button", name="Sign off").click()
    page.locator("dialog.wh-dialog").get_by_role("button", name="Checked · close job").click()


def assert_no_sideways_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0


def test_record_on_a_phone_then_the_lead_checks(users, base_url):
    t = users.as_user("wichai")
    t.set_viewport_size({"width": 390, "height": 844})
    t.goto(f"{base_url}/maintenance/new.html?machine=CMP-01")
    t.get_by_role("link", name="Record finished work").click()
    t.wait_for_selector("#l_title")
    assert parse_qs(urlparse(t.url).query)["machine"] == ["CMP-01"]
    expect(t.locator("#l_machine")).to_have_value("CMP-01")
    expect(t.locator("#l_date")).to_have_value(bangkok_today())
    for field in ("#l_title", "#l_action", "#l_cost"):
        expect(t.locator(field)).to_have_value("")
    assert_no_sideways_scroll(t)

    t.get_by_role("button", name=SAVE).click()
    expect(t.locator(".field.has-error")).to_have_count(2)

    title = "E2E: oil filter due"
    t.fill("#l_title", title)
    t.fill("#l_action", "Changed the oil filter\nTopped up oil")
    t.fill("#l_cost", "2,345.50")
    t.get_by_role("button", name=SAVE).click()
    t.wait_for_url("**/machine-log.html?code=CMP-01")  # ?saved= is removed once shown
    row = t.locator("tr.entry", has_text=title)
    expect(row).to_contain_text("Waiting for check")
    expect(row).to_contain_text("2,345.50")
    expect(row).to_have_class(re.compile(r"\bsaved\b"))
    expect(row.get_by_role("button", name="Sign off")).to_have_count(0)
    assert_no_sideways_scroll(t)
    number = row.get_attribute("data-no")

    lead = users.as_user("prasert")
    lead.goto(f"{base_url}/maintenance/machine-log.html?code=CMP-01")
    check(lead, number)
    expect(entry(lead, number).locator(".e-checker")).to_contain_text(re.compile(r"\d{2}/\d{2}/\d{2}"))
    expect(entry(lead, number).get_by_role("button", name="Sign off")).to_have_count(0)


def test_reuse_the_words_from_before(users, base_url):
    t = users.as_user("wichai")
    t.goto(f"{base_url}/maintenance/log.html?machine=CMP-01")
    button = t.locator(".chip-row button").first
    title = button.inner_text()
    button.click()
    expect(t.locator("#l_title")).to_have_value(title)
    assert t.locator("#l_action").input_value().strip()
    expect(t.locator("#l_cost")).to_have_value("")

    # something typed by hand is not replaced without asking
    t.fill("#l_action", "My own words")
    button.click()
    t.locator("dialog.wh-dialog").get_by_role("button", name="Cancel").click()
    expect(t.locator("#l_action")).to_have_value("My own words")
    button.click()
    t.locator("dialog.wh-dialog").get_by_role("button", name="Replace").click()
    expect(t.locator("#l_action")).not_to_have_value("My own words")


def test_sent_back_then_corrected(users, base_url):
    t = users.as_user("wichai")
    title = "E2E: belt worn"
    number = record(t, base_url, title)

    lead = users.as_user("prasert")
    lead.goto(f"{base_url}/maintenance/ticket.html?no={number}")
    expect(lead.get_by_text("Waiting for the lead to check")).to_be_visible()
    lead.get_by_role("button", name="Send back to correct").click()
    lead.fill(f"#note-reject", "Say which belt")
    lead.get_by_role("button", name="Confirm: Send back to correct").click()
    expect(lead.get_by_text("sent it back to be corrected")).to_be_visible()

    # the side panel of the list shows why and offers the way to correct it
    t.goto(f"{base_url}/maintenance/")
    t.locator("tbody tr", has_text=number).click()
    panel = t.locator(".panel").first
    expect(panel.get_by_text("Sent back to fix: Say which belt")).to_be_visible()
    expect(panel.get_by_role("link", name="Correct and send again")).to_be_visible()

    t.goto(f"{base_url}/maintenance/ticket.html?no={number}")
    expect(t.get_by_text("Sent back to fix: Say which belt")).to_be_visible()
    t.get_by_role("link", name="Correct and send again").click()
    t.wait_for_selector("#l_title")
    expect(t.get_by_text("Sent back to fix: Say which belt")).to_be_visible()
    expect(t.locator("#l_title")).to_have_value(title)
    t.fill("#l_action", "Changed the drive belt")
    with t.expect_navigation(url="**/machine-log.html?**"):
        t.get_by_role("button", name=SAVE).click()
    expect(entry(t, number)).to_contain_text("Changed the drive belt")
    expect(entry(t, number)).to_contain_text("Waiting for check")


def test_an_entry_edited_under_the_leads_eyes_is_not_signed(users, base_url):
    t = users.as_user("wichai")
    number = record(t, base_url, "E2E: seal leaking", cost="100")

    lead = users.as_user("prasert")
    lead.goto(f"{base_url}/maintenance/machine-log.html?code=CMP-01")
    expect(entry(lead, number).locator(".e-cost")).to_have_text("100")

    t.goto(f"{base_url}/maintenance/log.html?edit={number}")
    t.wait_for_selector("#l_title")
    t.fill("#l_cost", "9500")
    with t.expect_navigation(url="**/machine-log.html?**"):
        t.get_by_role("button", name=SAVE).click()

    check(lead, number)
    expect(lead.locator(".toast.error")).to_have_text("This entry was just changed. Look again before you sign it.")
    expect(entry(lead, number).locator(".e-cost")).to_have_text("9,500")
    expect(entry(lead, number).get_by_role("button", name="Sign off")).to_be_visible()


def test_waiting_logs_are_not_listed_as_open_problems(users, base_url):
    t = users.as_user("wichai")
    record(t, base_url, "E2E: grease points done")
    t.goto(f"{base_url}/maintenance/new.html")
    t.wait_for_selector("#n_title")
    t.evaluate(
        "() => { const f = new FormData(); f.append('machine', 'CMP-01'); f.append('title', 'E2E: air leak');"
        " f.append('priority', '2'); return api.upload('/maintenance/tickets', f); }"
    )
    t.goto(f"{base_url}/maintenance/new.html?machine=CMP-01")
    expect(t.get_by_role("link", name="E2E: air leak").first).to_be_visible()
    expect(t.get_by_text("E2E: grease points done")).to_have_count(0)


def test_back_after_saving_does_not_show_a_filled_form(users, base_url):
    t = users.as_user("wichai")
    record(t, base_url, "E2E: coupling checked", cost="50")
    t.go_back()
    t.wait_for_selector("#l_title")
    t.wait_for_load_state("networkidle")
    for field in ("#l_title", "#l_action", "#l_cost"):
        expect(t.locator(field)).to_have_value("")
    expect(t.get_by_role("button", name=SAVE)).to_be_enabled()


def test_production_staff_cannot_record(users, base_url):
    p = users.as_user("somchai")
    p.goto(f"{base_url}/maintenance/new.html?machine=CMP-01")
    p.wait_for_selector("#n_title")
    p.wait_for_load_state("networkidle")
    expect(p.get_by_role("link", name="Record finished work")).to_have_count(0)
    p.goto(f"{base_url}/maintenance/log.html?machine=CMP-01")
    expect(p.locator(".err-box")).to_contain_text("You do not have permission")
    expect(p.locator("#l_title")).to_be_hidden()


def pdf_pages(data: bytes):
    """(number of pages, width, height of the first) of a PDF made by Chromium."""
    boxes = re.findall(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", data)
    return len(re.findall(rb"/Type\s*/Page\b", data)), float(boxes[0][0]), float(boxes[0][1])


def test_printed_sheet_is_landscape_and_a_blank_machine_is_one_page(users, base_url):
    lead = users.as_user("prasert")
    lead.goto(f"{base_url}/maintenance/machine-log.html?code=CMP-01")
    lead.wait_for_selector("tr.entry")
    _, width, height = pdf_pages(lead.pdf(prefer_css_page_size=True))
    assert width > height

    lead.evaluate("api.post('/maintenance/machines', {code: 'E2E-BLANK', name: 'Spare pump', location: '', note: ''})")
    lead.goto(f"{base_url}/maintenance/machine-log.html?code=E2E-BLANK")
    expect(lead.get_by_text("No entries yet")).to_be_visible()
    pages, width, height = pdf_pages(lead.pdf(prefer_css_page_size=True))
    assert pages == 1 and width > height
