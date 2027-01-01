"""Standalone local classroom exercises inside the bank UI."""

import os
import shutil

from payments_browser import expect, server, sync_playwright

with server() as (base, users), sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("BANK_CHROMIUM", shutil.which("chromium")) or None
    )
    page = browser.new_page(viewport={"width": 380, "height": 800})
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.wait_for_selector(".hero")
    page.click(".profile [data-act=desk]")
    page.click('[data-id="workplace"]')
    page.click('[data-work="planning"]')
    box = page.locator(".pl-body")
    page.click("[data-pl-tab=scenarios]")
    box.locator("select").first.select_option("seasonal")
    box.get_by_text("Рассчитать", exact=True).click()
    expect(box.get_by_role("status")).to_contain_text("100 ₽ · 300 ₽")
    page.click("[data-pl-tab=pressure]")
    box.get_by_text("Взять паузу").click()
    page.wait_for_timeout(1200)
    expect(box).to_contain_text("30 с")
    for part in [
        "Просят аванс",
        "Остановиться",
        "номеру из договора",
        "Отказать и",
        "Давление сроком",
        "Обещание выгоды",
        "Проверить срок",
        "Передать заявку",
        "Отказаться от аванса",
    ]:
        box.get_by_role("button", name=part).click()
        expect(box).to_contain_text("Верно.")
        if part != "Отказаться от аванса":
            box.get_by_text("Далее").click()
    box.get_by_text("Итог").click()
    expect(box).to_contain_text("9 из 9")
    page.click("[data-pl-tab=atm]")
    expect(box).not_to_contain_text("Зал ·")
    box.get_by_text("Пересчитать").click()
    expect(box).to_contain_text("принято 4")
    box.get_by_text("Боковая кнопка").dblclick()
    box.locator("summary").click()
    expect(box.locator("details p")).to_have_count(2)
    expect(box.locator(".atm-attempt")).to_have_count(1)
    pad = box.locator("fieldset").filter(has_text="Экранная клавиатура")
    for key in ["Сброс", "5", "0", "Стереть"]:
        pad.get_by_role("button", name=key, exact=True).click()
    expect(box.locator("[name=count]")).to_have_value("5")
    box.get_by_text("Пересчитать").click()
    box.get_by_text("Экранная клавиша · Ввод").dblclick()
    expect(box.locator(".atm-attempt")).to_have_count(2)
    for attempt in box.locator(".atm-attempt").all():
        expect(attempt.locator("p")).to_have_count(2)
        expect(attempt).to_contain_text("Зачислено условно 400")
        expect(attempt).not_to_contain_text("alex")
    box.get_by_text("Выдать", exact=True).click()
    box.get_by_text("Экранная клавиша · Ввод").click()
    expect(box).to_contain_text("оспорить 400")
    box.locator("[name=wait]").fill("1")
    box.get_by_text("Выдать", exact=True).click()
    expect(box).to_contain_text("получено 0")
    box.locator("[name=count]").fill("41")
    box.get_by_text("Пересчитать").click()
    expect(box).to_contain_text("Лимит 40")
    box.get_by_text("А2 · 14:10 · 731", exact=True).click()
    expect(box).to_contain_text("Все поля чека совпали")
    page.click("[data-pl-tab=gifts]")
    box.get_by_role("button", name="Выпустить").click()
    box.get_by_text("Открытка получателя").click()
    expect(box.locator(".gift-print")).not_to_contain_text("900")
    page.evaluate(
        "()=>{window.print=()=>window.gift=document.querySelector('body>.gift-print').textContent;}"
    )
    box.get_by_text("Печать", exact=True).click()
    assert "Денежной стоимости нет" in page.evaluate("window.gift")
    box.get_by_role("button", name="Применить к товарам").click()
    expect(box).to_contain_text("доплата 150")
    box.get_by_text("Отменить покупку").click()
    expect(box).to_contain_text("Восстановлено")
    assert not errors, errors
    browser.close()
