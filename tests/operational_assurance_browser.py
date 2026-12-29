"""Actual local SLI/DQ screen; a routed queue fixture checks the resume control.

The resume API itself is verified in test_operational_assurance.py. No provider
request is made by this browser test.
"""

import json
import os
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="ru-RU")
    page.set_default_timeout(10000)
    errors, actions = [], []
    queue = [
        {
            "id": "fixture-check-1",
            "tries": 10,
            "last_attempt": 1798540000,
            "incident": None,
            "reason": "retry_budget_exhausted",
        }
    ]
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route(
        "**/api/operations/exhausted-checks",
        lambda route: route.fulfill(json={"checks": queue}),
    )

    def resume(route):
        actions.append((route.request.url, route.request.post_data_json))
        queue.clear()
        route.fulfill(json={"scheduled": True, "action": "status_read_only"})

    page.route("**/api/bills/fixture-check-1/resume-check", resume)
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.click(".profile [data-act=desk]")
    day = page.request.get(base + "/api/state").json()["today"]
    created = page.request.post(
        base + "/api/entries",
        headers={"X-Mango": "1"},
        data={
            "day": day,
            "amount": -123,
            "title": "<b>Read-only journal source</b>",
            "category": "Fixture",
        },
    )
    assert created.ok
    transferred = page.request.post(
        base + "/api/transfer",
        headers={"X-Mango": "1"},
        data={
            "recipient": "anna",
            "amount": 123,
            "key": "ba9164f6-ff43-4c36-b120-45f18de69a82",
        },
    )
    assert transferred.ok and "tx" in transferred.json()
    page.click('[data-id="workplace"]')
    page.click('[data-work="operations"]')
    root = page.locator(".work-root")
    expect(root).to_contain_text("HTTP и очередь")
    expect(root).to_contain_text("Ориентиры — гипотеза")
    expect(root).to_contain_text("Демо-счёт")
    expect(root).to_contain_text("Личный журнал")
    expect(root).to_contain_text("Счета магазина")
    expect(root.locator('[data-oa="resume"]')).to_have_count(1)
    journal = root.locator(".work-panel").filter(
        has=page.get_by_role("heading", name="Личный журнал", exact=True)
    )
    journal.locator("summary").click()
    journal.locator("[data-oa-journal]").first.click()
    expect(page.locator("dialog")).to_contain_text("<b>Read-only journal source</b>")
    page.locator('dialog [data-act="close"]').click()
    ledger = root.locator(".work-panel").filter(
        has=page.get_by_role("heading", name="Демо-счёт", exact=True)
    )
    ledger.locator("summary").click()
    ledger.locator('[data-act="guardReceipt"]').first.click()
    expect(page.locator("dialog")).to_contain_text("учебный перевод")
    page.locator('dialog [data-act="close"]').click()
    root.locator('[data-oa-filters] [name="mode"]').select_option("test")
    root.locator('[data-oa-filters] button[type="submit"]').click()
    expect(root).to_contain_text("Режим: test")
    for width in (320, 390, 900, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            width
        )
    screenshots = os.getenv("BANK_OPS_SHOTS")
    if screenshots:
        folder = Path(screenshots)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / "operations-desktop.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 900})
        page.screenshot(path=folder / "operations-mobile.png", full_page=True)
    root.locator('[data-oa="resume"]').click()
    expect(root.locator("[data-oa-status]")).to_contain_text(
        "Проверка статуса запланирована"
    )
    expect(root.locator('[data-oa="resume"]')).to_have_count(0)
    assert len(actions) == 1 and actions[0][1] == {}, actions
    assert not errors, errors
    page.close()
    return {
        "real_local_slo_and_quality": True,
        "queue_and_resume_browser_fixture": True,
        "journal_and_transfer_source_navigation": True,
        "mode_filter": True,
        "widths": [320, 390, 900, 1440],
        "page_errors": 0,
        "provider_requests": 0,
    }


if __name__ == "__main__":
    with server("practice") as (base, users), sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM") or None
        )
        try:
            print(json.dumps(exercise(browser, base, users)))
        finally:
            browser.close()
