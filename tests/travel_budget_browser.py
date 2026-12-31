"""Mango Travel files are treated as local, untrusted estimates."""

import json
import os
from datetime import date, timedelta

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(8000)
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    p.click("nav [data-act=budget]")
    submit = "dialog [type=submit]"
    result = p.locator("#travel-result")
    alert = p.locator("dialog [role=alert]")
    day = date.fromisoformat(p.evaluate("data.today")) + timedelta(days=15)
    calls = []
    p.on("request", lambda r: calls.append(r.url) if r.method == "POST" else None)

    def transfer(kind, **values):
        p.click("[data-act=tripBudget]")
        blob = {"format": "MangoTravel/1", "kind": kind, **values}
        p.set_input_files(
            "dialog [type=file]",
            {
                "name": "travel.json",
                "mimeType": "application/json",
                "buffer": json.dumps(blob).encode(),
            },
        )
        p.click(submit)

    def close():
        p.click("dialog [data-act=close]")

    transfer("budget", RUB=1200, secret="unexpected")
    expect(alert).to_contain_text("без дополнительных полей")
    close()
    transfer("budget", RUB=1200, EUR=10, fee=50, start=day.isoformat())
    p.fill("[name=rateEUR]", "90,50")
    p.fill("[name=actualEUR]", "1000")
    p.fill("[name=actualfee]", "0")
    p.click(submit)
    expect(result).to_contain_text("Местные сборы")
    expect(result).to_contain_text("перерасход 45")
    expect(result).to_contain_text("взносов 3")
    assert "2155" in "".join(result.inner_text().split())
    p.click("#travel-result summary")
    assert p.locator("dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    p.fill("[name=rateEUR]", "0")
    expect(result).to_be_empty()
    p.click(submit)
    expect(alert).not_to_be_empty()
    close()
    transfer("business", company=10000, services={"hotel": 9000, "transport": 1000})
    expect(p.locator("dialog")).to_contain_text("Гостиница")
    p.fill("[name=advance]", "9900")
    p.fill("[name=actual]", "10700")
    p.click(submit)
    expect(result).to_contain_text("Сверх согласованного")
    expect(result).to_contain_text("700")
    expect(result).to_contain_text("Компенсация сотруднику")
    close()
    transfer("refund", doc=77, refund=500)
    p.fill("[name=doc]", "76")
    p.fill("[name=actual]", "200")
    p.click(submit)
    expect(alert).to_contain_text("не совпадает")
    p.fill("[name=doc]", "77")
    p.click(submit)
    expect(result).to_contain_text("Осталось получить")
    expect(result).to_contain_text("300")
    close()
    transfer("refund", doc=3, refund=800, parts=[{"id": 1, "doc": 3, "amount": 300}])
    expect(p.locator("dialog")).to_contain_text("Осталось получить")
    expect(p.locator("dialog")).to_contain_text("500")
    assert not errors and not calls, (errors, calls)
    print(
        "PASS local file, savings plan, exchange, expenses, reconciliation and privacy"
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
            browser.new_page(viewport={"width": 320, "height": 760}, locale="ru-RU"),
            base,
            users,
        )
