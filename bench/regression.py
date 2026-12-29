"""Live robustness pairs and public fixture checks. No user imports or network datasets."""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import os
from collections.abc import Iterable
from pathlib import Path

import check_cases
import check_discovery
from understory.importer import aware, parse
from understory.mining import mine
from understory.model import CONFIG, MODEL_SHA, VERSION
from understory.pipeline import analyze

from .common import ROOT, Row, checksum, digest, encode, read_lines, save
from .runner import cache_key, load_set, now, source_hashes

FIX = Path("fixtures")
SOURCES = {"mixed": "mixed-50.csv", "finance": "understory-demo.csv", "rental": "rental.csv"}
PAIR_TYPES = ("id", "control", "prefix")
CSV_COLUMNS = ("conversation_id", "message_id", "timestamp", "role", "reply_to", "text")


class Unavailable(RuntimeError):
    """Keep completed work when a required resource cannot be reached."""


def _csv(rows: Iterable[Row]) -> dict:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return parse(buf.getvalue().encode(), "csv")


def public_import(messages: list[Row], *, renamed: bool = False) -> dict:
    """Bijection on chat and message IDs, including every reply target."""
    prefix = "renamed_" if renamed else ""
    ids = {m["m"]: prefix + m["message_id"] for m in messages}
    if len(set(ids.values())) != len(messages):
        raise ValueError("invalid_message_identity")
    return _csv(
        dict(
            conversation_id=prefix + "1",
            message_id=ids[m["m"]],
            timestamp=m.get("timestamp"),
            role=m["role"],
            reply_to=ids.get(m.get("reply_to")),
            text=m["text"],
        )
        for m in messages
    )


def proper_prefix(messages: list[Row]) -> list[Row]:
    """Exclude the final timestamp, including ties. Never cut a simultaneous group."""
    times = [aware(message["timestamp"]) for message in messages]
    if not times or not all(times) or times != sorted(times):
        return []
    return [msg for msg, time in zip(messages, times, strict=True) if time < times[-1]]


def _episode_key(ep: Row) -> Row:
    keys = (
        "signal",
        "state",
        "positions",
        "object",
        "due_utc",
        "update",
        "late_minutes",
        "overdue_minutes",
        "reminders",
        "urgent",
        "reason",
    )
    result = {key: ep.get(key) for key in keys}
    result["spans"] = [(r["start"], r["end"]) for r in ep["evidence"]]
    return result


def signature(report: Row) -> Row:
    """Normalize opaque IDs by grouping episodes and populations under case positions."""
    extracts = [event for event in report["trace"] if event["stage"] == "extract"]
    if any(error["code"] == "model_unavailable" for error in report["errors"]):
        raise Unavailable("model_unavailable")
    stamp = {
        "input_hash": extracts[0]["input_hash"] if len(extracts) == 1 else None,
        "result_hash": None,
        "error": report["errors"][0]["code"] if report["errors"] else None,
    }
    if not stamp["input_hash"] or stamp["error"] or len(report["chats"]) != 1:
        return stamp
    chat = report["chats"][0]
    mining = report["mining"]
    events = [ep for ep in mining["episodes"] if ep["signal"] != "commitment"]
    events += mining["commitments"] + mining["unfinished"]
    cases = []
    for case in chat["cases"]:
        populations = []
        key = encode([chat["id"], case["id"]])
        for denominator in mining["denominators"]:
            if key in denominator["eligible_ids"]:
                populations.append(
                    [denominator[field] for field in ("kind", "signal", "process", "object")]
                    + [key in denominator["matched_ids"]]
                )
        cases.append(
            {
                "messages": sorted(case["messages"]),
                "episodes": sorted(
                    (_episode_key(ep) for ep in events if ep["case_id"] == case["id"]), key=encode
                ),
                "populations": sorted(populations),
            }
        )
    counts = {k: mining[k] for k in ("message_count", "membership_count", "case_count", "timeliness")}
    counts["control"] = _control_counts(mining)
    counts["status"] = len(mining["status_ids"])
    counts["cards"] = sorted((card["measurement"] for card in mining["cards"]), key=encode)
    stamp["result_hash"] = digest(
        dict(
            cases=sorted(cases, key=encode),
            unassigned=sorted(chat["unassigned"]),
            counts=counts,
        )
    )
    return stamp


def _control_counts(mining: Row) -> tuple[int, int]:
    target = mining["repeat_order_id"]
    return len(target["matched_ids"]), len(target["eligible_ids"])


