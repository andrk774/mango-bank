import os

from payments_browser import expect, server, sync_playwright

with (
    server() as (url, users),
    sync_playwright() as w,
    w.chromium.launch(
        executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium")
    ) as b,
):
    errors = []
    a, c = [b.new_page(viewport={"width": 360, "height": 870}) for _ in range(2)]
    for p, user in [(a, "alex"), (c, "anna")]:
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(5000)
        p.goto(url)
        p.fill("#signin [name=name]", user)
        p.fill("#signin [name=password]", users[user])
        p.click("#signin button")
        p.click("nav [data-act=budget]")

    def act(page, action):
        page.locator("[data-act=study" + action + "]").first.click()

    submit = "dialog [type=submit]"
    act(a, "Index")
    act(a, "New")
    a.fill("[name=title]", "Бюджет")
    a.fill("[name=names]", "anna")
    a.click(submit)
    expect(a.locator("dialog")).to_contain_text("ожидает")
    act(c, "Index")
    act(c, "Show")
    c.click(submit)
    expect(c.locator("[name=answer0]")).to_be_visible()
    for field in c.locator("dialog [type=number]").all():
        field.fill("0")
    c.click(submit)
    expect(c.locator("dialog")).to_contain_text("Ответы приняты")
    act(a, "Show")
    act(a, "Publish")
    expect(a.locator("dialog")).to_contain_text("Разбор опубликован")
    act(c, "Show")
    expect(c.locator("[data-act=studyPractice]").first).to_be_visible()
    assert not errors, errors
    print("PASS authenticated lesson for two accounts")
