"""Rule-level positive, negative and unresolved examples independent of extraction."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from understory.mining import mine, parse_deadline
from understory.mining.cards import _verify
from understory.mining.core import read_cases

START = datetime.fromisoformat("2026-02-03T09:00:00+02:00")
PROMISE = ("agent", "promise_update", "status", "I will report within 1 hour.")
ID = ("customer", "provide", "order_id", "Is my payment [ORDER_1] complete?")
ASK = ("agent", "request", "order_id", "Please send the transaction number.")
FILE = ("customer", "provide", "photo", "Here is my photograph.")
REJECT = ("agent", "reject", "photo", "The date is missing.")
RESEND = ("agent", "request", "photo", "Please send a new photograph.")


def chat(
    *actions: tuple[str, ...],
    cid: str = "source",
    process: str = "photo_printing",
    cutoff: int = 120,
) -> dict:
    messages = []
    events = []
    for m, (role, act, obj, text, *subject) in enumerate(actions, 1):
        messages.append(
            dict(
                role=role,
                text=text,
                message_id=f"m{m}",
                m=m,
                timestamp=(START + timedelta(minutes=(m - 1) * 10)).isoformat(),
                reply_to=None,
            )
        )
        events.append(
            dict(
                actor=role,
                act=act,
                object=obj,
                subject=subject[0] if subject else "A",
                quote=text,
                m=m,
                due_text="within 1 hour" if act == "promise_update" else "",
            )
        )
    case = dict(
        id="A",
        process=process,
        messages=list(range(1, len(messages) + 1)),
        events=events,
        goal="Test",
        status="open",
        status_evidence=[],
    )
    return dict(
        id=cid,
        messages=messages,
        cases=[case],
        unassigned=[],
        as_of=(START + timedelta(minutes=cutoff)).isoformat(),
    )


@pytest.mark.parametrize(
    ("phrase", "delta"),
    [
        ("сегодня до 10:00", 60),
        ("до 10:00 сегодня", 60),
        ("через 1 минуту", 1),
        ("через 22 минуты", 22),
        ("через 115 минут", 115),
        ("today by 09:00", 0),
        ("by 11:00 today", 120),
        ("by 1:00 PM today", 240),
        ("in 25 minutes", 25),
        ("within 1 hour", 60),
        ("within 48 hours", 2880),
    ],
)
def test_anchored_deadline(phrase, delta):
    expected = START + timedelta(minutes=delta)
    assert parse_deadline(phrase, START) == expected


@pytest.mark.parametrize(
    "phrase",
    [
        "до 09:00",
        "soon",
        "today by 09:60",
        "today by 24:00",
        "by 11:00 GMT today",
        "by 03:00 today",
        "within 9999999999999999 hours",
        "in one hour",
        "до завтра",
        "",
    ],
)
def test_unsupported_time_requires_review(phrase):
    assert parse_deadline(phrase, START) is None
    assert parse_deadline("in 10 minutes", START.replace(tzinfo=None)) is None


def test_same_instant_at_different_offset_is_on_time():
    history = chat(PROMISE, ("agent", "update", "status", "The refund was approved."))
    history["messages"][1]["timestamp"] = "2026-02-03T08:00:00+00:00"
    outcome = mine([history])
    assert outcome["timeliness"]["rate"] == 1
    assert outcome["episodes"][0]["state"] == "on_time"
    assert not outcome["cards"]


def test_equal_deadline_without_update_is_pending_until_after_cutoff():
    history = chat(PROMISE, cutoff=60)
    before = mine([history])
    assert before["episodes"][0]["state"] == "pending"
    assert before["timeliness"]["rate"] is None
    history["as_of"] = (START + timedelta(minutes=60, seconds=30)).isoformat()
    after = mine([history])
    assert after["episodes"][0]["overdue_minutes"] == 0.5
    assert after["episodes"][0]["urgent"] is True
    assert after["episodes"][0]["due_utc"] == "2026-02-03T08:00:00+00:00"


@pytest.mark.parametrize(
    "event",
    [
        ("agent", "request", "status", "Could you provide a tracking number?"),
        ("agent", "acknowledge", "status", "I'm checking."),
        ("agent", "announce_handoff", "status", "I will refer this to the team."),
        ("agent", "update", "price", "The quote is ready."),
        ("agent", "update", "status", "The other ticket was resolved.", "B"),
        ("customer", "reminder", "status", "Any update?"),
    ],
)
def test_only_substantive_agent_updates_about_same_entity_count(event):
    result = mine([chat(PROMISE, event)])
    assert result["episodes"][0]["state"] == "unobserved"


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (("customer", "report_resolution", "status", "Resolved."), "customer_reported_resolution"),
        (("customer", "cancel", "status", "Please cancel."), "cancelled"),
        (PROMISE, "conflicting_promises"),
    ],
)
def test_do_not_issue_reminders_after_customer_result_cancellation_or_rescheduling(event, reason):
    report = mine([chat(PROMISE, event)])
    assert report["commitments"] and all(ep["reason"] == reason for ep in report["commitments"])
    assert not report["cards"] and not report["episodes"]


def test_deadline_cannot_be_fabricated_or_ignore_an_unbound_zone():
    history = chat(PROMISE)
    history["cases"][0]["events"][0]["due_text"] = "in 8 minutes"
    assert mine([history])["commitments"][0]["reason"] == "unsupported_deadline"
    history = chat(("agent", "promise_update", "status", "I'll report by 10:00 today GMT."))
    history["cases"][0]["events"][0]["due_text"] = "by 10:00 today"
    assert mine([history])["commitments"][0]["reason"] == "unsupported_deadline"


def test_prioritization_keeps_urgency_separate_from_observed_response_times():
    plain = chat(PROMISE, cid="plain")
    nudged = chat(PROMISE, ("customer", "reminder", "status", "Still waiting."), cid="nudge")
    pending = chat(PROMISE, cid="pending", cutoff=60)
    late = chat(PROMISE, ("agent", "update", "status", "Approved."), cid="late")
    late["messages"][1]["timestamp"] = (START + timedelta(minutes=61)).isoformat()
    result = mine([pending, late, plain, nudged])
    assert [c["episodes"][0]["conversation_id"] for c in result["cards"]] == [
        "nudge",
        "plain",
        "pending",
        "late",
    ]
    assert result["timeliness"]["rate"] == 0
    assert result["timeliness"]["pending"] == 1
    assert result["timeliness"]["unobserved"] == 2


def test_repeated_request_card_has_case_denominator_and_positive_counterexample():
    first = chat(ID, ASK, ASK, process="transfer_status", cid="01")
    second = chat(
        ID,
        ("agent", "confirm", "order_id", "Please confirm the identifier [ORDER_1]."),
        process="transfer_status",
        cid="02",
    )
    ignored = chat(ID, process="transfer_status", cid="03")
    report = mine([first, second, ignored])
    assert report["status_ids"] == ["01", "02"]
    assert report["repeat_order_id"] == {
        "eligible_ids": ["01", "02"],
        "matched_ids": ["01"],
        "rate": 0.5,
        "evidence": [{"conversation_id": "01", "provided": "m1", "requested": "m2"}],
    }
    card = report["cards"][0]
    assert card["scope"]["kind"] == "first_id"
    assert card["measurement"] == {
        "n": 1,
        "d": 2,
        "rate": 0.5,
        "episode_count": 2,
        "small_sample": True,
    }
    assert [ref["conversation_id"] for ref in card["counterexample"]] == ["02", "02"]
    assert card["excluded_by_reason"] == {"no_agent_reply": 1}


@pytest.mark.parametrize(
    "event",
    [
        (*ASK, "unknown"),
        (*ASK, "B"),
        ("agent", "request", "date", "What day was this?"),
        ("agent", "request", "order_id", "Please give the details of [ORDER_2]."),
        ("agent", "confirm", "order_id", "Mandatory check. Please confirm the number."),
        ("agent", "other", "order_id", "We don't need the identifier."),
    ],
)
def test_different_object_or_verification_is_not_a_repeat(event):
    assert mine([chat(ID, event)])["episodes"] == []


def test_no_status_slice_or_repeat_for_two_unclear_order_ids():
    history = chat(
        ("customer", "provide", "order_id", "Which of [ORDER_1] and [ORDER_2] is ready?"),
        ASK,
        process="transfer_status",
    )
    report = mine([history])
    assert report["status_ids"] == [] and not report["episodes"]
    assert report["repeat_order_id"]["rate"] is None


def test_missing_id_cannot_be_assumed_from_later_turn():
    history = chat(
        ("customer", "provide", "order_id", "The total is 5000."), ASK, ID, process="transfer_status"
    )
    report = mine([history])
    assert report["status_ids"] == ["source"]
    assert not report["episodes"] and report["repeat_order_id"]["rate"] is None


def test_more_recent_provision_supersedes_old_one_and_equal_action_duplicates_collapse():
    history = chat(FILE, FILE, RESEND)
    events = history["cases"][0]["events"]
    events.append(deepcopy(events[-1]))
    report = mine([history])
    assert [ep["positions"] for ep in report["episodes"]] == [[2, 3]]


def test_correction_chain_allows_joint_rejection_and_request_and_multiple_cycles():
    history = chat(FILE, REJECT, FILE, REJECT, RESEND, FILE)
    new = dict(history["cases"][0]["events"][4], m=2)
    history["cases"][0]["events"].append(new)
    history["messages"][1]["text"] = RESEND[3] + " " + REJECT[3]
    report = mine([history])
    assert report["case_output"]["rework"] == [[1, 2, 2, 3], [3, 4, 5, 6]]
    assert report["case_output"]["repeat"] == []
    assert report["cards"][0]["measurement"]["episode_count"] == 2
    assert report["cards"][0]["measurement"]["n"] == 1


def test_incomplete_and_ambiguous_resubmissions_are_not_completed_cycles():
    incomplete = mine([chat(FILE, REJECT, RESEND)])
    assert len(incomplete["unfinished"]) == 1 and not incomplete["episodes"]
    unresolved = mine([chat(FILE, REJECT, (*RESEND, "unknown"), FILE)])
    assert not unresolved["episodes"] and not unresolved["unfinished"]
    assert not mine([chat(FILE, FILE)])["episodes"]


def test_no_card_rates_have_no_denominator():
    result = mine([])
    assert result["audit"]["candidate_error_rate"] is None
    assert result["audit"]["published_error_rate"] is None
    assert result["timeliness"]["rate"] is None
    assert result["repeat_order_id"]["rate"] is None


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("caveat", "Unsupported conclusion.", "wrong_caveat"),
        ("eligible_ids", [], "population_mismatch"),
        ("measurement", {"n": 6, "d": 5}, "measurement_mismatch"),
        ("evidence_refs", [], "missing_evidence"),
    ],
)
def test_consistency_filter_rejects_tampered_measurements(field, value, code):
    history = chat(PROMISE)
    card = mine([history])["cards"][0]
    _, cases = read_cases([history])
    card[field] = value
    assert _verify(card, {case.key: case for case in cases}, None) == code


def test_assignment_gaps_cut_graph_and_reused_ids_do_not_merge():
    first = chat(FILE, RESEND, FILE)
    first["unassigned"] = [2]
    first["cases"][0]["messages"] = [1, 3]
    first["cases"][0]["events"].pop(1)
    second = chat(FILE, RESEND, cid="second")
    result = mine([first, second])
    assert len(result["gaps"]) == 1
    assert result["gaps"][0]["from_m"] == 1 and result["gaps"][0]["to_m"] == 3
    assert len(result["graph"]) == 1 and result["graph"][0]["case_count"] == 1
    assert len(result["episodes"]) == 1 and result["episodes"][0]["conversation_id"] == "second"


def test_process_observations_require_reliable_windows_and_supplied_comparable_periods():
    a = chat(FILE, FILE, RESEND, cid="a", cutoff=1600)
    b = chat(FILE, FILE, RESEND, cid="b", cutoff=1600)
    c = chat(FILE, FILE, REJECT, cid="c")
    a["complete_window"] = True
    b["messages"][2]["timestamp"] = (START + timedelta(minutes=40)).isoformat()
    observations = mine([a, b, c])["observations"]
    waiting = next(pair for pair in observations["waiting"] if "request" in pair["target"])
    assert waiting["observed"]["median_minutes"] == 20
    assert waiting["observed"]["p90_minutes"] == 28
    assert observations["followup"]["excluded"]["unconfirmed_window"] == 1
    assert len(observations["followup"]["unanswered"]) == 1
    assert observations["variants"] and observations["patterns"]
    periods = START - timedelta(hours=1), START, START + timedelta(hours=1)
    by_period = mine([a, b], periods=periods)["observations"]["waiting"][0]
    assert by_period["previous"]["count"] == 0 and by_period["previous"]["median_minutes"] is None
    assert by_period["current"]["count"] == 2


def test_no_inferred_handoffs_or_unanswered_requests_after_early_closure():
    announce = ("agent", "announce_handoff", "escalation", "I will escalate this.")
    history = chat(
        RESEND, announce, announce, ("agent", "report_resolution", "status", "Done."), cutoff=1600
    )
    history.update(complete_window=True)
    history["cases"][0].update(status="resolved", status_evidence=[4])
    observations = mine([history])["observations"]
    assert observations["handoffs"][0]["count"] == 2
    assert not observations["followup"]["eligible"]
    assert observations["followup"]["excluded"] == {"early_closure": 1}


def test_uncertain_response_or_defect_prevents_a_sensitive_claim():
    ambiguous_response = ("agent", "update", "status", "Under review.", "unknown")
    report = mine([chat(PROMISE, ambiguous_response)])
    assert report["commitments"][0]["reason"] == "ambiguous_update"
    assert not report["episodes"]
    ambiguous_defect = (*REJECT, "unknown")
    assert not mine([chat(FILE, ambiguous_defect, RESEND, FILE)])["episodes"]


def test_reminder_never_rounds_away_deadline_seconds():
    history = chat(PROMISE)
    history["messages"][0]["timestamp"] = "2026-02-03T09:00:15+02:00"
    report = mine([history])
    assert "10:00:15" in report["cards"][0]["summary"]


def test_deadline_beyond_the_calendar_is_unsupported_instead_of_failing_the_run():
    history = chat(PROMISE)
    late = "9999-12-31T22:30:00-01:00"
    history["messages"][0]["timestamp"] = history["as_of"] = late
    assert mine([history])["commitments"][0]["reason"] == "unsupported_deadline"
