"""Explicit journal retries after lost responses against a temporary offline bank."""

import os
import shutil

from payments_browser import server
from playwright.sync_api import expect, sync_playwright


def exercise(page, base, users):
    errors, writes, committed = [], [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "request",
        lambda req: (
            writes.append(req.post_data_json)
            if req.url == base + "/api/entries" and req.method == "POST"
            else None
        ),
    )
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.click("nav [data-act=payments]")
    page.fill("#pay-search", "Манго Мобайл")
    submit = page.locator("dialog [type=submit]")
    dialog = page.locator("dialog[open]")

    def confirm(note):
        page.click("#pay-results [data-id=mango-mobile][data-act=payService]")
        page.fill("dialog [name=amount]", "180,25")
        page.fill("dialog [name=note]", note)
        submit.click()
        expect(dialog).to_contain_text("Комиссия")

    def disconnect(route):
        response = route.fetch()
        assert response.ok
        committed.append(response.json()["id"])
        route.abort("connectionreset")

    confirm("Возврат ответа")
    page.route("**/api/entries", disconnect, times=1)
    submit.click()
    expect(dialog).to_contain_text("Статус записи неизвестен")
    retry = page.locator("dialog [data-act=payRetry]")
    expect(retry).to_be_visible()
    assert len(writes) == 1 and len(writes[0]["key"]) >= 16
    held = []
    page.route("**/api/entries", lambda route: held.append(route), times=1)
    retry.click()
    expect(retry).to_be_disabled()
    expect(dialog).to_contain_text("Ждём подтверждения")
    assert len(writes) == 2 and writes[0] == writes[1]
    held.pop().continue_()
    expect(dialog).to_contain_text("Расход записан")
    expect(page.locator("dialog [data-act=payJournal]")).to_have_attribute(
        "data-id", str(committed[0])
    )
    page.click("dialog [data-act=close]")
    confirm("Возврат ответа")
    submit.click()
    expect(dialog).to_contain_text("Расход записан")
    assert writes[-1]["key"] != writes[0]["key"]
    rows = page.request.get(base + "/api/state").json()["entries"]
    assert len([row for row in rows if "Возврат ответа" in row["title"]]) == 2
    page.click("dialog [data-act=close]")

    confirm("Удалённый расход")
    page.route("**/api/entries", disconnect, times=1)
    submit.click()
    expect(dialog).to_contain_text("Статус записи неизвестен")
    response = page.request.post(
        base + f"/api/entries/{committed[-1]}/delete", data={}, headers={"X-Mango": "1"}
    )
    assert response.ok
    retry.click()
    expect(dialog).to_contain_text("Запись уже удалена")
    expect(page.locator("dialog [data-act=payJournal]")).to_have_count(0)
    expect(page.locator("dialog .pay-check")).to_have_count(0)
    rows = page.request.get(base + "/api/state").json()["entries"]
    assert not [row for row in rows if "Удалённый расход" in row["title"]]
    page.click("dialog [data-act=close]")

    page.click("nav [data-act=budget]")
    page.click("main [data-act=add]")
    page.fill("dialog [name=title]", "Ручная запись после обрыва")
    page.fill("dialog [name=amount]", "21,50")
    page.fill("dialog [name=category]", "Дом")
    page.route("**/api/entries", disconnect, times=1)
    submit.click()
    expect(dialog).to_contain_text("Статус записи неизвестен")
    manual = writes[-1]
    assert len(manual["key"]) >= 16
    retry.click()
    expect(dialog).to_have_count(0)
    assert writes[-1] == manual
    rows = page.request.get(base + "/api/state").json()["entries"]
    assert len([row for row in rows if row["title"] == manual["title"]]) == 1
    expect(page.locator("main")).to_contain_text(manual["title"])
    assert not errors, errors


if __name__ == "__main__":
    with server() as (base, users), sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", shutil.which("chromium"))
            or None,
            args=["--disable-dev-shm-usage"],
        )
        try:
            page = browser.new_page(
                locale="ru-RU", viewport={"width": 390, "height": 844}
            )
            page.set_default_timeout(5000)
            exercise(page, base, users)
        finally:
            browser.close()
    print(
        "PASS explicit keyed journal retry, distinct creates, deleted receipt and manual entry"
    )
