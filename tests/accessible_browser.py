"""Accessible transfer review and card palette in a real local browser."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(7500)
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    p.click(".hero button.glass")
    p.click("dialog [data-act=guardSettings]")
    p.fill("dialog [name=daily]", "30000")
    p.click("dialog [type=submit]")
    p.click(".hero button.glass")
    expect(p.locator(".card-cap progress")).to_be_visible()
    p.click("dialog [data-act=atelier]")
    p.select_option("[name=a]", "#ffb656")
    expect(p.locator("#contrast")).to_contain_text("тёмных")
    expect(p.locator("dialog [type=submit]")).to_be_disabled()
    p.select_option("[name=a]", "#0a3452")
    p.fill("[name=preset]", "Озеро")
    p.click("dialog [type=submit]")
    expect(p.locator(".hero .plastic")).to_have_class("plastic tone tone-matte")
    p.select_option("[name=finish]", "gloss")
    p.fill("[name=preset]", "Закат")
    p.click("dialog [type=submit]")
    p.click("#palettes button:first-child")
    expect(p.locator("[name=preset]")).to_have_value("Озеро")
    assert p.locator("dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    expect(p.locator("#crop")).to_contain_text("помещается")
    p.reload()
    expect(p.locator(".hero .plastic")).to_have_class("plastic tone")
    p.click(".hero button.glass")
    p.click("dialog [data-act=atelier]")
    expect(p.locator("#palettes button")).to_have_count(2)
    p.click("dialog [data-act=close]")
    p.click(".hero [data-act=send]")
    p.fill("#transfer [name=recipient]", "anna")
    p.click("#transfer-access summary")
    p.click("#transfer .primary")
    field = p.locator("#transfer-amount")
    reason = p.locator("#transfer-amount-error")
    expect(field).to_be_focused()
    assert reason.get_attribute("aria-live") is None
    p.click("#say-again")
    assert reason.get_attribute("aria-live") is None
    assert field.get_attribute("aria-describedby") == "transfer-amount-error"
    expect(p.locator("#spoken")).to_contain_text("сумму")
    p.check("#stepby")
    for k in "1234":
        p.locator(".wide-pad").get_by_role("button", name=k, exact=True).click()
    expect(p.locator("#pad-read")).to_contain_text("@anna · 1 234")
    p.fill("#transfer [name=amount]", "40,10")
    p.click("#transfer .primary")
    for s in ("Получатель", "Сумма", "Подтвердите перевод"):
        expect(p.locator("#dialog-title")).to_contain_text(s)
        p.click("dialog [type=submit]")
    p.click(".transfer-done [data-act=guardReceipt]")
    p.click("dialog [data-act=switchHand]")
    p.evaluate(
        "window.print=()=>window.didPrint=!!document.querySelector('dialog.large-copy.lefty')"
    )
    p.click("dialog [data-act=largeReceipt]")
    p.wait_for_function("window.didPrint === true")
    p.click("dialog [data-act=close]")
    p.click("[data-act=history]")
    expect(p.locator("dialog.lefty")).to_be_visible()
    p.click("dialog [data-act=close]")
    p.click(".hero button.glass")
    expect(p.locator(".card-cap progress")).to_be_visible()
    expect(p.locator(".card-cap progress")).to_have_js_property("value", 2995990)
    assert not errors, errors
    print("PASS custom palette, contrast, keyboard, 3 screens, print mode and meter")


if __name__ == "__main__":
    with (
        server() as (base, users),
        sync_playwright() as w,
        w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None,
            args=["--disable-dev-shm-usage"],
        ) as browser,
    ):
        exercise(
            browser.new_page(viewport={"width": 320, "height": 850}, locale="ru-RU"),
            base,
            users,
        )
