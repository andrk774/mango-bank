"""Synthetic QR frames, Compare requests and posted classroom transfers."""

import os
import shutil

from payments_browser import expect, server, sync_playwright


def test_qr(page):
    result = page.evaluate("""async ()=>{
      const {decode}=await import("/static/vendor/qr-codec.js");
      const source=document.createElement("canvas");
      await renderPaymentQr(source,{to:"anna",amount:"11"});
      const canvas=document.createElement("canvas");canvas.width=600;canvas.height=600;
      const ctx=canvas.getContext("2d");
      ctx.fillStyle="white";ctx.fillRect(0,0,600,600);
      ctx.setTransform(1,0.25,-0.3,1,160,50);ctx.drawImage(source,0,0,300,300);
      const frame=ctx.getImageData(0,0,600,600);
      const text=decode(qrRectify(frame,[[160,50],[460,125],[370,425],[70,350]]));
      ctx.resetTransform();ctx.fillRect(0,0,600,600);ctx.drawImage(source,260,260,80,80);
      ctx.fillStyle="black";ctx.fillRect(0,0,600,30);ctx.fillStyle="white";
      const hint=qrHint(ctx.getImageData(0,0,600,600));
      ctx.fillRect(0,0,600,600);ctx.drawImage(source,0,250,100,100);
      const left=qrHint(ctx.getImageData(0,0,600,600));
      const bad=new Uint8Array([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,39,16,0,0,39,16]);
      let refused=false;
      try{qrDimensions(bad.buffer)}catch(err){refused=err.message.includes("24 мегапикселей")}
      return {text,hint,left,refused};
    }""")
    assert result["text"] == "mango:transfer?to=anna&amount=11"
    assert (
        "Приблизьте" in result["hint"]
        and "слева" in result["left"]
        and result["refused"]
    )
    page.evaluate("()=>payRequest()")
    page.click("dialog button[type=submit]")
    page.fill(".pay-code [type=number]", "12")
    expect(page.locator(".pay-code small")).to_contain_text("Увеличьте")
    page.keyboard.press("Escape")


def test_camera(page):
    page.evaluate("""() => {
      navigator.mediaDevices.getUserMedia=async()=>{
        const canvas=document.createElement('canvas');
        const track=canvas.captureStream(5).getVideoTracks()[0];
        window.testTrack=track;
        track.getCapabilities=()=>({torch:window.supported});
        track.applyConstraints=async value=>{window.torch=value.advanced[0].torch;};
        return new MediaStream([track]);
      };
      openPaymentQr(payDraft);
    }""")
    camera = page.locator(".pay-qr > button.primary")
    light = page.locator(".qr-light")
    camera.click()
    page.wait_for_function("window.testTrack?.readyState==='live'")
    expect(light).to_be_hidden()
    page.evaluate("testTrack.dispatchEvent(new Event('ended'))")
    expect(page.locator(".pay-qr video")).to_be_hidden()
    page.evaluate("window.supported=true")
    camera.click()
    light.click()
    assert page.evaluate("window.torch")
    page.evaluate("document.documentElement.style.zoom='200%'")
    expect(camera).to_be_in_viewport()
    rect = camera.bounding_box()
    assert rect
    x = rect["x"] + rect["width"] / 2
    y = rect["y"] + rect["height"] / 2
    assert camera.evaluate(
        "(button,p)=>document.elementFromPoint(p.x,p.y)===button", {"x": x, "y": y}
    ), rect
    page.mouse.click(x, y)
    page.wait_for_function("window.testTrack.readyState==='ended'")
    expect(page.locator(".pay-qr video")).to_be_hidden()
    page.evaluate("document.documentElement.style.zoom=''")
    page.evaluate("delete navigator.mediaDevices.getUserMedia")
    page.keyboard.press("Escape")