def compare(summary: Row, name: str, left: Row, right: Row) -> None:
    if not left["result_hash"] or not right["result_hash"]:
        summary["failed_pairs"] += 1
        return
    summary[f"{name}_pairs"] += 1
    summary[f"{name}_inputs_changed"] += int(left["input_hash"] != right["input_hash"])
    summary[f"{name}_results_changed"] += int(left["result_hash"] != right["result_hash"])


class Runs:
    """Save distinct, uncached model invocations atomically, including validation failures."""

    def __init__(self, root: Path, files: Row):
        self.root = root
        self.files = files
        fixtures = {
            name: checksum(FIX / name)
            for name in (*SOURCES.values(), "understory-edited.csv", "edge-cases.jsonl")
        }
        self.version = digest([MODEL_SHA, VERSION, files, checksum(Path(__file__)), fixtures])
        self.quick_config = None
        self.summary: Row = {}
        prior = root / "regression.json"
        if prior.exists():
            result = json.loads(prior.read_text())
            if result.get("regression_version") == self.version:
                for name in ("earlier", "no_defect", "fresh_id", "no_rent", "undated"):
                    if f"{name}_ok" in result:
                        self.summary[f"{name}_ok"] = result[f"{name}_ok"]

    def publish(self) -> None:
        metadata = {"source_hashes": self.files, "regression_version": self.version}
        save(self.root / "regression.json", encode(self.summary | metadata))

    async def infer(
        self,
        variant: str,
        parsed: Row,
        *,
        as_of: str | None = None,
        previous: Row | None = None,
        pair: str | None = None,
    ) -> Row:
        # Variants use separate checkpoints even when their normalized model inputs coincide.
        key = digest(
            [
                self.version,
                self.quick_config if pair else None,
                variant,
                pair,
                parsed["chats"],
                as_of,
                previous,
            ]
        )
        path = self.root / "regression-runs" / f"{key}.json"
        if path.is_file():
            return json.loads(path.read_text())["result"]
        print(f"Regression · {variant}", flush=True)
        report = await analyze(parsed, as_of=as_of, previous=previous)
        if any(error["code"] == "model_unavailable" for error in report["errors"]):
            raise Unavailable("model_unavailable")
        # Only built-in public fixtures can retain full reports. Support pairs keep hashes and counts.
        result = signature(report) if pair is not None else report
        save(
            path,
            encode(
                {
                    "version": self.version,
                    "kind": variant,
                    "at": now(),
                    "sample_id": pair,
                    "result": result,
                    "cost": [
                        {
                            k: step[k]
                            for k in ("ms", "input_tokens", "output_tokens", "retries", "invalid_json")
                            if k in step
                        }
                        for step in report["trace"]
                        if step["stage"] == "extract"
                    ],
                }
            ),
        )
        return result

    async def pairs(self) -> None:
        folder = self.root / "quick"
        if not (folder / "run.json").exists():
            raise Unavailable("quick_required")
        run = json.loads((folder / "run.json").read_text())
        if run.get("config", {}).get("files") != self.files:
            raise Unavailable("configuration_changed")
        self.quick_config = run["config_hash"]
        policy = json.loads((folder / "manifest.json").read_text())
        sources = {"support_random", "support_challenge"}
        if policy["sources"]["twcs"]["status"] != "ok" and any(
            policy["selected"].get(k) for k in sources | {"mixed_support"}
        ):
            raise Unavailable("no_support_permission")
        _, inputs, refs = load_set(folder)
        if policy["sources"]["twcs"]["status"] != "ok" and any(
            ref["slice"] in sources for ref in refs.values()
        ):
            raise Unavailable("no_support_permission")
        if not any(ref["slice"] in sources for ref in refs.values()):
            sources = {"synthetic"}
        primary = {}
        for record in read_lines(folder / "predictions.jsonl"):
            if record["mode"] == "product":
                if record["sample_id"] in primary:
                    raise Unavailable("duplicate_prediction")
                primary[record["sample_id"]] = record
        self.summary.update(synthetic=sources == {"synthetic"}, failed_pairs=0)
        for name in PAIR_TYPES:
            self.summary.update(
                {f"{name}_{metric}": 0 for metric in ("pairs", "inputs_changed", "results_changed")}
            )
        completed = 0
        for item in inputs:
            key = item["sample_id"]
            ref = refs[key]
            if ref["slice"] not in sources or key not in primary:
                continue
            label = "synthetic_truth" if self.summary["synthetic"] else "reply_proxy"
            prior = primary[key]
            if (
                ref["split"] != "test"
                or ref["label"] != label
                or prior["cache_key"] != cache_key(item, ref, "product", run["config_hash"])
            ):
                raise Unavailable("unverified_prediction")
            original = signature(prior["report"])
            messages = item["messages"]
            for name in ("control", "id"):
                fresh = await self.infer(
                    name,
                    public_import(messages, renamed=name == "id"),
                    as_of=item["as_of"],
                    pair=key,
                )
                compare(self.summary, name, original, fresh)
                self.publish()
            prefix = proper_prefix(messages)
            if prefix:
                short = await self.infer("prefix", public_import(prefix), pair=key)
                as_of = await self.infer(
                    "as_of", public_import(messages), as_of=prefix[-1]["timestamp"], pair=key
                )
                compare(self.summary, "prefix", short, as_of)
                self.publish()
            completed += 1
        if not completed:
            raise Unavailable("quick_predictions_required")

    async def fixtures(self, snapshots: Path) -> None:
        for name, source in SOURCES.items():
            path = snapshots / f"{name}.json"
            if not path.exists():
                print(f"Missing snapshot · {name}", flush=True)
                continue
            report = json.loads(path.read_text())
            if (
                report.get("source_sha256") != checksum(FIX / source)
                or report["version"] != VERSION
                or report["model_sha256"] != MODEL_SHA
                or report["mining"] != mine(report["chats"])
            ):
                raise Unavailable("snapshot_mismatch")
            result = report["mining"]
            if name == "mixed" and result["case_output"]:
                save(self.root / "regression-mixed.json", encode(result["case_output"]))
                measured = check_cases.evaluate(result["case_output"])
                for key in (
                    "pair_f1",
                    "exact_case_f1",
                    "repeat_ok",
                    "commitments_ok",
                    "customer_nudges_ok",
                    "rework_ok",
                ):
                    self.summary[key] = measured[key]
            elif name == "rental":
                parsed = parse((FIX / source).read_bytes(), "csv")
                all_positions = {
                    f"{c['id']}/{m['message_id']}": None for c in parsed["chats"] for m in c["messages"]
                }
                actions = all_positions | result["primary"]
                save(self.root / "regression-rental.json", encode(actions))
                measured = check_discovery.evaluate(actions)
                self.summary.update(
                    coverage=measured["coverage"],
                    action_f1=measured["action_pairs"]["f1"],
                    transition_f1=measured["transition_pairs"]["f1"],
                )
            elif name == "finance":
                if report["errors"]:
                    print("Financial control requires a complete source snapshot", flush=True)
                    continue
                self.control("base", result)
                await self.finance_variants(report)
            self.publish()
        await self.edges()

    def control(self, variant: str, result: Row) -> None:
        public = {
            k: result[k]
            for k in ("status_ids", "repeat_order_id", "conversation_count", "message_count")
        }
        name = "alternate" if variant == "alternate_request" else variant
        save(self.root / f"regression-{name}.json", encode(public))
        self.summary[f"{variant}_n"], self.summary[f"{variant}_d"] = _control_counts(result)
        self.publish()

    async def finance_variants(self, report: Row) -> None:
        original = parse((FIX / SOURCES["finance"]).read_bytes(), "csv")
        edited = parse((FIX / "understory-edited.csv").read_bytes(), "csv")
        alternate = parse((FIX / SOURCES["finance"]).read_bytes(), "csv")
        alternate["chats"][0]["messages"][1]["text"] = (
            "Добрый день! Подскажите, пожалуйста, время перевода."
        )
        for name, payload in (("edited", edited), ("alternate_request", alternate)):
            if payload["chats"][1:] != original["chats"][1:] or payload["chats"][0]["id"] != "C01":
                raise Unavailable("unexpected_fixture_change")
            updated = await self.infer(name, {"chats": payload["chats"][:1]}, previous=report)
            if updated["errors"]:
                continue
            changed = updated["chats"][0]
            merged = [changed if c["id"] == changed["id"] else c for c in report["chats"]]
            self.control(name, mine(merged))

    async def edges(self) -> None:
        details = []
        for row in read_lines(FIX / "edge-cases.jsonl"):
            # No scenario names, references, or expectations enter import or inference.
            messages = [
                {"message_id": m["id"], "role": m["role"], "text": m["text"], "m": pos}
                for pos, m in enumerate(row["messages"], 1)
            ]
            report = await self.infer("edge", public_import(messages))
            outcome = edge_result(row, report)
            details.append({"id": row["id"], **outcome})
            self.summary.update(
                edge_cases=len(details), edge_passed=sum(item["passed"] for item in details)
            )
            save(self.root / "regression-edges.json", encode(details))
            self.publish()


