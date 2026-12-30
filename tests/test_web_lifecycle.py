"""Synthetic service boundaries. No network, inference or live Telegram sessions."""

import asyncio
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException, Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from understory import pipeline, telemetry
from understory.bot import Adapter
from understory.web import api
from understory.web.security import Sessions
from understory.web.service import Store


@pytest.fixture
async def store(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/state.sqlite")
    service = Store()
    try:
        yield service
    finally:
        await service.close()


async def test_delete_during_http_body_read_prevents_late_preview(store, monkeypatch):
    reading = asyncio.Event()

    async def delayed(_request):
        reading.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # A transport may complete at the exact moment deletion is requested.
            return b"customer: stale import", "txt"

    monkeypatch.setattr(api, "_upload", delayed)
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(store=store)), state=SimpleNamespace(owner="one")
    )
    operation = asyncio.create_task(api.create(req))
    await reading.wait()
    store.delete_all("one")
    new = await store.upload("one", b"customer: new import", "txt")
    with pytest.raises(HTTPException) as exc:
        await operation
    assert exc.value.status_code == 410
    assert set(store.imports) == {new["id"]} and not store.reading
    assert store.meta.db.execute("SELECT COUNT(*) FROM imports").fetchone() == (1,)


def message(text=""):
    return SimpleNamespace(
        text=text,
        from_user=SimpleNamespace(id=4),
        chat=SimpleNamespace(type="private"),
        answer=AsyncMock(),
        document=None,
    )


async def test_delete_cancels_telegram_download_before_parsing(store):
    began = asyncio.Event()
    cancelled = asyncio.Event()

    async def download(_doc, *, destination):
        began.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    adapter = Adapter(store)
    source = message()
    source.document = SimpleNamespace(file_size=42, file_name="sample.csv")
    source.bot = SimpleNamespace(download=download)
    operation = asyncio.create_task(adapter.receive(source))
    await began.wait()
    await adapter.receive(message("Удалить данные"))
    await operation
    assert cancelled.is_set()
    assert not adapter.pending and not store.imports and not store.reading


async def test_transport_outage_is_retryable_but_a_validation_refusal_remains_partial(
    store, monkeypatch
):
    responses = [
        {"chats": [], "errors": [{"code": "model_unavailable"}]},
        {"chats": [{"id": "1"}], "errors": []},
        {"chats": [], "errors": [{"code": "context_limit"}]},
    ]
    operation = AsyncMock(side_effect=responses)
    monkeypatch.setattr(pipeline, "analyze", operation)
    item = store.create("a", b"customer: synthetic", "txt")
    key = store.start("a", item["id"], {})["id"]
    await store.runs[key].task
    assert store.status("a", key)["state"] == "failed"
    with pytest.raises(HTTPException):
        store.report("a", key)
    with pytest.raises(HTTPException):
        store.retry("other", key)
    assert store.retry("a", key)["state"] == "queued"
    await store.runs[key].task
    assert store.status("a", key)["state"] == "ready"
    assert store.status("a", key)["error"] is None
    other = store.create("a", b"customer: validation refusal", "txt")
    key = store.start("a", other["id"], {})["id"]
    await store.runs[key].task
    assert store.status("a", key)["state"] == "partial"
    assert store.report("a", key)["errors"] == [{"code": "context_limit"}]


