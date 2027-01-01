"""Local Chromium. Only synthetic transfers between disposable accounts."""

import os
import re

from payments_browser import expect, server, sync_playwright


def signin(p, name):
    p.goto(url)
    p.fill("#signin [name=name]", name)
    p.fill("#signin [name=password]", creds[name])
    p.click("#signin button")
    p.wait_for_selector(".hero")


with server() as (url, creds), sync_playwright() as w:
    browser = w.chromium.launch(
        executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium") or None
    )
    ctx = browser.new_context(locale="ru-RU", reduced_motion="reduce")
    p = ctx.new_page()
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.set_default_timeout(7500)
    signin(p, "alex")
    assert p.evaluate("""()=>{
      const row={day:"2026-03-31",transfer_at:Date.parse("2026-03-31T21:05:00Z")/1000,amount:-145,category:"Еда"};
      const a=hourlyDebits([row,{...row,transfer_at:null}],"Еда","Europe/Moscow");
      const b=hourlyDebits([row],"Еда","UTC");
      const entries=[1,2,3,4].map(id=>({...row,id}));
      const moved=journalRecalculation(entries,entries.map(x=>x.id===3?{...x,category:"Кафе"}:x));
      const changed=journalRecalculation(entries,entries.map(x=>x.id===3?{...x,amount:-300}:x));
      return a.hours[0]===145&&a.unknown===1&&b.hours[21]===145&&
        moved.categories.reduce((s,[k,u,v])=>s+u-v,0)===0&&moved.categories.length===2&&
        !moved.changed.length&&changed.changed.map(x=>x[0]).join()==="3,4";
    }""")
    p.click(".hero [data-act=send]")
    p.fill("#transfer [name=recipient]", "anna")
    p.fill("#transfer [name=amount]", "53,79")
    p.click("#transfer .primary")
    p.click("dialog [type=submit]")
    tx = p.locator(".transfer-done [data-act=guardReceipt]").get_attribute("data-id")
    p.click(".transfer-done [data-act=guardReceipt]")
    p.evaluate(
        """()=>{window.copies=[];window.print=()=>{document.body.dataset.testPrint=copies.push(document.getElementById("bank-paper").outerHTML)}}"""
    )
    for i, action in enumerate(("receiptRoll", "receiptPractice"), 1):
        p.click(f"dialog [data-act={action}]")
        expect(p.locator("body")).to_have_attribute("data-test-print", str(i))
        assert (
            tx in p.evaluate("copies.at(-1)") and not p.locator("#bank-paper").count()
        )
    assert "Сверка вручную" in p.evaluate("copies[1]")
    p.click("dialog [data-act=close]")
    p.click("[data-act=history]")
    p.click("#period-view summary")
    week = p.locator("#period-view [data-week]").first
    week.click()
    expect(week).to_have_attribute("aria-pressed", "true")
    assert (
        p.evaluate("document.querySelector('#period-view p').getAnimations().length")
        == 0
    )
    p.click("#receipt-list summary")
    p.check(f'[data-pack][value="{tx}"]')
    p.click("[data-act=receiptPack]")
    expect(p.locator("body")).to_have_attribute("data-test-print", "3")
    assert (
        "Стр. 2" in p.evaluate("copies[2]") and p.evaluate("copies[2]").count(tx) == 2
    )
    p.click("dialog [data-act=close]")
    for i, pages in ((0, 1), (2, 2)):
        p.evaluate("i=>document.body.insertAdjacentHTML('beforeend',copies[i])", i)
        p.emulate_media(media="print")
        if i == 0:
            assert p.locator("#bank-paper strong").evaluate(
                "n=>n.scrollWidth<=n.clientWidth"
            )
        pdf = p.pdf(prefer_css_page_size=True)
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == pages
        p.emulate_media(media="screen")
        p.evaluate("document.querySelector('#bank-paper').remove()")
    home_button = p.locator(f'.recent [data-act=guardReceipt][data-id="{tx}"]')
    home_button.click()
    p.click("dialog [data-act=close]")
    expect(home_button).to_be_focused()
    expect(home_button).to_be_in_viewport()
    p.evaluate("historyDialog(true)")
    p.click(f'#history-results [data-act=guardReceipt][data-id="{tx}"]')
    p.wait_for_selector("[data-act=receiptRoll]")
    other = ctx.new_page()
    other.goto(url)
    other.click("[data-act=logout]")
    expect(p.locator("[data-act=receiptRoll]")).to_have_count(0)
    assert not errors, errors
    browser.close()
    print(
        "PASS receipt tape, indexed print, exercise, session invalidation, UTC midnight, category totals, balances and reduced motion"
    )
