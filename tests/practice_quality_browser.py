"""Existing practice screen: quality runs and source-to-evidence flow, offline."""

import os

from payments_browser import expect, server, sync_playwright


def exercise(browser, base, users):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="ru-RU")
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base)
    page.fill("#signin [name=name]", "alex")
    page.fill("#signin [name=password]", users["alex"])
    page.click("#signin button")
    page.click(".profile [data-act=desk]")
    page.click('[data-id="workplace"]')
    for kind in ("antifraud", "forecast", "assistant"):
        page.click(f'[data-quality="{kind}"]')
        expect(page.locator("[data-quality-result] h3")).to_contain_text(kind)
    expect(page.locator("[data-quality-runs] button")).to_have_count(3)
    review = page.locator("[data-quality-result] form")
    review.locator("[name=reason]").fill("Checked local metrics and their limitations")
    review.locator("button").click()
    expect(page.locator("[data-quality-result]")).to_contain_text(
        "Checked local metrics"
    )
    page.fill('form[data-role=""] [name=title]', "<b>Quality role</b>")
    page.fill('form[data-role=""] [name=source]', "https://hh.ru/vacancy/12345")
    page.click('form[data-role=""] button')
    card = page.locator("[data-roles] > .lab-tile")
    expect(card).to_contain_text("<b>Quality role</b>")
    card.locator("form[data-role] [name=task]").fill(
        "Describe verifiable quality evidence"
    )
    card.locator("form[data-role] button").click()
    expect(card).to_contain_text("Describe verifiable quality evidence")
    card.locator("summary").first.click()
    form = card.locator('form[data-practice$="/provenance"]')
    form.locator("[name=employer]").fill("Example bank")
    form.locator("[name=employer_class]").select_option("bank")
    form.locator("[name=read_status]").select_option("full")
    form.locator("[name=read_at]").fill("2026-12-29")
    form.locator("[name=posting_status]").select_option("published")
    form.locator("[name=classification_note]").fill(
        "Source read manually for this exercise"
    )
    form.locator("button").click()
    expect(card.locator("details").first).not_to_have_attribute("open", "")
    card.locator("summary").first.click()
    card.get_by_text("Добавить требование", exact=True).click()
    form = card.locator('form[data-practice$="/requirements"]')
    values = {
        "requirement": "Compare quality with source evidence",
        "existing_base": "Existing guard and local assistant",
        "plan": "Add separately versioned holdout",
        "acceptance": "Report missed cases and sample limits",
        "code_url": "https://github.com/andrk774/mango-bank/blob/"
        + "a" * 40
        + "/quality_benchmarks.py",
        "test_path": "tests/test_quality_benchmarks.py",
    }
    for name, value in values.items():
        form.locator(f"[name={name}]").fill(value)
    form.locator("[name=relationship]").select_option("mandatory")
    form.locator("button").click()
    expect(card).to_contain_text("Compare quality with source evidence")
    card.locator("summary").first.click()
    expect(card).to_contain_text("Compare quality with source evidence")
    form = card.locator('form[data-practice$="/evidence"]')
    form.locator("[name=commit_sha]").fill("a" * 40)
    form.locator("[name=run_id]").fill("1")
    form.locator("[name=note]").fill(
        "Local synthetic report inspected with limitations"
    )
    form.locator("button").click()
    expect(card).to_contain_text("Результат указан автором")
    card.locator("summary").first.click()
    expect(card).to_contain_text("Результат указан автором")
    for width in (320, 390, 900, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            width
        )
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with server("practice") as (base, users), sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("BANK_CHROMIUM") or None)
        try:
            exercise(browser, base, users)
            print(
                "PASS quality runs/review, provenance/requirement/evidence, escaped title and four widths"
            )
        finally:
            browser.close()
