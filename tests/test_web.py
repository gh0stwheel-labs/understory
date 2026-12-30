"""Exercise the private boundary without loading weights or using external services."""

import asyncio
import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from understory import pipeline
from understory.mining import mine
from understory.web import app, pages
from understory.web.service import Store

TEXT = "Клиент: <script>private-sentinel</script> user@example.org\nОператор: Здравствуйте!"
OWNER = "test-owner"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/metadata.sqlite")


@pytest.fixture
def client():
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def test_home_and_reports_keep_evaluation_off_the_web(client):
    home = client.get("/").text
    assert "Paste text or upload a file" in home and "finding-title" not in home
    assert 'href="/ontology"' in home
    for path in ("/upload", "/demo/mixed", "/demo/finance", "/demo/rental"):
        assert f'href="{path}"' in home
        page = client.get(path + "?view=method")
        assert page.status_code == 200
        for token in ("/benchmarks", "Как посчитано", "Готовый расчёт", "view=method"):
            assert token not in page.text
    for path in ("/benchmarks", "/benchmarks/development", "/benchmarks/metrics.json"):
        assert client.get(path).status_code == 404


@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize("dataset", ["rental", "mixed", "finance"])
def test_export_uses_every_route_and_only_structured_evidence(client, lang, dataset):
    path = f"/demo/{dataset}?lang={lang}"
    page = client.get(path + "&view=chat")
    assert 'data-format="pdf"' in page.text and 'data-format="json"' in page.text
    response = client.get(path + "&part=report&view=actions")
    assert response.headers["content-type"] == "application/json"
    overview = response.json()
    board = response.context["board"]
    assert overview["general"]["routes"] == json.loads(json.dumps(board["routes"]))
    assert overview["recommendations"] == json.loads(json.dumps(board["findings"]))
    assert overview["totals"]["cases"] == len(overview["cases"]) == len(board["cases"])
    for data, row in zip(overview["cases"], board["cases"], strict=True):
        assert data["chat"] == row["chat"] + 1
        assert data["case_in_chat"] == row["index"] + 1
        assert data["messages"] == list(row["positions"])
        assert "goal" not in data
        for event in data["events"]:
            assert set(event) == {"message", "timestamp", "role", "action", "object"}
    for i in range(overview["totals"]["processes"]):
        response = client.get(path + f"&part=report&process={i}")
        scope = response.json()
        assert scope["index"] == i
        assert scope["routes"] == json.loads(json.dumps(response.context["board"]["routes"]))
        assert scope["created_at"] == overview["created_at"]
        batch = overview["maps"][i]
        for key in ("members", "skipped", "name"):
            assert batch[key] == scope[key]
        for group, single in zip(batch["routes"], scope["routes"], strict=True):
            assert [overview["general"]["activities"][k] for k in group["path"]] == [
                response.context["board"]["activities"][k] for k in single["path"]
            ]
            for key in ("cases", "timed", "median"):
                assert group[key] == single[key]


def login(client):
    response = client.get("/session")
    cookie = response.headers["set-cookie"].lower()
    assert all(attr in cookie for attr in ("secure", "httponly", "samesite=lax"))
    client.headers["X-CSRF-Token"] = response.json()["csrf"]


def test_language_survives_navigation_without_altering_evidence_or_route_identity(client):
    for path in ("/", "/upload", "/ontology", "/demo/mixed", "/?lang=invalid"):
        page = client.get(path, headers={"Accept-Language": "ru"})
        assert page.headers["content-language"] == "en"
        assert '<html lang="en">' in page.text
    before = client.get("/demo/mixed?lang=ru")
    assert before.headers["content-language"] == "ru"
    after = client.get("/demo/mixed?lang=en")
    assert after.headers["content-language"] == "en"
    assert before.context["board"]["members"] == after.context["board"]["members"]
    assert [v["path"] for v in before.context["board"]["routes"]] == [
        v["path"] for v in after.context["board"]["routes"]
    ]
    assert before.context["result"]["chats"] == after.context["result"]["chats"]
    assert "Chat analysis" in client.get("/").text
    assert "Process ontology" in client.get("/ontology").text
    assert "Show full chat" in client.get("/demo/finance?view=chat").text
    assert "Paste chat messages" in client.get("/upload").text
    login(client)
    err = client.post("/imports", json={"text": "No roles"})
    assert err.json()["detail"] == "Start line 1 with a role and a colon."
    assert "Загрузить чаты" in client.get("/upload?lang=ru").text
    assert "Вставить текст" in client.get("/").text


