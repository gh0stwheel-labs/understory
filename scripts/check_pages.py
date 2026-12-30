"""Exercise the deployed demo or a local preview at its project subpath."""

import json
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

base = os.getenv("PAGES_URL", "http://127.0.0.1:18784/understory/").rstrip("/") + "/"
with sync_playwright() as driver:
    browser = driver.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
    plain = browser.new_page(java_script_enabled=False)
    plain.goto(base + "ru.html")
    plain.locator("#watch-upload").click()
    expect(plain).to_have_url(base + "static/printing.gif")
    plain.goto(base + "ru-live.html")
    expect(plain.locator("#starter button").first).to_be_disabled()
    expect(plain.locator("#roles button").first).to_be_disabled()
    plain.close()
    for width in (360, 1440):
        page = browser.new_page(viewport={"width": width, "height": 740 if width == 360 else 900})
        page.set_default_timeout(15000)
        errors = []
        page.on("pageerror", lambda e, log=errors: log.append(str(e)))
        page.on(
            "response", lambda r, log=errors: log.append((r.status, r.url)) if r.status >= 400 else None
        )
        page.goto(base)
        expect(page.locator(".sample-link")).to_have_count(3)
        expect(page.locator('header .sections a[href*="benchmarks/en.html"]')).to_be_visible()
        expect(page.locator("header .language + .quickstart")).to_be_visible()
        expect(page.locator("main > .summary-row")).to_have_count(0)
        page.evaluate("document.fonts.ready")
        switcher = page.locator("header .language")
        position = switcher.bounding_box()
        # Simulate a stale, unversioned homepage cached before the shared header.
        stale = base + "index.html"
        page.route(
            stale,
            lambda route: route.fulfill(body="<header>Old home</header>", content_type="text/html"),
        )
        header = page.locator("header.top")
        layout = """el => [...el.querySelectorAll('a')].map(a => {
            const {x, y, width, height} = a.getBoundingClientRect();
            return [a.textContent.trim(), x, y, width, height];
        })"""
        reference = header.evaluate(layout)
        for index in (1, 0, 2, 1, 2, 0):
            header.locator(".sections a").nth(index).click()
            page.wait_for_load_state("load")
            page.evaluate("document.fonts.ready")
            current = header.evaluate(layout)
            assert current == reference, (page.url, reference, current)
            expect(page.locator("main > .summary-row")).to_have_count(0)
        page.unroute(stale)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        Path(".local/pages").mkdir(exist_ok=True, parents=True)
        page.screenshot(path=f".local/pages/home-{width}.png")
        page.locator('a[href="#walkthrough"]').click()
        recording = page.locator("#recording")
        expect(recording).to_be_visible()
        expect(recording.locator("img")).to_have_js_property("naturalWidth", 1160)
        assert recording.evaluate("el => el.scrollWidth <= el.clientWidth")
        with page.expect_download() as sample:
            recording.locator("[download]").click()
        assert sample.value.path().read_bytes() == Path("fixtures/custom-printing.csv").read_bytes()
        page.keyboard.press("Escape")
        expect(recording).not_to_be_visible()
        page.goto(base + "ru.html#walkthrough")
        expect(recording.locator("img")).to_have_js_property("naturalWidth", 1160)
        page.screenshot(path=f".local/pages/recording-{width}.png")
        recording.locator("[data-close]").click()
        expect(recording).not_to_be_visible()
        page.locator("#watch-upload").click()
        expect(recording.locator("img")).to_have_js_property("naturalWidth", 1160)
        page.keyboard.press("Escape")
        page.goto(base)
        page.locator(".language [lang=ru]").click()
        page.wait_for_url("**/ru.html*v=*")
        page.goto(base)
        page.wait_for_url("**/ru.html*v=*")
        page.locator('a[href*="benchmarks/index.html"]').click()
        expect(page.locator(".language [aria-current]")).to_have_text("RU")
        page.locator('header .sections a[href*="ru-live.html"]').click()
        expect(page.locator(".live-title h1")).to_have_text("T-Decision 0.8B")
        expect(page.locator("#hf")).to_have_attribute("href", re.compile(r"\.gguf\?download=true$"))
        expect(page.locator(".response")).to_be_hidden()
        expect(page.locator("#turns")).to_be_empty()
        page.locator("#starter button").first.click()
        expect(page.locator("#draft")).to_have_value("Хочу арендовать автомобиль.")
        expect(page.locator("#send")).to_be_disabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator('header a[href*="benchmarks/index.html"]').click()
        page.evaluate("document.fonts.ready")
        assert switcher.bounding_box() == position
        page.locator(".language [lang=en]").click()
        page.wait_for_url("**/benchmarks/en.html*v=*")
        page.locator(".logo").click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        page.locator(".intro .primary").click()
        page.locator(".language [lang=ru]").click()
        expect(page.locator("html")).to_have_attribute("lang", "ru")
        page.locator(".step").first.click()
        page.locator(".case-row").first.click()
        page.locator(".case-bar a").click()
        expect(page.locator("article")).to_have_count(50)
        expect(page.locator("#m7 .case-pill")).to_have_count(2)
        page.locator("#m7 .case-pill").first.click()
        page.wait_for_url("**/ru-mixed-chat-0-case-*.html*v=*#m7")
        expect(page.locator("#m7")).to_be_visible()
        assert 0 < page.locator("article").count() < 50
        page.locator(".language [lang=en]").click()
        page.wait_for_url("**/en-mixed-chat-0-case-*.html*v=*#m7")
        page.evaluate("document.fonts.ready")
        assert switcher.evaluate("el => el.getBoundingClientRect().top + scrollY") == position["y"]
        assert switcher.bounding_box()["x"] == position["x"]
        page.reload()
        expect(page.locator(".language [aria-current]")).to_have_text("EN")
        for name in ("mixed", "finance", "rental"):
            page.goto(base + f"en-{name}-process-0.html")
            expect(page.locator(".step").first).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for fmt in ("json", "pdf"):
                page.locator("#export summary").click()
                with page.expect_download() as download:
                    page.locator(f'[data-format="{fmt}"]').click()
                data = download.value.path().read_bytes()
                if fmt == "json":
                    assert json.loads(data)["totals"]["cases"] > 0
                else:
                    assert data.startswith(b"%PDF")
            page.locator(".mode a").nth(1).click()
            expect(page.locator(".step").first).to_be_visible()
        page.locator('a[href*="en-ontology.html"]').first.click()
        page.locator(".language [lang=ru]").click()
        page.wait_for_url("**/ru-ontology.html*v=*")
        page.locator(".entity summary").first.click()
        page.locator(".relation a").first.click()
        expect(page.locator("#drawer")).to_be_visible()
        page.keyboard.press("Escape")
        page.locator('a[href*="benchmarks/index.html"]').click()
        expect(page.locator("main h2")).to_have_text(
            ["Скорость и качество", "Анализ файлов с Qwen", "Метрики", "Ошибки", "Производительность Qwen"]
        )
        expect(page.locator("#comparison .best")).to_have_text(["1,249 с", "3,068 с", "0,995", "0,899", "0,889"])
        expect(page.locator("main dd")).to_have_count(7)
        expect(page.locator("main")).to_contain_text("430")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=f".local/pages/bench-{width}.png", full_page=True)
        page.locator('nav a[lang="en"]').click()
        expect(page.locator("main h2")).to_have_text(
            ["Speed and quality", "File analysis with Qwen", "Metrics", "Errors", "Qwen performance"]
        )
        expect(page.locator("#comparison .best")).to_have_text(["1.249 s", "3.068 s", "0.995", "0.899", "0.889"])
        assert not any("А" <= ch <= "я" for ch in page.locator("body").inner_text())
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".logo").click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        page.locator('a[href*="benchmarks/en.html"]').click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        page.locator('nav a[lang="ru"]').click()
        page.locator(".logo").click()
        expect(page.locator("html")).to_have_attribute("lang", "ru")
        assert not errors, errors
        print(width, "OK", flush=True)
        page.close()
    browser.close()
