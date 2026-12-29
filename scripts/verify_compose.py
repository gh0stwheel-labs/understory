"""Run inside the app container after local deployment. No external requests."""

import json
import os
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
    preview = client.post("/imports", json={"text": "customer: " + token}).raise_for_status().json()
    key = preview["id"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        row = db.execute("SELECT * FROM imports WHERE id=%s", (key,)).fetchone()
        assert row and token not in json.dumps(row)
        client.delete("/imports/" + key).raise_for_status()
        assert not db.execute("SELECT * FROM imports WHERE id=%s", (key,)).fetchone()
print("Image boundary, model readiness, PostgreSQL counters and immediate deletion verified.")
