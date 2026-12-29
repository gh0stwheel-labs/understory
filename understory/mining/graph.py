"""Case-local directly-follows graph and secondary, descriptive observations."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median, quantiles

from .core import PASSIVE, UNKNOWN, Case, History, Row, Rows, entity_of, instant
from .deadlines import minutes_between

type Periods = tuple[datetime, datetime, datetime] | None


@dataclass(frozen=True)
class Step:
    m: int
    key: str
    refs: Rows
    known: tuple[str, ...]

    @property
    def actor(self) -> str:
        return self.refs[0]["actor"]

    @property
    def explicit(self) -> bool:
        return all(ref["act"] != "other" and ref["object"] not in UNKNOWN for ref in self.refs)


def _sequence(case: Case) -> list[Step | None]:
    """A gap cuts the path. Interleaved, positively assigned cases do not."""
    events: dict[int, Rows] = defaultdict(list)
    for event in case.events:
        events[event["m"]].append(event)
    known = set()
    sequence: list[Step | None] = []
    previous = 0
    for m in case.positions:
        if previous and any(i in case.history.unassigned for i in range(previous + 1, m)):
            sequence.append(None)
        previous = m
        if not events[m]:
            sequence.append(None)
            continue
        keys = set()
        for event in events[m]:
            keys.add(f"{event['actor']}:{event['act']}:{event['object']}")
            identity = entity_of(event)
            if UNKNOWN.intersection(identity):
                continue
            if event["actor"] == "customer" and event["act"] == "provide":
                known.add(identity)
            elif event["act"] in {"reject", "correct", "cancel"}:
                known.discard(identity)
        sequence.append(
            Step(m, "+".join(sorted(keys)), events[m], tuple(sorted({obj for obj, _ in known})))
        )
    return sequence


def _link(case: Case, start: int, end: int) -> Row:
    return {"conversation_id": case.history.id, "case_id": case.id, "from_m": start, "to_m": end}


def _count(refs: Rows) -> Row:
    return {
        "count": len(refs),
        "case_count": len({(ref["conversation_id"], ref["case_id"]) for ref in refs}),
        "evidence": refs,
    }


def _waiting_stats(samples: Rows) -> Row:
    values = [s["minutes"] for s in samples]
    return {
        "count": len(values),
        "samples": samples,
        "median_minutes": median(values) if values else None,
        "p90_minutes": quantiles(values, n=10, method="inclusive")[8]
        if len(values) > 1
        else values[0]
        if values
        else None,
    }


def _waiting(samples: Rows, periods: Periods) -> Row:
    if not periods:
        return {"observed": _waiting_stats(samples)}
    start, split, end = periods
    if not start < split < end or split - start != end - split:
        raise ValueError("periods_not_comparable")
    previous, current = [], []
    for sample in samples:
        when = instant(sample["start"])
        if when is not None and start <= when < end:
            (previous if when < split else current).append(sample)
    return {
        "boundaries": [t.isoformat() for t in periods],
        "previous": _waiting_stats(previous),
        "current": _waiting_stats(current),
    }


def _request_followup(case: Case, requests: Rows) -> Row:
    """Only a confirmed export window can support the 24-hour nonresponse metric."""
    history = case.history
    eligible: Rows = []
    unanswered: Rows = []
    excluded: Counter[str] = Counter()
    for request in requests:
        m = request["m"]
        if not history.complete_window or history.as_of is None:
            excluded["unconfirmed_window"] += 1
            continue
        if history.as_of - history.times[m] < timedelta(days=1):
            excluded["short_window"] += 1
            continue
        end = history.times[m] + timedelta(days=1)
        if case.status in {"resolved", "cancelled"} and (
            not case.status_evidence or any(history.times[i] <= end for i in case.status_evidence)
        ):
            excluded["early_closure"] += 1
            continue
        eligible.append(request)
        if not any(
            i > m and history.messages[i]["role"] == "customer" and history.times[i] <= end
            for i in case.positions
        ):
            unanswered.append(request)
    return {"eligible": eligible, "unanswered": unanswered, "excluded": dict(excluded)}


def graph(histories: list[History], cases: list[Case], periods: Periods = None) -> Row:
    edges: dict[tuple, Rows] = defaultdict(list)
    paths: dict[tuple, dict[str, Rows]] = defaultdict(lambda: defaultdict(list))
    durations: dict[tuple, Rows] = defaultdict(list)
    sequences: dict[tuple, Rows] = defaultdict(list)
    primary: dict[tuple, set[str]] = defaultdict(set)
    gaps, handoffs = [], []
    followup: Row = {"eligible": [], "unanswered": [], "excluded": Counter()}
    for case in cases:
        window: deque[Step] = deque(maxlen=3)
        last_customer = None
        prior_position = None
        for step in _sequence(case):
            if not step:
                window.clear()
                last_customer = None
                continue
            primary[case.history.id, step.m].add(step.key)
            if window:
                prior = window[-1]
                link = _link(case, prior.m, step.m)
                edges[case.process, prior.key, step.key].append(link)
                paths[case.process, prior.key, prior.known][step.key].append(
                    link | {"outcome": case.status}
                )
            elif prior_position is not None:
                gaps.append(_link(case, prior_position, step.m))
            window.append(step)
            prior_position = step.m
            for size in range(2, len(window) + 1):
                run = list(window)[-size:]
                if all(item.explicit for item in run):
                    sequence = tuple(item.key for item in run)
                    sequences[case.process, sequence].append(
                        _link(case, run[0].m, step.m) | {"positions": [item.m for item in run]}
                    )
            if step.actor == "customer":
                last_customer = step
            elif last_customer and any(ref["act"] not in PASSIVE for ref in step.refs):
                times = case.history.times
                if times:
                    t0 = times[last_customer.m]
                    durations[case.process, last_customer.key, step.key].append(
                        _link(case, last_customer.m, step.m)
                        | {"start": t0.isoformat(), "minutes": minutes_between(times[step.m], t0)}
                    )
                last_customer = None
        announcements = {
            e["m"]: e for e in case.events if e["actor"] == "agent" and e["act"] == "announce_handoff"
        }
        if len(announcements) > 1:
            handoffs.append(
                {
                    "process": case.process,
                    "count": len(announcements),
                    "evidence": list(announcements.values()),
                }
            )
        requests = [e for e in case.events if e["actor"] == "agent" and e["act"] == "request"]
        samples = _request_followup(case, requests)
        followup["eligible"].extend(samples["eligible"])
        followup["unanswered"].extend(samples["unanswered"])
        followup["excluded"].update(samples["excluded"])

    variants = [
        {
            "process": process,
            "source": source,
            "known_objects": list(known),
            "routes": [
                {
                    "target": target,
                    "outcomes": dict(Counter(r["outcome"] for r in refs)),
                    **_count(refs),
                }
                for target, refs in sorted(choices.items(), key=lambda item: -len(item[1]))
            ],
        }
        for (process, source, known), choices in paths.items()
        if len(choices) > 1
    ]
    patterns = []
    for (process, keys), refs in sequences.items():
        counts = _count(refs)
        if counts["case_count"] < 2:
            continue
        alternatives = [
            ref
            for (proc, source, target), links in edges.items()
            if proc == process and source == keys[0] and target != keys[1]
            for ref in links
        ]
        patterns.append(
            {
                "process": process,
                "steps": list(keys),
                **counts,
                "exception": alternatives[0] if alternatives else None,
                "proposed_change": "Проверить подсказку следующего шага. Исключения оставить оператору.",
            }
        )
    return {
        "graph": [
            {"process": process, "source": source, "target": target, **_count(refs)}
            for (process, source, target), refs in sorted(edges.items(), key=lambda item: -len(item[1]))
        ],
        "gaps": gaps,
        "primary": {
            f"{history.id}/{message['message_id']}": next(iter(keys)) if len(keys) == 1 else None
            for history in histories
            for m, message in history.messages.items()
            for keys in [primary[history.id, m]]
        },
        "observations": {
            "waiting": [
                {"process": process, "source": source, "target": target, **_waiting(samples, periods)}
                for (process, source, target), samples in durations.items()
            ],
            "variants": variants,
            "followup": followup,
            "handoffs": handoffs,
            "patterns": sorted(patterns, key=lambda row: -row["case_count"]),
        },
    }
