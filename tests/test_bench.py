"""Offline evaluation contracts on generated examples and artificial archives."""

from __future__ import annotations

import io
import json
import tarfile
from collections import Counter
from copy import deepcopy
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from bench.aggregate import aggregate
from bench.baselines import interventions, merged_events
from bench.common import Sample, assert_disjoint, encode, msg
from bench.prepare import select, targets
from bench.report import csv_export, safe_sets
from bench.runner import cache_key, predict, rule_report
from bench.scoring import assignment, case_score, counts, detectors, events, metrics, summarize
from bench.sources import mix, sgd, windows
from bench.synthetic import generate
from bench.twcs import twcs
from understory import model


@pytest.mark.parametrize(
    "vector", json.loads(Path("bench/scoring-examples.json").read_text()), ids=lambda x: x["name"]
)
def test_vectors(vector):
    result = case_score(vector["reference"], vector["prediction"])
    assert result == {k: vector[k] for k in result}


def test_optimality_against_exhaustive_permutations():
    rng = Random(42)
    for n in range(1, 6):
        for _ in range(15):
            g, p = [[[i for i in range(1, 11) if rng.randrange(2)] for _ in range(n)] for _ in range(2)]
            brute = max(
                sum(len(set(g[j]) & set(p[i])) for i, j in enumerate(order))
                for order in permutations(range(n))
            )
            assert case_score(g, p)["membership_counts"][0] == brute
            assert assignment(g, p) == assignment(g, p)
    assert assignment([[1], [2]], [[4]]) == {}
    assert assignment([[1, 3], [2, 4]], [[3, 4], [1, 2]]) == {1: 0, 0: 1}


def test_undefined_support_and_duplicate_instances():
    assert metrics(0, 0, 0) == dict(tp=0, fp=0, fn=0, support=0, precision=None, recall=None, f1=None)
    assert counts([(1, 2)], [(1, 2), (1, 2)]) == (1, 1, 0)
    assert case_score([[1], [1]], [[1]])["case_counts"] == [1, 0, 1]


def test_generation_is_reproducible_balanced_and_partitioned():
    dev = generate("dev")
    test = generate("test")
    assert_disjoint(dev + test)
    assert len(dev) == 8
    assert [s.input for s in test] == [s.input for s in generate("test")]
    assert Counter(s.language for s in test if s.source == "synthetic") == {"ru": 50, "en": 50}
    assert Counter(len(s.messages) for s in test if s.source == "long") == {50: 2, 100: 2, 200: 2}
    quick = select(test, "quick")
    assert len([s for s in quick if s.source == "synthetic"]) == 12
    assert {s.sample_id for s in quick} <= {s.sample_id for s in select(test, "full")}
    for lang in ("ru", "en"):
        refs = [s.reference for s in test if s.language == lang]
        for name in ("commitment", "repeat", "rework"):
            assert any(name in ref["unknown"] for ref in refs)
            assert any(any(e["signal"] == name for e in ref["episodes"]) for ref in refs)
            assert any(not ref["episodes"] and name not in ref["unknown"] for ref in refs)
    assert all(len(sample.cases) > 1 for sample in dev[:2])
    assert all("cases" not in sample.input and "identity" not in sample.input for sample in dev + test)


def test_same_template_and_normalized_text_cannot_cross_splits():
    dev = Sample("dev", "synthetic", "a", "en", [msg(1, "customer", "Example 101!")], [[1]])
    test = Sample("test", "synthetic", "b", "en", [msg(1, "customer", "EXAMPLE 204")], [[1]])
    with pytest.raises(ValueError, match="split_overlap"):
        assert_disjoint([dev, test])
    first = generate("dev")[0]
    changed = generate("test")[0]
    changed.groups.add(next(iter(first.groups)))
    with pytest.raises(ValueError, match="split_overlap"):
        assert_disjoint([first, changed])
    with pytest.raises(ValueError, match="reused_sample"):
        assert_disjoint([first, first])


@pytest.mark.parametrize("sample", generate("dev"), ids=lambda s: s.identity)
def test_dev_state_machine_is_independent_of_rules(sample):
    ref = sample.reference
    actual = rule_report(sample.input, ref)
    totals = detectors(ref, actual["chats"][0]["cases"], actual["mining"], True)
    for signal in ("repeat", "commitment", "rework", "urgent"):
        assert totals[signal + ".fp"] == totals[signal + ".fn"] == 0
    assert not totals["abs_N"] and not totals["abs_D"]
    assert actual["mining"]["audit"]["published_errors"] == 0
    for c in ref["truth_cases"]:
        for event in c["events"]:
            m = sample.messages[event["m"] - 1]
            assert m["role"] == event["actor"]
            assert m["text"][event["start"] : event["end"]] == event["quote"]


