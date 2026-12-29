"""Control dashboard and assistant on isolated, offline, seeded accounts."""

import os
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.on(
        "response",
        lambda r: (
            errors.append((r.status, r.url))
            if r.status >= 400 and "/api/compare/" in r.url
            else None
        ),
    )
    p.goto(base)
    p.fill("#signin [name=name]", "max")
    p.fill("#signin [name=password]", users["max"])
    p.click("#signin button")
    p.click("[data-act=compare]")
    p.click("[data-ref=ops]")
    setup = p.locator("[data-provider=lima][data-mco=review]")
    setup.locator("[name=merchant]").fill("alex")
    setup.locator("[name=approved]").check()
    setup.locator("button").click()
    p.click("[data-mco=probe] button")
    p.get_by_text("Создать рекламную кампанию").click()
    ad = p.locator("[data-mco=campaign]")
    ad.locator("[name=cost]").fill("600")
    ad.locator("[name=title]").fill("Учебная кампания")
    ad.locator("[name=material]").fill("Сравнить тарифы")
    ad.locator("[name=approved]").check()
    ad.locator("button").click()
    expect(p.locator(".mco")).to_contain_text("В эфире")
    p.click("[data-ref=control]")
    area = p.locator(".mcc")

    def switch(tab):
        area.locator(f"[data-section={tab}]").click()

    def sizes(tab):
        p.evaluate("document.fonts.ready")
        for w in (320, 390, 768, 1240):
            p.set_viewport_size({"width": w, "height": 850})
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                w,
                tab,
            )
            if os.getenv("BANK_SHOTS") and w in (390, 1240):
                path = Path(os.environ["BANK_SHOTS"])
                path.mkdir(parents=True, exist_ok=True)
                area.screenshot(
                    path=path / f"control-{tab}-{w}.png",
                    style="nav, #toast {visibility:hidden!important}",
                )

    expect(area).to_contain_text("Источники отчётов")
    area.locator("[data-mcc-refresh]").click()
    expect(area).to_contain_text("Показы предложений")
    switch("plans")
    p.check("[data-control=plan] [name=approved]")
    p.click("[data-control=plan] button")
    expect(area).to_contain_text("Нет привлечённых")
    sizes("plans")
    switch("loss")
    p.fill("[name=pd0]", "0")
    p.click("[data-control=loss] button")
    expect(area).to_contain_text("Ожидаемый убыток")
    sizes("loss")
    switch("tariff")
    p.fill("[data-terms] [name=fixed]", "525")
    p.click("[data-control=preview] button")
    expect(area).to_contain_text("Абонплата, ₽ в месяц ·")
    sizes("tariff")
    p.fill("[data-terms] [name=fixed]", "550")
    expect(area.locator("[data-control=publish]")).to_have_count(0)
    p.click("[data-control=preview] button")
    p.check("[data-control=publish] [name=approved]")
    p.click("[data-control=publish] button")
    expect(area).to_contain_text("Стенд № 1")
    switch("risk")
    p.fill("[data-control=policy] [name=threshold]", "95000")
    p.click("[data-control=policy] button")
    expect(area.locator("[name=policy]")).to_contain_text("95")
    p.select_option("[data-control=review] [name=policy]", "1")
    p.select_option("[data-control=review] [name=decision]", "escalate")
    p.click("[data-control=review] button")
    expect(area).to_contain_text("Повторить ·")
    sizes("risk")
    switch("assistant")
    p.click("[data-control=benchmark] button")
    expect(area).to_contain_text("8 из 8")
    sizes("assistant")
    area.locator("summary").last.click()
    expect(area).to_contain_text("Отклонение")
    switch("reports")
    sizes("reports")
    p.click("nav [data-act=home]")
    p.click(".quick [data-act=assistant]")
    p.fill("#ai-q", "Сравни вклад 100000 на 9 месяцев")
    p.click(".ai-ask button")
    expect(p.locator("#ai-out")).to_contain_text("Север")
    expect(p.locator("#ai-out")).to_contain_text("Сумма вклада")
    assert not errors, errors


if __name__ == "__main__":
    with server(grants=(("max", "manager"),)) as (base, users), sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        try:
            page = browser.new_page(
                viewport={"width": 390, "height": 850}, locale="ru-RU"
            )
            page.set_default_timeout(9000)
            exercise(page, base, users)
            print("PASS • Compare Control, 6 panels, 4 sizes and assistant")
        finally:
            browser.close()
