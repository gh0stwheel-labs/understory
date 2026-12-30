"""Coverage-aware reduction, source-specific scores and publication-safe diagnostics."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median, quantiles

from .baselines import interventions, one_chat
from .common import LABELS, Row
from .scoring import SIGNALS, Totals, detectors, discover, events, ratio, summarize

ERRORS = set(
    """
invalid_redaction quote_not_verbatim deadline_not_verbatim deadline_without_promise invalid_speaker
position_out_of_range duplicate_positions schema duplicate_case_id status_outside_case event_outside_case
empty_quote assigned_and_unassigned uncovered fixed_membership_changed changed_membership context_limit
output_limit model_unavailable invalid_json missing_time empty_prefix missing_chat
wire_length wire_position unknown_case wire_format
deadline_outside_evidence invalid_status_selector invalid_defect process_conflict invalid_thread
""".split()
)
LANGUAGES = {"ru", "en", "und"}
MIXES = {"sequential", "interleaved", "return", "similar_goals"}


def known_error(code: str) -> str:
    return code if code in ERRORS else "other_failure"


def timings(records: list[Row], lengths: dict[str, int]) -> Row:
    elapsed = []
    server_ms: list[float] = []
    counters: Counter = Counter()
    peaks = {}
    rejected: Counter = Counter()
    for record in records:
        for k in ("peak_physical_footprint_bytes", "peak_rss_bytes"):
            if type(record.get(k)) is int:
                peaks[k] = max(peaks.get(k, 0), record[k])
        traces = [s for s in record["report"].get("trace", []) if s["stage"] == "extract"]
        if not traces:
            continue
        elapsed.append(float(record["elapsed_ms"]))
        counters["messages"] += lengths[record["sample_id"]]
        counters["valid"] += int(not record["error"])
        counters["reused_quick"] += int(record.get("reused_from") == "quick")
        counters["reused_full"] += int(record.get("reused_from") == "full")
        server_attempts = []
        for s in traces:
            for k in ("input_tokens", "output_tokens", "retries", "invalid_json"):
                counters[k] += int(s[k])
            for attempt in s.get("attempts", []):
                if reason := attempt.get("rejection"):
                    rejected[known_error(reason.split()[0])] += 1
                timing = attempt.get("timing", {})
                if type(timing.get("predicted_ms")) in (int, float) and type(
                    timing.get("prompt_ms")
                ) in (int, float):
                    server_attempts.append(timing["predicted_ms"] + timing["prompt_ms"])
                if type(timing.get("predicted_ms")) in (int, float):
                    counters["generation_ms"] += timing["predicted_ms"]
                    counters["generated"] += attempt["output_tokens"]
        if server_attempts and len(server_attempts) == sum(len(s.get("attempts", [])) for s in traces):
            server_ms.append(sum(server_attempts))
    if not elapsed:
        return {"n": 0}
    return dict(
        n=len(elapsed),
        p50_ms=median(elapsed),
        p95_ms=quantiles(elapsed, n=100, method="inclusive")[94] if len(elapsed) > 1 else elapsed[0],
        wall_ms=sum(elapsed),
        server_chats=len(server_ms),
        server_p50_ms=median(server_ms) if server_ms else None,
        server_p95_ms=(
            quantiles(server_ms, n=100, method="inclusive")[94]
            if len(server_ms) > 1
            else server_ms[0]
            if server_ms
            else None
        ),
        ms_per_message=ratio(sum(elapsed), counters["messages"]),
        decode_tokens_per_second=ratio(counters["generated"] * 1000, counters["generation_ms"]),
        attempt_rejections=dict(rejected),
        **counters,
        **peaks,
    )


def slice_keys(ref: Row, n: int) -> list[str]:
    language = ref["language"]
    if language not in LANGUAGES:
        raise ValueError("unsafe_language")
    length = (
        "1-10"
        if n <= 10
        else "11-49"
        if n < 50
        else "50-99"
        if n < 100
        else "100-199"
        if n < 200
        else "200+"
    )
    result = [
        "all",
        "multi" if len(ref["cases"]) > 1 else "single",
        "lang." + language,
        "length." + length,
    ]
    if ref.get("layout") in MIXES:
        result.append("layout." + ref["layout"])
    return result


def diagnostic(out: Totals) -> list[str]:
    errors = []
    if out["merge"]:
        errors.append("merge")
    if out["split"]:
        errors.append("split_or_omission")
    for key in ("case", "event", "shared_event", "due", *SIGNALS, "urgent"):
        for suffix in ("fp", "fn"):
            if out[key + "." + suffix]:
                errors.append(key + "_" + suffix)
    if out["rejected"]:
        errors.append("rejected_card")
    if out["published_errors"]:
        errors.append("published_card_error")
    return errors


def score(item: Row, ref: Row, record: Row) -> dict[str, Totals]:
    """The primary and one-chat partitions see the same target positions."""
    mode = record["mode"]
    valid = not record["error"]
    report = record["report"]
    chat = report["chats"][0] if valid else {}
    cases = chat.get("cases", [])
    mining = report.get("mining", {}) if valid else {}
    result: dict[str, Totals] = {}
    counts: Totals = Counter()
    if mode == "product":
        positions = {m["m"] for m in item["messages"]} - set(ref.get("unknown_positions", []))
        counts.update(
            discover(
                ref["cases"], [c["messages"] for c in cases], positions, chat.get("unassigned", [])
            )
        )
        result["one_chat"] = discover(ref["cases"], one_chat(item["messages"]), positions, [])
    if "truth_cases" in ref and mode in {"fixed", "product"}:
        counts.update(events(ref["truth_cases"], cases, chat.get("messages", [])))
    if "episodes" in ref and mode in {"product", "fixed", "rules"}:
        counts.update(detectors(ref, cases, mining, valid))
    if (
        valid
        and mode != "fixed"
        and ref["slice"] in {"synthetic", "long", "support_random", "support_challenge", "silver"}
    ):
        counters = mining["audit"]
        counts.update(
            {k: int(counters[k]) for k in ("candidates", "rejected", "published", "published_errors")}
        )
        shifts, naive = interventions(chat, mining, ref)
        prefix = "rules_" if mode == "rules" else ""
        result[prefix + "merged_events"] = Counter(
            {
                k: v
                for k, v in shifts.items()
                if k not in {"changed_outcomes", "promises_compared", "changed_updates"}
            }
        )
        result[prefix + "next_agent_reply"] = Counter(
            {k: shifts[k] for k in ("changed_outcomes", "promises_compared", "changed_updates")}
        )
        if "episodes" in ref:
            baseline = detectors(ref, cases, naive, True)
            result[prefix + "next_agent_reply"].update(
                {
                    k: v
                    for k, v in baseline.items()
                    if k.startswith(("matrix.", "urgent.", "commitment.", "delay_"))
                }
            )
    counts.update(samples=1, valid=int(valid), failed=int(not valid))
    result[mode] = counts
    return result


@dataclass
class Slice:
    name: str
    planned: int
    smoke: bool = False
    selected: int = 0
    messages: int = 0
    annotated_positions: int = 0
    units: int = 0
    event_units: int = 0
    cut_threads: int = 0
    distribution: Counter = field(default_factory=Counter)
    runs: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    attempts: dict[str, list[Row]] = field(default_factory=lambda: defaultdict(list))
    scores: dict[tuple[str, str, str], Totals] = field(default_factory=lambda: defaultdict(Counter))
    errors: list[Row] = field(default_factory=list)
    pairs: dict[str, list[bool]] = field(default_factory=lambda: defaultdict(list))

    def observe(self, item: Row, ref: Row, predictions: list[Row]) -> None:
        keys = slice_keys(ref, len(item["messages"]))
        self.selected += 1
        self.messages += len(item["messages"])
        self.annotated_positions += len({i for g in ref["cases"] for i in g})
        self.units += len(ref["cases"])
        self.cut_threads += int(ref.get("cut_threads", 0))
        self.event_units += sum(len(c["events"]) for c in ref.get("truth_cases", []))
        self.distribution.update(keys)
        self.distribution[f"n.{len(item['messages'])}"] += 1
        for record in predictions:
            mode = record["mode"]
            if mode not in {"rules", "product", "fixed"}:
                raise ValueError("unknown_mode")
            if mode != "rules":
                self.attempts[mode].append(record)
            valid = not record["error"]
            self.runs[mode].update(attempted=1, successful=int(valid), failed=int(not valid))
            measured = score(item, ref, record)
            if mode == "product" and "pair" in ref and self.name == "synthetic":
                stats = measured[mode]
                exact = valid and all(
                    not stats[signal + "." + suffix] for signal in SIGNALS for suffix in ("fp", "fn")
                )
                self.pairs[ref["pair"]].append(exact)
            for kind, totals in measured.items():
                for key in keys:
                    for subset in ["attempted", "successful"] if valid else ["attempted"]:
                        self.scores[kind, subset, key].update(totals)
            reasons = diagnostic(measured[mode]) if valid else [known_error(record["error"])]
            if reasons:
                error = dict(slice=self.name, mode=mode, codes=reasons)
                # Source-derived predictions and text never enter public error examples.
                if self.name in {"synthetic", "long"}:
                    error.update(
                        language=ref["language"],
                        length=len(item["messages"]),
                        expected_groups=len(ref["cases"]),
                        predicted_groups=None,
                    )
                    if valid:
                        error["predicted_groups"] = len(record["report"]["chats"][0]["cases"])
                        for signal in SIGNALS:
                            false_positive = measured[mode][signal + ".fp"]
                            false_negative = measured[mode][signal + ".fn"]
                            if false_positive or false_negative:
                                error[signal] = dict(fp=false_positive, fn=false_negative)
                self.errors.append(error)

    def summary(self, lengths: dict[str, int]) -> Row:
        mode = "rules" if self.smoke else "product"
        run = self.runs.get(mode, Counter())
        if not self.selected:
            status = "blocked" if self.name != "silver" else "not_run"
        elif not run:
            status = "not_run"
        elif not run["successful"]:
            status = "failed"
        elif run["successful"] < self.planned or any(
            r["failed"] or r["attempted"] != self.selected for r in self.runs.values()
        ):
            status = "partial"
        else:
            status = "ok"
        out: Row = {}
        for (kind, subset, key), values in self.scores.items():
            out.setdefault(kind, {}).setdefault(subset, {})[key] = summarize(values)
        attempted = run["attempted"]
        result = dict(
            label=LABELS[self.name],
            status=status,
            planned=self.planned,
            selected=self.selected,
            messages=self.messages,
            reference_cases=self.units,
            reference_positions=self.annotated_positions,
            reference_events=self.event_units if self.name in {"synthetic", "long"} else None,
            cut_threads=self.cut_threads,
            distribution=dict(self.distribution),
            attempted=attempted,
            successful=run["successful"],
            coverage=ratio(run["successful"], self.selected),
            short_share=ratio(self.distribution["length.1-10"], self.selected),
            long_share=ratio(
                self.selected - self.distribution["length.1-10"] - self.distribution["length.11-49"],
                self.selected,
            ),
            single_share=ratio(self.distribution["single"], self.selected),
            runs={k: dict(v) for k, v in self.runs.items()},
            metrics=out,
            performance={k: timings(rows, lengths) for k, rows in self.attempts.items()},
            reasons=dict(Counter(code for error in self.errors for code in error["codes"])),
        )
        if self.pairs:
            pairs = [values for values in self.pairs.values() if len(values) == 2]
            result.update(counterfactual_pairs=len(pairs), both_episode_sets_exact=sum(map(all, pairs)))
        return result


def aggregate(
    manifest: Row, inputs: list[Row], refs: dict[str, Row], records: list[Row], silver: list[Row]
) -> tuple[Row, list[Row]]:
    lengths = {item["sample_id"]: len(item["messages"]) for item in inputs}
    buckets = {
        source: Slice(source, n, manifest["profile"] == "smoke")
        for source, n in manifest["planned"].items()
    }
    auxiliary = {row["sample_id"]: row for row in silver}
    by_id: dict[str, list[Row]] = defaultdict(list)
    seen = set()
    for record in records:
        key = record["sample_id"], record["mode"]
        if key in seen or key[0] not in lengths:
            raise ValueError("duplicate_or_unrecognized_prediction")
        seen.add(key)
        by_id[record["sample_id"]].append(record)
    for item in inputs:
        key = item["sample_id"]
        ref = refs[key]
        source = ref["slice"]
        predictions = by_id[key]
        buckets[source].observe(item, ref, predictions)
        if key in auxiliary and source in {"support_random", "support_challenge"}:
            name = source + "_silver"
            if name not in buckets:
                buckets[name] = Slice("silver", buckets[source].planned)
            merged = ref | auxiliary[key] | dict(slice="silver")
            buckets[name].observe(item, merged, predictions)
    results = {key: bucket.summary(lengths) for key, bucket in buckets.items()}
    perf = {
        mode: timings([r for r in records if r["mode"] == mode], lengths)
        for mode in ("product", "fixed")
        if any(r["mode"] == mode for r in records)
    }
    return dict(slices=results, performance=perf), [e for s in buckets.values() for e in s.errors]
