"""One immutable identity boundary per source history and case."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

type Row = dict[str, Any]
type Rows = list[Row]
type Entity = tuple[str, str]

ORDER = re.compile(r"\[ORDER_[1-9][0-9]*\]")
UNKNOWN = {"", "unknown"}
PASSIVE = {"acknowledge", "other"}


def case_key(conversation_id: str, case_id: str) -> str:
    return json.dumps([conversation_id, case_id], ensure_ascii=False, separators=(",", ":"))


def key_of(row: Row) -> str:
    return case_key(row["conversation_id"], row["case_id"])


def entity_of(row: Row) -> Entity:
    return row["object"], row["subject"]


def orders(message: Row) -> set[str]:
    if "orders" in message:
        return set(message["orders"])
    return set(ORDER.findall(message["text"]))


def instant(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        time = datetime.fromisoformat(value)
    except ValueError:
        return None
    return time if time.utcoffset() is not None else None


def iso(time: datetime | None) -> str | None:
    return time.isoformat() if time is not None else None


@dataclass(frozen=True, slots=True)
class History:
    id: str
    messages: dict[int, Row]
    times: dict[int, datetime]
    as_of: datetime | None
    next_agent: dict[int, int | None]
    unassigned: set[int]
    complete_window: bool

    @classmethod
    def read(cls, chat: Row) -> History:
        messages = {message["m"]: message for message in chat["messages"]}
        if list(messages) != list(range(1, len(chat["messages"]) + 1)):
            raise ValueError("non_contiguous_history")
        times = {m: dt for m, msg in messages.items() if (dt := instant(msg.get("timestamp")))}
        if len(times) != len(messages) or list(times.values()) != sorted(times.values()):
            times = {}
        cutoff = None
        if times:
            last = times[len(messages)]
            cutoff = instant(chat["as_of"]) if chat.get("as_of") is not None else last
            if cutoff is not None and cutoff < last:
                raise ValueError("prefix_extraction_required")
        next_agent: dict[int, int | None] = {}
        next_m = None
        for m, msg in reversed(messages.items()):
            next_agent[m] = next_m
            if msg["role"] == "agent":
                next_m = m
        return cls(
            chat["id"],
            messages,
            times,
            cutoff,
            next_agent,
            set(chat["unassigned"]),
            chat.get("complete_window") is True,
        )


def _references(history: History, case: Row) -> Rows:
    """Preserve different fragments, remove exact duplicates, and order by source."""
    refs: Rows = []
    seen = set()
    for event in case["events"]:
        ref = {
            "conversation_id": history.id,
            "case_id": case["id"],
            **{key: event[key] for key in ("m", "act", "object", "subject", "quote", "due_text")},
        }
        message = history.messages[event["m"]]
        quote = event["quote"]
        text = message["text"]
        start = text.find(quote)
        ambiguous = text.find(quote, start + 1) >= 0
        ref.update(
            actor=event.get("actor", message["role"]),
            start=event.get("start", 0 if ambiguous else start),
            end=event.get("end", len(text) if ambiguous else start + len(quote)),
            ambiguous=event.get("ambiguous", ambiguous),
        )
        identity = tuple(ref.values())
        if identity not in seen:
            refs.append(ref)
            seen.add(identity)
    return sorted(refs, key=lambda ref: (ref["m"], ref["start"]))


@dataclass(frozen=True, slots=True)
class Case:
    history: History
    id: str
    process: str
    positions: tuple[int, ...]
    events: Rows
    status: str
    status_evidence: tuple[int, ...]

    @classmethod
    def read(cls, history: History, case: Row) -> Case:
        return cls(
            history,
            case["id"],
            case["process"],
            tuple(case["messages"]),
            _references(history, case),
            case["status"],
            tuple(case["status_evidence"]),
        )

    @property
    def key(self) -> str:
        return case_key(self.history.id, self.id)

    def episode(self, signal: str, state: str, refs: Rows, **extra: Any) -> Row:
        return {
            "signal": signal,
            "state": state,
            "conversation_id": self.history.id,
            "case_id": self.id,
            "process": self.process,
            "object": refs[0]["object"],
            "subject": refs[0]["subject"],
            "positions": [ref["m"] for ref in refs],
            "evidence": refs,
            "as_of": iso(self.history.as_of),
            "due": None,
            "due_utc": None,
            "due_text": None,
            "update": None,
            "late_minutes": None,
            "overdue_minutes": None,
            "reminders": [],
            "urgent": False,
            "next_agent": None,
            "reason": None,
        } | extra


def read_cases(chats: Rows) -> tuple[list[History], list[Case]]:
    histories: list[History] = []
    cases: list[Case] = []
    for chat in chats:
        history = History.read(chat)
        histories.append(history)
        cases.extend(Case.read(history, item) for item in chat["cases"])
    if len({history.id for history in histories}) != len(histories):
        raise ValueError("duplicate_conversation")
    if len({case.key for case in cases}) != len(cases):
        raise ValueError("duplicate_case")
    return histories, cases
