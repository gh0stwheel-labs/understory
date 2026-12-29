"""Offline boundary tests for the live regression runner. No server or weights required."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from bench import regression
from bench.common import checksum, digest, encode, msg, read_lines, save, write_lines
from bench.regression import (
    FIX,
    Runs,
    Unavailable,
    counterfactual,
    edge_result,
    proper_prefix,
    public_import,
    signature,
)
from bench.runner import cache_key
from understory import pipeline
from understory.importer import parse
from understory.mining import mine
from understory.model import CONFIG, request_messages


@pytest.fixture
def requests(monkeypatch):
    captured = []
    monkeypatch.delenv("UNDERSTORY_LANGFUSE", raising=False)

    async def extract(client, messages, catalog, trace, fixed, irc):
        assert not fixed and not irc
        request = request_messages(messages, catalog, fixed, irc, "")
        captured.append(request)
        trace.append({"stage": "extract", "input_hash": digest(request)})
        events = []
        for m in messages:
            events.append(
                dict(
                    m=m["m"],
                    actor=m["role"],
                    act="provide" if m["role"] == "customer" else "request",
                    object="order_id",
                    subject="A",
                    quote=m["text"],
                    due_text="",
                )
            )
        case = dict(
            id="A",
            messages=[m["m"] for m in messages],
            events=events,
            process="transfer_status",
            status="open",
            status_evidence=[],
            goal="Fixture",
        )
        return dict(messages=messages, cases=[case], unassigned=[])

    monkeypatch.setattr(pipeline, "extract", extract)
    return captured


def history() -> list[dict]:
    return [
        msg(1, "customer", "Protected order [ORDER_1].", "2026-01-01T04:00:00Z"),
        msg(2, "agent", "Please provide the ID.", "2026-01-01T04:01:00Z", 1),
        msg(3, "customer", "Late comment.", "2026-01-01T04:02:00Z", 2),
    ]


def test_csv_bijection_changes_only_technical_ids():
    original = public_import(history())["chats"][0]
    renamed = public_import(history(), renamed=True)["chats"][0]
    assert original["id"] != renamed["id"]
    for x, y in zip(original["messages"], renamed["messages"], strict=True):
        assert x.pop("message_id") != y.pop("message_id")
        assert x == y
    assert [m["reply_to"] for m in original["messages"]] == [None, 1, 2]


def test_prefix_has_a_strict_boundary_and_never_cuts_timestamp_ties():
    messages = history()
    messages[1]["timestamp"] = messages[2]["timestamp"]
    assert len(proper_prefix(messages)) == 1
    messages[0]["timestamp"] = messages[1]["timestamp"]
    assert not proper_prefix(messages)
    messages[0]["timestamp"] = None
    assert not proper_prefix(messages)


async def test_local_names_are_ignored_but_business_measurements_are_compared(requests):
    first = await pipeline.analyze(public_import(history()))
    second = await pipeline.analyze(public_import(history(), renamed=True))
    case = second["chats"][0]["cases"][0]
    case["id"] = "renamed"
    second["mining"] = mine(second["chats"])
    assert signature(first) == signature(second)
    case["events"][1]["act"] = "confirm"
    second["mining"] = mine(second["chats"])
    assert signature(first)["result_hash"] != signature(second)["result_hash"]
    assert "Protected" not in encode(signature(first))


async def quick_dataset(tmp_path: Path, *, support=False):
    folder = tmp_path / "quick"
    item = {"sample_id": "opaque", "messages": history(), "as_of": history()[-1]["timestamp"]}
    ref = {
        "sample_id": "opaque",
        "slice": "support_random" if support else "synthetic",
        "split": "test",
        "label": "reply_proxy" if support else "synthetic_truth",
        "cases": [[1, 2, 3]],
        "hidden": "DO_NOT_SEND",
    }
    write_lines(folder / "inputs.jsonl", [item])
    write_lines(folder / "references.jsonl", [ref])
    save(
        folder / "manifest.json",
        encode(
            dict(
                input_hash=digest([item]),
                reference_hash=digest([ref]),
                sources={"twcs": {"status": "blocked"}},
                selected={ref["slice"]: 1},
            )
        ),
    )
    save(folder / "run.json", encode({"config": {"files": {}}, "config_hash": "fixed"}))
    report = await pipeline.analyze(
        {"chats": [dict(id="1", messages=item["messages"])], "trace": []}, as_of=item["as_of"]
    )
    record = dict(
        mode="product",
        sample_id="opaque",
        report=report,
        error=None,
        cache_key=cache_key(item, ref, "product", "fixed"),
    )
    write_lines(folder / "predictions.jsonl", [record])


async def test_reuse_original_then_issue_four_independent_calls_and_resume(tmp_path, requests):
    await quick_dataset(tmp_path)
    runs = Runs(tmp_path, {})
    await runs.pairs()
    assert len(requests) == 5
    assert requests[0] == requests[1] == requests[2]
    assert requests[3] == requests[4] and "Late comment" not in encode(requests[4])
    for key in ("DO_NOT_SEND", "opaque", "renamed_", "synthetic_truth"):
        assert key not in encode(requests)
    assert runs.summary["synthetic"] and runs.summary["failed_pairs"] == 0
    for kind in ("control", "id", "prefix"):
        assert runs.summary[f"{kind}_pairs"] == 1
        assert runs.summary[f"{kind}_inputs_changed"] == runs.summary[f"{kind}_results_changed"] == 0
    checkpoints = list((tmp_path / "regression-runs").glob("*.json"))
    assert len(checkpoints) == 4
    assert all("Protected" not in path.read_text() for path in checkpoints)
    repeat = Runs(tmp_path, {})
    await repeat.pairs()
    assert len(requests) == 5 and repeat.summary == runs.summary


async def test_blocked_source_cannot_be_used_as_a_real_support_example(tmp_path, requests):
    await quick_dataset(tmp_path, support=True)
    with pytest.raises(Unavailable, match="no_support_permission"):
        await Runs(tmp_path, {}).pairs()
    assert len(requests) == 1


async def test_stale_inputs_and_configuration_cannot_reuse_quick_output(tmp_path, requests):
    await quick_dataset(tmp_path)
    with pytest.raises(Unavailable, match="configuration_changed"):
        await Runs(tmp_path, {"prompt": "new"}).pairs()
    path = tmp_path / "quick" / "predictions.jsonl"
    row = read_lines(path)[0]
    write_lines(path, [row | {"cache_key": "stale"}])
    with pytest.raises(Unavailable, match="unverified_prediction"):
        await Runs(tmp_path, {}).pairs()


async def test_a_failed_pair_never_counts_as_consistency(tmp_path, requests):
    await quick_dataset(tmp_path)
    path = tmp_path / "quick" / "predictions.jsonl"
    row = read_lines(path)[0]
    row["report"]["errors"] = [{"id": "1", "code": "invalid_json"}]
    write_lines(path, [row])
    runs = Runs(tmp_path, {})
    await runs.pairs()
    assert runs.summary["failed_pairs"] == 2
    assert runs.summary["id_pairs"] == runs.summary["control_pairs"] == 0
    assert runs.summary["prefix_pairs"] == 1


async def test_snapshots_and_twelve_edge_inputs_are_scored_without_reference_leakage(
    tmp_path, requests
):
    snapshots = tmp_path / "snapshots"
    for name, source in regression.SOURCES.items():
        fixture = FIX / source
        cutoff = CONFIG["synthetic_mixed_as_of"] if name == "mixed" else None
        report = await pipeline.analyze(parse(fixture.read_bytes(), "csv"), as_of=cutoff)
        report["source_sha256"] = checksum(fixture)
        save(snapshots / f"{name}.json", encode(report))
    before = len(requests)
    runs = Runs(tmp_path, {})
    await runs.fixtures(snapshots)
    assert len(requests) - before == 14  # two edits plus 12 edge cases
    assert runs.summary["edge_cases"] == 12
    assert all(k in runs.summary for k in ("coverage", "action_f1", "pair_f1", "base_n", "edited_d"))
    edges = read_lines(FIX / "edge-cases.jsonl")
    for row, wire in zip(edges, requests[before + 2 :], strict=True):
        user = wire[1]["content"]
        assert row["id"] not in user and "expected" not in user
        assert len(json.loads(user.split("\nCHAT ")[1])) == len(row["messages"])
    assert json.loads((tmp_path / "regression-edited.json").read_text())["conversation_count"] == 12
    assert json.loads((tmp_path / "regression-base.json").read_text())["message_count"] == 48


def test_announcement_is_not_a_completed_check():
    row = next(r for r in read_lines(FIX / "edge-cases.jsonl") if r["id"] == "promise")
    data = {
        "errors": [],
        "mining": {"status_ids": ["1"], "repeat_order_id": {"eligible_ids": ["1"], "matched_ids": []}},
        "chats": [
            {
                "cases": [
                    {
                        "events": [
                            {
                                "m": 2,
                                "actor": "agent",
                                "act": "other",
                                "object": "check",
                                "quote": "Сейчас проверю.",
                                "due_text": "",
                            }
                        ]
                    }
                ]
            }
        ],
    }
    assert edge_result(row, data)["passed"]
    altered = deepcopy(data)
    altered["chats"][0]["cases"][0]["events"][0]["act"] = "update"
    assert not edge_result(row, altered)["passed"]


def test_counterfactuals_edit_source_data_only():
    earlier = counterfactual("earlier")["chats"][0]["messages"]
    assert [m["message_id"] for m in earlier][17:19] == ["19", "20"]
    assert earlier[17]["reply_to"] == 9
    assert earlier[17]["timestamp"] == "2026-12-01T10:25:00+07:00"
    assert len(counterfactual("no_defect")["chats"][0]["messages"]) == 49
    assert len(counterfactual("no_rent")["chats"][0]["messages"]) == 32
    assert all(m["timestamp"] is None for m in counterfactual("undated")["chats"][0]["messages"])
    assert (
        counterfactual("fresh_id")["chats"]
        == parse((FIX / "mixed-50.csv").read_bytes(), "csv")["chats"]
    )