def test_ontology_respects_owner_expiry_and_deletion(client, monkeypatch):
    from test_mining import FILE, chat

    async def analysis(*args, **kwargs):
        return _report([chat(FILE, process="private_process")])

    monkeypatch.setattr(pipeline, "analyze", analysis)
    login(client)
    for expire in (False, True):
        key = client.post("/imports", json={"text": TEXT}).json()["id"]
        run = client.post(f"/imports/{key}/runs", json={}).json()["id"]
        page = client.get("/ontology")
        assert "private_process" in page.text
        assert f"/r/{run}?process=0&amp;activity=0" in page.text
        assert "private-sentinel" not in page.text
        export = f"/r/{run}?part=report&view=actions"
        response = client.get(export)
        assert response.json()["cases"][0]["process"] == "private_process"
        assert "no-store" in response.headers["cache-control"]
        for token in (key, run, FILE[3], "private-sentinel", "example.org", "Test"):
            assert token not in response.text
        original = client.cookies
        client.cookies = {}
        assert "private_process" not in client.get("/ontology").text
        assert client.get(export).status_code == 401
        client.cookies = original
        if expire:
            app.state.store.imports[key].expires_at = 0
        else:
            assert client.delete(f"/imports/{key}").status_code == 200
        assert "private_process" not in client.get("/ontology").text
        assert client.get(export).status_code == 404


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
    export = client.get(f"/r/{run}?view=actions&part=report")
    assert export.json()["general"] is None
    assert export.json()["cases"] == []
    assert export.json()["totals"]["excluded_chats"] == 1
    page = client.get(f"/r/{run}?view=chat")
    assert page.status_code == 200
    assert "private-sentinel" in page.text and "<script>private-sentinel" not in page.text
    assert "no-store" in page.headers["cache-control"]
    assert "object-src 'none'" in page.headers["content-security-policy"]
    metadata = sqlite3.connect(tmp_path / "metadata.sqlite")
    for table in ["runs", "imports"]:
        records = str(metadata.execute(f"SELECT * FROM {table}").fetchall())
        for secret in ["private-sentinel", "secret-id", "example.org"]:
            assert secret not in records and secret not in aggregate.text and secret not in export.text
    assert f'href="/r/{run}"' in client.get("/").text
    initial = client.cookies
    client.cookies = {}
    login(client)
    assert run not in client.get("/").text
    for url in (f"/runs/{run}", f"/runs/{run}/report", f"/r/{run}", f"/r/{run}?part=report"):
        assert client.get(url).status_code == 404
    assert client.post(f"/runs/{run}/cancel").status_code == 404
    client.cookies = initial
    login(client)
    client.delete(f"/imports/{key}")
    assert client.get(f"/r/{run}").status_code == 404
    assert metadata.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    metadata.close()


async def test_single_slot_cancellation_and_late_arrival(monkeypatch):
    monkeypatch.setenv("QUEUE_LIMIT", "3")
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
    response = client.get("/demo/mixed?lang=ru")
    board = response.context["board"]
    findings = {f["state"]: f for f in board["findings"]}
    assert "30 мин" in findings["unobserved"]["summary"]
    assert "17" in findings["late"]["summary"]
    assert any("10:47" in detail for detail in findings["late"]["details"])
    assert client.get("/demo/mixed?process=1").context["board"]["findings"] == []
    chat = client.get("/demo?view=chat&case=0")
    assert 'id="m7"' in chat.text and 'id="m8"' not in chat.text
    assert 'id="m18"' in chat.text
    assert 'class="t0"' in chat.text and 'class="t1"' in chat.text


