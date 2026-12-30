"""Recompute from local records. Publish only typed aggregates and safe reason codes."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from io import StringIO
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from understory.telemetry import record_benchmark

from .aggregate import aggregate
from .common import ROOT, Row, checksum, digest, encode, read_lines, save
from .prepare import targets
from .runner import cache_key, load_set, scoring_matches

REGRESSION = set(
    """
id_pairs id_inputs_changed id_results_changed control_pairs control_inputs_changed control_results_changed
prefix_pairs prefix_inputs_changed prefix_results_changed failed_pairs edge_cases edge_passed synthetic
alternate_request_n alternate_request_d edited_n edited_d base_n base_d coverage pair_f1 exact_case_f1
repeat_ok commitments_ok customer_nudges_ok rework_ok action_f1 transition_f1
earlier_ok no_defect_ok fresh_id_ok no_rent_ok undated_ok
""".split()
)
TEACHER = {"partition", "commitment", "repeat", "rework"}
JUDGE = {
    "groundedness",
    "correctness",
    "actionability",
    "relevance",
    "no_overclaiming",
    "measurability",
}
TEACHER_FIELDS = set(
    "agreed conflict abstain invalid missing positive negative total agreement_rate coverage".split()
)
JUDGE_FIELDS = {"zero", "one", "two", "unknown", "total"}
REASONS = set(
    "unconfigured no_support no_cards invalid_config missing_predictions incomplete complete".split()
)
STATUSES = {"ok", "partial", "blocked", "not_run", "failed"}
NAMES = {
    "synthetic": "Сценарии RU / EN",
    "irc": "Ubuntu IRC",
    "support_random": "Поддержка · случайные",
    "support_challenge": "Поддержка · сложные",
    "mixed_support": "Смеси TWCS",
    "sgd": "Смеси SGD",
    "long": "50 / 100 / 200 реплик",
    "support_random_silver": "Случайные · согласие",
    "support_challenge_silver": "Сложные · согласие",
}
MODES = {
    "product": "Весь пайплайн",
    "fixed": "Известны обращения",
    "rules": "Известны события",
    "one_chat": "Один чат = одно обращение",
    "next_agent_reply": "Следующий ответ",
}
METRICS = {
    "pair": "Пары сообщений",
    "membership": "Принадлежность",
    "case": "Целые обращения",
    "event": "События",
    "shared_event": "Общие реплики",
    "due": "Фраза о сроке",
    "commitment": "Обещания",
    "urgent": "Очередь ответа",
    "repeat": "Повторы",
    "rework": "Исправления",
}
TASKS = {
    "synthetic_truth": "Группы, события, правила, выводы",
    "human_thread": "Ветки дискуссий",
    "reply_proxy": "Граф публичных ответов",
    "mix_origin": "Исходные диалоги",
    "teacher_consensus": "Согласие с двумя моделями",
}


def numbers(row: Row, keys: set[str]) -> Row:
    return {
        k: row[k] for k in keys & row.keys() if row[k] is None or type(row[k]) in {int, float, bool}
    }


def optional(name: str, source_hashes: Row | None = None, *, binding: Row | None = None) -> Row:
    path = ROOT / (name + ".json")
    defaults = {"label": "blocked", "judge": "not_run", "regression": "not_run"}
    if not path.exists():
        return dict(status=defaults[name], reason="unconfigured")
    raw = json.loads(path.read_text())
    if name == "regression":
        if source_hashes is not None and raw.get("source_hashes") != source_hashes:
            return dict(status="not_run", reason="configuration_mismatch")
        return numbers(raw, REGRESSION)
    status, reason = raw.get("status"), raw.get("reason")
    if status not in STATUSES or reason not in REASONS:
        raise ValueError("unexpected_annotation_state")
    if binding is not None and reason not in {"unconfigured", "invalid_config"}:
        if raw.get("binding") != binding:
            return dict(status=defaults[name], reason="configuration_mismatch")
    result = dict(status=status, reason=reason, **numbers(raw, {"selected", "processed"}))
    for key in (TEACHER if name == "label" else JUDGE) & raw.keys():
        result[key] = numbers(raw[key], TEACHER_FIELDS if name == "label" else JUDGE_FIELDS)
        for k in ("accepted_lengths", "excluded_lengths"):
            series = raw[key].get(k)
            if isinstance(series, list) and all(type(v) is int and v >= 0 for v in series):
                result[key][k] = series
    return result


def validated(text: str | None, pattern: str) -> str | None:
    if text is not None and not re.fullmatch(pattern, text):
        raise ValueError("unsafe_public_metadata")
    return text


def iso(value: str | None) -> str | None:
    return datetime.fromisoformat(value).isoformat() if value is not None else None


def public_manifest(raw: Row, run: Row, profile: str) -> Row:
    if profile != raw["profile"] or raw["planned"] != targets(profile):
        raise ValueError("profile_mismatch")
    config = run.get("config", {})
    hashes = config.get("files", {})
    sha = r"[a-f0-9]{64}"
    if config and run["config_hash"] != digest(config):
        raise ValueError("bad_run_fingerprint")
    model = config.get("model", {})
    machine = config.get("machine", {})
    source_info = {}
    for name in ("irc", "sgd", "twcs"):
        source = raw["sources"].get(name)
        if source:
            reason = source.get("reason")
            if reason not in {
                None,
                "checksum_mismatch",
                "archive_missing",
                "TWCS_PATH_missing",
                "TWCS_PATH_inaccessible",
                "twcs_input_error",
            }:
                raise ValueError("unexpected_data_status")
            source_info[name] = dict(
                available=source["status"] == "ok",
                reason=reason,
                revision=validated(source.get("revision"), r"[a-f0-9]{40,64}"),
                sha256=validated(source.get("sha256"), sha),
            )
    diagnostics = raw.get("twcs_diagnostics", {})
    audit = numbers(
        diagnostics,
        set(
            "rows malformed duplicates conflicts missing_target one_sided self_link ambiguous one_role broken dm_mentions empty_after_mask excluded_pairs population".split()
        ),
    )
    for name in ("first", "last"):
        if name in diagnostics:
            audit[name] = iso(diagnostics[name])
    allowed = set(
        hash_path
        for hash_path in hashes
        if re.fullmatch(
            r"(?:understory/(?:mining/)?\w+\.py|configs/[\w.]+\.json|prompts/\w+\.txt|bench/(?:runner.py|objects.json)|uv.lock)",
            hash_path,
        )
    )
    device = numbers(machine, {"memory_bytes", "logical_cores"})
    for key in ("os", "architecture", "cpu"):
        device[key] = validated(machine.get(key), r"[\w (),./@+\-:®™]{1,160}")
    inference = dict(
        sha256=validated(model.get("sha256"), sha),
        server=validated(model.get("server"), r"[\w. ()+:,\-/]{1,100}"),
        version=validated(model.get("version"), r"[\w.\-]{1,100}"),
        context=numbers(model, {"context"}).get("context"),
        gpu_layers=validated(model.get("gpu_layers"), r"auto|all|-?\d+"),
        decoding=numbers(model.get("decoding", {}), {"seed", "temperature", "slots", "cache_prompt"}),
    )
    if model:
        from understory.model import MODEL

        inference["model"] = MODEL if model["model"] == MODEL else None
    marker = validated(run.get("config_hash"), sha)
    return dict(
        profile=profile,
        protocol="1.0",
        seed=42,
        run_id=profile + "-" + (marker or "blocked")[:12],
        started_at=iso(run.get("started_at")),
        updated_at=iso(run.get("updated_at")),
        status=run.get("status") if run.get("status") in STATUSES else "partial",
        reason=run.get("reason")
        if run.get("reason")
        in {"unregistered_model", "unverified_model_path", "unsupported_slots", "model_unavailable"}
        else None,
        config_hash=marker,
        input_hash=validated(raw["input_hash"], sha),
        reference_hash=validated(raw["reference_hash"], sha),
        commit=validated(run.get("commit"), r"[a-f0-9]{40}"),
        sources=source_info,
        twcs_diagnostics=audit,
        machine=device,
        model=inference,
        files={name: validated(hashes[name], sha) for name in sorted(allowed)},
        scoring={
            name: checksum(Path("bench") / (name + ".py"))
            for name in ("scoring", "aggregate", "baselines", "report")
        },
        preparation={
            key: validated(raw["sources"]["code"][key], sha)
            for key in ("common", "prepare", "sources", "synthetic", "twcs")
        },
        **numbers(run, {"remaining", "planned", "completed", "cold_start_ms"}),
    )


def csv_export(metrics: Row) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        (
            "slice",
            "label",
            "mode",
            "population",
            "stratum",
            "metric",
            "tp",
            "fp",
            "fn",
            "support",
            "precision",
            "recall",
            "f1",
        )
    )
    for source, bucket in metrics["slices"].items():
        for mode, choices in bucket["metrics"].items():
            for population, groups in choices.items():
                for group, scores in groups.items():
                    for metric in sorted(METRICS.keys() & scores.keys()):
                        values = scores[metric]
                        writer.writerow(
                            (
                                source,
                                bucket["label"],
                                mode,
                                population,
                                group,
                                metric,
                                *(
                                    values[k]
                                    for k in ("tp", "fp", "fn", "support", "precision", "recall", "f1")
                                ),
                            )
                        )
    return buffer.getvalue()


def safe_sets(slices: Row) -> None:
    """Reject unrecognized source names and non-numeric metric trees."""
    for source, bucket in slices.items():
        if source not in NAMES:
            raise ValueError("unknown_slice")

        def check(node: Row) -> None:
            for value in node.values():
                if isinstance(value, dict):
                    check(value)
                elif value is not None and type(value) not in {int, float}:
                    raise ValueError("unsafe_metrics")

        for key in bucket.keys() - {"label", "status"}:
            check({key: bucket[key]})


def render(manifest: Row, metrics: Row, errors: list[Row]) -> str:
    env = Environment(
        loader=FileSystemLoader("bench"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )

    def number(value: float | None, precision: int = 3) -> str:
        return "—" if value is None else f"{value:.{precision}f}".replace(".", ",")

    env.filters["num"] = number
    return env.get_template("report.html").render(
        manifest=manifest,
        metrics=metrics,
        slices=metrics["slices"],
        errors=errors,
        names=NAMES,
        modes=MODES,
        columns=METRICS,
        tasks=TASKS,
    )


def benchmark_events(metrics: Row) -> list[tuple[str, Row]]:
    """Full attempted cohort per source, without per-sample or user-provided keys."""
    events = []
    for mode in MODES:
        if perf := metrics["performance"].get(mode):
            events.append((f"performance.{mode}", perf))
        for source in NAMES:
            bucket = metrics["slices"].get(source, {})
            scores = bucket.get("metrics", {}).get(mode, {}).get("attempted", {}).get("all", {})
            for metric in METRICS:
                if isinstance(scores.get(metric), dict):
                    events.append((f"{source}.{mode}.{metric}", scores[metric]))
    return events


def publish(profile: str | None = None, *, latest: bool = True) -> Path:
    if not profile:
        profile = next(
            (key for key in ("full", "quick", "dev", "smoke") if (ROOT / key / "run.json").exists()),
            None,
        )
    if not profile:
        raise ValueError("no_local_run_first_run_bench_smoke")
    root = ROOT / profile
    raw, inputs, refs = load_set(root)
    run = json.loads((root / "run.json").read_text())
    manifest = public_manifest(raw, run, profile)
    records = read_lines(root / "predictions.jsonl")
    files = run.get("config", {}).get("files", {})
    if records and not scoring_matches(files):
        raise ValueError("scoring_changed_check_out_the_recorded_commit_before_replay")
    lookup = {item["sample_id"]: item for item in inputs}
    for row in records:
        key = row["sample_id"]
        if row["config_hash"] != run["config_hash"] or row["cache_key"] != cache_key(
            lookup[key], refs[key], row["mode"], run["config_hash"]
        ):
            raise ValueError("stale_prediction")
    bindings = {k: raw[k] for k in ("profile", "input_hash", "reference_hash")}
    labels = read_lines(ROOT / "silver.jsonl")
    optional_results = {
        "label": optional("label", binding=bindings | dict(silver_hash=digest(labels))),
        "judge": optional(
            "judge", binding=bindings | dict(prediction_hash=digest([digest(row) for row in records]))
        ),
        "regression": optional("regression", files),
    }
    silver = [
        r
        for r in labels
        if optional_results["label"]["status"] in {"ok", "partial"}
        and r["sample_id"] in lookup
        and r.get("input_hash") == digest(lookup[r["sample_id"]])
    ]
    metrics, errors = aggregate(raw, inputs, refs, records, silver)
    safe_sets(metrics["slices"])
    metrics.update(optional_results)
    outputs = {
        "manifest.json": encode(manifest) + "\n",
        "metrics.json": encode(metrics) + "\n",
        "metrics.csv": csv_export(metrics),
        "errors.jsonl": "".join(encode(row) + "\n" for row in errors),
        "index.html": render(manifest, metrics, errors),
    }
    target = Path("reports") / manifest["run_id"]
    for folder in (target, Path("reports/latest")) if latest else (target,):
        for key, body in outputs.items():
            save(folder / key, body)
    record_benchmark(manifest["run_id"], benchmark_events(metrics))
    print(target / "index.html")
    return target
