"""Documents: fill the expense form, send it, get it approved, download the Word file and open it."""

import io
import zipfile
from urllib.parse import parse_qs, urlparse

import docx
from playwright.sync_api import expect


def test_document_happy_path(users, base_url):
    s = users.as_user("somchai")
    s.goto(base_url + "/documents/new.html")
    s.locator("a.tpl-card", has_text="FN-01").click()
    s.wait_for_selector("#v_title")
    s.fill("#v_title", "E2E expense")
    s.fill("#v_pay_to", "E2E Supplier Co.")
    s.fill("#v_purpose", "Bearings for MIX-01")
    s.fill("#v_item_1", "Bearing 6205")
    s.fill("#v_amount_1", "1200")
    s.fill("#v_item_2", "Grease")
    s.fill("#v_amount_2", "50.50")
    s.select_option("#v_pay_method", "เงินสด")
    s.get_by_role("button", name="Save and send").click()
    s.wait_for_url("**/documents/doc.html?no=*")
    number = parse_qs(urlparse(s.url).query)["no"][0]
    doc_url = f"{base_url}/documents/doc.html?no={number}"
    # sending may ask for a confirmation first
    confirm = s.get_by_role("button", name="Yes, send")
    if confirm.count() and confirm.first.is_visible():
        confirm.first.click()
    expect(s.get_by_text("In review").first).to_be_visible()

    # the review the document started: three approvals
    href = s.get_by_role("link", name="Open the review").get_attribute("href")
    for username in ("prasert", "nok", "wipa"):
        r = users.as_user(username)
        r.goto(base_url + href)
        r.get_by_role("button", name="Approve", exact=True).click()
        expect(r.get_by_text("Approved").first).to_be_visible()

    s.goto(doc_url)
    expect(s.locator(".badge.ds-approved").first).to_be_visible()
    with s.expect_download() as info:
        s.get_by_role("button", name="Download").click()
    download = info.value
    assert download.suggested_filename == f"{number}.docx"
    data = open(download.path(), "rb").read()
    assert any(n.startswith("word/media/") for n in zipfile.ZipFile(io.BytesIO(data)).namelist())  # the signatures
    document = docx.Document(io.BytesIO(data))
    text = "\n".join(p.text for p in document.paragraphs) + "\n".join(
        c.text for t in document.tables for row in t.rows for c in row.cells
    )
    assert "E2E Supplier Co." in text and "Bearings for MIX-01" in text and number in text
    assert "1,250.50" in text
