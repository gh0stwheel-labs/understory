"""Run from the fixture bundle. Inspect two reports produced by the future CLI."""
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def check_set(value, want, key):
    require(isinstance(value, list) and all(isinstance(s, str) for s in value),
            f"{key} must be a list of strings")
    require(sorted(value) == sorted(want), f"Unexpected {key}: {value!r}, expected {want!r}")


def check(path, variant, gold):
    data = load(path)
    g = gold["variants"][variant]
    source = defaultdict(list)
    with (FIX / g["csv"]).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            source[row["conversation_id"]].append(row)
    require(data["conversation_count"] == len(source) == gold["conversation_count"], "conversation_count")
    require(data["message_count"] == sum(map(len, source.values())) == gold["message_count"], "message_count")
    check_set(data["status_ids"], gold["status_ids"], "status_ids")
    target = data["repeat_order_id"]
    for key in ("eligible_ids", "matched_ids"):
        check_set(target[key], g[key], key)
    n, d = map(len, (target["matched_ids"], target["eligible_ids"]))
    require(isinstance(target["rate"], (float, int)) and
            math.isclose(target["rate"], n/d, abs_tol=1e-8)
            and math.isclose(target["rate"], g["rate"], abs_tol=1e-8), "rate must be a fraction")
    evidence = target["evidence"]
    require(isinstance(evidence, list), "evidence must be an array")
    check_set([x["conversation_id"] for x in evidence], g["matched_ids"], "evidence IDs")
    for ref in evidence:
        case = ref["conversation_id"]
        require((ref["provided"], ref["requested"]) == ("m1", "m2"), f"Check evidence for {case}")
        require(source[case][0]["role"] == "customer" and source[case][1]["role"] == "agent",
                f"Wrong roles in {case}")
        require("DEMO-" in source[case][0]["text"], f"Missing fixture ID in {case}")
    print(f"{variant}: OK, {n}/{d} ({n/d:.0%})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python check_report.py BASE_REPORT.json EDITED_REPORT.json")
    try:
        expected = load(FIX / "expected.json")
        for arg, variant in zip(sys.argv[1:], ("base", "edit")):
            check(arg, variant, expected)
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        sys.exit(f"FAIL: {exc}")
