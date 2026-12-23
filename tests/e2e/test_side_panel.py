"""Lists with the opened row next to them (wide screens), and the colour picked for one browser."""

from playwright.sync_api import expect


def test_accept_a_job_from_the_list(users, base_url):
    p = users.as_user("wichai")
    p.set_viewport_size({"width": 1366, "height": 768})
    p.goto(base_url + "/maintenance/?tab=new")
    first = p.locator(".list tbody tr").first
    number = first.locator(".c-no").inner_text()
    panel = p.locator(".split-side")
    expect(panel.locator(".panel-top")).to_contain_text(number)  # the first job is already open

    other = p.locator(".list tbody tr").nth(1)
    other_number = other.locator(".c-no").inner_text()
    other.click()
    expect(panel.locator(".panel-top")).to_contain_text(other_number)
    assert "ticket.html" not in p.url  # opened next to the list, not on its own page

    panel.get_by_role("button", name="Accept job").click()
    expect(p.locator(".list .c-no", has_text=other_number)).to_have_count(0)  # no longer waiting for somebody

    panel.get_by_role("button", name="Close").click()
    expect(panel.get_by_text("Open jobs per technician")).to_be_visible()
    p.reload()
    expect(panel.get_by_text("Open jobs per technician")).to_be_visible()  # stays closed


def test_review_from_the_list(users, base_url):
    p = users.as_user("prasert")
    p.set_viewport_size({"width": 1366, "height": 768})
    p.goto(base_url + "/reviews/")
    panel = p.locator(".split-side")
    number = p.locator(".list tbody tr .c-no").first.inner_text()
    expect(panel.locator(".panel-top")).to_contain_text(number)
    panel.get_by_role("button", name="Approve", exact=True).click()
    expect(p.locator(".list .c-no", has_text=number)).to_have_count(0)


def test_narrow_screen_opens_the_page(users, base_url):
    p = users.as_user("wichai")
    p.set_viewport_size({"width": 390, "height": 800})
    p.goto(base_url + "/maintenance/")
    p.locator(".list tbody tr").first.click()
    p.wait_for_url("**/maintenance/ticket.html?no=*")


def test_colour_is_kept_in_this_browser(users, base_url):
    p = users.as_user("somchai")
    accent = "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()"
    company = p.evaluate(accent)
    p.locator(".look-menu summary").click()
    p.get_by_role("button", name="Blue").click()
    p.goto(base_url + "/maintenance/")
    assert p.evaluate(accent) != company
    p.locator(".look-menu summary").click()
    p.get_by_role("button", name="Company colour").click()
    assert p.evaluate(accent) == company
