"""Exercise the private boundary without loading weights or using external services."""

import asyncio
import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from understory import pipeline
from understory.mining import mine
from understory.web import app, pages
from understory.web.security import telegram_owner
from understory.web.service import Store

TEXT = "Клиент: <script>private-sentinel</script> user@example.org\nОператор: Здравствуйте!"
OWNER = "tg:1001"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/metadata.sqlite")


@pytest.fixture
def client():
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def login(client):
    response = client.get("/session")
    cookie = response.headers["set-cookie"].lower()
    assert all(attr in cookie for attr in ("secure", "httponly", "samesite=lax"))
    client.headers["X-CSRF-Token"] = response.json()["csrf"]


def test_private_ownership_csrf_limits_and_masking(client):
    assert client.post("/imports", json={"text": TEXT}).status_code == 401
    client.get("/session")
    assert client.post("/imports", json={"text": TEXT}).status_code == 403
    login(client)
    response = client.post("/imports", json={"text": TEXT})
    assert response.status_code == 200
    key = response.json()["id"]
    assert "private-sentinel" not in response.text
    store = app.state.store
    assert "[EMAIL_1]" in store.imports[key].parsed["chats"][0]["messages"][0]["text"]
    assert "example.org" not in str(store.imports[key].parsed)
    assert (
        client.post("/imports", files={"file": ("test.txt", b"x" * (2 * 1024**2 + 1))}).status_code
        == 413
    )
    assert (
        client.post(
            "/imports", content=b"x" * (2 * 1024**2 + 1), headers={"Content-Type": "text/plain"}
        ).status_code
        == 413
    )
    assert client.post("/imports", json={"unexpected": "private-sentinel"}).status_code == 422
    file = Path("fixtures/result.json").read_bytes()
    item = client.post("/imports", files={"file": ("private-name.json", file)}).json()
    assert len(item["preview"]["participants"]) == 2
    assert client.post(f"/imports/{item['id']}/runs", json={}).status_code == 422
    with pytest.raises(HTTPException):
        store.delete("wrong-owner", key)
    original = client.cookies
    client.cookies = {}
    login(client)
    assert client.delete(f"/imports/{key}").status_code == 404
    assert client.post(f"/imports/{key}/runs", json={}).status_code == 404
    client.cookies = original
    login(client)
    assert client.delete(f"/imports/{key}").json() == {"deleted": True}
    assert client.delete(f"/imports/{key}").status_code == 404


def _report(chats: list, errors: list | None = None) -> dict:
    return {
        "chats": chats,
        "errors": errors or [],
        "trace": [{"stage": "extract", "ms": 0}],
        "created_at": "2026-01-01T00:00:00+00:00",
        "version": "test",
        "model": "test-only",
        "mining": mine(chats),
    }


def test_aggregate_never_leaks_text_and_deletion_invalidates_runs(client, monkeypatch, tmp_path):
    async def analysis(parsed, **kwargs):
        chat = parsed["chats"][0]
        return _report(
            [
                {
                    **chat,
                    "as_of": None,
                    "cases": [],
                    "unassigned": [1, 2],
                }
            ],
            [{"id": "secret-id", "code": "context_limit"}],
        )

    monkeypatch.setattr(pipeline, "analyze", analysis)
    login(client)
    key = client.post("/imports", json={"text": TEXT}).json()["id"]
    path = f"/imports/{key}/runs"
    run = client.post(path, json={}).json()["id"]
    assert client.post(path, json={}).json()["id"] == run
    assert client.get(f"/runs/{run}").json()["state"] == "partial"
    aggregate = client.get(f"/runs/{run}/report")
    assert aggregate.json()["message_count"] == 2
    page = client.get(f"/r/{run}?view=chat")
    assert page.status_code == 200
    assert "private-sentinel" in page.text and "<script>private-sentinel" not in page.text
    assert "no-store" in page.headers["cache-control"]
    assert "object-src 'none'" in page.headers["content-security-policy"]
    metadata = sqlite3.connect(tmp_path / "metadata.sqlite")
    for table in ["runs", "imports"]:
        records = str(metadata.execute(f"SELECT * FROM {table}").fetchall())
        for secret in ["private-sentinel", "secret-id", "example.org"]:
            assert secret not in records and secret not in aggregate.text
    initial = client.cookies
    client.cookies = {}
    login(client)
    for url in (f"/runs/{run}", f"/runs/{run}/report", f"/r/{run}"):
        assert client.get(url).status_code == 404
    assert client.post(f"/runs/{run}/cancel").status_code == 404
    client.cookies = initial
    login(client)
    client.delete(f"/imports/{key}")
    assert client.get(f"/r/{run}").status_code == 404
    assert metadata.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    metadata.close()


