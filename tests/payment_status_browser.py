"""Run with python tests/payment_status_browser.py against a temporary offline bank."""

import os
import shutil
from urllib.parse import parse_qs, urlsplit

from payments_browser import server
from playwright.sync_api import expect, sync_playwright


def exercise(page, base, users):
    errors, downloads, writes = [], [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("download", lambda item: downloads.append(item))

    def track(req):
        if req.url == base + "/api/entries":
            writes.append(req)

    page.on("request", track)
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.click("nav [data-act=payments]")
    page.fill("#pay-search", "Манго Мобайл")
    submit = page.locator("dialog [type=submit]")
    close = page.locator("dialog [data-act=close]")
    dialog = page.locator("dialog[open]")
    check = page.locator("dialog .pay-check")

    def confirm(note):
        page.click("#pay-results [data-id=mango-mobile][data-act=payService]")
        page.fill("dialog [name=amount]", "180,25")
        page.fill("dialog [name=note]", note)
        submit.click()
        expect(dialog).to_contain_text("Комиссия")

    # The browser must wait for the journal's answer and prevent a second submit.
    confirm("Связь")
    held = []
    page.route("**/api/entries", lambda route: held.append(route), times=1)
    submit.click()
    expect(dialog).to_contain_text("Ждём подтверждения")
    expect(submit).to_be_disabled()
    expect(check).to_have_count(0)
    held.pop().continue_()
    expect(dialog).to_contain_text("Расход записан")
    expect(check).to_be_visible()
    assert (
        check.locator("path").evaluate("p => getComputedStyle(p).animationName")
        == "none"
    )
    assert len(writes) == 1
    page.click("dialog [data-act=payJournal]")
    expect(dialog).to_contain_text("Запись №")
    expect(dialog).to_contain_text("Связь")
    expect(dialog).to_contain_text("Мобильная связь")
    close.click()

    # Simulate a committed write with a lost response. Checking is read-only.
    def disconnect(route):
        assert route.fetch().ok
        route.abort("connectionreset")

    confirm("Проверка связи")
    page.route("**/api/entries", disconnect, times=1)
    submit.click()
    expect(dialog).to_contain_text("Статус записи неизвестен")
    expect(check).to_have_count(0)
    expect(submit).to_have_count(0)
    page.route("**/api/find", lambda route: route.abort(), times=1)
    page.click("dialog [data-act=payLookup]")
    expect(dialog).to_contain_text("Не удалось проверить операции")
    expect(check).to_have_count(0)
    page.click("dialog [data-act=payLookup]")
    expect(page.locator("#matches .deskitem")).to_have_count(1)
    expect(page.locator("#matches")).to_contain_text("Проверка связи")
    assert len(writes) == 2
    with page.expect_download() as export:
        page.click("#matches [data-act=v4csv]")
    output = export.value.path().read_text(encoding="utf-8-sig")
    assert "Проверка связи" in output and len(output.splitlines()) == 2
    expect(page.locator("dialog [name=source]")).to_have_value("entries")
    expect(page.locator("dialog [name=minimum]")).to_have_value("180.25")
    close.click()

    # Let Chromium cancel the actual request, with a shorter timeout for the test.
    confirm("Ожидание")
    page.route("**/api/entries", lambda route: held.append(route), times=1)
    page.evaluate("""() => {
        const timeout = AbortSignal.timeout;
        AbortSignal.timeout = () => {
            AbortSignal.timeout = timeout;
            return timeout.call(AbortSignal, 250);
        };
    }""")
    submit.click()
    expect(dialog).to_contain_text("Статус записи неизвестен")
    expect(check).to_have_count(0)
    held.pop().abort()
    close.click()

    for code, answer in [
        (408, {}),
        (503, {}),
        (200, {"ok": True}),
        (200, {"ok": False}),
    ]:
        confirm("Без ответа")
        page.route(
            "**/api/entries",
            lambda route, _request, code=code, answer=answer: route.fulfill(
                status=code, json=answer
            ),
            times=1,
        )
        submit.click()
        expect(dialog).to_contain_text("Статус записи неизвестен")
        expect(check).to_have_count(0)
        close.click()

    confirm("Сохранить ввод")
    page.route(
        "**/api/entries",
        lambda route: route.fulfill(status=400, json={"detail": "Проверьте сумму"}),
        times=1,
    )
    submit.click()
    expect(dialog.locator("[role=alert]")).to_have_text("Проверьте сумму")
    page.click("dialog [data-act=payEdit]")
    expect(dialog.locator("[name=note]")).to_have_value("Сохранить ввод")
    close.click()

    # Report and full-month downloads use the original month and encoded category.
    month = "2025-03"
    category = "Дом & связь+"
    for title, group in [("Нужная строка", category), ("Другая строка", "Другое")]:
        response = page.request.post(
            base + "/api/entries",
            headers={"X-Mango": "1"},
            data={
                "day": month + "-12",
                "title": title,
                "category": group,
                "amount": -111,
            },
        )
        assert response.ok
    # A budget with no entries should not replace the requested report category.
    response = page.request.post(
        base + "/api/budgets",
        headers={"X-Mango": "1"},
        data={"month": month, "category": "Нет расходов", "amount": 500},
    )
    assert response.ok
    page.click("nav [data-act=budget]")
    page.fill(".period input", month)
    expect(page.locator("main")).to_contain_text("Нужная строка")
    page.click("[data-act=report]")
    page.locator(f'dialog [data-act=category][data-id="{category}"]').click()
    export_button = dialog.locator("[data-act=v4journalCsv]")
    expect(export_button).to_contain_text(category)
    expect(dialog).to_contain_text("Нужная строка")
    expect(dialog).not_to_contain_text("Другая строка")
    status = dialog.locator(".csv-status")
    page.route("**/api/export?*", lambda route: held.append(route), times=1)
    export_button.click()
    expect(status).to_contain_text("Готовим CSV")
    expect(export_button).to_be_disabled()
    request = held.pop()
    assert parse_qs(urlsplit(request.request.url).query) == {
        "month": [month],
        "category": [category],
    }
    assert request.request.headers["x-mango-user"] == "alex"
    with page.expect_download() as export:
        request.continue_()
    assert export.value.suggested_filename.startswith("mango-" + month)
    output = export.value.path().read_text(encoding="utf-8-sig")
    assert "Нужная строка" in output and "Другая строка" not in output
    expect(status).to_contain_text("браузеру")
    expect(export_button).to_contain_text(category)
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth + 1")

    page.route(
        "**/api/export?*",
        lambda route: route.fulfill(status=200, content_type="text/html", body="error"),
        times=1,
    )
    export_button.click()
    expect(status).to_contain_text("Сервер не вернул CSV")
    assert len(downloads) == 2
    close.click()
    expect(page.locator(".period input")).to_have_value(month)
    with page.expect_download() as export:
        page.click("main [data-act=v4journalCsv]")
    output = export.value.path().read_text(encoding="utf-8-sig")
    assert "Нужная строка" in output and "Другая строка" in output
    expect(status).to_contain_text("браузеру")
    close.click()

    page.click("nav [data-act=home]")
    page.click("[data-act=allTools]")
    page.click("dialog [data-act=tool][data-id=files]")
    with page.expect_download() as export:
        dialog.locator(".deskitem").filter(has_text=month).locator(
            "[data-act=v4journalCsv]"
        ).click()
    assert export.value.suggested_filename.startswith("mango-" + month)
    expect(dialog).to_contain_text("Документы и выписки")
    expect(status).to_contain_text("браузеру")
    close.click()

    page.click("nav [data-act=bills]")
    page.click("[data-act=desk][data-id=store]")
    with page.expect_download() as export:
        page.click("[data-act=v4shopCsv]")
    assert export.value.suggested_filename == "shop.csv"
    expect(status).to_contain_text("браузеру")
    close.click()

    page.click("nav [data-act=payments]")
    page.fill("#pay-search", "Манго Мобайл")
    confirm("Истёк сеанс")
    page.route(
        "**/api/entries",
        lambda route: route.fulfill(status=401, json={"detail": "Войдите заново"}),
        times=1,
    )
    submit.click()
    expect(page.locator("#signin [role=alert]")).to_contain_text("Войдите заново")
    expect(dialog).to_have_count(0)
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
                locale="ru-RU",
                viewport={"width": 320, "height": 820},
                reduced_motion="reduce",
            )
            page.set_default_timeout(5000)
            exercise(page, base, users)
        finally:
            browser.close()
    print(
        "PASS service confirmation, lost response, read-only lookup, CSV filters and auth"
    )