def test_matrix(page):
    outcome = page.evaluate("""async()=>{
      const mount=document.createElement('section');
      document.body.append(mount);
      const row={id:"example",version:"1",request:{kind:"loan"},offers:[
        {title:"Первый",provider:"a",without:10000,rate_bps:500,extra:0},
        {title:"Второй",provider:"b",without:10000,rate_bps:500,extra:1200},
        {title:"Третий",provider:"c",without:11100,rate_bps:500,extra:200}
      ]};
      const table=document.createElement("div");table.className="mc-matrix";mount.append(table);
      compareInsights.matrix(table,row,false);
      const click=s=>table.querySelector(s).click();
      click("[data-blind]");click('[data-rank="1"]');click("[data-blind]");
      const pref=table.querySelector("p").innerText;
      const note=table.querySelector("[data-note]");note.value="Сомнение";note.dispatchEvent(new Event("input"));
      click("[data-distinct]");click('[data-pin="1"]');
      const pin=table.querySelector("thead th:nth-child(2)");
      const pinned=getComputedStyle(pin).position==="sticky" && pin.innerText==="Второй";
      const saved=table.querySelector('[data-note="1"]').value;
      const values=table.innerText;
      let resolve;
      const pending=new Promise(r=>resolve=r);
      const original=window.api;
      const payments=Array.from({length:60},(_,i)=>({month:i+1,principal:1000,interest:60-i,payment:1060-i,balance:59000-i*1000}));
      const terms={payments,principal:60000,interest:1830,premium:3000,without:61830,with_extra:64830};
      const node=document.createElement("div");mount.append(node);
      try{
        window.api=()=>pending;
        const first=compareInsights.explain(node,row,"a");
        window.api=async()=>({b:terms});
        await compareInsights.explain(node,row,"b");
        resolve({a:terms});await first;
        const select=node.querySelector("[data-month]");
        select.value="60";select.dispatchEvent(new Event("change"));
        const final=node.querySelector("h3").innerText;
        const ratio=node.querySelector("[data-ratio]").innerText;
        return {final,ratio,pinned,pref,saved,values,peak:node.innerText.includes("40,6")};
      }finally{window.api=original;mount.remove();}
    }""")
    assert (
        outcome["pinned"]
        and "Второй" in outcome["pref"]
        and outcome["saved"] == "Сомнение"
    ), outcome
    assert (
        outcome["values"].count("лучший итог") == 2 and "11 ₽" in outcome["values"]
    ), outcome
    assert "Страховка" in outcome["values"] and "Ставка" not in outcome["values"]
    assert (
        "Второй" in outcome["final"]
        and "Месяц 60" in outcome["ratio"]
        and outcome["peak"]
    ), outcome


def test_transfers(page, browser, url, users):
    draft = """async ()=>{
      const args={recipient:"anna",amount:701,key:key()};
      const preview=await api("transfer/preview",args);
      args.expected=preview.expected;
      dialog("Пробный перевод","","Проверить");
      await transferUI.submit(args,"Анна");
    }"""

    def change_response(route):
        response = route.fetch()
        assert response.ok
        route.fulfill(
            json={**response.json(), "key": "00000000-0000-0000-0000-000000000000"}
        )

    page.route("**/api/transfer", change_response, times=1)
    page.evaluate(draft)
    expect(page.locator(".tr-scene")).to_have_attribute("data-result", "unknown")
    expect(page.locator("[data-act=trRepeat]")).to_have_count(0)
    page.locator(".tr-haptic").click()
    page.get_by_text("Сверить попытку").click()
    expect(page.locator(".tr-scene")).to_have_attribute("data-result", "success")
    expect(page.locator(".tr-haptic")).to_have_attribute("aria-pressed", "false")
    page.evaluate("()=>window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    expect(page.locator(".tr-scene")).to_have_count(0)
    helper = browser.new_page()
    login(helper, url, users, "max")
    page.evaluate("api('guardian',{helper:'max'})")
    helper.evaluate("api('helper/alex',{action:'accept'})")
    # Same parties and amount, different attempt. Queue order cannot identify a transfer.
    other = page.evaluate("""async () => {
      const args = {recipient: "anna", amount: 702, key: key()};
      args.expected = (await api("transfer/preview", args)).expected;
      return (await api("transfer", args)).pending;
    }""")
    with page.expect_response(url + "/api/transfer") as transfer_response:
        page.evaluate(draft.replace("701", "702"))
    pending = transfer_response.value.json()["pending"]
    assert other and pending and pending != other
    expect(page.locator(".tr-scene")).to_have_attribute("data-result", "pending")
    incoming = helper.evaluate("async () => (await api('guardian')).incoming")
    assert {request["id"] for request in incoming} == {other, pending}
    helper.evaluate("id => api('guardian/' + id, {decision:'allow'})", pending)
    remaining = helper.evaluate("async () => (await api('guardian')).incoming")
    assert [request["id"] for request in remaining] == [other]
    expect(page.locator(".tr-scene")).to_have_attribute(
        "data-result", "success", timeout=15000
    )
    expect(page.locator(".tr-scene .pay-check")).to_have_count(1)


def login(page, url, users, name):
    page.goto(url)
    page.fill("#signin [name=name]", name)
    page.fill("#signin [name=password]", users[name])
    page.click("#signin button")
    page.wait_for_selector(".hero")


with server() as (base, users), sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.getenv("BANK_CHROMIUM", shutil.which("chromium")) or None
    )
    page = browser.new_page(viewport={"width": 390, "height": 800})
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    login(page, base, users, "alex")
    test_qr(page)
    test_camera(page)
    test_matrix(page)
    test_transfers(page, browser, base, users)
    assert not errors, errors
    browser.close()
