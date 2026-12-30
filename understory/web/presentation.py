"""Formatting and navigation only. Detector outputs are never inferred in this module."""

from collections import defaultdict
from datetime import datetime
from fractions import Fraction

from .i18n import LANG, phrase, t


def clock(value: str | None) -> str:
    if not value:
        return "—"
    stamp = datetime.fromisoformat(value)
    return stamp.time().isoformat(timespec="auto" if stamp.second or stamp.microsecond else "minutes")


def date_time(value: str | None) -> str:
    if not value:
        return t("Без надёжного времени", "No reliable timestamp")
    stamp = datetime.fromisoformat(value)
    zone = stamp.strftime("%:z")
    return f"{stamp:%d.%m.%Y} · {clock(value)} {zone}".strip()


def plural(count: int, one: str, few: str, many: str) -> str:
    if LANG.get() == "en":
        singular, plural_form = {
            "чат": ("chat", "chats"),
            "обращение": ("case", "cases"),
            "процесс": ("process", "processes"),
            "сообщение": ("message", "messages"),
            "маршрут": ("route", "routes"),
            "действие": ("action", "actions"),
            "набор": ("dataset", "datasets"),
        }[one]
        return singular if count == 1 else plural_form
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and count % 100 not in (12, 13, 14):
        return few
    return many


def percent(n: int, d: int) -> str:
    """Preserve exact frequencies, including repeating decimal ratios."""
    if d == 0:
        return "не определена"
    whole, remainder = divmod(100 * n, d)
    if not remainder:
        return f"{whole} %"
    part = Fraction(remainder, d)
    return (f"{whole} " if whole else "") + f"{part} %"


def select(query: dict, name: str, length: int, default: int = 0) -> int:
    try:
        index = int(query.get(name, default))
        if 0 <= index < length:
            return index
    except ValueError:
        pass
    return default


def fragments(text: str, events: list[tuple[int, dict]]) -> list[tuple[str, list[int]]]:
    """Split exact Unicode offsets, including overlap. No HTML construction."""
    cuts = sorted({0, len(text), *(e[key] for _, e in events for key in ("start", "end"))})
    return [
        (text[a:b], sorted({i for i, e in events if e["start"] <= a and e["end"] >= b}))
        for a, b in zip(cuts, cuts[1:], strict=False)
    ]


def conversation(chat: dict, index: int, focus: int) -> dict:
    tags: dict[int, list[int]] = defaultdict(list)
    events: dict[int, list[tuple[int, dict]]] = defaultdict(list)
    for case_index, case in enumerate(chat["cases"]):
        for m in case["messages"]:
            tags[m].append(case_index)
        for event in case["events"]:
            events[event["m"]].append((case_index, event))
    messages = []
    for msg in chat["messages"]:
        m = msg["m"]
        if focus != -1 and focus not in tags[m]:
            continue
        parts = fragments(msg["text"], events[m])
        messages.append(
            {
                **msg,
                "tags": tags[m],
                "parts": parts,
                "events": events[m],
                "actions": " + ".join(
                    phrase(act, obj)
                    for act, obj in sorted({(e["act"], e["object"]) for _, e in events[m]})
                ),
                "ambiguous": any(e["ambiguous"] for _, e in events[m]),
            }
        )
    return {
        "history": chat,
        "history_index": index,
        "messages": messages,
        "all_tags": tags,
        "overlaps": sorted(m for m, indices in tags.items() if len(indices) > 1),
        "focus": focus,
    }
