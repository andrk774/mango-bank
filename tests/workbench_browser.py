"""Check every calculator on narrow screens and exercise changes to a single input."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(p, base, users):
    p.set_default_timeout(14000)
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    p.click("nav [data-act=budget]")
    p.click("main [data-act=calcOpen]")
    roots = p.locator("dialog [data-act=calcGroup]")
    seen = set()
    for i in range(roots.count()):
        roots.nth(i).click()
        choices = p.locator("dialog [data-act=calcOpen]")
        for j in range(1, choices.count()):
            option = choices.nth(j)
            name = option.get_attribute("data-id")
            assert name not in seen
            seen.add(name)
            option.click()
            p.click("dialog [type=submit]")
            expect(p.locator("dialog .model-row").first).to_be_visible()
            assert p.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth+1"), (
                name
            )
            p.fill("dialog [name=v0]", "-5")
            expect(p.locator("dialog .model-row")).to_have_count(0)
            p.click("dialog [type=submit]")
            expect(p.locator("dialog [role=alert]")).not_to_be_empty()
            p.click("dialog [data-act=calcGroup]")
        choices.first.click()
    assert len(seen) == p.evaluate("bankWorkshop.items.size")
    assert not errors, errors
    print(
        "PASS",
        len(seen),
        "calculator forms at 320px, invalid inputs, stale results cleared",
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
