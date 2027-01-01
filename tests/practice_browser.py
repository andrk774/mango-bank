"""End-to-end user flows. Only a throwaway database and local Chromium."""

import os
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="ru-RU")
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.wait_for_selector(".profile [data-act=desk]")
    page.evaluate("""async () => {
        const a = await api("wallets",{title:"Накопления",opening:100000});
        const b = await api("wallets",{title:"Билет",opening:0});
        for(const amount of [100,250]) await api("wallets/move",{src:a.id,dst:b.id,key:key(),amount});
        await v4wallets();
    }""")
    page.click("#wallet-movements summary")
    slider = page.locator("#wallet-movements input[type=range]")
    slider.focus()
    slider.press("ArrowLeft")
    expect(slider).to_have_value("0")
    slider.press("ArrowLeft")
    expect(slider).to_have_value("0")
    expect(page.locator("#wallet-movements output")).to_contain_text("№ 1")
    page.evaluate("""() => {
      const select=document.querySelector("#wallet-movements select");
      for(const name of ["Билет","Накопления","Билет"]){
        select.value = [...select.options].find(o=>o.text===name).value;
        select.dispatchEvent(new Event("change"));
      }
    }""")
    expect(page.locator("#wallet-movements output")).to_contain_text("Накопления")
    expect(page.locator("#wallet-movements .wallet-view p")).to_contain_text("Билет")
    with page.expect_download() as data:
        page.click("#wallet-movements button")
    assert len(data.value.path().read_text(encoding="utf-8-sig").splitlines()) == 3
    page.click("dialog [data-act=close]")
    page.click(".profile [data-act=desk]")
    page.on("response", lambda r: errors.append(r.url) if r.status >= 400 else None)
    page.click('[data-id="workplace"]')
    page.click('[data-check="ai"]')
    expect(page.locator("[data-ai-checks]")).to_contain_text("Пройдено 8 из 8")
    shots = os.environ.get("BANK_PRACTICE_SHOTS")
    if shots:
        Path(shots).mkdir(exist_ok=True, parents=True)

    def capture(name):
        if shots:
            page.evaluate("window.scrollTo(0,0)")
            page.evaluate("document.fonts.ready")
            page.screenshot(path=str(Path(shots) / (name + ".png")))

    capture("checks")
    page.get_by_text("Сравнить с прежними", exact=False).first.click()
    expect(page.locator(".work-root")).to_contain_text(
        "Новые правила без сообщения о давлении"
    )
    expect(page.locator(".work-root")).to_contain_text("Только сигналы риска")
    page.get_by_text("Сравнить с прежними", exact=False).first.click()
    case = page.locator('details[data-num="1"]')
    case.locator("summary").click()
    case.locator('[data-check="pause"]').click()
    expect(case).to_contain_text("Ваше решение")
    page.fill("[data-role] [name=title]", "<b>Специалист</b>")
    page.fill(
        "[data-role] [name=source]",
        "https://getmatch.ru/vacancies/37496-rukovoditel-napravleniia-sre",
    )
    page.click("form[data-role] button")
    expect(page.locator("[data-roles]")).to_contain_text("<b>Специалист</b>")
    page.fill("[data-roles] input", "Сопровождать учебный сервис")
    page.click("[data-roles] button")
    expect(page.locator("[data-roles]")).to_contain_text("Сопровождать учебный сервис")
    for tab, selector in [
        ("cash", ".sb-content .work-panel"),
        ("planning", "[data-pl-form=loanPreview]"),
        ("cases", ".wc .work-panel"),
        ("checks", "[data-samples]"),
    ]:
        page.click("[data-work=" + tab + "]")
        page.wait_for_selector(selector)
        if tab == "planning":
            page.click("[data-pl-tab=tokens]")
            expect(page.locator(".pl-body")).to_contain_text("Мои жетоны")
            expect(page.locator(".pl-body")).to_contain_text("Учебная лавка")
            page.click("[data-pl-tab=scenarios]")
            page.set_viewport_size({"width": 320, "height": 760})
            tools = page.locator(".pl-body select")
            for value in tools.locator("option").evaluate_all(
                "(options)=>options.map(o=>o.value)"
            ):
                tools.select_option(value)
                page.click(".pl-body form button.primary")
                expect(page.locator(".pl-body .pl-summary b").first).to_be_visible()
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), value
            tools.select_option("reconnect")
            with page.expect_download() as archive:
                page.locator(".pl-summary button").click()
            history = archive.value.path().read_text()
            assert "А-17/451 ↔ A-29/451" in history
            tools.select_option("batch")
            page.locator(".pl-summary button").click()
            page.fill(".pl-body [name=cost]", "800")
            page.click(".pl-body form button.primary")
            expect(page.locator("[data-archive]")).to_contain_text("400")
            page.click("[data-pl-tab=loan]")
            page.wait_for_selector(selector)
        if tab != "checks":
            capture(tab)
        for width in [320, 390, 900, 1440]:
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), (tab, width)
            if width == 390:
                capture(tab + "-mobile")
    expect(case).to_contain_text("Ваше решение")
    page.set_viewport_size({"width": 320, "height": 740})
    page.click("nav [data-act=home]")
    page.click(".hero [data-act=send]")
    page.fill("#transfer [name=recipient]", "anna")
    page.fill("#transfer [name=amount]", "10,00")
    pressure = page.locator("#transfer [name=pressure]")
    sent = []
    page.on(
        "request",
        lambda r: sent.append(r.url) if r.url.endswith("/api/transfer") else None,
    )
    pressure.check()
    page.evaluate("load('',true)")
    expect(pressure).to_be_checked()
    page.click("#transfer .primary")
    expect(page.locator("dialog")).to_contain_text("Перевод остановлен")
    expect(page.locator("dialog button[type=submit]")).to_have_count(0)
    assert not sent
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    capture("stop-mobile")
    page.click("dialog [data-act=home]")
    page.click(".hero [data-act=send]")
    expect(pressure).not_to_be_checked()
    page.fill("#transfer [name=recipient]", "anna")
    page.fill("#transfer [name=amount]", "11,50")
    page.click("#transfer .primary")
    dialog = page.locator("dialog")
    expect(dialog).to_contain_text("Итого к списанию")
    expect(dialog).to_contain_text("@anna")
    dialog.locator("h1, p, b").evaluate_all(
        "els => els.forEach(e => e.style.fontSize = '36px')"
    )
    assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    page.click("dialog button[type=submit]")
    page.click(".transfer-done [data-act=guardReceipt]")
    page.click("dialog [data-act=workCase]")
    page.wait_for_selector("select[name=tx]")
    assert page.input_value("select[name=tx]")
    page.select_option("select[name=agent]", "anna")
    page.click("[data-wc-form=create] button[type=submit]")
    page.wait_for_selector("[data-wc-buttons]")
    # Lose the HTTP response *after* the debit, then replay the same request.
    before = page.evaluate('async () => (await api("state?month=")).balance')
    committed = []

    def disconnect(route):
        response = route.fetch()
        assert response.ok
        committed.append((route.request.post_data_json, response.json()))
        route.abort("connectionreset")

    page.route("**/api/transfer", disconnect, times=1)
    page.click("nav [data-act=home]")
    page.click(".hero [data-act=send]")
    page.fill("#transfer [name=recipient]", "anna")
    page.fill("#transfer [name=amount]", "13,17")
    page.click("#transfer .primary")
    page.click("dialog button[type=submit]")
    expect(dialog).to_contain_text("Статус перевода неизвестен")
    assert len(committed) == 1
    request, result = committed[0]
    assert result["tx"]
    replay = page.evaluate('order => api("transfer", order)', request)
    assert replay == result
    page.click("dialog [data-act=transferStatus]")
    after = page.evaluate('async () => (await api("state?month=")).balance')
    assert before - after == 1317
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with server("practice") as (base, users), sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        try:
            exercise(browser, base, users)
            print(
                "PASS practice navigation, AI, decisions, clarification, 4 widths, linked support, lost transfer response and idempotent replay"
            )
        finally:
            browser.close()
