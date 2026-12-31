"""Replay the original finger position after a real preview, without authorising any payment."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    p = browser.new_page(has_touch=True, is_mobile=True, locale="ru-RU")
    p.set_default_timeout(6000)
    errors = []
    sent = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on(
        "request",
        lambda r: sent.append(r.url) if r.url == base + "/api/transfer" else None,
    )
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.click(".hero [data-act=send]")
    p.fill("#transfer [name=recipient]", "anna")
    p.fill("#transfer [name=amount]", "80000")
    submit = p.locator("#modal [type=submit]")
    for width, height in [
        (320, 640),
        (390, 844),
        (768, 1024),
        (1024, 600),
        (1366, 900),
        (740, 360),
    ]:
        p.set_viewport_size({"width": width, "height": height})
        for step in (False, True):
            detail = p.locator("#transfer-access")
            if not detail.evaluate("n=>n.open"):
                detail.locator("summary").click()
            p.locator("#stepby").set_checked(step)
            if step:
                p.click("#transfer .primary")
                expect(p.locator("#dialog-title")).to_contain_text("Получатель")
                submit.tap()
                expect(p.locator("#dialog-title")).to_contain_text("Сумма")
            button = submit if step else p.locator("#transfer .primary")
            button.scroll_into_view_if_needed()
            b = button.bounding_box()
            x = round(b["x"] + b["width"] / 2)
            y = round(b["y"] + b["height"] / 2)
            p.touchscreen.tap(x, y)
            expect(p.locator("#dialog-title")).to_have_text("Подтвердите перевод")
            expect(submit).to_be_disabled()
            expect(submit).to_be_enabled()
            after = submit.bounding_box()
            assert (
                after["y"] >= b["y"] + b["height"]
                or after["y"] + after["height"] <= b["y"]
            ), (width, height, step, b, after)
            p.touchscreen.tap(x, y)
            assert not sent, (width, height, step)
            p.keyboard.press("Escape")
            expect(p.locator("#modal")).not_to_be_visible()
    assert not errors and not sent, (errors, sent)
    p.close()


if __name__ == "__main__":
    with (
        server() as (base, users),
        sync_playwright() as w,
        w.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium")
        ) as browser,
    ):
        exercise(browser, base, users)
    print(
        "PASS repeated tap at original coordinates, 12 warning flows, no debit request"
    )
