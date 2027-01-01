"""Actual local demo card, QR decoder, lost response, cross-account links."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    errors = []
    payments = []

    def session(user, fragment=""):
        page = browser.new_page(viewport={"width": 360, "height": 815}, locale="ru-RU")
        page.set_default_timeout(8500)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + fragment)
        page.fill("#signin [name=name]", user)
        page.fill("#signin [name=password]", users[user])
        page.click("#signin button")
        return page

    page = session("alex")
    page.click(".hub-nav [data-act=internet]")
    page.fill("[name=address]", "Миасс")
    page.click("[data-net-form=coverage] button")
    expect(page.locator(".net-offers")).to_contain_text("Адрес не подтверждён")
    expect(page.locator("[data-net=connect]")).to_have_count(0)
    page.fill("[name=address]", "Миасс, Учебная, 1")
    page.click("[data-net-form=coverage] button")
    expect(page.locator(".net-offers")).to_contain_text("8 250 ₽")
    expect(page.locator(".net-offers")).to_contain_text("Отправка")
    expect(page.locator(".net-offers")).to_contain_text("40 Мбит/с")
    expect(page.locator(".net-offers")).to_contain_text("Загрузка")
    for width in [320, 390, 1150]:
        page.set_viewport_size({"width": width, "height": 850})
        assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.click("[data-net=connect][data-value=bay]")
    page.wait_for_selector("#net-share")
    page.set_viewport_size({"width": 320, "height": 820})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.click("#net-share summary")
    page.wait_for_selector("#net-share canvas[width]")
    qr = page.locator("#net-share canvas").evaluate("""async canvas=>{
    const {decode}=await import('/static/vendor/qr-codec.js');
    return decode(canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height));
    }""")
    assert qr.endswith("&via=qr")
    assert page.evaluate(
        "link=>!netHub.fromQr(link)", qr.replace(base, "https://evil.example")
    )
    bot = qr.replace(base, "").replace("via=qr", "via=bot")
    helper = session("anna", bot)
    expect(helper.locator("#bank-hub [role=alert]")).to_contain_text("Счёт не найден")
    page.fill("[name=payer]", "anna")
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.locator(".net-root")).not_to_have_attribute("aria-busy", "true")
    expect(page.locator("[name=payer]")).to_have_value("anna")
    with page.expect_response("**/api/internet/invoice/*"):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator(".net-root")).not_to_have_attribute("aria-busy", "true")
    expect(page.locator("[name=payer]")).to_have_value("anna")
    page.click("[data-net-form=delegate] button")
    page.wait_for_selector("[data-net=revoke]")
    helper.goto(base + bot)
    helper.wait_for_selector("[data-net=pay]")
    assert "Учебная, 1" not in helper.locator("#bank-hub").inner_text()
    page.click("[data-net=revoke]")
    page.wait_for_selector("[name=payer]")
    helper.click("[data-net=pay]")
    helper.click("#action button[type=submit]")
    expect(helper.locator("#bank-hub [role=alert]")).to_contain_text("разрешения")
    page.click("nav [data-act=payments]")
    page.click("[data-act=payScan]")
    page.click("dialog .pay-qr summary")
    page.fill("dialog input[name=code]", qr)
    page.click("dialog button[type=submit]")
    page.wait_for_selector("[data-net=pay]")

    def lose_response(route):
        payments.append(route.request.post_data_json)
        assert route.fetch().ok
        route.abort()

    page.route("**/api/internet/pay", lose_response)
    page.click("[data-net=pay]")
    page.click("#action button[type=submit]")
    expect(page.locator("#bank-hub")).to_contain_text("Уточняем результат")
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.locator(".net-receipt")).to_contain_text("QR-код")
    assert len(payments) == 1 and payments[0]["channel"] == "qr"
    tx = page.locator(".net-receipt .net-row b").first.inner_text()
    for target in [bot, qr.replace(base, "")]:
        page.goto(base + target)
        expect(page.locator(".net-receipt")).to_contain_text(tx)
        expect(page.locator("[data-net=pay]")).to_have_count(0)
    assert len(payments) == 1

    # A fresh read should reflect the new UTC month even if the dashboard stayed open.
    def next_month(route):
        response = route.fetch()
        route.fulfill(
            response=response,
            json={
                **response.json(),
                "current_month": "2099-01",
                "options": [
                    {
                        "plan": "bay",
                        "title": "Бухта",
                        "returned": False,
                        "amount": 70000,
                    }
                ],
                "server_now": 4070908800,
            },
        )

    page.route("**/api/internet/invoice/*", next_month)
    page.click("[data-net=refresh]")
    expect(page.locator(".net-head + .hub-grid")).to_contain_text("2099-01")
    expect(page.locator("[data-net=renew-plan]")).to_contain_text("Бухта")
    page.unroute("**/api/internet/invoice/*", next_month)
    page.click("[data-act=compare]")
    page.click(".mc-bar [data-act=internet]")
    page.wait_for_selector("[data-net-form=coverage]")
    assert not errors, errors
    page.close()
    helper.close()


if __name__ == "__main__":
    with server() as (base, users), sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        exercise(browser, base, users)
        browser.close()
    print("Internet accounts, QR, consent and reconnection OK")
