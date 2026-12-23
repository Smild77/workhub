"""The side menu: collapse and expand, remembered on wide screens, opens over the page on narrow ones."""

from playwright.sync_api import expect


def _width(page):
    return page.locator(".topbar-inner").bounding_box()["width"]


def test_collapse_is_remembered(users, base_url):
    p = users.as_user("somchai")
    link = p.locator(".modnav a", has_text="Repairs")
    assert _width(p) > 200
    p.get_by_role("button", name="Collapse menu").click()
    assert _width(p) < 80
    expect(p.get_by_role("link", name="My work").first).to_be_visible()  # still has a name

    p.goto(base_url + "/reviews/")
    assert _width(p) < 80
    link.click()  # the icon alone works
    p.wait_for_url("**/maintenance/")
    p.get_by_role("button", name="Expand menu").click()
    assert _width(p) > 200


def test_narrow_screen_opens_over_the_page(users, base_url):
    p = users.as_user("somchai")
    p.set_viewport_size({"width": 800, "height": 700})
    p.goto(base_url + "/maintenance/")
    left = p.locator("main.page").bounding_box()["x"]
    p.get_by_role("button", name="Expand menu").click()
    assert _width(p) > 200
    assert p.locator("main.page").bounding_box()["x"] == left  # the page did not move
    p.keyboard.press("Escape")
    assert _width(p) < 80
    p.get_by_role("button", name="Expand menu").click()
    p.mouse.click(600, 500)  # outside: closes the menu and opens nothing below it
    assert _width(p) < 80
    assert p.url.endswith("/maintenance/")

    p.set_viewport_size({"width": 390, "height": 800})  # phone: bottom tabs, no side menu
    expect(p.locator(".tabbar")).to_be_visible()
    expect(p.locator(".side-toggle")).to_be_hidden()
    assert p.locator("main.page").bounding_box()["x"] == 0