def test_large_file_stays_in_memory(client, monkeypatch):
    import tempfile

    login(client)
    monkeypatch.setattr(
        tempfile.SpooledTemporaryFile,
        "rollover",
        lambda self: pytest.fail("Unmasked upload touched disk"),
    )
    text = ("customer: " + "x" * 3500 + "\n") * 320
    result = client.post("/imports", files={"file": ("sample.txt", text.encode())})
    assert result.status_code == 200
    assert result.json()["preview"]["message_count"] == 320


def test_restart_invalidates_old_cookie_and_preview(monkeypatch, tmp_path):
    origin = "https://testserver"
    with TestClient(app, base_url=origin) as client:
        login(client)
        item = client.post("/imports", json={"text": TEXT}).json()
        token, csrf = client.cookies, client.headers["X-CSRF-Token"]
    with TestClient(app, base_url=origin) as client:
        client.cookies = token
        client.headers["X-CSRF-Token"] = csrf
        assert client.post("/imports/" + item["id"] + "/runs", json={}).status_code == 401
        login(client)
        assert client.post("/imports/" + item["id"] + "/runs", json={}).status_code == 404
        with sqlite3.connect(tmp_path / "metadata.sqlite") as db:
            assert db.execute("SELECT COUNT(*) FROM imports").fetchone()[0] == 0


def test_upload_metadata_and_failure_diagnostics_do_not_leak(client, monkeypatch, caplog):
    async def fail(*args, **kwargs):
        raise RuntimeError("private-sentinel")

    monkeypatch.setattr(pipeline, "analyze", fail)
    login(client)
    imported = client.post("/imports", json={"text": TEXT}).json()
    start = f"/imports/{imported['id']}/runs"
    assert client.post(start, json={"as_of": "2026-01-02"}).status_code == 422
    assert client.post(start, json={"complete_window": True}).status_code == 422
    run = client.post(start, json={}).json()["id"]
    status = client.get("/runs/" + run)
    assert status.json()["state"] == "failed"
    assert "private-sentinel" not in caplog.text + status.text
    assert client.get("/runs/" + run + "/report").status_code == 409


def test_revision_reuses_exact_prior_catalog_and_cutoff(client, monkeypatch):
    from test_mining_mixed import mixed

    from understory.web import api

    source = mixed()
    source["catalog"] = ["transfer_status"]
    snapshot = _report([source])
    captured = []

    async def analyze(parsed, previous, **kwargs):
        captured.append((parsed, previous))
        return _report([])

    monkeypatch.setattr(api, "snapshot", lambda _: snapshot)
    monkeypatch.setattr(pipeline, "analyze", analyze)
    login(client)
    path = "/revise/demo/mixed"
    assert (
        client.post(path, json={"changes": [{"chat": 0, "m": 51, "text": "extra"}]}).status_code == 422
    )
    edited = "Проверьте заказ OP-533."
    response = client.post(path, json={"changes": [{"chat": 0, "m": 1, "text": edited}]})
    assert response.status_code == 200
    incoming = captured[0][0]["chats"][0]
    assert incoming["messages"][0]["text"] == "Проверьте заказ [ORDER_1]."
    assert incoming["as_of"] == source["as_of"]
    assert captured[0][1]["chats"][0]["catalog"] == ["transfer_status"]
    assert source["messages"][0]["text"] != edited
    assert client.post(path, json={}).status_code == 200
    assert captured[1][1] is None


def test_readiness_and_input_errors(client, monkeypatch):
    async def offline():
        return False

    monkeypatch.setattr(pipeline, "ready", offline)
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503
    assert client.get("/examples/rental.csv").content == Path("fixtures/rental.csv").read_bytes()
    assert client.get("/examples/expected.json").status_code == 404
    assert client.get("/benchmarks/predictions.jsonl").status_code == 404
    assert client.get("/benchmarks?file=..%2Fprivate").status_code == 404
    login(client)
    assert client.post("/imports", files={"file": ("archive.zip", b"not-supported")}).status_code == 415
    assert client.post("/imports", json={"text": "invalid", "kind": "txt"}).status_code == 422
    assert client.post("/imports", json={"text": TEXT, "model_path": "file"}).status_code == 422


