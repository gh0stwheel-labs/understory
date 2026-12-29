"""Three controlled interventions. None calls the language model again."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any

from understory.mining import mine

from .common import Row, encode
from .scoring import Totals


def one_chat(messages: list[Row]) -> list[list[int]]:
    return [list(range(1, len(messages) + 1))] if messages else []


def merged_events(chat: Row) -> Row:
    """Keep original entity strings and de-duplicate only byte-equivalent event objects."""
    result = deepcopy(chat)
    combined: dict[str, Row] = {}
    positions = set()
    for case in result["cases"]:
        positions.update(case["messages"])
        for event in case["events"]:
            combined[encode(event)] = event
    result["cases"] = (
        [
            dict(
                id="merged",
                process="merged",
                goal="",
                messages=sorted(positions),
                status="unknown",
                status_evidence=[],
                events=sorted(combined.values(), key=lambda e: (e["m"], e["start"])),
            )
        ]
        if positions
        else []
    )
    return result


def links(mining: Row) -> Counter[tuple[int, int, str, str]]:
    return Counter(
        (ref["from_m"], ref["to_m"], edge["source"], edge["target"])
        for edge in mining["graph"]
        for ref in edge["evidence"]
    )


def signatures(mining: Row) -> Counter[tuple[Any, ...]]:
    return Counter(
        (e["signal"], e["state"], tuple(e["positions"]), e["object"], e["subject"], e["due_utc"])
        for e in mining["episodes"]
    )


def interventions(chat: Row, mining: Row, reference: Row) -> tuple[Totals, Row]:
    merged = mine([merged_events(chat)])
    naive = mine([chat], next_agent_reply=True)
    actual = signatures(mining)
    altered = signatures(merged)
    added = links(merged) - links(mining)
    lost = links(mining) - links(merged)
    out: Totals = Counter(
        added_transitions=added.total(),
        removed_transitions=lost.total(),
        added_episodes=(altered - actual).total(),
        removed_episodes=(actual - altered).total(),
    )
    for signal in ("commitment", "repeat", "rework"):
        out[signal + "_added"] = sum(n for ep, n in (altered - actual).items() if ep[0] == signal)
        out[signal + "_removed"] = sum(n for ep, n in (actual - altered).items() if ep[0] == signal)
    if "truth_cases" in reference:
        known = [set(c) for c in reference["cases"]]
        out["added_cross_case_transitions"] = sum(
            n for (a, b, _, _), n in added.items() if not any(a in g and b in g for g in known)
        )

    def outcomes(report: Row) -> Counter:
        return Counter(
            (e["case_id"], e["object"], e["subject"], e["positions"][0], e["due_utc"], e["state"])
            for e in report["commitments"]
        )

    starts = outcomes(mining)
    out["promises_compared"] = starts.total()
    out["changed_outcomes"] = (starts - outcomes(naive)).total()
    out["changed_updates"] = (signatures(naive) - actual).total()
    return out, naive
