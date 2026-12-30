"""Opt-in responsive UI integration, using supplied test events and no real model."""

import asyncio
import json
import os
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from understory import pipeline
from understory.web import api, app, pages

pytestmark = pytest.mark.skipif(
    os.getenv("BROWSER_TESTS") != "1", reason="Set BROWSER_TESTS=1 with Playwright Chromium installed."
)


@pytest.fixture
def origin(monkeypatch):
    from test_mining import FILE, REJECT, chat
    from test_mining_mixed import mixed
    from test_web import _report

    public_example = _report([mixed()])
    # Shared prefixes, short paths, an explicit repeat and a long-tail process selector.
    bulk = [chat(FILE, REJECT, FILE, cid=str(i)) for i in range(190)]
    bulk.append(chat(FILE, cid="stop"))
    bulk.extend(chat(FILE, cid=f"other{i}", process=f"topic_{i}") for i in range(9))
    bulk[-1]["cases"][0]["status"] = "unknown"
    large = _report(bulk, [{"code": "context_limit"}])

    async def analysis(parsed, **kwargs):
        chats = [
            {**chat, "as_of": None, "cases": [], "unassigned": [m["m"] for m in chat["messages"]]}
            for chat in parsed["chats"]
        ]
        return _report(chats)

    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setattr(pipeline, "analyze", analysis)
    monkeypatch.setattr(pages, "snapshot", lambda name: large if name == "rental" else public_example)
    monkeypatch.setattr(api, "snapshot", lambda name: public_example)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False)
    with config.bind_socket() as sock:
        server = uvicorn.Server(config)
        runner = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        runner.start()
        try:
            while not server.started:
                assert runner.is_alive()
                time.sleep(0.01)
            yield "http://127.0.0.1:" + str(sock.getsockname()[1])
        finally:
            server.should_exit = True
            runner.join(timeout=10)


@pytest.mark.parametrize("width", [360, 1440])
def test_live_chat_does_not_start_inference_or_upload_on_visit(origin, width):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        page = browser.new_page(viewport={"width": width, "height": 800})
        requests, errors = [], []
        page.on("request", lambda r: requests.append((r.method, r.url)))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("Object.defineProperty(navigator, 'gpu', {value:undefined})")
        page.goto(origin + "/?lang=ru")
        page.locator(".intro a[href='/live']").click()
        expect(page.locator("#load-state")).to_contain_text("нужен WebGPU")
        expect(page.locator("#hf")).to_be_visible()
        source = page.evaluate("async () => (await import('/static/live/model.js')).source")
        assert source.startswith("https://huggingface.co/t-tech/T-Decision-1-0.8B-GGUF/resolve/")
        assert page.locator("#hf").get_attribute("href") == source + "?download=true"
        expect(page.locator(".response")).to_be_hidden()
        expect(page.locator("#load")).to_be_hidden()
        page.locator("#starter button").first.click()
        expect(page.locator("#draft")).to_have_value("Хочу арендовать автомобиль.")
        page.locator("[data-role=agent]").click()
        expect(page.locator("[data-role=agent]")).to_have_attribute("aria-pressed", "true")
        page.locator("#draft").fill("Тестовое сообщение")
        page.locator("#draft").press("Enter")
        expect(page.locator("#send")).to_be_disabled()
        expect(page.locator("#turns")).to_be_empty()
        expect(page.locator(".mode-bar")).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
        assert all(m == "GET" and url.startswith(origin + "/") for m, url in requests)
        assert not any(".wasm" in url or ".gguf" in url for _, url in requests)
        page.locator("header a[href='/upload']").click()
        expect(page.locator("input[type=file]").first).to_be_attached()
        browser.close()


def test_live_probabilities_require_all_labels(origin):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        page = browser.new_page()
        page.goto(origin + "/live?lang=ru")
        result = page.evaluate("""async () => {
            const {distribution} = await import('/static/live/model.js');
            const x = {id:1, logprob:Math.log(0.125)};
            const y = {id:2, logprob:Math.log(0.375)};
            const z = {id:3, logprob:Math.log(0.5)};
            function rejected(rows, ids = [1, 2]) {
                try { distribution(rows, ids); }
                catch (e) { return e.message; }
                return false;
            }
            return {
                p:distribution([z, y, x], [1, 2]),
                invalid:[rejected([x, z]), rejected([x, x, y]),
                         rejected([x, {...y, logprob:NaN}]), rejected([x, y], [1, 1])]
            };
        }""")
        assert result["p"] == pytest.approx([0.25, 0.75])
        assert result["invalid"] == ["scores", "scores", "scores", "labels"]
        browser.close()


