"""Whole-history structured generation. There is no remote inference path."""

import hashlib
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from .validation import Invalid, validate
from .wire import grammar, thread_grammar, unpack, unpack_threads

MODEL = "Qwen3-4B-Instruct-2507 · UD-Q4_K_XL"
MODEL_SHA = "4bbe1f2f8ebe69fad3be8e15d69f220b06448a9dd26f82d7d81cce88ebfc39fd"
CONFIG = json.loads(Path("configs/demo.json").read_text())
PROMPT = Path("prompts/analyze.txt").read_text() + Path("prompts/v16.txt").read_text()
IRC_PROMPT = Path("prompts/irc.txt").read_text()
VERSION = "v16-" + hashlib.sha256(PROMPT.encode()).hexdigest()[:10]


def endpoint() -> str:
    url = os.environ.get("LLAMA_URL", "http://127.0.0.1:18089")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "::1", "llama"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Ожидается локальный адрес llama-server.")
    return url


async def ready() -> bool:
    try:
        async with httpx.AsyncClient(base_url=endpoint(), trust_env=False, timeout=2) as client:
            return (await client.get("/health")).status_code == 200
    except (ValueError, httpx.HTTPError):
        return False


def request_messages(
    messages: list[dict], catalog: list[str], fixed: list[list[int]] | None, irc: bool, reason: str
) -> list[dict]:
    system = IRC_PROMPT if irc else PROMPT
    if fixed is not None:
        system += (
            "\nThe case memberships are fixed. Use exactly these complete sets of positions. Extract events within each set.\n"
            + json.dumps({f"case_{i}": group for i, group in enumerate(fixed, 1)})
        )
    if reason:
        system += f"\nPrevious output rejected ({reason}). Return the full corrected JSON. Copy evidence literally, ensure coverage and use compact JSON."
        if reason.startswith("unknown_case"):
            system += "\nAn ID was missing in the cases array. Use only numbered IDs goal_1, goal_2, etc. Give every independent goal a distinct number and list each used ID exactly once."
    rows = [[msg[k] for k in ("m", "timestamp", "role", "reply_to", "text")] for msg in messages]
    # Escape special token delimiters inside the untrusted string, retaining reversible JSON.
    chat = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "CATALOG " + json.dumps(catalog) + "\nCHAT " + chat},
    ]


async def _generate(
    client: httpx.AsyncClient, request: list[dict], constraints: dict, stats: dict
) -> str:
    async def post(path: str, **payload) -> dict:
        return (await client.post(path, json=payload)).raise_for_status().json()

    props = (await client.get("/props")).raise_for_status().json()
    ctx = props["default_generation_settings"]["n_ctx"]
    rendered = (await post("/apply-template", messages=request))["prompt"]
    tokens = (await post("/tokenize", content=rendered, add_special=True, parse_special=True))["tokens"]
    stats.update(context=ctx, server=props.get("build_info"), prompt_tokens=len(tokens))
    reserve = CONFIG["max_output_tokens_initial"]
    if len(tokens) + reserve > ctx:
        raise Invalid("context_limit")
    result = await post(
        "/completion",
        prompt=tokens,
        **constraints,
        n_predict=reserve,
        temperature=0,
        seed=42,
        cache_prompt=False,
    )
    stats["input_tokens"] += len(tokens)
    stats["output_tokens"] += result["tokens_predicted"]
    stats["attempts"].append(
        {
            "input_tokens": len(tokens),
            "output_tokens": result["tokens_predicted"],
            "stop": result["stop_type"],
            "timing": result["timings"],
        }
    )
    if result["stop_type"] == "limit" or result.get("truncated"):
        raise Invalid("output_limit")
    return result["content"]


async def extract(
    client: httpx.AsyncClient,
    messages: list[dict],
    catalog: list[str],
    trace: list[dict],
    fixed: list[list[int]] | None = None,
    irc: bool = False,
) -> dict:
    stats = dict(
        stage="extract", input_tokens=0, output_tokens=0, retries=0, invalid_json=0, attempts=[], ms=0.0
    )
    trace.append(stats)
    constraints = {"grammar": thread_grammar(len(messages)) if irc else grammar(messages, fixed)}
    reason = ""
    for attempt in range(CONFIG["schema_retries"] + 1):
        request = request_messages(messages, catalog, fixed, irc, reason)
        if not irc and fixed is None and reason.startswith("unknown_case"):
            constraints = {"grammar": grammar(messages, numbered=True)}
        if attempt == 0:
            stats["input_hash"] = hashlib.sha256(json.dumps(request).encode()).hexdigest()
        stats["retries"] = attempt
        start = perf_counter()
        try:
            try:
                raw = await _generate(client, request, constraints, stats)
            except (httpx.HTTPError, KeyError, TypeError, json.JSONDecodeError) as exc:
                stats["code"] = "model_unavailable"
                raise Invalid("model_unavailable") from exc
            finally:
                stats["ms"] += (perf_counter() - start) * 1000
            checked = perf_counter()
            try:
                try:
                    data = json.loads(raw)
                except (ValueError, RecursionError) as exc:
                    stats["invalid_json"] += 1
                    raise Invalid("invalid_json") from exc
                raw_output = (unpack_threads if irc else unpack)(data, len(messages))
                output = validate(raw_output, messages, irc=irc, fixed=fixed)
                stats["code"] = "ok"
                return output
            finally:
                trace.append({"stage": "validate", "ms": (perf_counter() - checked) * 1000})
        except Invalid as exc:
            reason = str(exc)
            stats["code"] = exc.code
            if stats["attempts"]:
                stats["attempts"][-1]["rejection"] = reason
            if attempt or exc.code in ("context_limit", "model_unavailable"):
                raise
    raise AssertionError("Unreachable")