def test_merged_and_next_reply_interventions_preserve_source():
    sample = generate("dev")[0]
    original = rule_report(sample.input, sample.reference)
    chat = original["chats"][0]
    copy = deepcopy(chat)
    delta, naive = interventions(chat, original["mining"], sample.reference)
    assert copy == chat
    assert delta["added_cross_case_transitions"] == 2
    assert delta["changed_outcomes"] == 1
    assert naive["commitments"][0]["state"] == "on_time"
    assert original["mining"]["commitments"][0]["state"] == "late"
    copy["cases"][1]["events"].append(copy["cases"][0]["events"][0])
    assert len(merged_events(copy)["cases"][0]["events"]) == len(sample.messages)


def test_duplicated_signal_and_forged_quote():
    sample = generate("dev")[2]
    actual = rule_report(sample.input, sample.reference)
    cases = deepcopy(actual["chats"][0]["cases"])
    cases[0]["events"][0]["quote"] = "forged"
    result = summarize(events(sample.reference["truth_cases"], cases, sample.messages))
    assert result["quote_support"] == 0.5
    actual["mining"]["episodes"] *= 2
    assert detectors(sample.reference, cases, actual["mining"], True)["repeat.fp"] == 1


def test_local_ids_never_match_across_stories():
    sample = generate("dev")[2]
    other = generate("dev")[3]
    positive = rule_report(sample.input, sample.reference)
    positive["mining"]["episodes"] = []
    negative = deepcopy(other.reference)
    negative["episodes"] = []
    records = [
        dict(sample_id=sample.sample_id, error=None, report=positive, mode="product"),
        dict(
            sample_id=other.sample_id,
            error=None,
            report=rule_report(other.input, other.reference),
            mode="product",
        ),
    ]
    data, _ = aggregate(
        dict(profile="quick", planned={"synthetic": 2}),
        [sample.input, other.input],
        {sample.sample_id: sample.reference, other.sample_id: negative},
        records,
        [],
    )
    score = data["slices"]["synthetic"]["metrics"]["product"]["attempted"]["all"]["repeat"]
    assert (score["tp"], score["fp"], score["fn"]) == (0, 1, 1)


def test_two_refusals_are_not_two_true_negatives():
    samples = generate("dev")[:2]
    records = [
        dict(sample_id=s.sample_id, error="output_limit", mode="product", report={}) for s in samples
    ]
    data, errors = aggregate(
        dict(profile="quick", planned={"synthetic": 2}),
        [s.input for s in samples],
        {s.sample_id: s.reference for s in samples},
        records,
        [],
    )
    subset = data["slices"]["synthetic"]
    assert subset["status"] == "failed" and len(errors) == 2
    assert "successful" not in subset["metrics"]["product"]
    totals = subset["metrics"]["product"]["attempted"]["all"]
    assert totals["commitment"]["fn"] == 2 and totals["counts"]["repeat_true_empty_chats"] == 0
    assert totals["membership"]["f1"] == 0


def test_silver_scores_only_explicitly_accepted_signal_case_units():
    s = generate("dev")[0]
    report = rule_report(s.input, s.reference)
    silver = dict(cases=s.cases, episodes=[], accepted=[dict(case_id="1", signal="repeat")])
    out = detectors(silver, report["chats"][0]["cases"], report["mining"], True)
    assert out["commitment_excluded"] == out["commitment_unscored_predictions"] == 1
    assert "commitment" not in summarize(out)
    assert out["repeat_units"] == 1


def test_no_data_leakage_in_model_payload(monkeypatch):
    item = generate("dev")[0]
    ref = item.reference | {"pair": "NEVER_EXPOSE_REFERENCE"}
    markers = []

    def intercept(client, request, *args):
        markers.append(request)
        raise model.Invalid("context_limit")

    monkeypatch.setattr(model, "_generate", intercept)

    async def execute():
        for mode in ("product", "fixed"):
            report, error = await predict(item.input, ref, mode)
            assert error == "context_limit"
            assert not report["chats"]

    import asyncio

    asyncio.run(execute())
    assert len(markers) == 2
    for payload in markers:
        assert "NEVER_EXPOSE_REFERENCE" not in encode(payload)
        assert item.sample_id not in encode(payload)
        rows = json.loads(payload[1]["content"].split("CHAT ", 1)[1])
        assert rows == [
            [m[k] for k in ("m", "timestamp", "role", "reply_to", "text")] for m in item.messages
        ]
    constraints = json.loads(markers[1][0]["content"].splitlines()[-1])
    assert constraints == {f"case_{i}": group for i, group in enumerate(ref["cases"], 1)}
    assert markers[0][0]["content"] == model.PROMPT
    assert json.dumps(constraints) not in markers[0][0]["content"]


