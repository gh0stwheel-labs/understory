"""Manual QA automation on the real local app. Uses only built-in synthetic material."""

import argparse
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"
args = argparse.ArgumentParser()
args.add_argument(
    "--live", action="store_true", help="Also run new model calls and delete their sessions"
)
args.add_argument("--mixed-only", action="store_true")
args.add_argument("--out", type=Path, default=Path(".local/browser"))
config = args.parse_args()
config.out.mkdir(exist_ok=True, parents=True)


def exercise(browser, width: int):
    mobile = width == 360
    page = browser.new_page(
        viewport={"width": width, "height": 640 if mobile else 890}, is_mobile=mobile
    )
    errors = []
    page.on("pageerror", lambda err: errors.append(type(err).__name__))
    page.on("dialog", lambda dialog: dialog.accept())
    page.set_default_timeout(7000)
    page.set_default_navigation_timeout(2400000)

    def shot(name: str):
        page.evaluate("document.fonts.ready")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        page.screenshot(path=config.out / f"{name}-{width}.png")
        print(width, name, flush=True)

    def remove():
        path = page.url
        page.locator("#delete").click()
        page.wait_for_url(BASE + "/")
        assert page.request.get(path).status in (401, 403, 404, 410)

    page.goto(BASE + "/demo/mixed")
    cta = page.get_by_text("Открыть обращение")
    expect(cta).to_be_in_viewport(ratio=1)
    shot("overview")
    cta.click()
    expect(page.locator("#m49")).to_be_in_viewport()
    shot("evidence")
    page.locator(".legend").get_by_text("Показать весь чат").click()
    expect(page.locator("article")).to_have_count(50)
    expect(page.locator("#m7 .case-pill")).to_have_count(2)
    page.locator("#m7 .case-pill").first.click()
    assert 0 < page.locator("article").count() < 50
    shot("shared")
    page.locator(".tabs").get_by_text("Находки").click()
    page.get_by_text("Где возникла задержка").click()
    expect(page.locator(".evidence")).to_contain_text("10:11")
    expect(page.locator(".evidence")).to_contain_text("10:47")
    shot("late")
    page.locator(".tabs").get_by_text("Как посчитано").click()
    expect(page.locator(".trace")).to_contain_text("токены")
    shot("trace")
    if config.mixed_only:
        page.close()
        return
    page.goto(BASE + "/demo/rental?view=flow")
    shot("rental")
    page.locator(".edges summary").first.click()
    expect(page.locator(".edge-sources").first).to_be_visible()
    page.locator(".edge-sources").first.scroll_into_view_if_needed()
    shot("rental-expanded")
    page.goto(BASE + "/demo/finance")
    shot("finance")
    page.locator("#edit-open").click()
    page.locator("#remove-number").click()
    expect(page.locator("#edit-fields textarea").first).not_to_have_value("[ORDER_1]")
    assert "[ORDER_" not in page.locator("#edit-fields textarea").first.input_value()
    shot("edit")
    if config.live:
        page.locator("#rerun").click()
        page.wait_for_url("**/r/*")
        expect(page.locator(".revision")).to_contain_text("Заново обработано чатов — 1")
        shot("revision")
        remove()
    page.goto(BASE + "/upload")
    page.locator("#file").set_input_files("fixtures/understory-chat.txt")
    page.locator("#preview").click()
    expect(page.locator("#confirm")).to_be_visible()
    shot("preview")
    if config.live:
        page.locator("#start").click()
        page.wait_for_url("**/r/*")
        page.locator(".tabs").get_by_text("Переписка").click()
        expect(page.locator("article")).to_have_count(4)
        shot("private")
        remove()
    else:
        page.locator("#discard").click()
        expect(page.locator("#confirm")).to_be_hidden()
    page.goto(BASE + "/benchmarks")
    expect(page.locator("body")).to_contain_text("Understory")
    shot("benchmarks")
    page.locator('a[href="/benchmarks/development"]').click()
    expect(page.locator(".series").first).to_be_visible()
    shot("development")
    page.locator(".pills").get_by_text("Токены").click()
    expect(page.locator("h2").first).to_contain_text("Сумма токенов")
    page.locator(".series").last.click()
    expect(page.locator(".version-ledger article").first).to_be_in_viewport()
    shot("cost")
    assert not errors, errors
    page.close()


with sync_playwright() as p:
    chrome = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
    for width in (1440, 360):
        exercise(chrome, width)
    chrome.close()
