"""Lock source bytes and splits before producing the model and scorer files."""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path

from understory.importer import mask_chat

from .common import (
    PLAN,
    ROOT,
    SEED,
    Row,
    Sample,
    assert_disjoint,
    checksum,
    digest,
    encode,
    save,
    write_lines,
)
from .sources import SOURCES, archive, irc, sgd
from .synthetic import generate
from .twcs import twcs


def targets(profile: str) -> dict[str, int]:
    if profile == "dev":
        return dict(synthetic=8, irc=2, sgd=8)
    if profile == "smoke":
        return PLAN["profiles"]["smoke"].copy()
    return PLAN["profiles"][profile] | {"sgd": 24, "long": 6}


def lock_sources(download: bool, smoke: bool) -> tuple[Row, dict[str, Path]]:
    lock: Row = dict(
        seed=SEED,
        plan=checksum(Path("bench/plan.json")),
        protocol=PLAN["protocol"],
        split_policy="Preserve upstream dev/test. Entire TWCS customer groups within one test pool.",
        code={
            name: checksum(Path("bench") / (name + ".py"))
            for name in ("common", "sources", "synthetic", "twcs", "prepare")
        },
    )
    local = {}
    if not smoke:
        for name, source in SOURCES.items():
            try:
                path = archive(name, download)
            except ValueError:
                lock[name] = source | dict(status="blocked", reason="checksum_mismatch")
                continue
            if path:
                local[name] = path
                lock[name] = source | dict(status="ok")
            else:
                lock[name] = source | dict(status="blocked", reason="archive_missing")
        configured = os.environ.get("TWCS_PATH")
        lock["twcs"] = dict(
            license="CC-BY-NC-SA-4.0",
            filter="complete reciprocal components, stable pairs",
            status="blocked",
            reason="TWCS_PATH_missing",
        )
        if configured:
            path = Path(configured)
            try:
                sha = checksum(path)
            except OSError:
                lock["twcs"]["reason"] = "TWCS_PATH_inaccessible"
            else:
                local["twcs"] = path
                lock["twcs"].update(status="ok", revision=sha, sha256=sha, reason=None)
    save(ROOT / ("smoke-sources.json" if smoke else "sources.json"), encode(lock))
    return lock, local


def select(samples: list[Sample], profile: str) -> list[Sample]:
    split = "dev" if profile in {"smoke", "dev"} else "test"
    return [
        sample
        for name, n in targets(profile).items()
        for sample in [s for s in samples if s.split == split and s.source == name][:n]
    ]


def prepare(download: bool = False, smoke: bool = False) -> None:
    lock, paths = lock_sources(download, smoke)
    samples = generate("dev")
    stats = {}
    if not smoke:
        samples.extend(generate("test"))
        for key, loader in (("irc", irc), ("sgd", sgd)):
            if key in paths:
                samples.extend(loader(paths[key]))
        if "twcs" in paths:
            try:
                rows, stats = twcs(paths["twcs"])
                samples.extend(rows)
            except (ValueError, OSError):
                lock["twcs"].update(status="blocked", reason="twcs_input_error")
    for sample in samples:
        sample.messages = mask_chat(sample.messages)
    assert_disjoint(samples)
    for profile in ("smoke",) if smoke else ("dev", "quick", "full"):
        subset = select(samples, profile)
        root = ROOT / profile
        inputs = [s.input for s in subset]
        refs = [s.reference for s in subset]
        manifest = dict(
            profile=profile,
            sources=lock,
            planned=targets(profile),
            twcs_diagnostics=stats,
            selected=Counter(s.source for s in subset),
            population=Counter(
                s.source
                for s in samples
                if s.split == ("dev" if profile in {"dev", "smoke"} else "test")
            ),
            messages=Counter(k for s in subset for k in [s.source] * len(s.messages)),
            input_hash=digest(inputs),
            reference_hash=digest(refs),
        )
        prev = root / "manifest.json"
        if (root / "predictions.jsonl").exists() and prev.exists():
            old = json.loads(prev.read_text())
            if any(manifest[key] != old[key] for key in ("input_hash", "reference_hash", "sources")):
                raise ValueError("prepared_data_changed_archive_previous_run_first")
        write_lines(root / "inputs.jsonl", inputs)
        write_lines(root / "references.jsonl", refs)
        save(prev, encode(manifest))
        print(profile, manifest["selected"], flush=True)
