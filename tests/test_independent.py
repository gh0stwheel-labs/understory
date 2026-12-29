"""Offline protocol tests. All model replies below are artificial contract vectors."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest

from bench.common import digest, encode, msg, read_lines, save, write_lines
from bench.independent import (
    AXES,
    JUDGE,
    SIGNALS,
    TEACHER,
    Config,
    Consensus,
    Evaluator,
    evaluate,
    judge_payload,
    provenance,
    ratings,
    teacher_payload,
)
from bench.runner import cache_key
from understory.mining import mine
from understory.model import MODEL_SHA


def evaluator(index: int, source: str = "import") -> dict:
    return dict(
        family=f"family{index}",
        model_id=f"offline-model-{index}",
        revision="v1",
        weights_sha256=str(index) * 64,
        approved=True,
        endpoint=f"http://127.0.0.1:{3000 + index}/v1/chat/completions",
        allowed_slices=["support_random"],
        source=source,
    )


def support() -> dict:
    turns = [
        ("customer", "Order [ORDER_1] is delayed."),
        ("agent", "Please send your order ID."),
        ("agent", "I will check by 09:20 today."),
        ("agent", "The shipment is now approved."),
    ]
    return dict(
        sample_id="hidden-sample-key",
        messages=[
            msg(i, actor, text, f"2026-04-01T09:{minute:02}:00+02:00", 1 if i > 1 else None)
            for i, ((actor, text), minute) in enumerate(zip(turns, (0, 2, 5, 25), strict=True), 1)
        ],
        as_of="2026-04-01T09:30:00+02:00",
    )


def group(*positions: int) -> dict:
    return dict(
        messages=list(positions), signals={s: dict(verdict="absent", episodes=[]) for s in SIGNALS}
    )


def annotation() -> dict:
    refs = [dict(m=row["m"], role=row["role"], quote=row["text"]) for row in support()["messages"]]
    case = group(1, 2, 3, 4)
    case["signals"]["repeat"] = {
        "verdict": "present",
        "episodes": [
            dict(
                state="repeated", object_type="order_id", due_text=None, due_utc=None, evidence=refs[:2]
            )
        ],
    }
    case["signals"]["commitment"] = {
        "verdict": "present",
        "episodes": [
            dict(
                state="late",
                object_type="status",
                due_text="by 09:20 today",
                due_utc="2026-04-01T07:20:00+00:00",
                evidence=refs[2:],
            )
        ],
    }
    return dict(cases=[case], neutral=[], ambiguous=[])


def compare(first, second):
    consensus = Consensus()
    item = support()
    result = consensus.compare(item, teacher_payload(item), first, second)
    return result, consensus.summary()


def test_automatic_agreement_records_positive_and_negative_units_separately():
    other = annotation()
    other["cases"][0]["signals"]["repeat"]["episodes"][0]["object_type"] = "transaction_id"
    result, counts = compare(annotation(), other)
    assert result["input_hash"] == digest(support())
    assert result["cases"] == [[1, 2, 3, 4]]
    assert len(result["episodes"]) == 2 and result["episodes"][0]["late_minutes"] == 5
    assert result["episodes"][0]["case_id"] == "0"
    assert len(result["accepted"]) == 3
    assert counts["partition"]["coverage"] == counts["partition"]["agreement_rate"] == 1
    assert counts["rework"]["negative"] == counts["commitment"]["positive"] == 1


def test_disagreement_drops_only_the_disputed_signal():
    other = annotation()
    other["cases"][0]["signals"]["repeat"] = {"verdict": "absent", "episodes": []}
    result, counts = compare(annotation(), other)
    assert counts["repeat"]["conflict"] == 1
    assert counts["repeat"]["accepted_lengths"] == [] and counts["repeat"]["excluded_lengths"] == [4]
    assert {x["signal"] for x in result["accepted"]} == {"commitment", "rework"}
    assert {x["signal"] for x in result["episodes"]} == {"commitment"}


def test_two_unknowns_are_not_two_negatives():
    left = annotation()
    left["cases"][0]["signals"]["rework"]["verdict"] = "unknown"
    result, counts = compare(left, deepcopy(left))
    assert len(result["accepted"]) == 2
    assert counts["rework"]["abstain"] == 1 and counts["rework"]["negative"] == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("state", "on_time"),
        ("due_utc", "2026-04-01T09:20:00+02:00"),
        ("due_utc", "2026-04-01T07:00:00Z"),
        ("due_text", "in 15 minutes"),
        ("evidence", []),
    ],
)
def test_false_time_or_wrong_outcome_cannot_become_silver(field, value):
    bad = annotation()
    bad["cases"][0]["signals"]["commitment"]["episodes"][0][field] = value
    result, counts = compare(bad, deepcopy(bad))
    assert counts["commitment"]["invalid"] == 1
    assert counts["commitment"]["agreement_rate"] is None
    assert len(result["accepted"]) == 2


@pytest.mark.parametrize(
    ("field", "value"), [("m", True), ("m", 5), ("role", "agent"), ("quote", "fake text")]
)
def test_invalid_reference_excludes_whole_episode_set(field, value):
    bad = annotation()
    bad["cases"][0]["signals"]["repeat"]["episodes"][0]["evidence"][0][field] = value
    result, counts = compare(bad, annotation())
    assert counts["repeat"]["invalid"] == 1
    assert all(x["signal"] != "repeat" for x in result["accepted"])


def test_membership_comparison_is_a_multiset_and_never_aligns_by_predictions():
    groups = dict(cases=[group(1, 2), group(2, 3)], neutral=[4], ambiguous=[])
    result, _ = compare(groups, groups | {"cases": list(reversed(groups["cases"]))})
    assert result["cases"] == [[1, 2], [2, 3]] and result["unknown_positions"] == [4]
    repeated = dict(cases=[group(1, 2), group(1, 2), group(2, 3)], neutral=[4], ambiguous=[])
    result, counts = compare(groups, repeated)
    assert result is None and counts["partition"]["conflict"] == 1
    assert all(counts[s]["total"] == 0 for s in SIGNALS)
    result, counts = compare(repeated, repeated)
    assert counts["rework"]["abstain"] == 2
    assert all(unit["case_id"] == "2" for unit in result["accepted"])


@pytest.mark.parametrize(
    ("other", "reason"),
    [
        (None, "missing"),
        (dict(cases=[group(1, 2, 3)], neutral=[], ambiguous=[]), "invalid"),
        (dict(cases=[group(1, 2, 3)], neutral=[1, 4], ambiguous=[]), "invalid"),
        (dict(cases=[group(1, 2, 3)], neutral=[], ambiguous=[4]), "abstain"),
    ],
)
def test_no_dependent_scoring_on_unsupported_partition(other, reason):
    result, counts = compare(annotation(), other)
    assert result is None and counts["partition"][reason] == 1
    assert counts["commitment"]["total"] == 0


@pytest.mark.parametrize(
    "changes",
    [
        dict(weights_sha256=MODEL_SHA),
        dict(weights_sha256="1" * 64),
        dict(family="family1"),
        dict(family="qwen"),
        dict(model_id="offline-model-1"),
        dict(approved=False),
        dict(allowed_slices=["private"]),
        dict(endpoint="https://outside.example/v1/chat/completions"),
        dict(endpoint="http://127.0.0.1:7070@outside.example/v1/chat/completions"),
        dict(endpoint="http://127.0.0.1:65536/v1/chat/completions"),
    ],
)
def test_explicit_permission_and_distinct_weights_required(changes):
    with pytest.raises(ValueError):
        Config.model_validate({"teachers": [evaluator(1), evaluator(2) | changes]}).check()
    with pytest.raises(ValueError):
        Config.model_validate({"teachers": [evaluator(1), evaluator(2)], "judge": evaluator(2)}).check()


def seed(root: Path, item: dict | None = None) -> tuple[dict, dict]:
    item = item or support()
    ref = dict(
        sample_id=item["sample_id"],
        split="test",
        slice="support_random",
        label="reply_proxy",
        cases=[[1, 2, 3, 4]],
        groups=["hidden-reference-group"],
    )
    path = root / "quick"
    write_lines(path / "inputs.jsonl", [item])
    write_lines(path / "references.jsonl", [ref])
    manifest = dict(
        profile="quick",
        input_hash=digest([item]),
        reference_hash=digest([ref]),
        sources={"twcs": {"status": "ok"}},
    )
    save(path / "manifest.json", encode(manifest))
    return item, ref


def test_no_configuration_or_single_teacher_never_connects(monkeypatch, tmp_path):
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **kw: pytest.fail("unapproved call"))
    monkeypatch.setenv("OPENAI_API_KEY", "should-never-be-used")
    seed(tmp_path)
    assert evaluate("label", tmp_path)["status"] == "blocked"
    assert evaluate("judge", tmp_path)["status"] == "not_run"
    save(tmp_path / "evaluation.json", encode({"teachers": [evaluator(1, "loopback")]}))
    assert evaluate("label", tmp_path)["reason"] == "unconfigured"


@pytest.mark.parametrize("duplicate", [True, False])
def test_aliases_without_distinct_weight_hashes_never_reach_an_endpoint(
    monkeypatch, tmp_path, duplicate
):
    seed(tmp_path)
    first, alias = evaluator(1, "loopback"), evaluator(2, "loopback")
    alias.update(model_id="different-name", family="second-family", revision="other")
    if duplicate:
        alias["weights_sha256"] = first["weights_sha256"]
    else:
        del alias["weights_sha256"]
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **kw: pytest.fail("identity check bypassed"))
    save(tmp_path / "evaluation.json", encode({"teachers": [first, alias]}))
    result = evaluate("label", tmp_path)
    assert result["status"] == "blocked" and result["reason"] == "invalid_config"
    assert not (tmp_path / "silver.jsonl").exists()


def test_actual_model_body_is_an_independent_masked_prefix(monkeypatch, tmp_path):
    item = support()
    item["messages"][0].update(
        message_id="hidden-technical-id", text="Order [ORDER_1] is delayed. user@example.net"
    )
    item["messages"][-1].update(text="hidden-future-answer")
    item["as_of"] = "2026-04-01T09:18:00+02:00"
    seed(tmp_path, item)
    config = {"teachers": [evaluator(1, "loopback"), evaluator(2, "loopback")]}
    save(tmp_path / "evaluation.json", encode(config))
    requests = []

    def capture(request):
        body = json.loads(request.content)
        requests.append(body["messages"])
        assert request.url.host == "127.0.0.1"
        assert "authorization" not in request.headers
        answer = dict(cases=[group(1, 2, 3)], neutral=[], ambiguous=[])
        return httpx.Response(
            200, json={"model": body["model"], "choices": [{"message": {"content": encode(answer)}}]}
        )

    original = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(capture), **kw)
    )
    assert evaluate("label", tmp_path)["status"] == "ok"
    assert len(requests) == 2 and requests[0] == requests[1]
    assert all(
        s not in encode(requests) for s in ("hidden-", "user@example", "support_random", "reply_proxy")
    )
    visible = json.loads(requests[0][1]["content"])
    assert "[EMAIL_1]" in visible["CHAT"][0][-1]
    assert len(visible["CHAT"]) == 3 and all(m[3] is None for m in visible["CHAT"])


def test_import_requires_exact_provenance_and_public_summary_has_no_free_text(tmp_path):
    item, _ = seed(tmp_path)
    teachers = [evaluator(1), evaluator(2)]
    save(tmp_path / "evaluation.json", encode({"teachers": teachers}))
    for i, role in enumerate(("A", "B")):
        stamp = provenance(Evaluator.model_validate(teachers[i]), TEACHER, teacher_payload(item))
        write_lines(
            tmp_path / "independent" / "imports" / f"{role}.jsonl", [stamp | {"answer": annotation()}]
        )
    result = evaluate("label", tmp_path)
    assert result["status"] == "ok" and result["repeat"]["positive"] == 1
    silver = read_lines(tmp_path / "silver.jsonl")
    assert result["binding"]["profile"] == "quick"
    assert result["binding"]["input_hash"] == digest([item])
    assert result["binding"]["silver_hash"] == digest(silver)
    assert len(silver[0]["episodes"]) == 2
    assert "Order [ORDER_" not in encode(silver)
    assert all(k not in encode(result) for k in ("hidden-", "Order [ORDER_", "offline-model-"))
    path = tmp_path / "independent" / "imports" / "B.jsonl"
    changed = read_lines(path)[0] | {"task_hash": "mismatched"}
    write_lines(path, [changed])
    stale = evaluate("label", tmp_path)
    assert stale["partition"]["invalid"] == 1 and stale["status"] == "blocked"
    assert not read_lines(tmp_path / "silver.jsonl")


def predicted(item: dict) -> dict:
    events = [
        dict(
            m=1,
            actor="customer",
            act="provide",
            object="order_id",
            subject="A",
            quote="[ORDER_1]",
            due_text="",
        ),
        dict(
            m=2,
            actor="agent",
            act="request",
            object="order_id",
            subject="A",
            quote="order ID",
            due_text="",
        ),
    ]
    case = dict(
        id="A",
        process="transfer_status",
        goal="Confidential",
        messages=[1, 2, 3, 4],
        status="open",
        status_evidence=[],
        events=events,
    )
    chat = dict(id="1", messages=item["messages"], cases=[case], unassigned=[], as_of=item["as_of"])
    return dict(chats=[chat], mining=mine([chat]), model="hidden-model")


def test_judge_is_blind_and_preserves_null_scores(tmp_path):
    item, ref = seed(tmp_path)
    report = predicted(item)
    model = evaluator(3)
    save(
        tmp_path / "evaluation.json", encode({"teachers": [evaluator(1), evaluator(2)], "judge": model})
    )
    record = dict(
        sample_id=item["sample_id"],
        mode="product",
        error=None,
        report=report,
        cache_key=cache_key(item, ref, "product", "frozen"),
    )
    write_lines(tmp_path / "quick" / "predictions.jsonl", [record])
    save(tmp_path / "quick" / "run.json", encode({"config_hash": "frozen"}))
    payload = judge_payload(report["mining"]["cards"][0], item["messages"])
    assert "hidden-" not in encode(payload) and "Confidential" not in encode(payload)
    stamp = provenance(Evaluator.model_validate(model), JUDGE, payload)
    scores = {axis: dict(score=2, refs=["E1"], reason="local only") for axis in AXES}
    scores["measurability"]["score"] = None
    scores["correctness"]["score"] = 0
    write_lines(tmp_path / "independent" / "imports" / "judge.jsonl", [stamp | {"answer": scores}])
    result = evaluate("judge", tmp_path)
    assert result["status"] == "ok"
    assert result["binding"] == dict(
        profile="quick",
        input_hash=digest([item]),
        reference_hash=digest([ref]),
        prediction_hash=digest([digest(record)]),
    )
    assert result["measurability"]["unknown"] == result["correctness"]["zero"] == 1
    assert result["actionability"]["two"] == 1
    assert "local only" not in encode(result)
    assert "local only" in (tmp_path / "independent" / "judge.jsonl").read_text()
    scores["relevance"]["refs"] = ["not-provided"]
    with pytest.raises(ValueError):
        ratings(scores, payload)


def test_same_message_rejection_and_request_can_share_a_position():
    item = support()
    turns = [
        ("customer", "Uploaded scan."),
        ("agent", "Date cut off. Please try again."),
        ("customer", "Corrected scan."),
    ]
    item["messages"] = [msg(m, role, text) for m, (role, text) in enumerate(turns, 1)]
    item["as_of"] = None
    answer = dict(cases=[group(1, 2, 3)], neutral=[], ambiguous=[])
    refs = [
        dict(m=1, role="customer", quote="Uploaded scan."),
        dict(m=2, role="agent", quote="Date cut off."),
        dict(m=2, role="agent", quote="Please try again."),
        dict(m=3, role="customer", quote="Corrected scan."),
    ]
    episode = dict(state="corrected", object_type="scan", evidence=refs, due_text=None, due_utc=None)
    answer["cases"][0]["signals"]["rework"] = dict(verdict="present", episodes=[episode])
    result = Consensus().compare(item, teacher_payload(item), answer, answer)
    assert result["episodes"][0]["positions"] == [1, 2, 2, 3]
    assert result["episodes"][0]["evidence"][1]["start"] < result["episodes"][0]["evidence"][2]["start"]


def test_non_unique_quote_requires_abstention():
    sample = support()
    sample["messages"][1]["text"] *= 2
    judge = Consensus()
    result = judge.compare(sample, teacher_payload(sample), annotation(), annotation())
    assert judge.summary()["repeat"]["abstain"] == 1
    assert all(unit["signal"] != "repeat" for unit in result["accepted"])


def test_hash_of_hidden_suffix_does_not_change_what_the_teachers_see():
    sample = support()
    sample["as_of"] = "2026-04-01T09:10:00+02:00"
    prefix = teacher_payload(sample)
    sample["messages"][-1]["text"] = "Different future outcome"
    assert teacher_payload(sample) == prefix
    answer = dict(cases=[group(1, 2, 3)], neutral=[], ambiguous=[])
    result = Consensus().compare(sample, prefix, answer, answer)
    assert result["unknown_positions"] == [4]


def test_judge_refuses_unrelated_transcript_even_with_a_valid_cache_key(tmp_path, monkeypatch):
    item, ref = seed(tmp_path)
    unrelated = deepcopy(item)
    unrelated["messages"][0]["text"] = "Private transcript [ORDER_1]"
    save(tmp_path / "evaluation.json", encode({"judge": evaluator(3, "loopback")}))
    record = dict(
        sample_id=item["sample_id"],
        mode="product",
        error=None,
        report=predicted(unrelated),
        cache_key=cache_key(item, ref, "product", "frozen"),
    )
    write_lines(tmp_path / "quick" / "predictions.jsonl", [record])
    save(tmp_path / "quick" / "run.json", encode({"config_hash": "frozen"}))
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **kw: pytest.fail("foreign transcript sent"))
    assert evaluate("judge", tmp_path)["status"] == "not_run"


def test_unauthorized_source_and_denied_subset_block_both_voices(tmp_path, monkeypatch):
    seed(tmp_path)
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **kw: pytest.fail("permissions ignored"))
    pair = [
        evaluator(1, "loopback"),
        evaluator(2, "loopback") | {"allowed_slices": ["support_challenge"]},
    ]
    save(tmp_path / "evaluation.json", encode({"teachers": pair}))
    assert evaluate("label", tmp_path)["partition"]["missing"] == 1
    manifest = tmp_path / "quick" / "manifest.json"
    data = json.loads(manifest.read_text())
    data["sources"]["twcs"]["status"] = "blocked"
    save(manifest, encode(data))
    assert evaluate("label", tmp_path)["status"] == "blocked"
