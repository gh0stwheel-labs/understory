"""Synthetic test doubles exercise interruption, experiment locks and safe exports."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import report, runner
from bench.aggregate import known_error, score, timings
from bench.common import checksum, digest, encode, read_lines, save, write_lines
from bench.prepare import lock_sources, targets
from bench.synthetic import generate


def test_model_rejections_are_bounded():
    assert known_error("invalid_status_selector") == "invalid_status_selector"
    assert known_error("deadline_outside_evidence") == "deadline_outside_evidence"
    assert known_error("sensitive user detail") == "other_failure"


def mini_corpus(root: Path, profile: str, count: int) -> None:
    samples = generate("dev")[:count]
    inputs = [s.input for s in samples]
    refs = [s.reference for s in samples]
    manifest = dict(
        profile=profile,
        planned=targets(profile),
        input_hash=digest(inputs),
        reference_hash=digest(refs),
        sources=lock_sources(False, True)[0],
    )
    save(root / profile / "manifest.json", encode(manifest))
    write_lines(root / profile / "inputs.jsonl", inputs)
    write_lines(root / profile / "references.jsonl", refs)


@pytest.fixture
def runs(tmp_path, monkeypatch):
    mini_corpus(tmp_path, "quick", 1)
    mini_corpus(tmp_path, "full", 2)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "hardware", lambda: dict(logical_cores=1))
    monkeypatch.setattr(runner, "source_hashes", lambda: {"prompt": "first"})
    monkeypatch.setattr(runner, "model_details", lambda: dict(cold_start_ms=0))
    monkeypatch.setattr(runner, "memory_high_water", lambda: {})
    return tmp_path


async def test_resume_common_records_even_when_failures_occurred(runs, monkeypatch):
    calls = []

    async def fake(item, ref, mode):
        calls.append((item["sample_id"], mode))
        if mode == "fixed":
            return dict(chats=[]), "fixed_membership_changed"
        return runner.rule_report(item, ref), None

    monkeypatch.setattr(runner, "predict", fake)
    assert await runner.run("quick") == 0
    assert await runner.run("quick") == 0
    assert len(calls) == 3
    assert await runner.run("full") == 0
    assert len(calls) == 6
    rows = read_lines(runs / "full/predictions.jsonl")
    assert [row.get("reused_from") for row in rows] == ["quick"] * 3 + [None] * 3
    assert len({x["cache_key"] for x in rows}) == 6
    assert len([x for x in rows if x["error"]]) == 2
    monkeypatch.setattr(runner, "source_hashes", lambda: {"prompt": "changed"})
    with pytest.raises(ValueError, match="frozen_configuration_changed"):
        await runner.run("full")
    assert read_lines(runs / "full/predictions.jsonl") == rows


async def test_unavailable_model_no_fabricated_predictions(runs, monkeypatch):
    def unavailable():
        raise OSError("private exception never persisted")

    monkeypatch.setattr(runner, "model_details", unavailable)
    assert await runner.run("quick") != 0
    state = json.loads((runs / "quick/run.json").read_text())
    assert state["status"] == "blocked"
    assert state["reason"] == "model_unavailable"
    assert "private exception" not in encode(state)
    assert not (runs / "quick/predictions.jsonl").exists()


async def test_service_interruption_checkpoints_only_complete_jobs(runs, monkeypatch):
    async def paused(item, ref, mode):
        if mode == "product":
            return {}, "model_unavailable"
        return runner.rule_report(item, ref), None

    monkeypatch.setattr(runner, "predict", paused)
    assert await runner.run("full") != 0
    state = json.loads((runs / "full/run.json").read_text())
    assert state["status"] == "partial" and state["remaining"] == 4
    assert [row["mode"] for row in read_lines(runs / "full/predictions.jsonl")] == ["rules", "rules"]


def test_no_label_or_judge_private_strings_cross_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "ROOT", tmp_path)
    base = dict(status="ok", reason="complete", selected=1, processed=1, private="SECRET")
    save(
        tmp_path / "label.json",
        encode(
            base
            | dict(
                partition=dict(
                    accepted_lengths=[4],
                    agreed=1,
                    excluded_lengths=["SECRET"],
                    conflict="SECRET",
                    other="SECRET",
                )
            )
        ),
    )
    save(
        tmp_path / "judge.json", encode(base | dict(groundedness=dict(two=1, total=1, reason="SECRET")))
    )
    assert report.optional("label")["partition"] == dict(agreed=1, accepted_lengths=[4])
    assert "SECRET" not in encode(report.optional("judge"))
    save(tmp_path / "regression.json", encode(dict(source_hashes={"model": "stale"}, pair_f1=1)))
    assert report.optional("regression", {"model": "latest"})["status"] == "not_run"


def test_dates_and_model_outputs_cannot_be_reused_with_changed_inputs(runs):
    path = runs / "quick/inputs.jsonl"
    rows = read_lines(path)
    rows[0]["messages"][0]["text"] = "modified"
    write_lines(path, rows)
    with pytest.raises(ValueError, match="modified_sample"):
        runner.load_set(path.parent)


def test_queueing_and_retry_costs():
    first = dict(
        output_tokens=3,
        rejection="unknown_case at position 8",
        timing={"predicted_ms": 50, "prompt_ms": 10},
    )
    last = dict(output_tokens=2, timing={"predicted_ms": 30, "prompt_ms": 20})
    stages = [
        dict(
            stage="extract",
            attempts=[first, last],
            input_tokens=22,
            output_tokens=5,
            retries=1,
            invalid_json=0,
        )
    ]
    result = timings(
        [dict(report={"trace": stages}, elapsed_ms=250, error=None, sample_id="a")], {"a": 5}
    )
    assert result["p50_ms"] == result["p95_ms"] == 250
    assert result["server_p50_ms"] == result["server_p95_ms"] == 110
    assert result["decode_tokens_per_second"] == 62.5
    assert result["retries"] == 1 and result["output_tokens"] == 5
    assert result["ms_per_message"] == 50
    assert result["attempt_rejections"] == {"unknown_case": 1}


def test_fixed_grouping_scores_downstream_detectors_and_failures():
    sample = generate("dev")[0]
    item, ref = sample.input, sample.reference
    record = dict(mode="fixed", error=None, report=runner.rule_report(item, ref))
    result = score(item, ref, record)
    assert set(result) == {"fixed"}
    assert result["fixed"]["commitment.tp"] == 1 and result["fixed"]["event.tp"] > 0
    failed = score(item, ref, record | dict(error="schema"))["fixed"]
    assert failed["commitment.fn"] == 1 and failed["commitment.tp"] == 0
    assert failed["repeat_true_empty_chats"] == 0


def test_model_check_uses_server_path_and_slot_count(tmp_path, monkeypatch):
    from understory import model

    monkeypatch.chdir(tmp_path)
    valid = tmp_path / "correct.gguf"
    valid.write_bytes(b"expected")
    wrong = tmp_path / "other.gguf"
    wrong.write_bytes(b"different")
    monkeypatch.setenv("MODEL_PATH", str(valid))
    monkeypatch.setattr(model, "MODEL_SHA", checksum(valid))
    props = dict(total_slots=1, build_info="local", default_generation_settings={"n_ctx": 64})
    client = SimpleNamespace(open=lambda *_args, **_kwargs: BytesIO(encode(props).encode()))
    monkeypatch.setattr(runner, "build_opener", lambda _: client)
    for path in (None, str(tmp_path / "not-mounted.gguf")):
        props["model_path"] = path
        with pytest.raises(ValueError, match="unverified_model_path"):
            runner.model_details()
    props["model_path"] = str(wrong)
    with pytest.raises(ValueError, match="unregistered_model"):
        runner.model_details()
    props.update(model_path=str(valid), total_slots=2)
    with pytest.raises(ValueError, match="unsupported_slots"):
        runner.model_details()
    props["total_slots"] = 1
    assert runner.model_details()["sha256"] == checksum(valid)


def test_stale_scoring_rejected_but_dev_can_start_a_new_run(tmp_path, monkeypatch):
    mini_corpus(tmp_path, "dev", 1)
    root = tmp_path / "dev"
    monkeypatch.setattr(report, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "hardware", lambda: {})
    monkeypatch.setattr(runner, "shell", lambda *_: None)
    hashes = runner.source_hashes()
    assert runner.scoring_matches(hashes)
    stale = hashes | {"understory/mining/deadlines.py": "0" * 64}
    assert not runner.scoring_matches(stale)
    assert not runner.scoring_matches(hashes | {"bench/scoring.py": "0" * 64})
    manifest, inputs, refs = runner.load_set(root)
    with monkeypatch.context() as old:
        old.setattr(runner, "source_hashes", lambda: stale)
        prior = runner.freeze(root, manifest, "dev", None)
    save(root / "run.json", encode(prior))
    item = inputs[0]
    ref = refs[item["sample_id"]]
    record = dict(
        sample_id=item["sample_id"],
        mode="rules",
        config_hash=prior["config_hash"],
        cache_key=runner.cache_key(item, ref, "rules", prior["config_hash"]),
        report=runner.rule_report(item, ref),
        error=None,
    )
    write_lines(root / "predictions.jsonl", [record])
    with pytest.raises(ValueError, match="scoring_changed"):
        report.publish("dev", latest=False)
    current = runner.freeze(root, manifest, "dev", None)
    assert prior["config_hash"] != current["config_hash"]
    assert read_lines(root / prior["config_hash"] / "predictions.jsonl") == [record]
    assert not (root / "predictions.jsonl").exists()


@pytest.mark.parametrize("name,field", [("label", "silver_hash"), ("judge", "prediction_hash")])
def test_only_matching_evaluation_results_can_appear(tmp_path, monkeypatch, name, field):
    monkeypatch.setattr(report, "ROOT", tmp_path)
    expected = dict(profile="quick", input_hash="a", reference_hash="b") | {field: "original"}
    result = dict(status="ok", reason="complete", binding=expected, processed=1)
    save(tmp_path / f"{name}.json", encode(result))
    assert report.optional(name, binding=expected)["processed"] == 1
    for key in expected:
        stale = report.optional(name, binding=expected | {key: "changed"})
        assert stale["reason"] == "configuration_mismatch" and "processed" not in stale
