"""Run inside the app container after local deployment. No external requests."""

import json
import os
import sys
import time
from pathlib import Path

import httpx
import psycopg

assert {p.name for p in Path("fixtures").iterdir()} == {
    "mixed-50.csv",
    "understory-demo.csv",
    "rental.csv",
}
assert not any(Path(".").glob("**/*.gold.json"))
assert not Path("bench").exists()
assert not Path(".env").exists()
token = "DoNotStoreSentinel179"
with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as client:
    assert client.get("/readyz").raise_for_status().json() == {"status": "ok"}
    csrf = client.get("/session").raise_for_status().json()["csrf"]
    client.headers["cookie"] = "; ".join(f"{x.name}={x.value}" for x in client.cookies.jar)
    client.headers["X-CSRF-Token"] = csrf
    sample = f"customer: Когда будет готова справка {token}?\nagent: Сообщу через 10 минут."
    preview = client.post("/imports", json={"text": sample}).raise_for_status().json()
    key = preview["id"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        endpoint = f"/imports/{key}"
        try:
            row = db.execute("SELECT * FROM imports WHERE id=%s", (key,)).fetchone()
            assert row and token not in json.dumps(row)
            if "--live" in sys.argv:
                start = time.monotonic()
                run = client.post(endpoint + "/runs", json={}).raise_for_status().json()
                path = "/runs/" + run["id"]
                while run["state"] in {"queued", "running"}:
                    assert time.monotonic() - start < 600, "Live check timed out"
                    time.sleep(1)
                    run = client.get(path).raise_for_status().json()
                assert run["state"] == "ready", run["state"]
                print("Seconds to observed ready", time.monotonic() - start)
                export = client.get(path + "/report").raise_for_status()
                assert export.json()["message_count"] == 2 and token not in export.text
                row = db.execute("SELECT * FROM runs WHERE id=%s", (run["id"],)).fetchone()
                assert row and token not in json.dumps(row)
                with httpx.Client(base_url=client.base_url, trust_env=False) as outsider:
                    assert outsider.get(path + "/report").status_code == 401
        finally:
            client.delete(endpoint).raise_for_status()
        assert not db.execute("SELECT * FROM imports WHERE id=%s", (key,)).fetchone()
        if "--live" in sys.argv:
            assert not db.execute("SELECT * FROM runs WHERE id=%s", (run["id"],)).fetchone()
            assert client.get(path + "/report").status_code == 404
print("Image boundary, model readiness, PostgreSQL counters and immediate deletion verified.")