def test_exact_percent_and_unicode_boundaries():
    from understory.web.presentation import fragments, percent

    assert percent(1, 3) == "33 1/3 %"
    assert percent(3, 6) == "50 %"
    assert percent(0, 0) == "не определена"
    pieces = fragments("🎫 café ☕", [(1, {"start": 0, "end": 5}), (0, {"start": 2, "end": 6})])
    assert pieces == [("🎫 ", [1]), ("caf", [0, 1]), ("é", [0]), (" ☕", [])]


async def test_delete_all_invalidates_in_flight_preview(monkeypatch):
    import threading

    store = Store()
    started = threading.Event()
    finished = threading.Event()

    def delayed(data: bytes, kind: str):
        started.set()
        assert finished.wait(5)
        return Store._parse(data, kind)

    monkeypatch.setattr(store, "_parse", delayed)
    task = asyncio.create_task(store.upload(OWNER, TEXT.encode(), "txt"))
    assert await asyncio.to_thread(started.wait, 5)
    store.delete_all(OWNER)
    finished.set()
    with pytest.raises(HTTPException) as exc:
        await task
    assert exc.value.status_code == 410
    assert not store.imports and not store.reading
    await store.close()


def test_one_client_address_cannot_use_the_whole_import_quota(client):
    upload = dict(content=TEXT.encode(), headers={"content-type": "text/plain"})
    login(client)
    assert [client.post("/imports", **upload).status_code for _ in range(8)] == [200] * 8
    client.cookies.clear()
    login(client)
    assert client.post("/imports", **upload).status_code == 429


async def test_import_quota_of_one_client_address_leaves_room_for_others():
    store = Store()
    for i in range(8):
        store.create(f"session-{i}", TEXT.encode(), "txt", origin="192.0.2.1")
    with pytest.raises(HTTPException) as exc:
        store.create("session-8", TEXT.encode(), "txt", origin="192.0.2.1")
    assert exc.value.status_code == 429
    assert store.create("neighbour", TEXT.encode(), "txt", origin="192.0.2.2")["state"] == "preview"
    await store.close()


async def test_one_client_address_cannot_fill_the_analysis_queue(monkeypatch):
    monkeypatch.setenv("QUEUE_LIMIT", "4")
    store = Store()

    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "analyze", stalled)

    def begin(owner, origin):
        item = store.create(owner, TEXT.encode(), "txt", origin=origin)
        return store.start(owner, item["id"], {})

    begin("session-1", "192.0.2.1")
    begin("session-2", "192.0.2.1")
    with pytest.raises(HTTPException) as exc:
        begin("session-3", "192.0.2.1")
    assert exc.value.status_code == 429
    assert begin("neighbour", "192.0.2.2")["state"] == "queued"
    await store.close()


async def test_shared_queue_limit_still_applies_across_client_addresses(monkeypatch):
    monkeypatch.setenv("QUEUE_LIMIT", "1")
    store = Store()

    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "analyze", stalled)
    items = [
        store.create(f"session-{i}", TEXT.encode(), "txt", origin=f"192.0.2.{i}") for i in range(3)
    ]
    for i in range(2):
        store.start(f"session-{i}", items[i]["id"], {})
    with pytest.raises(HTTPException) as exc:
        store.start("session-2", items[2]["id"], {})
    assert exc.value.status_code == 429
    await store.close()


async def test_one_client_address_cannot_hold_every_upload_slot(monkeypatch):
    monkeypatch.setenv("QUEUE_LIMIT", "4")
    store = Store()

    async def stalled():
        await asyncio.Event().wait()

    held = [
        asyncio.create_task(store.upload(f"session-{i}", stalled, origin="192.0.2.1")) for i in range(2)
    ]
    await asyncio.sleep(0)
    with pytest.raises(HTTPException) as exc:
        await store.upload("session-3", stalled, origin="192.0.2.1")
    assert exc.value.status_code == 429
    other = await store.upload("neighbour", TEXT.encode(), "txt", origin="192.0.2.2")
    assert other["state"] == "preview"
    await store.close()
    await asyncio.gather(*held, return_exceptions=True)
