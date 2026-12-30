"""Run with a disposable local bank, no external payments or production accounts."""

import os
import time
from pathlib import Path

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    page = browser.new_page(viewport={"width": 390, "height": 860}, locale="ru-RU")
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def login(p, user):
        p.goto(base)
        p.fill("#signin input[name=name]", user)
        p.fill("#signin input[name=password]", users[user])
        p.click("#signin button")
        p.wait_for_selector(".hero")

    def shot(name):
        out = os.getenv("BANK_SHOTS")
        if out:
            path = Path(out)
            path.mkdir(parents=True, exist_ok=True)
            page.evaluate("document.fonts.ready")
            page.screenshot(path=path / ("client-" + name + ".png"), full_page=True)

    def tab(name):
        page.locator("#bank-hub .hub-nav").get_by_role(
            "button", name=name, exact=True
        ).click()

    def ready(title):
        page.locator("#service-body").get_by_role(
            "heading", name=title, exact=True
        ).first.wait_for()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), title

    login(page, "alex")
    page.click('[data-act="serviceHub"]')
    ready("Север")
    page.locator('[data-hub-form="permission"] button').first.click()
    page.locator("[data-hub=permission]").first.wait_for()
    page.click("[data-hub=sync]")
    expect(page.locator("#service-body")).to_contain_text("Обновлено")
    shot("banks")
    page.click("[data-hub=permission]")
    expect(page.locator("[data-hub=permission]")).to_have_count(0)
    tab("Командировки")
    ready("Командировка")
    page.locator('[data-hub-form="trips"] button').click()
    page.fill('[data-hub-form="trips/charge"] input[name=amount]', "125,30")
    page.locator('[data-hub-form="trips/charge"] button').click()
    page.locator('[data-hub="trips/refund"]').wait_for()
    page.locator('[data-hub="trips/close"]').click()
    expect(page.locator("#service-body")).to_contain_text("Поездка завершена")
    page.locator('[data-hub="trips/refund"]').click()
    expect(page.locator("#service-body")).to_contain_text("Возвращено")
    tab("Связь с оператором")
    ready("Мой текущий шаг")
    tab("Передача карты")
    ready("Передача учебной карты")
    tab("Статусы платежа")
    ready("Состояния платежа")
    page.set_viewport_size({"width": 320, "height": 850})
    page.evaluate("document.querySelector('#bank-hub').style.zoom='200%'")
    for key, reason in [
        ("pending", "Дождитесь сверки"),
        ("unknown", "Ответ не получен"),
    ]:
        page.select_option("#hub-status", key)
        box = page.locator(".hub-example")
        expect(box).to_contain_text("1 250 ₽")
        expect(box).to_contain_text(reason)
        expect(page.locator("#service-body button")).to_have_count(0)
        assert box.evaluate(
            "(el)=>el.scrollWidth<=el.clientWidth && el.getBoundingClientRect().right<=innerWidth"
        )
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    shot("status")
    page.evaluate("document.querySelector('#bank-hub').style.zoom='100%'")
    page.set_viewport_size({"width": 1190, "height": 860})
    tab("Акции")
    ready("Редакция условий")

    def post(p, path, payload):
        resp = p.request.post(
            base + "/api/client/" + path, data=payload, headers={"X-Mango": "1"}
        )
        assert resp.ok, (resp.status, resp.text())
        return resp.json()

    reviewer = browser.new_page()
    login(reviewer, "max")
    now = int(time.time())
    oid = post(
        page,
        "offers",
        {
            "campaign": "trip",
            "title": "Поездка",
            "terms": "Скидка по карте в отеле",
            "starts": now - 30,
            "ends": now + 5,
            "channels": ["home"],
        },
    )["id"]
    post(reviewer, "offers/approve", {"id": oid})
    page.click("nav [data-act=home]")
    page.locator(".hub-offer").wait_for()
    address = page.locator(".hub-offer").get_attribute("href")
    expect(page.locator(".hub-offer")).to_have_count(0, timeout=8500)
    page.goto(base + address)
    expect(page.locator("dialog")).to_contain_text("Архивные условия")
    expect(page.locator("dialog button[type=submit]")).to_have_count(0)

    def revision(title, starts):
        record = post(
            page,
            "offers",
            {
                "campaign": "season",
                "title": title,
                "terms": "Версия условий — " + title,
                "starts": starts,
                "ends": starts + 360,
                "channels": ["home"],
            },
        )
        post(reviewer, "offers/approve", record)
        return f"/?offer={record['id']}&channel=home"

    now = int(time.time())
    first = revision("Первый сезон", now - 20)
    second = revision("Второй сезон", now + 6)
    page.goto(base)
    page.click('[data-act="serviceHub"]')
    tab("Акции")
    ready("Редакция условий")
    expect(page.locator("#service-body")).to_contain_text("Запланировано на")
    expect(page.locator(f'a[href="{second}"]')).to_have_count(0)
    page.goto(base + first)
    banner = page.locator(".hub-offer")
    submit = page.locator("dialog button[type=submit]")
    expect(banner).to_have_attribute("href", first)
    expect(submit).to_be_visible()
    expect(banner).to_have_attribute("href", second, timeout=9500)
    expect(page.locator("dialog")).to_contain_text("Архивные условия")
    expect(page.locator("dialog")).to_contain_text("Версия условий — Первый сезон")
    expect(submit).to_have_count(0)
    page.reload()
    expect(page.locator("dialog")).to_contain_text("Архивные условия")
    expect(banner).to_have_attribute("href", second)
    page.goto(base + second)
    expect(submit).to_be_visible()
    # A replacement approved after the client opens the link must retire it too.
    third = revision("Третий сезон", now)
    expect(banner).to_have_attribute("href", third, timeout=8500)
    expect(page.locator("dialog")).to_contain_text("Архивные условия")
    expect(submit).to_have_count(0)
    page.goto(base + third)
    submit.click()
    expect(page.locator("#toast")).to_have_text("Заявка сохранена")
    assert not errors, errors
    page.close()
    reviewer.close()


if __name__ == "__main__":
    with (
        server(grants=[("alex", "manager"), ("max", "ops")]) as (base, users),
        sync_playwright() as p,
    ):
        browser = p.chromium.launch(executable_path=os.getenv("BANK_CHROMIUM") or None)
        try:
            exercise(browser, base, users)
        finally:
            browser.close()
        print(
            "PASS • client hub, trip credit, 320 px at 200%, banner expiry, revisions and archived terms"
        )
