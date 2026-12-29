"""Partner lifecycle with separate manager, visitor and merchant browser contexts."""

import os
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    errors = []

    def login(name):
        p = browser.new_page(viewport={"width": 390, "height": 870}, locale="ru-RU")
        p.set_default_timeout(6000)
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on(
            "response",
            lambda r: (
                errors.append(r.url)
                if r.status >= 400 and "/api/compare" in r.url
                else None
            ),
        )
        p.goto(base)
        p.fill("#signin [name=name]", name)
        p.fill("#signin [name=password]", users[name])
        p.click("#signin button")
        p.click("[data-act=compare]")
        p.wait_for_selector("#mc-form")
        return p

    manager = login("max")
    manager.click("[data-ref=ops]")
    expect(manager.locator("[data-mco-monitor]")).to_contain_text("На связи")
    onboarding = manager.locator("[data-provider=lima][data-mco=review]")
    onboarding.locator("[name=merchant]").fill("alex")
    onboarding.locator("[name=approved]").check()
    onboarding.locator("button").click()
    manager.click("[data-mco=probe] button")
    expect(manager.locator(".mco")).to_contain_text("Учебная квитанция")
    manager.get_by_text("Создать рекламную кампанию").click()
    ad = manager.locator("[data-mco=campaign]")
    ad.locator("[name=cost]").fill("750,50")
    ad.locator("[name=title]").fill("Платёж на год")
    ad.locator("[name=material]").fill("<b>Выберите срок</b>")
    ad.locator("[name=approved]").check()
    ad.locator("[name=cost]").fill("800")
    expect(ad.locator("[name=approved]")).not_to_be_checked()
    ad.locator("[name=approved]").check()
    ad.locator("button").click()
    expect(manager.locator(".mco")).to_contain_text("В эфире")
    expect(manager.locator(".mco")).to_contain_text("<b>Выберите срок</b>")
    manager.evaluate("document.fonts.ready")
    for width in (320, 390, 768, 1240):
        manager.set_viewport_size({"width": width, "height": 880})
        assert manager.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
            width
        )
        if os.environ.get("BANK_SHOTS"):
            target = Path(os.environ["BANK_SHOTS"])
            target.mkdir(parents=True, exist_ok=True)
            manager.locator(".mco").screenshot(path=target / f"compare-ops-{width}.png")

    visitor = login("anna")
    expect(visitor.locator("[data-ref=ops]")).to_have_count(0)
    expect(visitor.locator("#mc-content")).to_contain_text("<b>Выберите срок</b>")
    visitor.click("[data-mc=ad]")
    visitor.click("#mc-form button[type=submit], #mc-form button.primary")
    visitor.wait_for_selector("#mc-results")
    merchant = login("alex")
    merchant.click("[data-ref=ops]")
    expect(merchant.locator(".mco")).to_contain_text("Сводка откроется")
    expect(merchant.locator(".mco form")).to_have_count(0)
    expect(merchant.locator(".mco")).not_to_contain_text("@max")
    manager.click("[data-mco-refresh]")
    expect(manager.locator(".mco-metrics > div").first.locator("b")).to_have_text("1")
    manager.get_by_text("Снять с публикации").click()
    manager.check("[data-mco=stop] [name=approved]")
    manager.click("[data-mco=stop] button")
    expect(manager.locator(".mco")).to_contain_text("Остановлена")
    manager.get_by_text("Отключить партнёра").click()
    manager.check("[data-mco=disconnect] [name=approved]")
    manager.click("[data-mco=disconnect] button")
    expect(manager.locator("[data-provider=lima][data-mco=review]")).to_have_count(1)
    merchant.click("[data-mco-refresh]")
    expect(merchant.locator(".mco")).to_contain_text("Кампаний пока нет")
    assert not errors, errors


if __name__ == "__main__":
    grants = (("max", "manager"), ("max", "ops"))
    with server(grants=grants) as (base, users), sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        try:
            exercise(browser, base, users)
            print("PASS Compare Ops · 3 accounts, campaign lifecycle, 4 widths")
        finally:
            browser.close()
