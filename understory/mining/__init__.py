"""Deterministic case-local business measurements. See docs/mining.md."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .cards import VERSION, publish
from .core import Case, History, Row, Rows, iso, key_of, read_cases
from .deadlines import commitments, parse_deadline, timeliness
from .graph import Periods, graph
from .supply import SupplyLedger

__all__ = ["mine", "parse_deadline"]


def _control(cases: list[Case], supply: SupplyLedger) -> Row:
    """Legacy single-case checker output. Composite IDs always remain in denominators."""
    samples = supply.first_id
    refs = {case.key: case for case in cases}
    counts = Counter(refs[key].history.id for key in supply.status_ids)
    simple = all(count <= 1 for count in counts.values())

    def name(key: str) -> str:
        return refs[key].history.id if simple else key

    proof: dict[str, Row] = {}
    for episode in samples.episodes:
        key = key_of(episode)
        case = refs[key]
        first = samples.eligible[key][0]["m"]
        requested = episode["positions"][-1]
        proof.setdefault(
            key,
            {
                "conversation_id": name(key),
                "provided": case.history.messages[first]["message_id"],
                "requested": case.history.messages[requested]["message_id"],
            },
        )
    return {
        "status_ids": [name(key) for key in supply.status_ids],
        "repeat_order_id": {
            "eligible_ids": [name(key) for key in samples.eligible],
            "matched_ids": [name(key) for key in proof],
            "rate": len(proof) / len(samples.eligible) if samples.eligible else None,
            "evidence": list(proof.values()),
        },
    }


def _case_output(history: History, cases: list[Case], episodes: Rows, excluded: Rows) -> Row:
    return {
        "as_of": iso(history.as_of),
        "cases": {case.id: list(case.positions) for case in cases},
        "repeat": [ep["positions"] for ep in episodes if ep["signal"] == "repeat"],
        "rework": [ep["positions"] for ep in episodes if ep["signal"] == "rework"],
        "excluded_requests": sorted({item["ref"]["m"] for item in excluded}),
        "customer_nudges": sorted({m for ep in episodes for m in ep["reminders"]}),
        "commitments": [
            {
                "start": ep["positions"][0],
                "due": ep["due"],
                "update": ep["update"],
                "state": ep["state"],
                **{key: ep[key] for key in ("late_minutes", "overdue_minutes") if ep[key] is not None},
            }
            for ep in episodes
            if ep["signal"] == "commitment"
        ],
    }


def mine(
    chats: list[dict[str, Any]], *, next_agent_reply: bool = False, periods: Periods = None
) -> dict[str, Any]:
    """Process validated histories. Only an explicit benchmark may override reply selection."""
    histories, cases = read_cases(chats)
    supply = SupplyLedger()
    promises: Rows = []
    for case in cases:
        promises.extend(commitments(case, next_agent_reply=next_agent_reply))
        supply.classify(case)
    timing = timeliness(promises)
    episodes = [ep for ep in promises if ep["state"] != "review"]
    episodes.extend(ep for group in supply.populations.values() for ep in group.episodes)
    cards, audit = publish(
        [] if next_agent_reply else cases,
        SupplyLedger() if next_agent_reply else supply,
        [] if next_agent_reply else promises,
        timing["excluded_by_reason"],
    )
    return {
        "detector_version": VERSION,
        "conversation_count": len(histories),
        "message_count": sum(len(h.messages) for h in histories),
        "case_count": len(cases),
        "membership_count": sum(len(case.positions) for case in cases),
        "unassigned_count": sum(len(h.unassigned) for h in histories),
        "episodes": episodes,
        "commitments": promises,
        "timeliness": timing,
        "denominators": [group.measure() for group in [supply.first_id, *supply.populations.values()]],
        "unfinished": supply.unfinished,
        "excluded_requests": supply.excluded_requests,
        "cards": cards,
        "audit": audit,
        "case_output": _case_output(histories[0], cases, episodes, supply.excluded_requests)
        if len(histories) == 1
        else None,
        **_control(cases, supply),
        **graph(histories, cases, periods),
    }
