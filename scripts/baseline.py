"""Reproduce the original one-pass response on public development fixtures only."""

import csv
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jsonschema

dest = Path(sys.argv[1])
dest.mkdir(parents=True, exist_ok=False)
prompt = Path("prompts/analyze.txt").read_text()
schema = json.loads(Path("configs/extraction.schema.json").read_text())
client = httpx.Client(base_url="http://127.0.0.1:18089", timeout=900, trust_env=False)
server = json.loads(Path(".local/server.json").read_text())
props = client.get("/props").raise_for_status().json()


def call(path, **data):
    return client.post(path, json=data).raise_for_status().json()


def run(name, rows):
    data = [
        {"role": "system", "content": prompt},
        {
            "role": "user",
            "content": "CATALOG []\nCHAT "
            + json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
        },
    ]
    rendered = call("/apply-template", messages=data)["prompt"]
    tokens = call("/tokenize", content=rendered, add_special=True, parse_special=True)["tokens"]
    assert len(tokens) + 8192 <= server["ctx"]
    start = time.monotonic()
    result = call(
        "/completion",
        prompt=tokens,
        json_schema=schema,
        n_predict=8192,
        temperature=0,
        seed=42,
        cache_prompt=False,
    )
    seconds = time.monotonic() - start
    summary = dict(
        created_at=datetime.now(UTC).isoformat(),
        server=props.get("build_info"),
        ctx=server["ctx"],
        cold_start_ms=server["cold_start_ms"],
        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        input_tokens=len(tokens),
        output_tokens=result["tokens_predicted"],
        wall_s=seconds,
        timing=result["timings"],
        stop=result["stop_type"],
    )
    (dest / f"{name}.txt").write_text(result["content"])
    try:
        obj = json.loads(result["content"])
        jsonschema.validate(obj, schema)
        summary.update(
            schema_valid=True,
            groups=[c["messages"] for c in obj["cases"]],
            unassigned=obj["unassigned"],
            events=sum(len(c["events"]) for c in obj["cases"]),
        )
    except (json.JSONDecodeError, jsonschema.ValidationError):
        summary["schema_valid"] = False
    (dest / f"{name}.json").write_text(json.dumps(summary, indent=2))
    print(summary, flush=True)


for language, turns in [
    ("ru", ["Где мой груз?", "Отвечу через 10 минут."]),
    ("en", ["Where is my shipment?", "I will update you within 10 minutes."]),
]:
    run(language, [[1, None, "customer", None, turns[0]], [2, None, "agent", 1, turns[1]]])
ids = {}
with Path("fixtures/mixed-50.csv").open() as f:
    rows = [
        [
            int(x["message_id"]),
            x["timestamp"],
            x["role"],
            int(x["reply_to"]) if x["reply_to"] else None,
            re.sub(
                r"\b[A-Z]+-\d+\b", lambda m: ids.setdefault(m[0], f"[ORDER_{len(ids) + 1}]"), x["text"]
            ),
        ]
        for x in csv.DictReader(f)
    ]
run("mixed", rows)
