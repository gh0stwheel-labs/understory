"""Resumable local runs. Inputs, predictions and references stay in separate files."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import subprocess
import time
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from .common import ROOT, Row, checksum, digest, encode, read_lines, save
from .prepare import prepare


def shell(*args: str) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, check=True, timeout=5)
        return result.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return None


def hardware() -> Row:
    if platform.system() == "Darwin":
        cpu = shell("sysctl", "-n", "machdep.cpu.brand_string")
        memory = shell("sysctl", "-n", "hw.memsize")
    else:
        cpu = next(
            (
                s.split(":", 1)[1].strip()
                for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")
            ),
            platform.machine(),
        )
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return dict(
        cpu=cpu,
        os=platform.system(),
        architecture=platform.machine(),
        memory_bytes=int(memory) if memory else None,
        logical_cores=os.cpu_count(),
    )


def model_details() -> Row:
    from understory.model import MODEL, MODEL_SHA, VERSION, endpoint

    local = Path(".local/server.json")
    info = json.loads(local.read_text()) if local.exists() else {}
    client = build_opener(ProxyHandler({}))
    with client.open(endpoint() + "/props", timeout=8) as response:
        props = json.load(response)
    # A different GGUF on disk says nothing about the weights served by this process.
    path = props.get("model_path")
    if not isinstance(path, str) or not Path(path).is_file():
        raise ValueError("unverified_model_path")
    sha = checksum(Path(path))
    if sha != MODEL_SHA:
        raise ValueError("unregistered_model")
    if props.get("total_slots") != 1:
        raise ValueError("unsupported_slots")
    return dict(
        model=MODEL,
        version=VERSION,
        sha256=sha,
        server=props["build_info"],
        context=props["default_generation_settings"]["n_ctx"],
        cold_start_ms=info.get("cold_start_ms"),
        gpu_layers=os.getenv("GPU_LAYERS", "auto"),
        decoding=dict(temperature=0, seed=42, cache_prompt=False, slots=1),
    )


SCORING_FILES = (
    "understory/mining/*.py",
    "bench/objects.json",
    "bench/plan.json",
    "bench/common.py",
    "bench/scoring.py",
    "bench/baselines.py",
    "bench/aggregate.py",
)


def scoring_matches(frozen: Row) -> bool:
    """Baselines are re-mined at report time and must use the original detector."""
    paths = {str(p) for pattern in SCORING_FILES for p in Path().glob(pattern)}
    saved = {name for name in frozen if any(Path(name).match(p) for p in SCORING_FILES)}
    return saved == paths and all(frozen[p] == checksum(Path(p)) for p in paths)


def source_hashes() -> Row:
    files = sorted(
        p
        for pattern in (
            "understory/importer.py",
            "understory/model.py",
            "understory/wire.py",
            "understory/validation.py",
            "understory/pipeline.py",
            *SCORING_FILES,
            "configs/*.json",
            "prompts/*.txt",
            "bench/runner.py",
            "uv.lock",
        )
        for p in Path().glob(pattern)
    )
    return {str(p): checksum(p) for p in files}


def memory_high_water() -> Row:
    local = Path(".local/server.json")
    if not local.exists():
        return {}
    pid = int(json.loads(local.read_text())["pid"])
    if platform.system() == "Darwin":
        peak = shell(".local/footprint", str(pid))
        return {"peak_physical_footprint_bytes": int(peak)} if peak else {}
    status = Path(f"/proc/{pid}/status")
    if status.is_file():
        for line in status.read_text().splitlines():
            if line.startswith("VmHWM:"):
                return {"peak_rss_bytes": int(line.split()[1]) * 1024}
    return {}


def now() -> str:
    return datetime.now(UTC).isoformat()


def load_set(root: Path) -> tuple[Row, list[Row], dict[str, Row]]:
    manifest = json.loads((root / "manifest.json").read_text())
    inputs = read_lines(root / "inputs.jsonl")
    refs = read_lines(root / "references.jsonl")
    if manifest["input_hash"] != digest(inputs) or manifest["reference_hash"] != digest(refs):
        raise ValueError("modified_sample")
    return manifest, inputs, {r["sample_id"]: r for r in refs}


def work(item: Row, ref: Row, profile: str) -> list[str]:
    if profile == "smoke":
        return ["rules"]
    if "truth_cases" in ref:
        return ["rules", "product", "fixed"]
    return ["product"]


def rule_report(item: Row, ref: Row) -> Row:
    from understory.mining import mine

    chat = dict(
        id="1",
        messages=item["messages"],
        as_of=item["as_of"],
        cases=ref["truth_cases"],
        unassigned=[],
        catalog=[],
    )
    return dict(chats=[chat], mining=mine([chat]), trace=[], errors=[])


async def predict(item: Row, ref: Row, mode: str) -> tuple[Row, str | None]:
    if mode == "rules":
        return rule_report(item, ref), None
    from understory.pipeline import analyze

    payload = {"chats": [{"id": "1", "messages": deepcopy(item["messages"])}], "trace": []}
    report = await analyze(
        payload,
        as_of=item["as_of"],
        fixed=ref["cases"] if mode == "fixed" else None,
        irc=ref["slice"] == "irc",
    )
    if report.get("errors"):
        return report, report["errors"][0]["code"]
    if len(report["chats"]) != 1:
        return report, "missing_chat"
    if mode == "fixed" and (
        Counter(tuple(c["messages"]) for c in report["chats"][0]["cases"])
        != Counter(tuple(g) for g in ref["cases"])
    ):
        return report, "changed_membership"
    return report, None


def cache_key(item: Row, ref: Row, mode: str, config_hash: str) -> str:
    # Hashing the scoring records alongside the inputs prevents attribution to a different split.
    return digest([item, ref, mode, config_hash])


def freeze(root: Path, manifest: Row, profile: str, model: Row | None) -> Row:
    machine = hardware()
    config = dict(
        files=source_hashes(),
        sources=manifest["sources"],
        machine=machine,
        model={k: v for k, v in (model or {}).items() if k != "cold_start_ms"},
    )
    marker = digest(config)
    run_file = root / "run.json"
    old = json.loads(run_file.read_text()) if run_file.exists() else {}
    started = old.get("started_at", now())
    existing = (root / "predictions.jsonl").is_file()
    if old.get("config_hash") != marker and existing:
        if profile in {"quick", "full"}:
            raise ValueError("frozen_configuration_changed_archive_and_mark_reviewed_before_rerunning")
        if profile == "dev" and scoring_matches(old["config"]["files"]):
            from .report import publish

            publish("dev", latest=False)
        elif profile == "dev":
            print("Scoring code changed. Preserving raw dev results without replay.")
        archive = root / old["config_hash"]
        archive.mkdir(exist_ok=True)
        for file in ("predictions.jsonl", "run.json"):
            (root / file).replace(archive / file)
        started = now()
    return dict(
        profile=profile,
        config_hash=marker,
        config=config,
        started_at=started,
        updated_at=now(),
        commit=old.get("commit")
        if existing and old.get("config_hash") == marker
        else shell("git", "rev-parse", "HEAD"),
        cold_start_ms=(model or {}).get("cold_start_ms"),
        status="running",
    )


async def run(profile: str, limit: int | None = None) -> int:
    if profile == "smoke":
        prepare(smoke=True)
    elif not (ROOT / profile / "manifest.json").is_file():
        prepare()
    root = ROOT / profile
    manifest, inputs, references = load_set(root)
    if any(
        checksum(Path("bench") / (name + ".py")) != sha
        for name, sha in manifest["sources"]["code"].items()
    ):
        raise ValueError("prepared_source_changed_run_prepare")
    model = None
    if profile != "smoke":
        try:
            model = await asyncio.to_thread(model_details)
        except (OSError, KeyError, ValueError) as error:
            reasons = {"unregistered_model", "unverified_model_path", "unsupported_slots"}
            code = str(error) if str(error) in reasons else "model_unavailable"
            path = root / "run.json"
            save(
                path if not path.exists() else root / "blocked.json",
                encode(dict(profile=profile, status="blocked", reason=code, updated_at=now())),
            )
            print(code)
            return 2
    run_info = freeze(root, manifest, profile, model)
    config_hash = run_info["config_hash"]
    previous = read_lines(root / "predictions.jsonl")
    done = {r["cache_key"] for r in previous if r["config_hash"] == config_hash}
    cached = {}
    peer = "quick" if profile == "full" else "full"
    if profile in {"quick", "full"}:
        rows = read_lines(ROOT / peer / "predictions.jsonl")
        if any(r["config_hash"] != config_hash for r in rows):
            raise ValueError("quick_full_configuration_differs")
        cached = {r["cache_key"]: r for r in rows}
    total = sum(len(work(item, references[item["sample_id"]], profile)) for item in inputs)

    def checkpoint(status: str) -> None:
        run_info.update(
            status=status,
            updated_at=now(),
            completed=len(done),
            remaining=total - len(done),
            planned=total,
        )
        save(root / "run.json", encode(run_info))

    checkpoint("partial")
    success = any(
        not r["error"] and r["mode"] == ("rules" if profile == "smoke" else "product") for r in previous
    )
    jobs = []
    for item in inputs[:limit]:
        ref = references[item["sample_id"]]
        for mode in work(item, ref, profile):
            key = cache_key(item, ref, mode, config_hash)
            jobs.append((key, item, ref, mode))
    # Include all prior quick observations and finish the independent rule run
    # before starting further long-running inference. Preserve order within each tier.
    jobs.sort(key=lambda job: (job[0] not in cached, job[3] != "rules"))
    with (root / "predictions.jsonl").open("a", encoding="utf-8") as fp:
        for key, item, ref, mode in jobs:
            if key in done:
                continue
            if key in cached:
                record = cached[key] | dict(reused_from=peer)
            else:
                start = time.perf_counter()
                report, error = await predict(item, ref, mode)
                if error == "model_unavailable":
                    checkpoint("partial" if done else "blocked")
                    return 2
                record = dict(
                    sample_id=item["sample_id"],
                    mode=mode,
                    config_hash=config_hash,
                    cache_key=key,
                    report=report,
                    error=error,
                    elapsed_ms=(time.perf_counter() - start) * 1000,
                    at=now(),
                )
                if mode != "rules":
                    record.update(memory_high_water())
            fp.write(encode(record) + "\n")
            fp.flush()
            done.add(key)
            success |= not record["error"] and mode == ("rules" if profile == "smoke" else "product")
            checkpoint("partial")
            print(f"{len(done)}/{total} {ref['slice']} {mode} {record['error'] or 'ok'}", flush=True)
    checkpoint("ok" if len(done) == total and success else "partial" if done else "failed")
    return 0 if success else 1