@pytest.mark.parametrize("width", [360, 1440])
def test_browser(origin, width, monkeypatch, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        context = browser.new_context(
            viewport={"width": width, "height": 640 if width == 360 else 820}, is_mobile=width == 360
        )
        page = context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def check(name: str):
            page.evaluate("document.fonts.ready")
            if directory := os.environ.get("TEST_SCREENSHOTS"):
                page.screenshot(path=Path(directory) / f"{name}-{width}.png")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name

        def download(name):
            for fmt in ("pdf", "json"):
                page.locator("#export summary").click()
                if fmt == "pdf":
                    check(name + "-menu")
                with page.expect_download(timeout=15000) as pending:
                    page.locator(f'#export [data-format="{fmt}"]').click()
                path = Path(os.getenv("TEST_SCREENSHOTS", str(tmp_path))) / f"{name}-{width}.{fmt}"
                pending.value.save_as(path)
                if fmt == "pdf":
                    assert path.read_bytes().startswith(b"%PDF-")
            return json.loads(path.read_text())

        page.goto(origin)
        expect(page.locator("h1")).to_have_text("Discover processes in customer chats")
        check("home")
        page.locator('.language a[lang="ru"]').click()
        expect(page.locator("html")).to_have_attribute("lang", "ru")
        page.locator('.sample-link[href="/demo/mixed"]').click()
        page.locator(".step").first.press("Enter")
        expect(page.locator("#drawer")).to_be_visible()
        page.locator(".case-row").first.click()
        expect(page.locator(".turn.hit mark").first).to_be_visible()
        page.locator("#return").click()
        page.keyboard.press("Escape")
        page.locator("#variants").click()
        expect(page.locator(".route")).to_have_count(1)
        page.locator("#skipped").click()
        expect(page.locator(".case-row")).to_have_count(2)
        page.keyboard.press("Escape")
        check("routes")
        mixed = download("partial")
        assert len(mixed["processes"][0]["incomplete_case_ids"]) == 2
        assert mixed["recommendations"][0]["hits"] == {"4": [49, 50]}
        assert mixed["recommendations"][0]["markers"] == {"4": [49]}
        page.locator("#map").click()
        page.locator(".opportunity .link").first.click()
        page.locator(".case-row").first.click()
        page.get_by_text("К чатам").click()
        expect(page.locator("#m49")).to_be_in_viewport()
        expect(page.locator("article")).to_have_count(50)
        check("chat")
        page.locator("#edit-open").click()
        page.locator("#edit-fields textarea").first.fill("Где перевод?")
        check("edit")
        page.locator("#rerun").click()
        page.wait_for_url("**/r/*")
        page.on("dialog", lambda dialog: dialog.accept())
        page.locator("#delete").click()
        page.wait_for_url(origin + "/")
        page.locator(".intro a[href='/upload']").click()
        check("upload")
        draft = "Клиент: Где мой заказ?\nОператор: Проверяю."
        page.locator("#transcript").fill(draft)
        page.locator('.language a[lang="en"]').click()
        expect(page.locator("h1")).to_have_text("Upload chats")
        expect(page.locator("#transcript")).to_have_value(draft)
        page.locator("#preview").click()
        expect(page.locator("#confirm")).to_be_visible()
        expect(page.locator("#warnings")).to_contain_text("reliable timestamps")
        page.locator('.language a[lang="ru"]').click()
        expect(page.locator("#warnings")).to_contain_text("надёжных дат")
        check("preview")
        page.get_by_text("Настроить период анализа").click()
        expect(page.locator("#cutoff")).to_be_visible()
        page.locator("#start").click()
        page.wait_for_url("**/r/*")
        expect(page.get_by_text("Обращения не обнаружены")).to_be_visible()
        expect(page.locator("#tree")).to_have_count(0)
        page.locator(".sections").get_by_text("Чаты").click()
        expect(page.locator("article")).to_have_count(2)
        check("private")
        empty = download("empty")
        assert empty["totals"]["messages"] == 2
        assert not empty["processes"] and not empty["recommendations"] and not empty["cases"]
        assert "Где мой заказ" not in json.dumps(empty, ensure_ascii=False)
        page.locator(".bar .btn").click()
        page.locator("#file").set_input_files("fixtures/result.json")
        page.locator('.language a[lang="en"]').click()
        expect(page.locator("h1")).to_have_text("Upload chats")
        expect(page.locator("#file-label")).to_have_text("result.json")
        page.locator("#preview").click()
        expect(page.locator("#roles select")).to_have_count(2)
        page.locator("#roles select").first.select_option("customer")
        page.locator('.language a[lang="ru"]').click()
        expect(page.locator("h1")).to_have_text("Загрузить чаты")
        expect(page.locator("#roles select").first).to_have_value("customer")
        page.locator("#start").click()
        expect(page.locator("#upload-error")).to_contain_text("Укажите роль")
        page.locator("#roles select").last.select_option("agent")
        check("telegram")
        page.locator("#discard").click()
        expect(page.locator("#preview")).to_be_visible()
        page.locator("#file").set_input_files("fixtures/result.json")
        page.locator("#preview").click()
        page.locator("#roles select").first.select_option("customer")
        page.locator("#roles select").last.select_option("agent")
        page.locator("#start").click()
        page.wait_for_url("**/r/*")
        page.locator(".sections").get_by_text("Чаты").click()
        expect(page.locator("article")).to_have_count(4)
        expect(page.locator("article").first).to_contain_text("Баты ещё не пришли")
        expect(page.locator("main")).not_to_contain_text("user100001")
        page.goto(origin + "/demo/rental")
        expect(page.locator("#all-cases")).to_have_text("200 обращений")
        expect(page.locator(".panel summary")).to_contain_text("Не удалось разобрать 1 чат")
        expect(page.locator(".step").first.locator("b")).to_have_text("191")
        expect(page.locator(".step.repeat")).to_have_count(1)
        page.locator(".step.end").click()
        expect(page.locator(".case-row")).to_have_count(1)
        page.keyboard.press("Escape")
        page.locator("#members").click()
        expect(page.locator(".case-row")).to_have_count(191)
        page.locator(".case-row").last.click()
        expect(page.locator(".turn")).to_have_count(1)
        page.keyboard.press("Escape")
        check("large")
        page.locator("#browse").click()
        page.locator("#search").fill("topic 8")
        page.locator(".results a:visible").click()
        expect(page.locator(".status")).to_have_text("Неизвестно · 1")
        expect(page.locator(".step")).to_have_count(1)
        expect(page.locator(".opportunity")).to_have_count(0)
        check("single")
        large = download("bulk")
        assert len(large["cases"]) == 200
        assert len(large["processes"]) == 10
        assert large["totals"]["excluded_chats"] == 1
        assert large["processes"][-1]["case_ids"] == [200]
        main = large["processes"][0]
        assert main["nodes"][0]["count"] == 191
        assert main["routes"][0]["count"] == 190
        assert main["routes"][0]["median"] == "20 мин"
        assert main["nodes"][-1]["end"]
        assert main["nodes"][2]["repeat"]
        assert main["routes"][1]["case_ids"] == [191]
        assert large["recommendations"] == []

        from test_mining import ASK, ID, chat
        from test_web import _report

        async def one_case(*args, **kwargs):
            return _report([chat(ID, ASK, process="museum_ticket_reservation")])

        monkeypatch.setattr(pipeline, "analyze", one_case)
        page.goto(origin + "/upload?lang=en")
        page.locator("#transcript").fill(f"Customer: {ID[3]}\nAgent: {ASK[3]}")
        page.locator("#preview").click()
        page.locator("#start").click()
        page.wait_for_url("**/r/*")
        single = download("private-one")
        assert single["language"] == "en"
        assert single["totals"]["cases"] == 1
        assert single["processes"][0]["key"] == "museum_ticket_reservation"
        assert single["processes"][0]["routes"][0]["case_ids"] == [1]
        assert all(value not in json.dumps(single) for value in (ID[3], ASK[3], "photo_printing"))

        other = context.new_page()
        other.on("dialog", lambda dialog: dialog.accept())
        other.goto(page.url)
        other.locator("#delete").click()
        other.wait_for_url(origin + "/")
        other.close()
        page.locator("#export summary").click()
        page.locator('#export [data-format="json"]').click()
        expect(page.locator("#export-title")).to_have_text("Download failed")
        page.locator("#export-stop").click()

        async def in_progress(parsed, *, progress, **kwargs):
            progress(1, len(parsed["chats"]))
            await asyncio.Event().wait()

        monkeypatch.setattr(pipeline, "analyze", in_progress)
        page.goto(origin + "/upload?lang=en")
        page.locator("#transcript").fill(draft + "\n---\n" + draft)
        page.locator("#preview").click()
        page.locator("#start").click()
        expect(page.locator("#progress-detail")).to_contain_text("1 of 2")
        spinner = "getComputedStyle(document.querySelector('#progress-title'), '::before')"
        assert page.evaluate(spinner + ".animationName") == "analysis-spin"
        assert page.evaluate(spinner + ".content") != "none"
        check("processing")
        page.locator("#cancel").click()
        expect(page.locator("#progress-title")).to_have_text("Analysis cancelled")
        assert page.evaluate(spinner + ".content") == "none"
        assert errors == []
        browser.close()
