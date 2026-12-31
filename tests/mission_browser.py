"""Single-user local travel expense simulations with synthetic amounts."""

import os
from datetime import date, timedelta

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(6000)
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    p.click("nav [data-act=budget]")
    p.click("main [data-act=mission]")
    day = date.fromisoformat(p.evaluate("data.today"))
    report = p.locator("dialog")
    submit = "dialog [type=submit]"
    p.click(submit)
    expect(report).to_contain_text("8 000")
    p.click("[data-act=missionCalendar]")
    p.check(f'dialog [name="{day + timedelta(days=1)}"]')
    p.fill("[name=distance]", "70+15+43")
    expect(p.locator("#km-value")).to_contain_text("128 км · 896")
    p.click(submit)
    expect(report).to_contain_text("6 000")
    p.click("[data-act=missionExtend]")
    p.fill("[name=day]", (day + timedelta(days=6)).isoformat())
    p.click(submit)
    expect(report).to_contain_text("новый итог 10 000")
    p.click(submit)
    p.click("[data-act=missionAdd]")
    p.select_option("[name=head]", "event")
    p.select_option("[name=type]", "claim")
    p.fill("[name=b]", "600")
    p.click(submit)
    expect(report).to_contain_text("Сумма долей")
    p.fill("[name=a]", "400")
    p.click(submit)
    expect(report).to_contain_text("Личные средства")
    p.click("[data-act=missionClose]")
    expect(report).to_contain_text("без подтверждения")
    p.click("[data-act=missionProof]")
    p.fill("[name=reason]", "Утерян в пути")
    p.click(submit)
    p.click("[data-act=missionPaid]")
    expect(report).to_contain_text("возмещение отмечено")
    p.click("[data-act=missionAdd]")
    p.select_option("[name=person]", "1")
    p.select_option("[name=type]", "reserved")
    p.click(submit)
    expect(report).to_contain_text("58 000")
    p.click("[data-act=missionClose]")
    p.click(submit)
    p.click("[data-act=missionReceive]")
    expect(report).to_contain_text("После закрытия")
    expect(p.locator("[data-act=missionAdd]")).to_have_count(0)
    assert not errors, errors
    print("PASS group expenses, calendar, approvals, personal claims and late receipts")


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
            browser.new_page(viewport={"width": 320, "height": 850}, locale="ru-RU"),
            base,
            users,
        )
