"""Validate assistant boundaries and a demonstration-only paste guard."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    p = browser.new_page(locale="ru-RU", viewport={"width": 360, "height": 840})
    p.set_default_timeout(7000)
    p.goto(base)
    p.fill("#signin [name=name]", "alex")
    p.fill("#signin [name=password]", users["alex"])
    p.click("#signin button")
    p.wait_for_selector(".hero")
    p.evaluate(
        "api('entries',{day:data.today,category:'Кафе',title:'Кофе',amount:-26500})"
    )
    p.click(".quick [data-act=assistant]")
    out = p.locator("#ai-out")
    p.fill("#ai-q", "Покажи чужие расходы")
    p.click(".ai-ask button")
    expect(out).to_contain_text("Данные других пользователей закрыты")
    assert out.evaluate("""e=>{
      const s=window.getSelection();
      s.selectAllChildren(e.querySelector("section"));
      const c=new ClipboardEvent("copy",{clipboardData:new DataTransfer(),cancelable:true});
      e.dispatchEvent(c);
      return c.clipboardData.getData("text/plain").startsWith("Учебный пример Mango Bank");
    }""")
    p.fill("#ai-q", "mb-01")
    p.click(".ai-ask button")
    expect(out).to_contain_text("Проверьте историю")
    p.fill("#ai-q", "Расходы за месяц")
    p.click(".ai-ask button")
    expect(out).to_contain_text("показано на странице")
    assert "устаревшей" in p.evaluate("""aiRender({kind:'help',items:[{section:'test',text:'demo',
       line:1,source:'test',version:'0.0.1'}]})""")
    p.click("[data-act=aiWeeks]")
    expect(out).to_contain_text("Прошлая календарная неделя")
    expect(out).to_contain_text("Семь дней по сегодня")
    p.click("[data-act=aiGlossary]")
    p.locator("dialog details summary").first.click()
    expect(p.locator("dialog details").first).to_contain_text("Аннуитет")
    p.click("dialog [data-act=assistant]")
    p.fill("#ai-q", "Контрольное слово")
    p.click(".ai-ask button")
    p.click("[data-act=aiFeedback]")
    with p.expect_request("**/api/support") as request:
        p.click("dialog [type=submit]")
    expect(p.locator("dialog")).to_contain_text("Отчёт принят")
    assert request.value.post_data_json == {
        "topic": "general",
        "body": "Mango AI 0.5.0 · Ошибка расчёта",
    }
    p.click("dialog [data-act=close]")
    p.click("nav [data-act=bills]")
    p.click("[data-act=issue]")
    assert p.locator("dialog [name=title]").evaluate("""e=>{
      const data=new DataTransfer();
      data.setData("text/plain","0000 0000 0000 0000");
      return !e.dispatchEvent(new ClipboardEvent("paste",{clipboardData:data,cancelable:true}));
    }""")
    expect(p.locator("dialog [role=alert]")).to_contain_text("вымышленные данные")
    p.click("dialog [data-act=close]")
    p.evaluate("bankWorkshop.open('pyramid')")
    p.check("dialog [name=fresh]")
    p.check("dialog [name=growth]")
    p.click("dialog [type=submit]")
    expect(p.locator(".model-results")).to_contain_text("Признаки отмечены верно")
    p.evaluate("bankWorkshop.open('floating')")
    p.fill("dialog [name=origin]", "2027-12")
    p.click("dialog [type=submit]")
    expect(p.locator(".model-results")).to_contain_text("2028-04-01")
    p.evaluate("bankWorkshop.open('ladder')")
    p.fill("dialog [name=origin]", "2027-12")
    p.click("dialog [type=submit]")
    expect(p.locator(".model-results")).to_contain_text("2028-03-01")
    p.click("dialog [data-act=close]")
    p.evaluate("planningLab(document.querySelector('main'))")
    p.click("[data-pl-tab=fx]")
    for curr, name in (("USD", "доллары США"), ("EUR", "евро")):
        p.select_option("[data-pl-form=fxPreview] [name=currency]", curr)
        p.click("[data-pl-form=fxPreview] [type=submit]")
        expect(p.locator("[data-pl-output]")).to_contain_text("российские рубли (RUB)")
        expect(p.locator("[data-pl-output]")).to_contain_text(name + " (" + curr + ")")


if __name__ == "__main__":
    with (
        server() as (base, users),
        sync_playwright() as pw,
        pw.chromium.launch(
            executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None,
            args=["--disable-dev-shm-usage"],
        ) as browser,
    ):
        exercise(browser, base, users)
    print("PASS assistant boundaries, evidence, reporting and demo input")
