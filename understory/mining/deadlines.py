"""Deadline arithmetic and commitment state transitions on a single case."""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from itertools import groupby

from .core import UNKNOWN, Case, Row, Rows, entity_of, iso

_CLOCK = r"([0-9]{1,2}):([0-9]{2})"
_ABSOLUTE = (
    re.compile(rf"сегодня до {_CLOCK}"),
    re.compile(rf"до {_CLOCK} сегодня"),
    re.compile(rf"today by {_CLOCK}(?: ?(am|pm))?"),
    re.compile(rf"by {_CLOCK}(?: ?(am|pm))? today"),
)
_RELATIVE = re.compile(
    r"(?:через ([0-9]+) (?:минуту|минуты|минут)|(?:in|within) ([0-9]+) (minutes?|hours?))"
)
# These make the reference zone explicit and require a timezone-aware calendar parser.
_ZONE = re.compile(
    r"\b(?:UTC|GMT|МСК|MSK|PST|PDT|EST|EDT|CET|CEST)\b|[+-]\d\d:?\d\d\b|\bпо [^.,]+ времени\b",
    re.I,
)


def parse_deadline(due_text: str, promised_at: datetime | None) -> datetime | None:
    """Parse only supported complete, literal phrases, preserving the source offset."""
    if promised_at is None or promised_at.utcoffset() is None:
        return None
    phrase = " ".join(due_text.lower().split())
    if match := _RELATIVE.fullmatch(phrase):
        minutes, amount, unit = match.groups()
        try:
            delay = int(minutes or amount)
            return promised_at + timedelta(
                minutes=delay * (60 if unit and unit.startswith("hour") else 1)
            )
        except (ValueError, OverflowError):
            return None
    for pattern in _ABSOLUTE:
        if not (match := pattern.fullmatch(phrase)):
            continue
        hour, minute = int(match[1]), int(match[2])
        if len(match.groups()) == 3 and match[3]:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if match[3] == "pm" else 0)
        if hour > 23 or minute > 59:
            return None
        due = promised_at.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return due if due >= promised_at else None
    return None


def literal_deadline(text: str, due_text: str, start: datetime | None) -> datetime | None:
    if not due_text:
        return None
    occurrences = list(re.finditer(r"(?<!\w)" + re.escape(due_text) + r"(?!\w)", text))
    if not occurrences or _ZONE.search(text):
        return None
    return parse_deadline(due_text, start)


def minutes_between(later: datetime, earlier: datetime) -> int | float:
    minutes = (later - earlier).total_seconds() / 60
    return int(minutes) if minutes.is_integer() else minutes


def _baseline_ref(case: Case, m: int) -> Row:
    """The explicit intervention may cross a case boundary. Never publish this ref."""
    text = case.history.messages[m]["text"]
    return {
        "conversation_id": case.history.id,
        "case_id": case.id,
        "m": m,
        "actor": "agent",
        "act": "next_agent_reply",
        "subject": "unknown",
        "object": "unknown",
        "quote": text,
        "start": 0,
        "end": len(text),
        "ambiguous": False,
        "due_text": "",
    }


def _outcome(
    case: Case, promise: Row, update: Row | None, reminders: Rows, reason: str | None, baseline: bool
) -> Row:
    history = case.history
    start = promise["m"]
    due_text = promise["due_text"]
    due = literal_deadline(history.messages[start]["text"], due_text, history.times.get(start))
    next_agent = history.next_agent[start]
    if (
        not reason
        and not update
        and case.status == "resolved"
        and any(m > start for m in case.status_evidence)
    ):
        reason = "case_reported_resolved"
    if not reason and any(
        e["m"] > start
        and (not update or e["m"] < update["m"])
        and e["act"] in {"update", "report_resolution", "promise_update"}
        and UNKNOWN.intersection(entity_of(e))
        and (e["object"] == promise["object"] or e["object"] in UNKNOWN)
        for e in case.events
    ):
        reason = "ambiguous_update"
    if baseline and next_agent is not None:
        update = _baseline_ref(case, next_agent)
    evidence = [promise] + ([update] if update else [])
    nudges = sorted({r["m"] for r in reminders if not update or r["m"] < update["m"]})
    episode = case.episode(
        "commitment",
        "review",
        evidence,
        due_text=due_text,
        reminders=nudges,
        next_agent=next_agent,
        update=update["m"] if update else None,
    )
    if reason:
        return episode | {"reason": reason}
    if UNKNOWN.intersection(entity_of(promise)):
        return episode | {"reason": "unknown_subject"}
    if history.as_of is None:
        return episode | {"reason": "unknown_time"}
    if due is None:
        return episode | {"reason": "unsupported_deadline"}
    try:
        due_utc = due.astimezone(UTC)
    except OverflowError:
        return episode | {"reason": "unsupported_deadline"}
    episode.update(due=iso(due), due_utc=iso(due_utc))
    if update:
        when = history.times[update["m"]]
        if when <= due:
            return episode | {"state": "on_time"}
        return episode | {"state": "late", "late_minutes": minutes_between(when, due)}
    if history.as_of <= due:
        return episode | {"state": "pending"}
    return episode | {
        "state": "unobserved",
        "urgent": True,
        "overdue_minutes": minutes_between(history.as_of, due),
    }


def commitments(case: Case, *, next_agent_reply: bool = False) -> Rows:
    """Resolve promises on later turns only. Overlapping promises need review."""
    results: Rows = []
    # A stream belongs to one disputed object instance. Retain requests and
    # acknowledgments in the graph, but neither settles a promise.
    streams: dict[tuple[str, str], Rows] = {}
    for event in case.events:
        streams.setdefault(entity_of(event), []).append(event)
    cancelled = case.status == "cancelled" or any(event["act"] == "cancel" for event in case.events)
    for events in streams.values():
        results.extend(_stream_outcomes(case, events, next_agent_reply, cancelled))
    return sorted(results, key=lambda row: row["positions"][0])


def _stream_outcomes(case: Case, events: Rows, baseline: bool, cancelled: bool) -> Rows:
    results: Rows = []
    pending: Rows = []
    reminders: Rows = []
    customer_result = False

    def settle(update: Row | None) -> None:
        reason = None
        if cancelled:
            reason = "cancelled"
        elif len(pending) > 1:
            reason = "conflicting_promises"
        elif customer_result and not update:
            reason = "customer_reported_resolution"
        for promise in pending:
            results.append(_outcome(case, promise, update, reminders, reason, baseline))
        pending.clear()
        reminders.clear()

    for _, turn in groupby(events, key=lambda event: event["m"]):
        items = list(turn)
        if pending:
            for event in items:
                if event["actor"] == "customer":
                    if event["act"] == "reminder":
                        reminders.append(event)
                    if event["act"] == "report_resolution":
                        customer_result = True
                elif event["act"] in {"update", "report_resolution"}:
                    settle(event)
                    customer_result = False
                    break
        pending.extend(
            event for event in items if event["actor"] == "agent" and event["act"] == "promise_update"
        )
    if pending:
        settle(None)
    return results


def timeliness(rows: Rows) -> Row:
    counts = Counter(row["state"] for row in rows)
    observed = counts["on_time"] + counts["late"]
    return {name: counts[name] for name in ("on_time", "late", "pending", "unobserved", "review")} | {
        "rate": counts["on_time"] / observed if observed else None,
        "excluded_by_reason": dict(Counter(row["reason"] for row in rows if row["reason"])),
    }
