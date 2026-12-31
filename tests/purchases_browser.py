"""Owner-only reminders linked to real journal entries in an isolated local database."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(6000)
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    day = p.evaluate("data.today")
    p.evaluate(
        "api('entries',{day:data.today,title:'Принтер',category:'Дом',amount:-123450})"
    )
    p.click("nav [data-act=budget]")
    p.click("main [data-act=buyerEdit]")
    p.select_option("[name=place]", "Дача")
    p.fill("[name=uses]", "10")
    p.fill("[name=warranty]", day)
    p.fill("[name=remind]", day)
    p.click("dialog [type=submit]")
    expect(p.locator("dialog")).to_contain_text("Дача")
    expect(p.locator("dialog")).to_contain_text("123,45")
    expect(p.locator("dialog")).to_contain_text("Проверить гарантию")
    p.click("[data-act=buyerWish]")
    p.fill("dialog [name=title]", "Сканер")
    p.fill("dialog [name=amount]", "3900")
    p.click("dialog [type=submit]")
    expect(p.locator("dialog")).to_contain_text("Сканер")
    p.click("dialog [data-act=buyerRemove]")
    p.click("dialog [type=submit]")
    expect(p.locator("dialog")).to_contain_text("Покупки и гарантии")
    expect(p.locator("dialog")).not_to_contain_text("Сканер")
    p.click("dialog [data-act=close]")
    expect(p.locator("main [data-act=buyer]")).to_contain_text("напоминаний 1")
    print("PASS purchase reminders, usage counter, place grouping, deferred decisions")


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