async def test_telegram_retry_is_bound_to_the_failed_run(monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    service = Mock()
    service.retry.return_value = {"id": "run", "state": "ready"}
    service.report.return_value = {
        "mining": {"case_count": 1, "message_count": 1, "cards": []},
        "errors": [],
    }
    adapter = Adapter(service)
    failed = message()
    await adapter._follow(failed, "tg:4", {"id": "run", "state": "failed", "expires_at": 9999999999})
    assert "/retry" in failed.answer.call_args.args[0]
    await adapter.receive(message("/retry"))
    service.retry.assert_called_once_with("tg:4", "run")
    assert not adapter.retryable


@pytest.mark.parametrize(
    ("cutoff", "confirmed"),
    [(None, True), ("2026-01-01T12:00:00Z", True), ("2026-01-02T12:00:00Z", False)],
)
async def test_revision_confirmation_applies_only_at_original_cutoff(
    store, monkeypatch, cutoff, confirmed
):
    report = {
        "chats": [
            {
                "id": "one",
                "as_of": "2026-01-01T12:00:00Z",
                "complete_window": True,
                "messages": [{"m": 1, "role": "customer", "text": "sample"}],
            }
        ]
    }
    analysis = AsyncMock(return_value={"chats": [], "errors": []})
    monkeypatch.setattr(pipeline, "analyze", analysis)
    item = store.edit("a", report, {})
    key = store.start("a", item["id"], {}, as_of=cutoff)["id"]
    await store.runs[key].task
    assert analysis.await_args.args[0]["chats"][0]["complete_window"] is confirmed
    assert report["chats"][0]["complete_window"] is True


def test_observations_keep_real_numeric_timings_without_sensitive_fields(monkeypatch, caplog):
    spans = []

    class Sink:
        def __init__(self, *, mask, **options):
            self.mask = mask

        @contextmanager
        def start_as_current_observation(self, *, name, version, metadata):
            spans.append((name, self.mask(data=metadata)))
            yield self

        def create_event(self, *, name, metadata):
            spans.append((name, self.mask(data=metadata)))

    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(key, "offline")
    monkeypatch.setenv("UNDERSTORY_LANGFUSE", "1")
    monkeypatch.setitem(sys.modules, "langfuse", SimpleNamespace(Langfuse=Sink))
    telemetry._client.cache_clear()
    try:
        telemetry.record(
            [
                {
                    "stage": "extract",
                    "ms": 11.25,
                    "prompt": "CANARY",
                    "input_tokens": 99,
                    "input_hash": "CANARY",
                },
                {"stage": "validate", "ms": 0.5, "retries": "CANARY", "attempts": ["CANARY"]},
                {"stage": "CANARY", "ms": 4},
            ],
            2,
            1,
        )
        assert spans == [
            ("audit", {"processed": 2, "excluded": 1}),
            ("extract", {"ms": 11.25, "input_tokens": 99}),
            ("validate", {"ms": 0.5}),
        ]
        from bench.report import benchmark_events

        scores = {"event": {"f1": 0.0, "fp": 2, "precision": None, "text": "CANARY"}}
        bucket = {"metrics": {"product": {"attempted": {"all": scores}}}}
        events = benchmark_events(
            {
                "performance": {"product": {"p95_ms": 10.25, "CANARY": 99}},
                "slices": {"synthetic": bucket, "CANARY": bucket},
            }
        )
        telemetry.record_benchmark("dev-123456789abc", events)
        assert spans[3:] == [
            ("benchmark", None),
            ("performance.product", {"p95_ms": 10.25}),
            ("synthetic.product.event", {"f1": 0.0, "fp": 2}),
        ]
        assert telemetry._mask(data="CANARY") is None
        assert telemetry._mask(data={"user": "CANARY", "processed": True, "ms": float("nan")}) is None
        assert "CANARY" not in caplog.text
        assert json.loads(caplog.records[-1].message)["timings"][0][1]["ms"] == 11.25
    finally:
        telemetry._client.cache_clear()


async def test_only_caddy_can_set_forwarded_rate_limit_address():
    compose = Path("compose.yaml").read_text()
    assert 'ipv4_address: "${EDGE_PREFIX:-172.30.243}.14"' in compose
    assert 'FORWARDED_ALLOW_IPS: "${EDGE_PREFIX:-172.30.243}.14"' in compose
    sessions = Sessions(60)

    async def check(scope, receive, send):
        sessions.limit(Request(scope))

    caddy = "172.30.243.14"
    proxy = ProxyHeadersMiddleware(check, trusted_hosts=caddy)
    for peer, client in [(caddy, "192.0.2.1"), (caddy, "192.0.2.2"), ("172.30.243.3", "192.0.2.3")]:
        scope = {
            "type": "http",
            "client": (peer, 4321),
            "headers": [(b"x-forwarded-for", client.encode())],
        }
        await proxy(scope, None, None)
    assert set(sessions.rates) == {"192.0.2.1", "192.0.2.2", "172.30.243.3"}
