"""Validation and exact evidence projection. No semantic inference in this module."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = json.loads(Path("configs/extraction.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
POSITION = {"type": "integer", "minimum": 1}
GROUP = {"type": "array", "items": POSITION, "minItems": 1}
THREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "threads": {"type": "array", "items": GROUP},
        "unassigned": {"type": "array", "items": POSITION},
    },
    "required": ["threads", "unassigned"],
    "additionalProperties": False,
}
THREAD_VALIDATOR = Draft202012Validator(THREAD_SCHEMA)
_WORD = re.compile(r"[^\W_]+")


class Invalid(ValueError):
    """Safe, bounded diagnostic suitable for a retry."""

    def __init__(self, code: str, m: int | None = None):
        self.code = code
        super().__init__(code + (f" at position {m}" if m is not None else ""))


def check(condition: object, code: str, m: int | None = None) -> None:
    if not condition:
        raise Invalid(code, m)


def _mask_ranges(text: str, quotes: list[str], m: int) -> list[tuple[int, int]]:
    spans = []
    for q in quotes:
        check(q in text, "invalid_redaction", m)
        cursor = text.find(q)
        while cursor != -1:
            spans.append((cursor, cursor + len(q)))
            cursor = text.find(q, cursor + 1)
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _project(msg: dict, events: list[dict], quotes: list[str]) -> dict:
    text, m = msg["text"], msg["m"]
    spans = _mask_ranges(text, quotes, m)
    marker = "[PII]"
    output = text
    for lo, hi in reversed(spans):
        output = output[:lo] + marker + output[hi:]

    def offset(x: int, right: bool = False) -> int:
        delta = 0
        for a, b in spans:
            if a < x < b:
                return a + delta + (len(marker) if right else 0)
            if b <= x:
                delta += len(marker) - (b - a)
        return x + delta

    for e in events:
        q = e["quote"]
        start = text.find(q)
        check(start >= 0, "quote_not_verbatim", m)
        check(e["due_text"] in q, "deadline_outside_evidence", m)
        ambiguous = text.find(q, start + 1) != -1
        lo, hi = offset(start), offset(start + len(q), True)
        q = output[lo:hi]
        ambiguous |= output.find(q) != lo or output.find(q, lo + 1) != -1
        if ambiguous:
            lo, hi, q = 0, len(output), output
        check(e["due_text"] in q, "deadline_not_verbatim", m)
        check(not e["due_text"] or e["act"] == "promise_update", "deadline_without_promise", m)
        actor = msg["role"]
        check(
            e["act"] not in {"promise_update", "announce_handoff"} or actor == "agent",
            "invalid_speaker",
            m,
        )
        check(e["act"] != "reminder" or actor == "customer", "invalid_speaker", m)
        e.update(actor=actor, start=lo, end=hi, quote=q, ambiguous=ambiguous)
    return {**msg, "text": output}


def _positions(values: list[int], size: int) -> None:
    check(all(type(x) is int and 1 <= x <= size for x in values), "position_out_of_range")
    check(len(set(values)) == len(values), "duplicate_positions")
    values.sort()


def _spells(key: str, quote: str) -> bool:
    """Whether the words of a redacted quote appear as whole words of an identifier."""
    words, phrase = _WORD.findall(key.casefold()), _WORD.findall(quote.casefold())
    size = len(phrase)
    return bool(phrase) and any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


def validate(
    raw: dict, messages: list[dict], *, fixed: list[list[int]] | None = None, irc: bool = False
) -> dict:
    """Return only masked, supported output. Input JSON is consumed in place."""
    size = len(messages)
    check((THREAD_VALIDATOR if irc else VALIDATOR).is_valid(raw), "schema")
    if irc:
        cases = [
            dict(
                id=str(i),
                messages=g,
                events=[],
                goal="",
                process="thread",
                status="unknown",
                status_evidence=[],
            )
            for i, g in enumerate(raw["threads"])
        ]
    else:
        cases = raw["cases"]
    check(len({c["id"] for c in cases}) == len(cases), "duplicate_case_id")
    seen: set[int] = set()
    by_m: dict[int, list[dict]] = defaultdict(list)
    hidden: dict[int, list[str]] = defaultdict(list)
    for r in raw.get("redactions", []):
        _positions([r["m"]], size)
        hidden[r["m"]].append(r["quote"])
    for c in cases:
        _positions(c["messages"], size)
        seen.update(c["messages"])
        _positions(c["status_evidence"], size)
        check(set(c["status_evidence"]) <= set(c["messages"]), "status_outside_case")
        for e in c["events"]:
            m = e["m"]
            check(type(m) is int and m in c["messages"], "event_outside_case", m)
            check(e["quote"].strip(), "empty_quote", m)
            by_m[m].append(e)
        supported = {"resolved": "report_resolution", "cancelled": "cancel"}.get(c["status"])
        if supported and not any(
            e["m"] in c["status_evidence"] and e["act"] == supported for e in c["events"]
        ):
            c.update(status="unknown", status_evidence=[])
        c["events"].sort(key=lambda e: e["m"])
        # Case IDs and subjects are fixed labels. A process or object is a snake_case key
        # that the model words itself: hide it only when it spells out a redacted phrase.
        for quotes in hidden.values():
            for q in quotes:
                c["goal"] = c["goal"].replace(q, "[PII]")
                for item, field in [(c, "process"), *[(e, "object") for e in c["events"]]]:
                    if _spells(item[field], q):
                        item[field] = "unknown"
    check(len({c["id"] for c in cases}) == len(cases), "duplicate_case_id")
    unassigned = raw["unassigned"]
    _positions(unassigned, size)
    check(not set(unassigned) & seen, "assigned_and_unassigned")
    missing = set(range(1, size + 1)) - seen - set(unassigned)
    if missing:
        raise Invalid("uncovered", min(missing))
    if fixed is not None:
        check(
            Counter(tuple(c["messages"]) for c in cases) == Counter(tuple(sorted(g)) for g in fixed),
            "fixed_membership_changed",
        )
    result = [_project(msg, by_m[msg["m"]], hidden[msg["m"]]) for msg in messages]
    # The same request for a single field of a single subject within a single
    # source turn is one step. Preserve the union's enclosing literal span.
    for case in cases:
        requests: dict[tuple, dict] = {}
        retained = []
        for event in case["events"]:
            key = (event["m"], event["object"], event["subject"])
            if event["act"] == "request" and event["actor"] == "agent":
                if prior := requests.get(key):
                    lo = min(prior["start"], event["start"])
                    hi = max(prior["end"], event["end"])
                    prior.update(
                        start=lo,
                        end=hi,
                        quote=result[event["m"] - 1]["text"][lo:hi],
                        ambiguous=prior["ambiguous"] or event["ambiguous"],
                    )
                    continue
                requests[key] = event
            retained.append(event)
        case["events"] = retained
    return {"messages": result, "cases": cases, "unassigned": unassigned}


def catalog_keys(chat: dict) -> list[str]:
    keys = []
    for case in chat["cases"]:
        for key in (case["process"], *(e["object"] for e in case["events"])):
            if re.fullmatch("[a-z]+(?:_[a-z]+)*", key) and key != "unknown" and key not in keys:
                keys.append(key)
    return keys
