"""Browser checks against a running local app. Only synthetic inputs are used."""

import argparse
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:" + os.getenv("BROWSER_PORT", "8000")
parser = argparse.ArgumentParser()
parser.add_argument("--live", action="store_true", help="Also run the local model")
parser.add_argument("--out", type=Path, default=Path(".local/browser"))
config = parser.parse_args()
config.out.mkdir(exist_ok=True, parents=True)


def shot(page, name):
    page.evaluate("document.fonts.ready")
    width = page.viewport_size["width"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    page.screenshot(path=config.out / f"{name}-{width}.png")
    print(width, name, flush=True)


def board(page):
    return json.loads(page.locator("#data").text_content())


def download_report(page, key):
    language = page.locator("html").get_attribute("lang")
    stem = f"{key}-{language}"
    for fmt in ("pdf", "json"):
        page.locator("#export summary").click()
        if fmt == "pdf":
            shot(page, "download")
        with page.expect_download() as pending:
            page.locator(f'#export [data-format="{fmt}"]').click()
        download = pending.value
        assert download.suggested_filename.endswith(f"-{language}.{fmt}")
        target = config.out / f"{stem}.{fmt}"
        download.save_as(target)
        if fmt == "pdf":
            assert target.read_bytes().startswith(b"%PDF-")
    result = json.loads(target.read_text())
    assert result["language"] == language
    assert len(result["cases"]) == len(board(page)["cases"])
    for scope in result["processes"] + [result["across_processes"]]:
        routed = [i for route in scope["routes"] for i in route["case_ids"]]
        assert sorted(routed + scope["incomplete_case_ids"]) == sorted(scope["case_ids"])
        for route in scope["routes"]:
            parent = None
            for index in route["path"]:
                node = scope["nodes"][index - 1]
                assert node["parent_id"] == parent
                assert route["count"] <= node["count"] <= node["from_count"]
                parent = index
    return result


def visit(page, key):
    page.locator("#examples summary").click()
    page.locator(f'#examples a[href="/demo/{key}"]').click()
    page.wait_for_url(BASE + "/demo/" + key)
    expect(page.locator("#tree .step").first).to_be_visible()


def exercise(page):
    page.goto(BASE + "/")
    shot(page, "home")
    expect(page.locator(".sample-link")).to_have_count(3)
    page.locator('.language [lang="en"]').click()
    expect(page.locator("h1")).to_have_text("Discover processes in customer chats")
    page.locator('.sections a[href="/ontology"]').click()
    expect(page.locator("h1")).to_have_text("Process ontology")
    shot(page, "ontology")
    page.locator("#lookup").fill("payment")
    page.locator("#dataset").select_option("/demo/finance")
    relation = page.locator(".relation:visible").filter(has_text="request · payment").first
    relation.locator("a:visible").first.click()
    expect(page.locator("#detail-title")).to_contain_text("Request for payment")
    page.locator(".case-row").first.click()
    expect(page.locator(".turn.hit mark").first).to_be_visible()
    page.keyboard.press("Escape")
    page.locator(".mode a").last.click()
    expect(page.locator("#process-title")).to_have_text("All processes")
    expect(page.locator(".step").first).to_be_visible()
    assert len(board(page)["members"]) == 12
    if page.viewport_size["width"] == 1366:
        assert len(download_report(page, "finance")["processes"]) == 3
        for key in ("rental", "mixed"):
            visit(page, key)
            download_report(page, key)
        page.goto(BASE + "/demo/finance?view=actions&process=2")
    shot(page, "actions")
    page.locator('.language [lang="ru"]').click()
    expect(page.locator("#process-title")).to_have_text("Все процессы")
    page.locator(".mode a").first.click()
    expect(page.locator("#process-title")).to_have_text("Аренда")
    expect(page.locator(".step").filter(has_text="Запрос оплаты").first).to_be_visible()
    page.locator(".logo").click()
    page.locator('.sample-link[href="/demo/finance"]').click()
    expect(page.locator("#tree .step").first).to_be_visible()
    shot(page, "overview")
    expect(page.locator("#catalog > a")).to_have_count(3)
    drawer = page.locator("#drawer")
    ratios = page.locator(".ratio:not(.on-focus)")
    if ratios.count():
        ratios.first.click()
    else:
        page.locator(".ratio").first.press("Enter")
    expect(drawer.locator(".case-row").first).to_be_visible()
    drawer.locator(".case-row").first.click()
    expect(drawer.locator(".turn.hit")).to_have_count(2)
    page.keyboard.press("Escape")
    page.locator(".step.alert").first.press("Enter")
    expect(drawer.locator(".case-row").first).to_be_visible()
    shot(page, "step")
    page.locator(".case-row").first.click()
    expect(drawer.locator(".hit mark").first).to_be_visible()
    shot(page, "evidence")
    drawer.get_by_text("Весь чат", exact=True).click()
    expect(drawer.locator(".turn")).to_have_count(4)
    page.locator("#return").click()
    page.locator("#return").click()
    page.keyboard.press("Escape")
    expect(drawer).not_to_be_visible()
    page.locator("#expand").click()
    expect(page.locator("#range")).to_contain_text("8")
    assert page.locator(".step").count() > 8
    page.locator("#expand").click()
    page.locator("#next").click()
    page.locator("#prev").click()
    page.locator("#variants").click()
    shot(page, "routes")
    expect(page.locator(".route")).to_have_count(8)
    page.locator(".route").last.click()
    expect(drawer.locator(".case-row")).to_have_count(1)
    page.keyboard.press("Escape")
    page.locator("#map").click()
    page.locator(".opportunity .link").first.click()
    expect(drawer.locator(".case-row")).to_have_count(3)
    shot(page, "suggestion")
    page.keyboard.press("Escape")
    page.locator("#catalog > a").nth(1).click()
    expect(page.locator(".opportunity")).to_have_count(0)
    assert len(board(page)["members"]) == 2
    if page.viewport_size["width"] == 360:
        assert len(download_report(page, "finance")["recommendations"]) == 1
    visit(page, "rental")
    expect(page.locator("#catalog > a")).to_have_count(1)
    expect(page.locator("#process-title")).to_be_visible()
    assert len(board(page)["cases"]) == 8
    shot(page, "rental")
    if page.viewport_size["width"] in (1366, 360):
        assert download_report(page, "rental")["totals"]["routes"] == 8
    visit(page, "mixed")
    assert len(board(page)["cases"]) == 4
    expect(page.locator("#catalog > a")).to_have_count(2)
    shot(page, "mixed")
    if page.viewport_size["width"] in (1366, 360):
        assert len(download_report(page, "mixed")["recommendations"]) == 4
    page.locator(".step").last.click()
    expect(drawer.locator(".case-row").first).to_be_visible()
    page.keyboard.press("Escape")
    page.locator(".opportunity .link").first.click()
    page.locator(".case-row").first.click()
    expect(drawer.locator(".hit").first).to_be_visible()
    drawer.get_by_text("К чатам").click()
    expect(page.locator("#m49")).to_be_in_viewport()
    expect(page.locator("article")).to_have_count(50)
    expect(page.locator("#m7 .case-pill")).to_have_count(2)
    page.locator("#m7 .case-pill").first.click()
    assert 0 < page.locator("article").count() < 50
    visit(page, "finance")
    assert len(board(page)["cases"]) == 12
    page.locator("#edit-open").click()
    shot(page, "edit")
    page.keyboard.press("Escape")
    page.locator(".logo").click()
    page.locator('.intro a[href="/upload"]').click()
    page.locator("#file").set_input_files("fixtures/understory-chat.txt")
    page.locator("#preview").click()
    expect(page.locator("#confirm")).to_be_visible()
    shot(page, "preview")
    page.locator("#discard").click()
    expect(page.locator("#confirm")).to_be_hidden()


def live(page):
    case = "Клиент: Хочу записаться на чистку зубов.\nОператор: Подойдёт пятница в 12 часов?\nКлиент: Да, спасибо."
    urls = []

    def result(name):
        page.wait_for_url("**/r/*", timeout=240000)
        urls.append(page.url)
        expect(page.locator("#tree .step").first).to_be_visible()
        data = board(page)
        print(name, page.locator("#process-title").inner_text(), data["routes"], flush=True)
        shot(page, name)
        return data

    def upload(text, name):
        page.goto(BASE + "/upload")
        page.locator("#transcript").fill(text)
        page.locator("#preview").click()
        page.locator("#start").click()
        return result(name)

    try:
        original = upload(case + "\n---\n" + case, "dental")
        assert len(original["cases"]) == 2
        page.locator('a[href="/ontology"]').click()
        page.locator("#dataset").select_option(urls[0].removeprefix(BASE))
        expect(page.locator(".entity:visible .term strong").first).to_have_text(
            original["cases"][0]["process"]
        )
        page.locator(".relation:visible a:visible").first.click()
        expect(page.locator("#drawer")).to_be_visible()
        page.keyboard.press("Escape")
        page.goto(urls[0])
        page.locator(".step").first.click()
        expect(page.locator(".case-row")).to_have_count(len(original["members"]))
        page.locator(".case-row").first.click()
        expect(page.locator(".turn.hit")).to_contain_text("чистку зубов")
        page.keyboard.press("Escape")
        page.locator("#edit-open").click()
        page.locator("#edit-fields textarea").last.fill("Нет, отмените запись, пожалуйста.")
        page.locator("#rerun").click()
        page.wait_for_url(lambda url: "/r/" in url and url != urls[0], timeout=240000)
        changed = result("changed")
        assert len(changed["cases"]) == 2
        visit(page, "finance")
        assert "чистку зубов" not in page.content()
        page.locator("#examples summary").click()
        page.locator('#examples a[href^="/r/"]').first.click()
        assert page.url == urls[0]
        assert board(page) == original
        single = upload(case, "single")
        assert len(single["cases"]) == len(single["routes"]) == 1
        assert len(original["routes"]) == 1 and len(changed["routes"]) == 2
        mirror = upload(
            "Customer: Can you recoat a telescope mirror?\n"
            "Agent: What diameter is the mirror?\nCustomer: The mirror is 200 mm across.",
            "optics",
        )
        assert len(mirror["cases"]) == 1
        page.locator('.language a[lang="en"]').click()
        expect(page.locator("h1")).to_have_text("Business processes")
        page.locator(".mode a").last.click()
        expect(page.locator("#process-title")).to_have_text("All processes")
        page.locator(".step").first.click()
        page.locator(".case-row").first.click()
        expect(page.locator(".turn.hit")).to_contain_text("telescope mirror")
        page.keyboard.press("Escape")
        page.locator('.language a[lang="ru"]').click()
        expect(page.locator("#process-title")).to_have_text("Все процессы")
    finally:
        for url in urls:
            page.goto(url)
            page.locator("#delete").click()
            page.wait_for_url(BASE + "/")


with sync_playwright() as p:
    browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
    errors = []
    for width in (1366, 360, 390, 768):
        page = browser.new_page(viewport={"width": width, "height": 850}, is_mobile=width < 768)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.set_default_timeout(7000)
        if config.live and width == 1366:
            live(page)
        exercise(page)
        page.close()
    assert not errors, errors
    browser.close()
