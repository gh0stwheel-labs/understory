"""All matching happens inside one history. Reduce only additive counts across histories."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from itertools import combinations, zip_longest
from pathlib import Path
from typing import Any

from .common import PLAN, Row

type Groups = list[list[int]]
type Key = tuple[Any, ...]
type Totals = Counter[str]
type Counts = tuple[int, int, int]

SYNONYMS = {
    alias: canonical
    for canonical, aliases in json.loads(Path("bench/objects.json").read_text()).items()
    for alias in aliases
}
STATES = {"on_time", "late", "unobserved", "pending"}
SIGNALS = PLAN["signals"]


def ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def metrics(tp: int, fp: int, fn: int) -> Row:
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        support=tp + fn,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
    )


def counts(gold: Iterable[Key], pred: Iterable[Key]) -> Counts:
    expected, actual = Counter(gold), Counter(pred)
    tp = (expected & actual).total()
    return tp, actual.total() - tp, expected.total() - tp


def assignment(reference: Groups, prediction: Groups) -> dict[int, int]:
    """Maximum-weight 1:1 assignment using the Hungarian shortest augmenting path algorithm.

    Rows/columns are sorted by positions before breaking ties. No case IDs, events or
    downstream scores influence tie resolution. Map prediction index to reference index.
    """
    row_order = sorted(range(len(reference)), key=lambda i: sorted(reference[i]))
    col_order = sorted(range(len(prediction)), key=lambda i: sorted(prediction[i]))
    n = max(len(row_order), len(col_order))
    cost = [[0] * (n + 1) for _ in range(n + 1)]
    for i, g in enumerate(row_order, 1):
        gold = set(reference[g])
        for j, p in enumerate(col_order, 1):
            cost[i][j] = -len(gold.intersection(prediction[p]))
    u, v = [0] * (n + 1), [0] * (n + 1)
    partner, previous = [0] * (n + 1), [0] * (n + 1)
    infinity = 1 + sum(map(len, reference)) + sum(map(len, prediction))
    for i in range(1, n + 1):
        partner[0] = i
        minimum = [infinity] * (n + 1)
        seen = [False] * (n + 1)
        j = 0
        while True:
            seen[j] = True
            row = partner[j]
            delta, step = infinity, 0
            for col in range(1, n + 1):
                if seen[col]:
                    continue
                value = cost[row][col] - u[row] - v[col]
                if value < minimum[col]:
                    minimum[col], previous[col] = value, j
                if minimum[col] < delta:
                    delta, step = minimum[col], col
            for col in range(n + 1):
                if seen[col]:
                    u[partner[col]] += delta
                    v[col] -= delta
                else:
                    minimum[col] -= delta
            j = step
            if partner[j] == 0:
                break
        while j:
            partner[j] = partner[previous[j]]
            j = previous[j]
    return {
        col_order[j - 1]: row_order[partner[j] - 1] for j in range(1, n + 1) if cost[partner[j]][j] < 0
    }


def case_score(reference: Groups, prediction: Groups) -> Row:
    def pairs(groups: Groups) -> set[tuple[int, int]]:
        return {pair for group in groups for pair in combinations(sorted(group), 2)}

    g, p = pairs(reference), pairs(prediction)
    aligned = assignment(reference, prediction)
    w = sum(
        len(set(reference[g_idx]).intersection(prediction[p_idx])) for p_idx, g_idx in aligned.items()
    )
    return dict(
        pair_counts=[len(g & p), len(p - g), len(g - p)],
        case_counts=list(
            counts(map(tuple, map(sorted, reference)), map(tuple, map(sorted, prediction)))
        ),
        membership_counts=[w, sum(map(len, prediction)) - w, sum(map(len, reference)) - w],
        count_error=abs(len(reference) - len(prediction)),
    )


def add(totals: Totals, name: str, vector: Iterable[int]) -> None:
    for key, n in zip(("tp", "fp", "fn"), vector, strict=True):
        totals[f"{name}.{key}"] += n


def discover(gold: Groups, pred: Groups, positions: set[int], unassigned: list[int]) -> Totals:
    out: Totals = Counter()
    masked = [sorted(positions.intersection(c)) for c in pred]
    valid = [c for c in masked if c]
    score = case_score(gold, valid)
    for key in ("pair", "case", "membership"):
        add(out, key, score[key + "_counts"])
    out.update(
        chats=1,
        positions=len(positions),
        assigned=len({m for case in valid for m in case}),
        unassigned=len(set(unassigned) & positions),
        count_error=score["count_error"],
        merge=int(score["pair_counts"][1] > 0),
        split=int(score["pair_counts"][2] > 0),
    )
    return out


def norm(name: str) -> str:
    return SYNONYMS.get(name, name)


def events(gold: list[Row], pred: list[Row], messages: list[Row]) -> Totals:
    alignment = assignment([c["messages"] for c in gold], [c["messages"] for c in pred])
    memberships = Counter(i for g in gold for i in g["messages"])

    def rows(cases: list[Row], match: dict[int, int] | None) -> list[Key]:
        return [
            (i if match is None else match.get(i, -1), e["m"], e["actor"], e["act"], norm(e["object"]))
            for i, c in enumerate(cases)
            for e in c["events"]
        ]

    expected = rows(gold, None)
    actual = rows(pred, alignment)
    out: Totals = Counter()
    add(out, "event", counts(expected, actual))
    add(
        out,
        "shared_event",
        counts(
            [x for x in expected if memberships[x[1]] > 1], [x for x in actual if memberships[x[1]] > 1]
        ),
    )
    deadlines = []
    literals = []
    for c in pred:
        for event in c["events"]:
            m = event["m"]
            text = messages[m - 1]["text"] if 1 <= m <= len(messages) else ""
            q = event.get("quote")
            out["quotes"] += 1
            out["verbatim"] += int(
                bool(q)
                and q in text
                and m in c["messages"]
                and text[event["start"] : event["end"]] == q
            )
            if event["due_text"]:
                out["deadlines"] += 1
                out["literal"] += int(event["due_text"] in text)
    for dest, cases, match in ((deadlines, gold, None), (literals, pred, alignment)):
        for i, case in enumerate(cases):
            for event in case["events"]:
                if event["due_text"]:
                    dest.append(
                        (i if match is None else match.get(i, -1), event["m"], event["due_text"])
                    )
    add(out, "due", counts(deadlines, literals))
    return out


def utc(value: str | None) -> str | None:
    if value is None:
        return None
    when = datetime.fromisoformat(value)
    if not when.tzinfo:
        raise ValueError("missing_time_zone")
    return when.astimezone(UTC).isoformat()


def detail(ep: Row) -> Key:
    return norm(ep["object"]), tuple(r.get("start") for r in ep.get("evidence", []))


def anchor(ep: Row) -> Key:
    return ep["owner"], ep["signal"], ep["positions"][0]


def key(ep: Row, distinguish: set[Key]) -> Key:
    value = anchor(ep) + (ep["state"], tuple(ep["positions"]), utc(ep.get("due_utc")))
    return value + (detail(ep),) if anchor(ep) in distinguish else value


def commitment_matrix(
    out: Totals, values: list[Row], predictions: list[Row], distinct: set[Key]
) -> None:
    by_start: dict[Key, tuple[list[Row], list[Row]]] = defaultdict(lambda: ([], []))
    for i, episodes in enumerate((values, predictions)):
        for ep in episodes:
            if ep["signal"] == "commitment":
                start = anchor(ep)
                if start in distinct:
                    start += detail(ep)
                by_start[start][i].append(ep)
    for gold, actual in by_start.values():
        for g, p in zip_longest(gold, actual):
            before = g["state"] if g else "missing"
            after = p["state"] if p else "missing"
            if before not in STATES | {"missing"} or after not in STATES | {"missing"}:
                raise ValueError("invalid_commitment_outcome")
            out[f"matrix.{before}.{after}"] += 1
            if g and p and before in {"on_time", "late"} and after in {"on_time", "late"}:
                out["delay_pairs"] += 1
                out["delay_error"] += abs((g["late_minutes"] or 0) - (p["late_minutes"] or 0))


def populations(ref: Row, mining: Row) -> Totals:
    """Independent scenario populations, in addition to the first-turn transfer control.

    The generator has only two customer-supplied data types. A second order
    with no subsequent agent turn has no eligible provision. A rejected
    receipt is invalid for repeats but observable for the correction cycle.
    """
    if not ref.get("pair"):
        return Counter()
    family = ref["pair"].split(".")[1]
    second = ref["variant"] == 1
    eligible_orders = 1 + int(family == "two_orders")
    if family == "new_order" and second or family == "first_id" and not second:
        eligible_orders = 0
    has_receipt = family in {
        "document",
        "invalid",
        "incomplete",
        "resubmission",
        "combined",
        "unclear_document",
    }
    populations = [
        ("repeat", "order_id", eligible_orders),
        ("repeat", "receipt", int(family == "document" and second)),
        ("rework", "receipt", int(has_receipt)),
    ]
    totals: Totals = Counter()
    for signal, obj, denominator in populations:
        if signal in ref.get("unknown", []):
            continue
        numerator = len(
            {ep["case_id"] for ep in ref["episodes"] if ep["signal"] == signal and ep["object"] == obj}
        )
        rows = [
            group
            for group in mining.get("denominators", [])
            if group["kind"] == "process" and group["signal"] == signal and norm(group["object"]) == obj
        ]
        predicted_n = len({k for group in rows for k in group["matched_ids"]})
        predicted_d = len({k for group in rows for k in group["eligible_ids"]})
        label = signal + "." + obj + "."
        for suffix, value in dict(
            N=numerator,
            D=denominator,
            pred_N=predicted_n,
            pred_D=predicted_d,
            abs_N=abs(predicted_n - numerator),
            abs_D=abs(predicted_d - denominator),
            pairs=1,
        ).items():
            totals[label + suffix] += value
        if denominator and predicted_d:
            totals[label + "rate_pairs"] += 1
            totals[label + "rate_error_pp"] += 100 * abs(
                numerator / denominator - predicted_n / predicted_d
            )
    return totals


def detectors(ref: Row, cases: list[Row], mining: Row, valid: bool) -> Totals:
    """Match episodes only inside aligned cases. Silver support is explicit per unit."""
    aligned = assignment(ref["cases"], [c["messages"] for c in cases])
    gold_ids = (
        {c["id"]: i for i, c in enumerate(ref["truth_cases"])}
        if "truth_cases" in ref
        else {str(i): i for i in range(len(ref["cases"]))}
    )
    owners = {case["id"]: aligned.get(i, -1) for i, case in enumerate(cases)}
    accepted = {(gold_ids[unit["case_id"]], unit["signal"]) for unit in ref.get("accepted", [])}

    def include(owner: int, signal: str) -> bool:
        if "accepted" in ref:
            return (owner, signal) in accepted
        return signal not in ref.get("unknown", [])

    gold = [
        ep | dict(owner=gold_ids[ep["case_id"]])
        for ep in ref["episodes"]
        if include(gold_ids[ep["case_id"]], ep["signal"])
    ]
    actual = [
        ep | dict(owner=owners[ep["case_id"]])
        for ep in mining.get("episodes", [])
        if include(owners[ep["case_id"]], ep["signal"])
    ]
    out: Totals = Counter()
    by_position: dict[Key, set[Key]] = defaultdict(set)
    for episode in gold:
        by_position[anchor(episode)].add(detail(episode))
    distinct = {k for k, v in by_position.items() if len(v) > 1}
    for signal in SIGNALS:
        if not any(include(i, signal) for i in gold_ids.values()):
            out[signal + "_excluded"] += 1
            out[signal + "_unscored_predictions"] += sum(
                ep["signal"] == signal for ep in mining.get("episodes", [])
            )
            continue
        expect = [key(e, distinct) for e in gold if e["signal"] == signal]
        result = [key(e, distinct) for e in actual if e["signal"] == signal]
        add(out, signal, counts(expect, result))
        out[signal + "_units"] += sum(include(i, signal) for i in gold_ids.values())
        out[signal + "_true_empty_chats"] += int(valid and not expect and not result)
    commitment_matrix(out, gold, actual, distinct)

    def queue(episodes: list[Row]) -> list[Key]:
        return [
            anchor(e) + (detail(e) if anchor(e) in distinct else ())
            for e in episodes
            if e["signal"] == "commitment" and e.get("urgent", e["state"] == "unobserved")
        ]

    if any(include(i, "commitment") for i in gold_ids.values()):
        add(out, "urgent", counts(queue(gold), queue(actual)))
    if "N" in ref and "D" in ref:
        out.update(populations(ref, mining))
        control = mining.get("repeat_order_id", {})
        n, d = len(control.get("matched_ids", [])), len(control.get("eligible_ids", []))
        out.update(
            reference_N=ref["N"],
            reference_D=ref["D"],
            predicted_N=n,
            predicted_D=d,
            abs_N=abs(n - ref["N"]),
            abs_D=abs(d - ref["D"]),
            control_samples=1,
        )
        if d and ref["D"]:
            out["rate_error_pp"] += abs(n / d - ref["N"] / ref["D"]) * 100
            out["rate_pairs"] += 1
    return out


def summarize(out: Totals) -> Row:
    result: Row = {}
    for name in ("pair", "case", "membership", "event", "shared_event", "due", *SIGNALS, "urgent"):
        if f"{name}.tp" in out:
            result[name] = metrics(*(out[f"{name}.{suffix}"] for suffix in ("tp", "fp", "fn")))
    if "chats" in out:
        result.update(
            coverage=ratio(out["assigned"], out["positions"]),
            unassigned_rate=ratio(out["unassigned"], out["positions"]),
            merge_rate=ratio(out["merge"], out["chats"]),
            split_rate=ratio(out["split"], out["chats"]),
            case_count_mae=ratio(out["count_error"], out["chats"]),
        )
    if "event" in result:
        result.update(
            quote_support=ratio(out["verbatim"], out["quotes"]),
            literal_deadline_support=ratio(out["literal"], out["deadlines"]),
        )
    if "commitment" in result:
        result.update(delay_mae_minutes=ratio(out["delay_error"], out["delay_pairs"]))
    if "control_samples" in out:
        for scope in ("repeat.order_id", "repeat.receipt", "rework.receipt"):
            prefix = scope + "."
            if not out[prefix + "pairs"]:
                continue
            result[scope] = {
                "N_mae": ratio(out[prefix + "abs_N"], out[prefix + "pairs"]),
                "D_mae": ratio(out[prefix + "abs_D"], out[prefix + "pairs"]),
                "rate_mae_pp": ratio(out[prefix + "rate_error_pp"], out[prefix + "rate_pairs"]),
            }
        for key_name in ("N", "D"):
            result[key_name + "_mae"] = ratio(out["abs_" + key_name], out["control_samples"])
        result["rate_mae_pp"] = ratio(out["rate_error_pp"], out["rate_pairs"])
        result["aggregate_rate_error_pp"] = (
            100 * (out["predicted_N"] / out["predicted_D"] - out["reference_N"] / out["reference_D"])
            if out["reference_D"] and out["predicted_D"]
            else None
        )
    if "candidates" in out:
        result.update(
            candidate_error_rate=ratio(out["rejected"], out["candidates"]),
            published_error_rate=ratio(out["published_errors"], out["published"]),
        )
    result["counts"] = dict(out)
    return result
