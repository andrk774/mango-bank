"""Mango Compare, isolated profiles and local examples in a real browser."""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def exercise(browser, url, password):
    page = browser.new_page(viewport={"width": 1280, "height": 1000}, locale="ru-RU")
    page.set_default_timeout(5500)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.fill("#signin input[name=name]", "alex")
    page.fill("#signin input[name=password]", password)
    page.click("#signin button")
    entry = page.locator(".quick [data-act=compare]")
    entry.click()

    def click(name, ref=""):
        sel = f'[data-mc="{name}"]'
        if ref:
            sel += f'[data-ref="{ref}"]'
        page.locator(sel).first.click()

    def fit(width):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width

    def shot(label):
        if os.environ.get("BANK_SHOTS"):
            folder = Path(os.environ["BANK_SHOTS"])
            folder.mkdir(parents=True, exist_ok=True)
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(500)
            page.screenshot(path=folder / f"bank-{label}.png", full_page=True)

    page.locator("#mc-form .primary").click()
    expect(page.locator(".mc-offer")).to_have_count(3)
    for w in (1280, 1024, 800, 768, 390, 320):
        fit(w)
        if w in (1280, 390):
            shot(str(w))
    click("explain", "lima")
    expect(page.locator("#mc-explain tbody tr")).to_have_count(12)
    expect(
        page.locator("#mc-explain tbody tr").last.locator("td").last
    ).to_contain_text("0 ₽")
    fit(320)
    click("hide")
    click("select", "lima")
    page.fill("#mc-form [name=amount]", "300001")
    expect(page.locator("#mc-review")).to_have_count(0)
    click("tab", "catalog")
    click("answer", "lima")
    expect(page.locator("#mc-results [role=status]")).to_contain_text("Верно")
    click("select", "lima")
    agree = page.locator("#mc-agree")
    before = agree.locator("output").inner_text()
    agree.locator("[name=consent]").check()
    agree.locator("[name=extra]").check()
    expect(agree.locator("[name=consent]")).not_to_be_checked()
    assert before != agree.locator("output").inner_text()
    agree.locator("[name=consent]").check()
    agree.locator(".primary").click()
    expect(page.locator(".mc-done")).to_contain_text("со страховкой")
    for k in ("deposit", "business"):
        click("mode", k)
        page.locator("#mc-form .primary").click()
        expect(page.locator(".mc-offer")).to_have_count(3)
        fit(320)
        if k == "deposit":
            click("explain", "lima")
            page.fill("#mci-scenario [name=renewal]", "12,34")
            page.click("#mci-scenario button")
            expect(page.locator(".mci-output")).to_contain_text("После продления")
            page.fill("#mci-scenario [name=early]", "1")
            expect(page.locator(".mci-output")).to_be_empty()
            fit(320)
            click("hide")
        else:
            click("explain")
            expect(page.locator("#mc-explain table")).to_have_count(2)
            fit(320)
            click("ask-decline")
            click("cancel")
            expect(page.locator("[data-mc=select]")).to_have_count(3)
            click("ask-decline")
            click("decline")
            expect(page.locator("[data-mc=select]")).to_have_count(0)
            expect(page.locator("#mc-results")).to_contain_text("Вы отказались")
    click("tab", "history")
    expect(page.locator(".mc-history")).to_have_count(3)
    click("open")
    click("tab", "prefs")
    page.select_option("#mc-prefs select", "home")
    policy = page.locator("#mc-prefs input[type=date]")
    policy.fill(policy.get_attribute("min"))
    page.click("#mc-prefs .primary")
    expect(page.locator("#toast")).to_have_text("Настройки сохранены")
    click("tab", "metrics")
    expect(page.locator("#mc-content")).to_contain_text("Верных 1")
    expect(page.locator(".mci-score")).to_have_text("100%")
    expect(page.locator(".mci-ab")).to_contain_text("Показов1")
    if os.environ.get("BANK_SHOTS"):
        expect(page.locator("#toast")).not_to_be_visible()
    for width in (320, 390, 768, 1024, 1280):
        fit(width)
        if width in (390, 1280):
            shot("insights-" + str(width))
    page.click("nav [data-act=home]")
    expect(page.locator(".mc-reminder")).to_contain_text("Проверьте полис")
    page.locator(".mc-reminder button").click()
    page.select_option("#mc-prefs select", "off")
    page.click("#mc-prefs .primary")
    expect(page.locator("#toast")).to_have_text("Настройки сохранены")
    page.reload()
    entry.click()
    click("tab", "history")
    expect(page.locator(".mc-history")).to_have_count(3)
    expect(page.locator(".mc-history").last).to_contain_text("со страховкой")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        env = {"BANK_HOME": home, "PATH": os.environ["PATH"], "PAYMENT_MODE": "offline"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]

        def manage(*args):
            return subprocess.check_output(
                [sys.executable, "manage.py", *args], env=env, cwd=ROOT, text=True
            )

        users = dict(line.split() for line in manage("demo").splitlines())
        manage("grant", "alex", "manager")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "main:app",
                "--port",
                str(port),
                "--log-level",
                "warning",
                "--no-access-log",
            ],
            cwd=ROOT,
            env=env,
        )
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url + "/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            with sync_playwright() as w:
                b = w.chromium.launch(
                    executable_path=os.getenv("BANK_CHROMIUM", "/usr/bin/chromium")
                    or None
                )
                exercise(b, url, users["alex"])
                b.close()
                print(
                    "Mango Compare • three products, history, single consent, reminders, A/B, six widths OK"
                )
        finally:
            process.terminate()
            process.wait(10)
