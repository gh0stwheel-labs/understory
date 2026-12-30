"""Shared product runner. Reference data and offline experiment logic stay out."""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

import httpx

from .importer import aware, mask_chat
from .model import MODEL, MODEL_SHA, VERSION, endpoint, extract, ready
from .validation import Invalid, catalog_keys

__all__ = ["analyze", "ready"]
logger = logging.getLogger(__name__)


def prepare_chat(source: dict, roles: dict, as_of: str | None, irc: bool = False) -> dict:
    if as_of is not None and not aware(as_of):
        raise ValueError("Укажите полную дату с часовым поясом.")
    messages = source["messages"]
    reliable = all(aware(m["timestamp"]) for m in messages)
    cutoff = aware(as_of)
    if cutoff and not reliable:
        raise Invalid("missing_time")
    result = []
    for msg in messages:
        role = roles.get(msg["role"], msg["role"])
        if not irc and role not in ("customer", "agent"):
            raise ValueError("Укажите роли всех участников.")
        if cutoff and datetime.fromisoformat(msg["timestamp"]) > cutoff:
            continue
        result.append({**msg, "role": role, "timestamp": msg["timestamp"] if reliable else None})
    if not result:
        raise Invalid("empty_prefix")
    for item in result:
        if item["reply_to"] and item["reply_to"] > len(result):
            item["reply_to"] = None
    return dict(
        id=source["id"],
        messages=mask_chat(result),
        as_of=as_of or result[-1]["timestamp"],
        complete_window=bool(source.get("complete_window") and reliable),
    )


async def analyze(
    parsed: dict,
    roles: dict[str, str] | None = None,
    as_of: str | None = None,
    progress: Callable[[int, int], None] | None = None,
    previous: dict | None = None,
    *,
    fixed: list[list[int]] | None = None,
    irc: bool = False,
) -> dict[str, Any]:
    """Recompute aggregates from successful chats, never from excluded evidence."""
    from .mining import mine

    inputs = parsed["chats"]
    if (fixed is not None or irc) and len(inputs) != 1:
        raise ValueError("Evaluation modes require one chat")
    trace = list(parsed.get("trace", []))
    errors = []
    old = {c["id"]: c for c in previous["chats"]} if previous else {}
    if as_of and any(c["as_of"] != as_of for c in old.values()):
        # A previous catalog can encode vocabulary introduced after this cutoff.
        old.clear()
    chats = []
    catalog: list[str] = []
    async with httpx.AsyncClient(base_url=endpoint(), timeout=1200, trust_env=False) as client:
        for i, source in enumerate(inputs, 1):
            before = old.get(source["id"])
            try:
                start = perf_counter()
                # Masking a full-size import is CPU-bound. Keep the single worker responsive.
                chat = await asyncio.to_thread(
                    prepare_chat, source, roles or {}, as_of or source.get("as_of"), irc
                )
                trace.append(dict(stage="mask", ms=(perf_counter() - start) * 1000))
                vocab = before["catalog"] if before else catalog.copy()
                if (
                    before
                    and chat["messages"] == before["messages"]
                    and chat["as_of"] == before["as_of"]
                    and chat["complete_window"] == before.get("complete_window", False)
                    and previous["version"] == VERSION
                ):
                    chat = before
                    trace.append(dict(stage="reuse", ms=0.0))
                else:
                    chat.update(await extract(client, chat["messages"], vocab, trace, fixed, irc))
                    chat["catalog"] = vocab
                chats.append(chat)
                catalog = list(dict.fromkeys(catalog + catalog_keys(chat)))[:64]
            except Invalid as exc:
                errors.append({"id": source["id"], "code": exc.code})
            if progress:
                progress(i, len(inputs))
    start = perf_counter()
    mining = {} if irc else await asyncio.to_thread(mine, chats)
    trace.append(dict(stage="mine", ms=(perf_counter() - start) * 1000))
    start = perf_counter()
    report = dict(
        chats=chats,
        mining=mining,
        errors=errors,
        trace=trace,
        model=MODEL,
        model_sha256=MODEL_SHA,
        created_at=datetime.now(UTC).isoformat(),
        version=VERSION,
    )
    trace.append(dict(stage="report", ms=(perf_counter() - start) * 1000))
    from .telemetry import record

    await asyncio.to_thread(record, trace, len(chats), len(errors))
    return report
