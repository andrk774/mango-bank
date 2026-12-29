"""Interactive card, transfer validation and receipt. Temporary demo accounts only."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(page, base, users):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on(
        "console",
        lambda msg: (
            errors.append(msg.text)
            if "content security policy" in msg.text.lower()
            else None
        ),
    )
    page.set_default_timeout(7000)
    page.goto(base)
    page.click(".card-motion")
    expect(page.locator(".card-wave")).to_have_css("animation-play-state", "paused")
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    card = page.locator(".hero .plastic")
    expect(card).to_have_attribute("data-design", "ocean")
    before = page.request.get(base + "/api/state").json()
    # A drag in the dialog previews the next design without changing the account.
    card.click()
    stage = page.locator(".cardbox .plastic")
    expect(stage.locator(".card-limits")).to_contain_text("лимит не задан")
    stage.focus()
    page.keyboard.press("Enter")
    expect(stage).to_have_attribute("data-back", "true")
    expect(stage).to_have_accessible_name(
        "Карта активна За день · лимит не задан Отправлено · 0 ₽ Пауза за минуту · не задана · Показать лицевую сторону"
    )
    page.click(".card-flip")
    box = stage.bounding_box()
    y = box["y"] + box["height"] * 0.6
    page.mouse.move(box["x"] + box["width"] * 0.8, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.2, y, steps=3)
    assert stage.evaluate("el=>el.style.getPropertyValue('--yaw')")
    page.mouse.up()
    expect(stage).to_have_attribute("data-design", "lagoon")
    expect(stage).to_have_attribute("data-back", "false")
    expect(card).to_have_attribute("data-design", "ocean")
    page.keyboard.press("ArrowRight")
    expect(stage).to_have_attribute("data-design", "sunset")
    page.click(".card-prev")
    expect(stage).to_have_attribute("data-design", "lagoon")
    page.keyboard.press("Escape")
    expect(card).to_have_attribute("data-design", "ocean")
    card.click()
    page.click(".card-next")
    page.click(".card-apply")
    expect(card).to_have_attribute("data-design", "lagoon")
    page.reload()
    expect(card).to_have_attribute("data-design", "lagoon")
    after = page.request.get(base + "/api/state").json()
    assert before["user"] == after["user"] and before["balance"] == after["balance"]
    page.emulate_media(reduced_motion="reduce")
    page.route("**/api/transfer-controls", lambda route: route.fulfill(json={}))
    card.tap()
    expect(stage.locator(".card-limits")).to_contain_text("Лимиты недоступны")
    expect(stage.locator(".card-body")).to_have_css("transition-duration", "0s")
    page.unroute("**/api/transfer-controls")
    page.click("dialog [data-act=close]")
    # The status on the reverse comes from the active user's real settings.
    page.click(".hero button.glass")
    page.click("dialog [data-act=guardSettings]")
    page.fill("dialog input[name=daily]", "900")
    page.click("dialog button[type=submit]")
    expect(page.locator("dialog")).not_to_be_visible()
    card.tap()
    page.click(".card-flip")
    expect(stage.locator(".card-limits")).to_contain_text("Осталось · 900 ₽")
    page.click(".card-flip")
    for width in (320, 360, 390, 768, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 870})
        assert page.locator("dialog").evaluate("e=>e.scrollWidth<=e.clientWidth"), width
        assert stage.locator(
            ".card-number"
        ).evaluate("""e=> e.scrollWidth <= e.clientWidth + 1 &&
            [...e.children].every(child => child.offsetHeight < e.closest('.plastic').offsetHeight * .17)"""), (
            width
        )
    page.click("dialog [data-act=close]")
    page.click(".hero [data-act=send]")
    amount = page.locator("#transfer [name=amount]")
    recipient = page.locator("#transfer [name=recipient]")
    page.fill("#transfer [name=note]", "Тест")
    recipient.fill("anna")
    amount.fill("3.456")
    page.click("#transfer .primary")
    expect(amount).to_have_attribute("aria-invalid", "true")
    expect(amount).to_have_attribute("aria-describedby", "transfer-amount-error")
    expect(page.locator("#transfer-amount-error")).not_to_be_empty()
    amount.fill("40,10")
    recipient.fill("nouser")
    page.click("#transfer .primary")
    expect(recipient).to_have_attribute("aria-invalid", "true")
    expect(amount).to_have_value("40,10")
    expect(page.locator("#transfer [name=note]")).to_have_value("Тест")
    recipient.fill("anna")
    page.click("#transfer .primary")
    page.click("dialog button[type=submit]")
    expect(page.locator(".transfer-done .pay-check")).to_be_visible()
    page.click(".transfer-done [data-act=guardReceipt]")
    expect(page.locator("dialog")).to_contain_text("Квитанция")
    page.click("dialog [data-act=close]")

    # A saved filter can hide a later successful transfer after its response is lost.
    page.click("[data-act=history]")
    expect(page.locator("#history-results .entry").first).to_be_visible()
    page.fill("dialog [name=from]", "2099-01-01")
    page.locator("dialog [name=from]").dispatch_event("change")
    expect(page.locator("#history-results .entry")).to_have_count(0)
    page.click("dialog [data-act=close]")
    calls = []

    def lose_response(route):
        response = route.fetch()
        assert response.ok
        calls.append(response.json()["tx"])
        route.abort()

    page.route("**/api/transfer", lose_response)
    page.click(".hero [data-act=send]")
    recipient.fill("anna")
    amount.fill("12")
    page.click("#transfer .primary")
    page.click("dialog button[type=submit]")
    expect(page.locator("dialog")).to_contain_text("Статус перевода неизвестен")
    expect(page.locator("dialog .pay-check")).to_have_count(0)
    page.click("[data-act=transferStatus]")
    expect(page.locator("dialog [name=from]")).to_have_value("")
    receipt = page.locator(f'[data-act=guardReceipt][data-id="{calls[0]}"]')
    row = page.locator("#history-results .entry").filter(has=receipt)
    expect(row).to_be_visible()
    expect(row).to_contain_text("@anna")
    assert len(calls) == 1
    assert (
        page.request.get(base + "/api/state").json()["balance"]
        == before["balance"] - 5210
    )
    assert not errors, errors


if __name__ == "__main__":
    with server() as (base, users), sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None,
            args=["--disable-dev-shm-usage"],
        )
        try:
            exercise(
                browser.new_page(
                    viewport={"width": 390, "height": 850},
                    has_touch=True,
                    locale="ru-RU",
                ),
                base,
                users,
            )
            print(
                "PASS designs, tilt, swipe, flip, limits, validation, receipt and lost response with saved filters"
            )
        finally:
            browser.close()
