"""Offline three-seat classroom including timer, resume, playback and anonymous projection."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(6500)
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    submit = "dialog [type=submit]"
    dialog = p.locator("dialog")

    def menu():
        p.click("nav [data-act=budget]")
        p.click("main [data-act=lesson]")

    def action(s):
        p.locator("dialog [data-act=lesson" + s + "]").first.click()

    def answer(n):
        p.fill("dialog [name=answer]", str(n))
        p.click(submit)

    menu()
    p.fill("[name=sample]", "none")
    p.click(submit)
    expect(dialog).to_contain_text("не найден")
    p.fill("[name=sample]", "check")
    p.select_option("[name=no]", "tax")
    p.click(submit)
    action("Pause")
    expect(dialog).to_contain_text("Общая пауза")
    expect(p.locator("[data-act=lessonSolve]")).to_have_count(0)
    action("Pause")
    action("Solve")
    expect(dialog).to_contain_text("Покупатель")
    answer(199)
    expect(dialog).to_contain_text("Кассир")
    p.reload()
    menu()
    action("Solve")
    expect(dialog).to_contain_text("Кассир")
    answer(90)
    expect(dialog).to_contain_text("Проверяющий")
    answer(1890)
    p.click(submit)
    expect(p.locator("[data-act=lessonOpen]")).to_have_count(0)
    p.click("dialog details summary")
    action("Snapshot")
    action("Solve")
    expect(dialog).to_contain_text("3000")
    answer(300)
    action("Reset")
    expect(dialog).to_contain_text("шаг 1")
    action("")
    p.click("dialog details summary")
    action("Restore")
    p.click(submit)
    with p.expect_popup() as opened:
        action("Screen")
    remote = opened.value
    for n in (300, 400):
        action("Solve")
        for v in (n, n * 9 // 20, n * 9 + n * 9 // 20):
            answer(v)
        p.select_option("[name=sure]", "yes")
        p.click(submit)
    action("Open")
    action("Review")
    expect(dialog).to_contain_text("Первая ошибка")
    p.fill("[name=memo]", "Обсудить скидку")
    p.click(submit)
    expect(remote.locator("body")).to_contain_text("Обсудить скидку")
    expect(remote.locator("body")).not_to_contain_text("alex")
    expect(remote.locator("button")).to_have_count(0)
    assert remote.evaluate("window.opener===null")
    p.get_by_role("button", name="Следующее решение").click()
    p.get_by_role("button", name="Следующее решение").click()
    action("Follow")
    expect(dialog).to_contain_text("Сверить комиссию")
    answer(225)
    expect(dialog).to_contain_text("Верно.")
    assert not errors, errors
    print(
        "PASS three-seat training, timer, role rotation, reset, restore, review and projector"
    )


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
            browser.new_page(viewport={"width": 360, "height": 850}, locale="ru-RU"),
            base,
            users,
        )
