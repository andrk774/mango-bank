"""Transfer outcomes on disposable accounts. No real payment rails or devices."""

import os
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    errors = []
    shots = os.getenv("BANK_TRANSFER_SHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)

    def account(name):
        p = browser.new_page(
            viewport={"width": 390, "height": 844},
            locale="ru-RU",
            has_touch=True,
            timezone_id="Europe/Moscow",
            device_scale_factor=2,
            is_mobile=True,
        )
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(10000)
        p.add_init_script("""window.buzz=[];
            Object.defineProperty(navigator, "vibrate", {
                value:pattern=>{window.buzz.push(pattern);return true}
            });""")
        p.goto(base)
        p.fill("#signin [name=name]", name)
        p.fill("#signin [name=password]", users[name])
        p.click("#signin button")
        p.wait_for_selector(".hero")
        return p

    page = account("alex")
    done = page.locator("dialog .tr-scene")
    dialog = page.locator("dialog[open]")
    before = page.request.get(base + "/api/state").json()["balance"]
    posted = []
    page.on(
        "request",
        lambda r: posted.append(r.url) if r.url == base + "/api/transfer" else None,
    )

    def shot(name):
        if shots:
            page.mouse.move(1, 1)
            page.evaluate("document.fonts.ready")
            page.screenshot(path=Path(shots) / (name + ".png"), animations="disabled")

    def draft(value="50", recipient="anna"):
        page.click(".hero [data-act=send]")
        page.fill("#transfer [name=recipient]", recipient)
        page.fill("#transfer [name=amount]", value)
        page.click("#transfer .primary")
        expect(dialog).to_contain_text("Подтвердите перевод")

    def outcome(kind):
        expect(done).to_have_attribute("data-result", kind)
        expect(page.locator("dialog #dialog-title")).to_be_focused()
        assert done.locator(".pay-check").count() == int(kind == "success")
        assert done.locator("[data-act=guardReceipt]").count() == int(kind == "success")

    def action(name):
        dialog.locator('[data-act="' + name + '"]').first.click()

    # Hold a real server response after the decision has been committed. Neither
    # Escape nor a second action may dismiss the result before it arrives.
    def delayed_response(route):
        response = route.fetch()
        try:
            assert response.ok
            expect(dialog.locator("#action")).to_have_attribute("aria-busy", "true")
            expect(dialog.locator("button:enabled")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(dialog).to_be_visible()
        finally:
            route.fulfill(response=response)

    draft()
    shot("preview")
    page.route("**/api/transfer", delayed_response, times=1)
    dialog.locator("[type=submit]").click()
    outcome("success")
    expect(dialog.locator("[data-act=close]")).to_be_enabled()
    expect(done).to_contain_text("50 ₽")
    expect(done).to_contain_text("Комиссия 0 ₽")
    expect(done).to_contain_text("Анна Орлова")
    expect(done).to_contain_text("@anna")
    assert page.evaluate("window.buzz") == [32]
    assert (
        page.evaluate(
            "getComputedStyle(document.querySelector('.tr-stroke')).animationName"
        )
        == "tr-draw"
    )
    tx = done.locator("[data-act=guardReceipt]").get_attribute("data-id")
    for w, h in ((320, 568), (360, 740), (1440, 900), (390, 844)):
        page.set_viewport_size({"width": w, "height": h})
        assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth+1"), w
        assert done.locator(".tr-home").evaluate(
            "b=>b.getBoundingClientRect().bottom<=innerHeight"
        ), w
        if w in (320, 390, 1440):
            shot("success-" + str(w))
    action("guardReceipt")
    expect(dialog).to_contain_text("Квитанция")
    expect(dialog).to_contain_text(tx)
    shot("receipt")
    with page.expect_download() as download:
        action("trPdf")
    pdf = download.value
    assert pdf.suggested_filename == "mango-demo-" + tx + ".pdf"
    content = pdf.path().read_bytes()
    assert content.startswith(b"%PDF-") and content.rstrip().endswith(b"%%EOF")
    if shots:
        pdf.save_as(Path(shots) / "mango-demo.pdf")
    action("trRepeat")
    expect(page.locator("#transfer [name=amount]")).to_have_value("50,00")
    expect(page.locator("#transfer [name=recipient]")).to_have_value("anna")
    assert len(posted) == 1
    page.click("nav [data-act=home]")
    page.click(".recent [data-act=guardReceipt][data-id='" + tx + "']")
    action("trSchedule")
    dialog.locator("select[name=period]").select_option("weekly")
    expect(dialog.locator(".tr-zone")).to_contain_text("UTC")
    first = page.evaluate(
        "new Date(document.querySelector('[name=first]').value).getTime()/1000"
    )
    assert not dialog.locator("input[type=checkbox]").is_checked()
    consent = dialog.locator("input[type=checkbox]")
    consent.check()
    dialog.locator("select[name=period]").select_option("daily")
    expect(consent).not_to_be_checked()
    dialog.locator("select[name=period]").select_option("weekly")
    consent.check()
    shot("schedule")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_contain_text("Автоперевод включён")
    expect(dialog.locator(".tr-plan")).to_contain_text("Еженедельно")
    assert (
        page.request.get(base + "/api/transfer-schedules").json()["items"][0]["next_at"]
        == first
    )
    action("close")
    page.click("nav [data-act=payments]")
    page.click(".pay-upcoming [data-act=trList]")
    expect(dialog).to_contain_text("@anna")
    shot("schedules")
    action("trCancel")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_contain_text("Автоперевод отключён")
    assert (
        page.request.get(base + "/api/transfer-schedules").json()["items"][0]["state"]
        == "cancelled"
    )
    action("close")
    page.click("nav [data-act=home]")
    page.click(".recent [data-act=guardReceipt][data-id='" + tx + "']")
    action("trSchedule")
    dialog.locator("select[name=period]").select_option("quarterly")
    expect(dialog.locator(".tr-diff")).to_have_text(
        "Изменения к отключённому поручению · периодичность"
    )
    action("close")
    # Mandatory pause must not look like a debit. Cancellation must leave the balance intact.
    draft("80000")
    dialog.locator("[type=submit]").click()
    outcome("hold")
    shot("hold")
    action("v4holds")
    page.route("**/api/holds/*", delayed_response, times=1)
    action("v4stop")
    outcome("cancelled")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    # A real server refusal after preview, not a simulated decline screen.
    draft()
    page.evaluate("api('card',{frozen:true})")
    dialog.locator("[type=submit]").click()
    outcome("rejected")
    expect(dialog).to_contain_text("заморожена")
    shot("rejected")
    page.evaluate("api('card',{frozen:false})")
    action("home")
    # The user reports pressure. Neither submit nor any receipt should be offered.
    page.click(".hero [data-act=send]")
    page.fill("#transfer [name=amount]", "100")
    page.fill("#transfer [name=recipient]", "anna")
    page.check("#transfer [name=pressure]")
    page.click("#transfer .primary")
    outcome("blocked")
    shot("blocked")
    assert len(posted) == 3
    action("home")
    helper = account("max")
    page.evaluate("api('guardian',{helper:'max'})")
    helper.evaluate("api('helper/alex',{action:'accept'})")
    draft("21")
    dialog.locator("[type=submit]").click()
    outcome("pending")
    shot("pending")
    action("approvals")
    # The previous scene already contains this phrase on the navigation button.
    expect(dialog.locator("#dialog-title")).to_have_text("Второе подтверждение")
    expect(dialog.locator("input[name=helper]")).to_have_value("max")
    expect(dialog).to_contain_text("@anna · 21")

    # A late reply must not resurrect an approval screen the user has closed.
    def close_before_reply(route):
        response = route.fetch()
        try:
            assert response.ok
            action("close")
            expect(dialog).not_to_be_visible()
        finally:
            route.fulfill(response=response)

    page.route("**/api/guardian", close_before_reply, times=1)
    page.evaluate("approvals()")
    expect(dialog).not_to_be_visible()
    assert page.request.get(base + "/api/state").json()["balance"] == before - 5000
    page.evaluate("api('guardian',{helper:''})")
    page.emulate_media(reduced_motion="reduce")
    calls = page.evaluate("window.buzz.length")
    draft("5,01")
    period = page.locator(".period input").input_value()
    page.route(
        "**/api/state?month=*",
        lambda route: route.fulfill(status=503, json={}),
        times=1,
    )
    dialog.locator("[type=submit]").click()
    outcome("success")
    expect(done).to_contain_text("Баланс не обновился")
    expect(page.locator("#transfer")).to_have_count(0)
    expect(page.locator("main")).to_contain_text("Обновить баланс")
    assert page.evaluate("window.buzz.length") == calls
    assert done.evaluate("e=>e.getAnimations({subtree:true}).length") == 0
    action("trRepeat")
    expect(page.locator("#transfer [name=amount]")).to_have_value("5,01")
    expect(page.locator(".period input")).to_have_value(period)
    assert page.evaluate("data.balance") == before - 5000 - 501
    assert len(posted) == 5
    assert not errors, errors
    print(
        "PASS outcomes, holds, helper, reduced motion, haptic API, PDF, repeat, schedules and balances"
    )


if __name__ == "__main__":
    with server() as (url, credentials), sync_playwright() as w:
        app = w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None,
            headless=True,
        )
        try:
            exercise(app, url, credentials)
        finally:
            app.close()