def edge_result(row: Row, report: Row) -> Row:
    if report["errors"]:
        return {"passed": False, "reason": "extraction_failed"}
    result = report["mining"]
    n, d = _control_counts(result)
    actual = {"in_status": bool(result["status_ids"]), "eligible": bool(d), "matched": bool(n)}
    expected = row["expected"]
    checks = {name: value == expected[name] for name, value in actual.items()}
    cases = report["chats"][0]["cases"]
    if row["id"] == "two_orders":
        checks["ambiguous"] = 2 in report["chats"][0]["unassigned"]
    if expected.get("required_event") == "announce_check":
        # The verb here expresses future intent. A completed check is unsupported.
        agent = [e for case in cases for e in case["events"] if e["m"] == 2 and e["actor"] == "agent"]
        checks["announced"] = any(
            "проверю" in e["quote"].casefold()
            and e["act"] in {"promise_update", "other"}
            and not e["due_text"]
            for e in agent
        )
        checks["no_completed_check"] = not any(
            e["act"] in {"update", "report_resolution"} or e["object"] == expected["forbidden_event"]
            for e in agent
        )
    return {"passed": all(checks.values()), "actual": actual, "checks": checks}


def counterfactual(name: str) -> dict:
    """Predeclared edits of the public synthetic source. Never consult reference assignments."""
    with (FIX / SOURCES["mixed"]).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if name == "earlier":
        rows[18].update(timestamp="2026-12-01T10:25:00+07:00", reply_to="9")
        rows[19].update(timestamp="2026-12-01T10:26:00+07:00")
        rows = [row for row in rows if row["message_id"] != "18"]
    elif name == "no_defect":
        rows[44]["reply_to"] = "43"
        rows = [row for row in rows if row["message_id"] != "44"]
    elif name == "fresh_id":
        for row in rows:
            row["text"] = row["text"].replace("TT-303", "ZX-87540")
    elif name == "no_rent":
        rows[6]["text"] = rows[6]["text"].split(".")[0] + "."
        removed = {4, 5, 6, 8, *range(10, 18), *range(21, 27)}
        rows = [row for row in rows if int(row["message_id"]) not in removed]
    elif name == "undated":
        rows[0]["timestamp"] = ""
    else:
        raise ValueError("unknown_counterfactual")
    return _csv(rows)


