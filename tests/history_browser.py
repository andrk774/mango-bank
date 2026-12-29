"""Local demo fixture: history filtering never initiates a payment."""

import os

from payments_browser import server
from playwright.sync_api import expect, sync_playwright

with server() as (base, users), sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
    )
    page = browser.new_page(locale="ru-RU")
    errors = []
    writes = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on(
        "request",
        lambda req: (
            writes.append(req.url)
            if req.method == "POST"
            and req.url.startswith(base + "/api/")
            and req.url not in (base + "/api/login", base + "/api/logout")
            else None
        ),
    )
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.click("[data-act=history]")
    original = page.locator("#history-results .entry").count()
    assert original > 0
    page.fill("dialog [name=from]", "2099-01-01")
    page.locator("dialog [name=from]").dispatch_event("change")
    expect(page.locator("#history-results .entry")).to_have_count(0)
    page.click("dialog [data-act=close]")
    page.click("[data-act=history]")
    expect(page.locator("dialog [name=from]")).to_have_value("2099-01-01")
    page.fill("dialog [name=to]", "2000-01-01")
    page.locator("dialog [name=to]").dispatch_event("change")
    expect(page.locator("#history-count")).to_contain_text("Начало периода")
    page.click("#history-reset")
    expect(page.locator("#history-results .entry")).to_have_count(original)
    categories = page.locator(
        "select[name=history-category] option"
    ).all_text_contents()
    page.select_option("select[name=history-category]", label=categories[1])
    expect(page.locator("#history-results .entry").first).to_be_visible()
    for row in page.locator("#history-results .entry").all():
        assert categories[1] in row.inner_text()
    page.click("dialog [data-act=close]")
    page.click("[data-act=logout]")
    page.fill("#signin [name=name]", "anna")
    page.fill("#signin [name=password]", users["anna"])
    page.click("#signin button")
    page.click("[data-act=history]")
    expect(page.locator("select[name=history-category]")).to_have_value("")
    expect(page.locator("dialog [name=from]")).to_have_value("")
    assert not errors, errors
    assert not writes, writes
    browser.close()
print("PASS history date/category/reset, reopen and account isolation")
