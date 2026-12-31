"""Run in Chromium with two isolated authenticated contexts and no payment gateways."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    errors = []

    def login():
        p = browser.new_page(locale="ru-RU", viewport={"width": 375, "height": 833})
        p.set_default_timeout(14000)
        p.on("pageerror", lambda err: errors.append(str(err)))
        p.goto(base)
        p.fill("#signin [name=name]", "alex")
        p.fill("#signin [name=password]", users["alex"])
        p.click("#signin button")
        p.wait_for_selector(".hero")
        return p

    p = login()
    peer = login()
    dialog = p.locator("dialog[open]")

    def show(page):
        page.click(".hero [data-act=send]")
        page.fill("#transfer [name=recipient]", "anna")
        page.fill("#transfer [name=amount]", "21002,11")

    p.click(".hero button.glass")
    expect(dialog).to_contain_text("Входящие остаются доступны")
    p.click("dialog [data-act=guardSettings]")
    p.fill("dialog [name=daily]", "30000")
    p.click("dialog [type=submit]")
    expect(dialog).not_to_be_visible()
    p.click(".hero button.glass")
    expect(dialog.locator(".card-cap")).to_contain_text("30")
    p.click("dialog details summary")
    expect(dialog.locator(".card-readable")).to_contain_text("Осталось")
    p.click("dialog [type=submit]")
    expect(p.locator(".hero .card-frozen")).to_be_visible()
    p.click(".hero button.glass")
    p.click("dialog [type=submit]")
    expect(p.locator(".hero .card-frozen")).to_have_count(0)
    show(peer)
    show(p)
    expect(p.locator("#amount-words")).to_have_text(
        "двадцать одна тысяча два рубля одиннадцать копеек"
    )
    assert p.evaluate("transferInWords(100000000)") == "один миллион рублей ноль копеек"
    assert p.evaluate("transferInWords(1)") == "ноль рублей одна копейка"
    p.check("#transfer [name=pressure]")
    p.click("#transfer .primary")
    expect(dialog).to_contain_text("позвоните сами")
    p.click("dialog [data-act=close]")
    p.click("[data-act=protectTrial]")
    p.click("dialog [type=submit]")
    expect(dialog).to_contain_text("Поздний период")
    expect(dialog.locator(".prot-score")).to_have_count(4)
    for width in (320, 390, 1024):
        p.set_viewport_size({"width": width, "height": 800})
        assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    p.click("dialog [data-act=close]")
    p.click("[data-act=protectOptions]")
    p.click("dialog [data-act=protectRehearsal]")
    for _ in range(4):
        p.locator("dialog [data-act=protectRehearsal]").first.click()
    expect(dialog).to_contain_text("Упражнение завершено")
    assert not p.request.get(base + "/api/protection").json()["stopped"]
    p.click("dialog [data-act=close]")
    p.click("[data-act=protectOptions]")
    p.click("dialog [data-act=protectMemo]")
    expect(dialog.locator("#prot-memo")).to_contain_text("SIM")
    p.evaluate("window.print=()=>window.printed=true")
    p.click("dialog [data-act=protectPrint]")
    assert p.evaluate("window.printed")
    p.click("dialog [data-act=close]")
    peer.click("#transfer .primary")
    expect(peer.locator("dialog[open]")).to_contain_text("Подтвердите перевод")
    p.click(".protect-stop")
    expect(p.locator("section.protection")).to_contain_text("остановлены")
    peer.click("dialog [type=submit]")
    expect(peer.locator("dialog[open]")).to_contain_text("экстренная остановка")
    p.click("[data-act=protectOptions]")
    p.click("dialog [data-id=request]")
    p.click("dialog [data-id=stop]")
    expect(dialog).not_to_be_visible()
    state = p.request.get(base + "/api/protection").json()
    assert state["stopped"] and state["release_at"] is None
    assert not errors, errors
    p.close()
    peer.close()


if __name__ == "__main__":
    with (
        server() as (base, users),
        sync_playwright() as pw,
        pw.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None,
            args=["--disable-dev-shm-usage"],
        ) as browser,
    ):
        exercise(browser, base, users)
    print(
        "PASS two sessions, stop/release, card limits, pressure, training and trial UI"
    )
