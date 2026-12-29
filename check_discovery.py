"""Grouping and graph smoke test for rental.csv. Standard library only."""
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import json
import sys

GOLD = Path(__file__).resolve().parent / "fixtures" / "rental.gold.json"


def pairs(flat):
    groups = defaultdict(list)
    for key, value in flat.items():
        if value is not None:
            groups[value].append(key)
    return {p for g in groups.values() for p in combinations(sorted(g), 2)}


def compare(gold, pred):
    tp = len(gold & pred)
    return {"tp": tp, "fp": len(pred)-tp, "fn": len(gold)-tp,
            "f1": 2*tp/(len(gold)+len(pred)) if gold or pred else None}


def edges(flat):
    groups = defaultdict(list)
    for key, val in sorted(flat.items()):
        case, msg = key.split("/")
        groups[case].append((int(msg[1:]), val))
    return Counter((a[1], b[1]) for row in groups.values()
                   for a, b in zip(sorted(row), sorted(row)[1:]))


def evaluate(flat):
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    if not isinstance(flat, dict) or set(flat) != set(gold):
        raise ValueError("Return exactly one record for each rental.csv message")
    if any(v is not None and (not isinstance(v, str) or not v.strip()) for v in flat.values()):
        raise ValueError("Each value must be a non-empty local action ID or null")
    # Compare whether two transition instances have equal start and end actions.
    # Unknown endpoints abstain. Every transition remains tied to its source.
    def grouped_edges(labels):
        result = {}
        for key in labels:
            case, msg = key.split("/")
            other = case + "/m" + str(int(msg[1:]) + 1)
            if other in labels:
                a, b = labels[key], labels[other]
                result[key] = (a, b) if a and b else None
        return result
    return {"messages": len(gold), "transitions": sum(edges(gold).values()),
            "coverage": sum(v is not None for v in flat.values()) / len(gold),
            "action_pairs": compare(pairs(gold), pairs(flat)),
            "transition_pairs": compare(pairs(grouped_edges(gold)), pairs(grouped_edges(flat)))}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python check_discovery.py predicted.primary.json")
    result = evaluate(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    print(json.dumps(result, indent=2))