async def check_edits(runs: Runs) -> None:
    comparisons = {}
    for name in ("earlier", "no_defect", "fresh_id", "no_rent", "undated"):
        result = await runs.infer(
            name,
            counterfactual(name),
            as_of=None if name == "undated" else CONFIG["synthetic_mixed_as_of"],
        )
        if result["errors"]:
            comparisons[name] = {"passed": False, "reason": "extraction_failed"}
        else:
            mining = result["mining"]
            messages = result["chats"][0]["messages"]
            if name in {"earlier", "no_rent"}:
                passed = any(
                    messages[e["positions"][0] - 1]["message_id"] == "9"
                    and e["update"]
                    and messages[e["update"] - 1]["message_id"] == "19"
                    and (e["state"] == "on_time" if name == "earlier" else e["late_minutes"] == 17)
                    for e in mining["commitments"]
                )
            elif name == "fresh_id":
                passed = check_cases.evaluate(mining["case_output"])["exact_case_f1"] == 1
            elif name == "no_defect":
                passed = not mining["case_output"]["rework"]
            else:
                passed = (
                    not mining["case_output"]["commitments"]
                    and not mining["observations"]["waiting"]
                    and all(e["reason"] == "unknown_time" for e in mining["commitments"])
                )
            comparisons[name] = {"passed": passed}
        save(runs.root / "regression-counterfactuals.json", encode(comparisons))
        runs.summary[f"{name}_ok"] = comparisons[name]["passed"]
        runs.publish()


async def run(root: Path, snapshots: Path, *, fixtures_only: bool, counterfactuals: bool) -> int:
    runs = Runs(root, source_hashes())
    try:
        await runs.fixtures(snapshots)
        if counterfactuals:
            await check_edits(runs)
        if not fixtures_only:
            await runs.pairs()
    except Unavailable as error:
        print(str(error), flush=True)
        return 2
    runs.publish()
    print(encode(runs.summary), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-only", action="store_true", help="Skip quick robustness pairs")
    parser.add_argument(
        "--counterfactuals", action="store_true", help="Run five additional mixed chat edits"
    )
    args = parser.parse_args()
    os.umask(0o077)
    return asyncio.run(
        run(
            ROOT,
            Path("snapshots"),
            fixtures_only=args.fixtures_only,
            counterfactuals=args.counterfactuals,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