async def test_single_slot_cancellation_and_late_arrival(monkeypatch):
    monkeypatch.setenv("QUEUE_LIMIT", "1")
    store = Store()
    started = asyncio.Event()
    entered = []

    async def slow(*args, **kwargs):
        entered.append("start")
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # A worker that completes after cancellation must not recreate its result.
            return _report([])

    monkeypatch.setattr(pipeline, "analyze", slow)
    first, second, third = [store.create(OWNER, TEXT.encode(), "txt")["id"] for _ in range(3)]
    a = store.start(OWNER, first, {})
    b = store.start(OWNER, second, {})
    await started.wait()
    assert store.status(OWNER, a["id"])["state"] == "running"
    assert store.status(OWNER, b["id"])["state"] == "queued"
    assert len(entered) == 1
    with pytest.raises(HTTPException) as exc:
        store.start(OWNER, third, {})
    assert exc.value.status_code == 429
    store.cancel(OWNER, b["id"])
    store.delete(OWNER, first)
    await asyncio.sleep(0)
    assert a["id"] not in store.runs
    assert store.status(OWNER, b["id"])["state"] == "cancelled"
    assert not store.runs[b["id"]].result
    store.imports[second].expires_at = time.time() - 1
    with pytest.raises(HTTPException):
        store.retry(OWNER, b["id"])
    assert store.meta.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    await store.close()


def test_report_links_shared_messages_and_boundary(client, monkeypatch):
    from test_mining_mixed import mixed

    result = _report([mixed()])
    monkeypatch.setattr(pages, "snapshot", lambda _: result)
    assert "30 мин" in client.get("/").text
    response = client.get("/demo/mixed?card=1")
    assert all(t in response.text for t in ("10:11", "10:47", "17 мин"))
    for page in ("flow", "method", "issues", "chat"):
        assert client.get(f"/demo/rental?view={page}").status_code == 200
    for number in range(len(result["mining"]["cards"])):
        assert client.get(f"/demo/finance?card={number}").status_code == 200
    chat = client.get("/demo?view=chat&case=0")
    assert 'id="m7"' in chat.text and 'id="m8"' not in chat.text
    assert 'id="m18"' in chat.text
    assert 'class="t0"' in chat.text and 'class="t1"' in chat.text


def test_telegram_validity_and_freshness(monkeypatch):
    token = "12345:local-test-key"
    monkeypatch.setenv("BOT_TOKEN", token)

    def signed(timestamp):
        body = {"user": json.dumps({"id": 1001, "first_name": "test"}), "auth_date": str(timestamp)}
        content = "\n".join(f"{key}={body[key]}" for key in sorted(body))
        secret = hmac.digest(b"WebAppData", token.encode(), "sha256")
        body["hash"] = hmac.new(secret, content.encode(), hashlib.sha256).hexdigest()
        return urlencode(body)

    now = int(time.time())
    data = signed(now)
    assert telegram_owner(data) == OWNER
    for malformed in (data + "&user=foo", data + "x", signed(now - 301), signed(now + 60), "bogus"):
        with pytest.raises(HTTPException):
            telegram_owner(malformed)
