"""View as: a superuser switches one tab to another user and back (only when the server allows it)."""

from playwright.sync_api import expect


def test_use_as_and_return(users, base_url):
    p = users.as_user("admin")
    p.locator("details.user-menu summary").click()
    p.get_by_role("button", name="Use as…").click()
    p.locator("#va_q").fill("somchai")
    p.locator(".view-as-user", has_text="somchai").click()

    banner = p.locator(".view-as-banner")
    expect(banner).to_contain_text("you are")
    p.goto(base_url + "/maintenance/new.html")
    p.wait_for_selector("#n_title")
    p.fill("#n_title", "E2E: reported while using as somchai")
    p.fill("#n_location", "Line A")
    p.get_by_role("button", name="Send request").click()
    p.wait_for_url("**/maintenance/ticket.html?no=*")
    expect(banner).to_be_visible()

    # A second tab of the same login is still the administrator.
    other = p.context.new_page()
    other.goto(base_url + "/")
    expect(other.locator("details.user-menu")).to_be_visible()
    expect(other.locator(".view-as-banner")).to_be_hidden()

    banner.get_by_role("button", name="Back to yourself").click()
    expect(p.locator(".view-as-banner")).to_be_hidden()
    p.goto(base_url + "/audit.html")
    expect(p.get_by_text("admin → as somchai").first).to_be_visible()
