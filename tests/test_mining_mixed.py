"""Regression on supplied key events only. Never use these inputs during inference."""

import csv
import json
from pathlib import Path

import pytest

import check_cases
from understory.mining import mine
from understory.validation import validate

FIX = Path("fixtures")


def mixed(
    *, earlier: bool = False, no_defect: bool = False, new_id: bool = False, no_rent: bool = False
) -> dict:
    with (FIX / "mixed-50.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))
    raw = json.loads((FIX / "mixed-50.events.json").read_text())
    if earlier:
        rows[18].update(timestamp="2026-12-01T10:25:00+07:00", reply_to="9")
        rows[19].update(timestamp="2026-12-01T10:26:00+07:00")
        rows = [row for row in rows if row["message_id"] != "18"]
    if no_defect:
        rows[44]["reply_to"] = "43"
        rows = [row for row in rows if row["message_id"] != "44"]
    if no_rent:
        rows[6]["text"] = rows[6]["text"].split(".")[0] + "."
        raw["cases"] = [case for case in raw["cases"] if case["process"] != "rent"]
        remaining = {m for case in raw["cases"] for m in case["messages"]}
        rows = [row for row in rows if int(row["message_id"]) in remaining]
    rows.sort(key=lambda row: row["timestamp"])
    positions = {int(row["message_id"]): i for i, row in enumerate(rows, 1)}
    order_facts = set()
    for case in raw["cases"]:
        for key in ("messages", "status_evidence"):
            case[key] = [positions[m] for m in case[key] if m in positions]
        case["events"] = [event for event in case["events"] if event["m"] in positions]
        for event in case["events"]:
            event["m"] = positions[event["m"]]
            if new_id:
                event["quote"] = event["quote"].replace("TT-303", "ZX-87540")
            if event["object"] == "order_id" and event["act"] == "provide":
                order_facts.add(event["quote"])
    for i, row in enumerate(rows, 1):
        if new_id:
            row["text"] = row["text"].replace("TT-303", "ZX-87540")
        row.update(
            m=i,
            reply_to=positions.get(int(row["reply_to"] or "0")),
            orders=[value for value in order_facts if value in row["text"]],
        )
    return dict(id="demo", as_of="2026-12-04T14:30:00+07:00", **validate(raw, rows))


def test_reference_events_and_queue_order():
    history = mixed()
    report = mine([history])
    assert check_cases.evaluate(report["case_output"])["all_ok"]
    assert report["conversation_count"] == 1
    assert report["case_count"] == 4
    assert report["message_count"] == 50
    assert report["membership_count"] == 51
    assert report["timeliness"]["rate"] == 0.5
    assert report["timeliness"]["unobserved"] == 1
    first, second, *_ = report["cards"]
    assert first["state"] == "unobserved"
    assert [ref["m"] for ref in first["evidence_refs"]] == [49, 50]
    assert first["as_of"] == history["as_of"]
    assert second["state"] == "late"
    assert [ref["m"] for ref in second["evidence_refs"]] == [9, 18, 19]
    assert report["audit"]["published_errors"] == report["audit"]["rejected"] == 0
    # All exclusions are reported, including unrelated first-time requests for other objects.
    assert {28, 30, 45} <= set(report["case_output"]["excluded_requests"])
    assert json.loads(json.dumps(report)) == report


def test_baseline_cannot_publish_borrowed_evidence():
    chat = mixed()
    actual = mine([chat])["commitments"][0]
    baseline = mine([chat], next_agent_reply=True)
    first = baseline["commitments"][0]
    assert actual["next_agent"] == first["update"] == 10
    assert actual["state"] == "late" and first["state"] == "on_time"
    assert actual["update"] == 19
    assert not baseline["cards"]


def test_shared_message_is_not_a_cross_case_edge():
    history = mixed()
    memberships = {case["id"]: set(case["messages"]) for case in history["cases"]}
    report = mine([history])
    assert report["graph"]
    for edge in report["graph"]:
        assert len(edge["evidence"]) == edge["count"]
        for pair in edge["evidence"]:
            assert {pair["from_m"], pair["to_m"]} <= memberships[pair["case_id"]]
    assert report["primary"]["demo/7"] is None
    assert all(
        "amount" not in edge["source"] + edge["target"]
        for edge in report["graph"]
        if edge["process"] == "transfer_status"
    )


def test_early_response_with_new_order_and_links():
    history = mixed(earlier=True)
    report = mine([history])
    first = report["commitments"][0]
    message = history["messages"][first["update"] - 1]
    assert message["message_id"] == "19" and message["reply_to"] == 9
    assert first["state"] == "on_time"
    assert first["reminders"] == []


def test_no_explicit_defect_does_not_prove_rework():
    history = mixed(no_defect=True)
    report = mine([history])
    assert not report["case_output"]["rework"]
    assert all(card["signal"] != "rework" for card in report["cards"])


def test_unknown_order_value_cannot_merge_cases():
    assert mine([mixed(new_id=True)])["case_output"] == mine([mixed()])["case_output"]


def test_removing_other_goal_does_not_change_delay():
    history = mixed(no_rent=True)
    report = mine([history])
    assert report["case_count"] == 3
    assert report["commitments"][0]["late_minutes"] == 17


def test_missing_date_suppresses_all_intervals():
    history = mixed()
    history["messages"][6]["timestamp"] = None
    result = mine([history])
    assert all(event["reason"] == "unknown_time" for event in result["commitments"])
    assert result["timeliness"]["rate"] is None
    assert not result["observations"]["waiting"]
    assert not result["case_output"]["commitments"]


def test_cutoff_refuses_leakage_from_future_messages():
    history = mixed()
    history["as_of"] = history["messages"][15]["timestamp"]
    with pytest.raises(ValueError, match="prefix_extraction_required"):
        mine([history])


def test_forged_quote_is_rejected_before_publication():
    chat = mixed()
    promise = next(ref for case in chat["cases"] for ref in case["events"] if ref["m"] == 49)
    promise["quote"] = "Fabricated quote"
    report = mine([chat])
    assert report["audit"]["rejected"] == 1
    assert report["audit"]["reasons"] == {"unsupported_quote": 1}
    assert all(card["state"] != "unobserved" for card in report["cards"])
