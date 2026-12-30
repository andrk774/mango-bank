"""A lost response, frozen renderer and app restart on a disposable Chromium profile."""

import json
import os
import time

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844},
        locale="ru-RU",
        has_touch=True,
        is_mobile=True,
    )
    ctx.set_default_timeout(12000)
    errors = []
    posted = []
    ctx.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
    ctx.on(
        "request",
        lambda r: posted.append(r.method) if r.url == base + "/api/transfer" else None,
    )
    page = ctx.new_page()
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.wait_for_selector(".hero")
    initial = ctx.request.get(base + "/api/state").json()
    page.click(".hero [data-act=send]")
    page.fill("#transfer [name=recipient]", "anna")
    page.fill("#transfer [name=amount]", "50")
    page.click("#transfer .primary")
    expect(page.locator("dialog[open]")).to_contain_text("Подтвердите перевод")
    held = []
    page.route("**/api/transfer", lambda route: held.append(route), times=1)
    with page.expect_request(base + "/api/transfer"):
        page.click("dialog [type=submit]")
    # The bank commits. An interruption backgrounds the app before it can consume
    # the response, then the OS discards the page. No client resubmission.
    expect(page.locator("dialog #action")).to_have_attribute("aria-busy", "true")
    reply = held[0].fetch()
    assert reply.ok
    tx = reply.json()["tx"]
    session = ctx.new_cdp_session(page)
    session.send("Page.setWebLifecycleState", {"state": "frozen"})
    held[0].abort("connectionreset")
    page.close()
    page = ctx.new_page()
    page.goto(base)
    receipt = page.locator('.recent [data-act=guardReceipt][data-id="' + tx + '"]')
    expect(receipt).to_have_count(1)
    receipt.click()
    expect(page.locator("dialog[open]")).to_contain_text(tx)
    page.click("dialog [data-act=close]")
    current = ctx.request.get(base + "/api/state").json()
    assert current["balance"] == initial["balance"] - 5000
    assert [d["amount"] for d in current["history"] if d["tx"] == tx] == [-5000]
    assert posted == ["POST"]
    page.locator(".hub-nav [data-act=safety]").first.click()
    expect(page.locator("#safe-risk")).to_contain_text("История операций")
    page.set_viewport_size({"width": 320, "height": 760})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    with page.expect_download() as download:
        page.click("[data-operation=dispute] button")
    package = json.loads(download.value.path().read_text())
    assert package["receipt"]["amount"] == 5000 and tx not in str(package)
    page.fill("[data-operation=group] [name=ceiling]", "100000")
    page.click("[data-operation=group] button")
    page.fill("[data-operation=reserve] [name=amount]", "60000")
    page.fill("[data-operation=reserve] [name=branch]", "Север")
    page.click("[data-operation=reserve] button")
    page.click("[data-operation=cancel] button")
    expect(page.locator("[data-operation=cancel]")).to_have_count(0)
    page.fill("[data-operation=deposit] [name=amount]", "10000")
    page.fill("[data-operation=deposit] [name=opened]", "2024-02-29")
    page.click("[data-operation=deposit] button")
    page.click('[data-operation="deposit/close"] button')
    expect(page.locator("#safe-deposit")).to_contain_text("Закрыть день 2024-03-01")
    staff_flow(browser, base, users, page, package["ticket"], errors)
    assert not errors, errors
    ctx.close()


def staff_flow(browser, base, users, merchant, ticket, errors):
    def login(name):
        page = browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
        page.set_default_timeout(12000)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(base)
        page.fill("#signin [name=name]", name)
        page.fill("#signin [name=password]", users[name])
        page.click("#signin button")
        page.wait_for_selector(".hero")
        return page

    def hub(page):
        page.locator(".hub-nav [data-act=safety]").first.click()
        expect(page.locator("#safe-risk")).to_be_visible()

    def post(page, path, **body):
        res = page.request.post(
            base + "/api/" + path, data=body, headers={"X-Mango": "1"}
        )
        assert res.ok, (path, res.status)

    ops = login("max")
    agent = login("anna")
    # Reuse the dispute created by the customer. Only the current agent may call.
    post(
        agent,
        "support/" + str(ticket) + "/route",
        agent="anna",
        topic="payment",
        revision=0,
    )
    post(
        merchant,
        "incident",
        owner="alex",
        backup="max",
        area="payment",
        scenario="timeout",
        due=int(time.time()) + 2000,
    )
    hub(agent)
    agent.click("#safe-calls [data-operation=calls] button")
    expect(agent.locator("#safe-calls")).to_contain_text("Завершить звонок")
    hub(merchant)
    merchant.click("#safe-calls [data-operation=calls] button")
    expect(merchant.locator("#safe-calls")).to_contain_text("Клиент отметил звонок")
    agent.click("#safe-calls [data-operation=calls] button")
    expect(agent.locator("#safe-calls")).to_contain_text("Активных проверок нет")
    expect(merchant.locator("#safe-calls")).to_contain_text(
        "Активных проверок нет", timeout=15000
    )
    merchant.fill("#safe-shop [name=domain]", "demo.example.org")
    merchant.fill("#safe-shop [name=company]", "Учебная компания")
    merchant.click("#safe-shop [data-operation=shop] button")
    expect(merchant.locator("#safe-shop")).to_contain_text("на проверке")
    merchant.click("#safe-drills [data-operation=drill] button")
    expect(merchant.locator("#safe-drills")).to_contain_text("Назначено @max")
    hub(ops)
    ops.click("#safe-approvals [data-operation=shop] button")
    expect(ops.locator("#safe-approvals")).to_have_count(0)
    ops.select_option("#safe-drills select", "deduplicate")
    ops.click("#safe-drills button")
    expect(ops.locator("#safe-drills")).to_contain_text("Сначала сверьте")
    ops.select_option("#safe-drills select", "reconcile")
    ops.click("#safe-drills button")
    expect(ops.locator("#safe-drills")).to_contain_text("Пройдено")
    hub(merchant)
    expect(merchant.locator("#safe-shop")).to_contain_text("разрешён")
    ops.close()
    agent.close()


if __name__ == "__main__":
    with (
        server("practice", grants=(("max", "ops"),)) as (base, users),
        sync_playwright() as p,
    ):
        browser = p.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        try:
            exercise(browser, base, users)
        finally:
            browser.close()
    print(
        "PASS three profiles, calls, shop, drill, interrupted response and restart, one debit"
    )