def test_irc_preserves_context_edges_self_links_and_unknown_positions():
    lines = ["=== Example [a@b.com] has joined #ubuntu"] * 1000
    lines += [
        "[10:00] <nick> Hi",
        "[10:01] <other> nick: help",
        "=== name [abc@private] has left",
        "[10:02] <nick> ?",
    ]
    edges = [(990, 1000), (990, 1001), (1002, 1002)]
    sample = next(windows(lines, edges, "test", "demo", 4))
    assert sample.cases == [[1, 2], [3]]
    assert sample.annotations == dict(unknown_positions=[4], cut_threads=1)
    assert sample.messages[0]["role"] in sample.messages[1]["text"]
    assert "private" not in encode(sample.input)
    assert all(m["reply_to"] is None for m in sample.messages)
    assert all(m["role"] not in {"customer", "agent"} for m in sample.messages)


@pytest.mark.parametrize("layout", ["sequential", "interleaved", "return", "similar_goals"])
def test_mix_has_only_local_ids_no_times_and_preserves_order(layout):
    source = [
        [msg(1, "customer", "start", "a"), msg(2, "agent", "end", "b", 1)],
        [msg(1, "customer", "second"), msg(2, "agent", "last")],
    ]
    rows, groups = mix(source, layout)
    assert all(row["timestamp"] is row["reply_to"] is None for row in rows)
    for thread, positions in zip(source, groups, strict=True):
        assert [rows[i - 1]["text"] for i in positions] == [r["text"] for r in thread]


def test_sgd_rejects_multi_service_and_masks_internal_annotations(tmp_path):
    path = tmp_path / "mini.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        rows = [
            dict(
                services=["SECRET_SERVICE"],
                dialogue_id=str(i),
                turns=[
                    dict(speaker="USER", utterance=word, frames=["SECRET_FRAME"]),
                    dict(speaker="SYSTEM", utterance="Thanks"),
                ],
            )
            for i, word in enumerate(["hi", "there", "ignored"])
        ]
        rows[-1]["services"].append("other")
        info = tarfile.TarInfo("repo/dev/dialogues_001.json")
        payload = encode(rows).encode()
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    result = sgd(path)
    assert len(result) == 1
    assert all(word not in encode(result[0].input) for word in ("SECRET", "ignored", "USER", "SYSTEM"))
    assert len(result[0].cases) == 2


def test_twcs_synthetic_csv_pairs_edges_conflicts_and_mixes():
    samples, stats = twcs(Path("bench/twcs-example.csv"))
    assert_disjoint(samples)
    assert (
        stats["conflicts"] == stats["duplicates"] == stats["ambiguous"] == stats["missing_target"] == 1
    )
    assert stats["dm_mentions"] == 1
    assert any(s.source == "mixed_support" for s in samples)
    assert any(s.cases == [[1, 2], [3, 4]] for s in samples)
    for s in samples:
        assert "@user" not in encode(s.input)
        assert all(m["reply_to"] is None for m in s.messages)
        assert "I already sent" not in encode(s.input) or s.source == "support_random"


def test_cache_invalidation_inputs_settings_and_mode():
    s = generate("dev")[0]
    assert (
        len(
            {
                cache_key(source, s.reference, mode, config)
                for source in (s.input, s.input | dict(as_of=None))
                for mode in ("rules", "fixed", "product")
                for config in ("v1", "v2")
            }
        )
        == 12
    )


def test_public_exports_cannot_publish_private_fields():
    s = generate("dev")[0]
    report = rule_report(s.input, s.reference)
    secret = "SENSITIVE_TEST_DATA"
    report["chats"][0]["messages"][0]["text"] = secret
    report["mining"]["cards"][0]["title"] = secret
    record = dict(sample_id=s.sample_id, mode="product", error=None, report=report)
    data, errors = aggregate(
        dict(profile="quick", planned=targets("quick")),
        [s.input],
        {s.sample_id: s.reference},
        [record],
        [],
    )
    safe_sets(data["slices"])
    assert secret not in encode([data, errors])
    assert secret not in csv_export(data)
    data["slices"]["synthetic"]["metrics"]["raw"] = secret
    with pytest.raises(ValueError, match="unsafe_metrics"):
        safe_sets(data["slices"])


def test_empty_slices_and_unavailable_sources_do_not_produce_false_zeros():
    stats, _ = aggregate(dict(profile="quick", planned=targets("quick")), [], {}, [], [])
    assert stats["slices"]["support_random"]["status"] == "blocked"
    assert stats["slices"]["support_random"]["metrics"] == {}
    assert stats["slices"]["support_random"]["coverage"] is None
