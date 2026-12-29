"""Opt-in responsive UI integration, using supplied test events and no real model."""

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
    from test_mining_mixed import mixed
    from test_web import _report

    public_example = _report([mixed()])

    async def analysis(parsed, **kwargs):
        chats = [
            {**chat, "as_of": None, "cases": [], "unassigned": [m["m"] for m in chat["messages"]]}
            for chat in parsed["chats"]
        ]
        return _report(chats)

    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setattr(pipeline, "analyze", analysis)
    monkeypatch.setattr(pages, "snapshot", lambda name: public_example)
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
def test_browser(origin, width):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"))
        page = browser.new_page(
            viewport={"width": width, "height": 640 if width == 360 else 820}, is_mobile=width == 360
        )
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def check(name: str):
            page.evaluate("document.fonts.ready")
            if directory := os.environ.get("TEST_SCREENSHOTS"):
                page.screenshot(path=Path(directory) / f"{name}-{width}.png")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name

        page.goto(origin)
        check("overview")
        cta = page.get_by_text("Открыть обращение")
        expect(cta).to_be_in_viewport(ratio=1)
        cta.click()
        expect(page.locator("#m49")).to_be_in_viewport()
        check("proof")
        page.locator(".legend").get_by_text("Показать весь чат").click()
        expect(page.locator("article")).to_have_count(50)
        check("chat")
        page.locator(".tabs").get_by_text("Карта процесса").click()
        check("flow")
        page.locator(".tabs").get_by_text("Как посчитано").click()
        check("method")
        page.locator(".tabs").get_by_text("Находки").click()
        page.get_by_text("Где возникла задержка").click()
        expect(page.locator(".evidence")).to_contain_text("10:11")
        check("late")
        page.locator("#edit-open").click()
        page.locator("#edit-fields textarea").first.fill("Где перевод?")
        check("edit")
        page.locator("#rerun").click()
        page.wait_for_url("**/r/*")
        page.on("dialog", lambda dialog: dialog.accept())
        page.locator("#delete").click()
        page.wait_for_url(origin + "/")
        page.locator(".bar-actions .btn").click()
        check("upload")
        page.locator("#transcript").fill("Клиент: Где мой заказ?\nОператор: Проверяю.")
        page.locator("#preview").click()
        expect(page.locator("#confirm")).to_be_visible()
        check("preview")
        page.locator("#start").click()
        page.wait_for_url("**/r/*")
        page.locator(".tabs").get_by_text("Переписка").click()
        expect(page.locator("article")).to_have_count(2)
        check("private")
        page.locator(".bar-actions .btn").click()
        page.locator("#file").set_input_files("fixtures/result.json")
        page.locator("#preview").click()
        expect(page.locator("#roles select")).to_have_count(2)
        page.locator("#start").click()
        expect(page.locator("#upload-error")).to_contain_text("Укажите роль")
        page.locator("#roles select").first.select_option("customer")
        page.locator("#roles select").last.select_option("agent")
        check("telegram")
        page.locator("#discard").click()
        expect(page.locator("#preview")).to_be_visible()
        assert errors == []
        browser.close()
