"""Two mobile sessions, disposable support tickets, local network only."""

import os
from datetime import datetime, timedelta

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    errors = []

    def session(username):
        page = browser.new_page(viewport={"width": 360, "height": 820}, locale="ru-RU")
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base)
        page.fill("#signin [name=name]", username)
        page.fill("#signin [name=password]", users[username])
        page.click("#signin button")
        page.wait_for_selector(".hero")
        return page

    def post(page, url, **data):
        response = page.request.post(
            base + "/api/" + url, data=data, headers={"X-Mango": "1"}
        )
        assert response.ok, (url, response.status)
        return response.json()

    agent, user = session("anna"), session("max")
    ticket = post(user, "support", topic="payment", body="Интернет не работает")["id"]
    post(agent, f"support/{ticket}/route", agent="anna", topic="payment", revision=0)

    def safety(page):
        page.locator(".hub-nav [data-act=safety]").first.click()
        expect(page.locator("#safe-calls")).to_be_visible()

    safety(agent)
    agent.select_option("#safe-calls [name=reason]", "support")
    agent.click("#safe-calls [data-operation=calls] button")
    expect(agent.locator("#safe-calls")).to_contain_text("Завершить звонок")
    safety(user)
    user.click("#safe-calls [data-operation=calls] button")
    expect(user.locator("#safe-calls")).to_contain_text("Клиент отметил звонок")
    agent.click("#safe-calls [data-act=thread]")
    agent.click("dialog [data-act=line-visit]")
    future = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    agent.fill("dialog [name=street]", "Лен")
    agent.fill("dialog [name=time]", future)
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog")).to_contain_text("Перенести визит")
    user.click("#safe-visits [data-act=safety]")
    user.click("#safe-visits [data-act=thread]")
    expect(user.locator("dialog")).to_contain_text("Лен•••")
    user.click('dialog [data-act=line-check][data-id$="/confirm"]')
    expect(user.locator("dialog")).to_contain_text("Клиент сверил наряд")
    agent.click("dialog [data-act=line-outage]")
    agent.fill("dialog [name=node]", "A-33")
    agent.fill("dialog [name=time]", future)
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog .line-guide")).to_contain_text("Авария на узле")
    src = agent.locator("dialog .line-guide").get_attribute("href")
    assert "редакция 1" in agent.request.get(base + src).text()
    # A late draft must not erase work typed during the source check.
    held = []
    url = base + f"/api/support/{ticket}"
    agent.route(url, lambda route: held.append(route), times=1)
    with agent.expect_request(url):
        agent.click("dialog [data-act=draft]")
    manual = "Уточняю причину сбоя"
    agent.fill("dialog textarea", manual)
    with agent.expect_event("requestfinished", predicate=lambda req: req.url == url):
        held[0].continue_()
    expect(agent.locator("dialog [data-act=draft]")).to_be_enabled()
    expect(agent.locator("dialog textarea")).to_have_value(manual)
    agent.fill("dialog textarea", "")
    agent.click("dialog [data-act=draft]")
    expect(agent.locator("dialog textarea")).to_have_value(
        "На узле зарегистрирована авария. Прогноз может измениться. Сохраним ваше обращение до проверки связи."
    )
    agent.fill("dialog textarea", "")
    assert agent.locator("dialog textarea").get_attribute("data-guide") is None
    agent.click("dialog [data-act=line-restore]")
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog")).to_contain_text("Обращение осталось открытым")
    user.click("dialog .line-report [data-act=thread]")
    expect(user.locator("dialog")).to_contain_text("Обращение осталось открытым")
    assert "Прогноз может измениться" not in user.locator("dialog").inner_text()
    agent.click("dialog [data-act=draft]")
    expect(agent.locator("dialog textarea")).not_to_have_value("")
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog textarea")).to_have_value("")
    user.fill("dialog textarea", "Мой вопрос по визиту")
    agent.click('dialog [data-act=line-check][data-id$="/revoke"]')
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog")).to_contain_text("Наряд отозван")
    expect(user.locator("dialog")).to_contain_text(
        "наряд больше не действует", timeout=12000
    )
    expect(user.locator("dialog textarea")).to_have_value("Мой вопрос по визиту")
    user.click("dialog .line-report [data-act=thread]")
    expect(user.locator("dialog")).to_contain_text("Наряд отозван")
    expect(user.locator("dialog textarea")).to_have_value("Мой вопрос по визиту")
    agent.click("dialog [data-act=line-outage]")
    agent.fill("dialog [name=node]", "A-33")
    agent.fill("dialog [name=time]", future)
    agent.click("dialog button[type=submit]")
    expect(agent.locator("dialog .line-guide")).to_contain_text("Авария на узле")
    for page in (agent, user):
        page.set_viewport_size({"width": 320, "height": 750})
        assert page.locator("dialog").evaluate(
            "el => el.scrollWidth <= el.clientWidth + 1"
        )
    # Resume a delayed thread response after navigation. No stale modal should open.
    agent.click("dialog [data-act=close]")
    # A badge refresh can already have restored the form on the old page.
    # Wait for navigation to replace the hub before choosing a reason.
    old_hub = agent.locator("#bank-hub").element_handle()
    agent.locator(".hub-nav [data-act=safety]").first.click()
    agent.wait_for_function("hub => !hub.isConnected", arg=old_hub)
    # Revoking the visit ends its safety call. Start a new call for this ticket.
    form = agent.locator("#safe-calls form:has([name=reason])")
    form.locator("[name=ticket]").select_option(str(ticket))
    form.locator("[name=reason]").select_option("support")
    with agent.expect_response("**/api/safety/calls*") as started:
        form.locator("button[type=submit]").click()
    assert started.value.ok
    assert started.value.request.post_data_json["reason"] == "support"
    action = agent.locator(f'#safe-calls [data-act=thread][data-id="{ticket}"]')
    expect(action).to_be_visible()
    held = []
    url = base + f"/api/support/{ticket}"
    agent.route(url, lambda route: held.append(route))
    with agent.expect_request(url):
        action.click()
    agent.locator(".hub-nav [data-act=serviceHub]").first.click()
    expect(agent.locator("#service-body")).to_be_visible()
    with agent.expect_event("requestfinished", predicate=lambda req: req.url == url):
        held[0].continue_()
    expect(agent.locator("#safe-calls [data-act=thread]")).to_have_count(0)
    agent.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    assert not agent.locator("dialog").is_visible()
    user.close()
    agent.close()
    assert not errors, errors


if __name__ == "__main__":
    with server("practice") as (base, users), sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
        )
        try:
            exercise(browser, base, users)
        finally:
            browser.close()
    print("PASS service call, visit, incident, draft, two mobile sessions")
