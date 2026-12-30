import json
import threading
from copy import deepcopy

import httpx
import pytest

from understory import model, pipeline
from understory.importer import parse
from understory.pipeline import analyze
from understory.telemetry import record
from understory.validation import Invalid, validate
from understory.wire import status_positions, unpack, unpack_threads


def test_selector_can_cite_one_occurrence_or_the_whole_set():
    events = [dict(m=3, act="update"), dict(m=7, act="update")]
    assert status_positions(["update"], events) == [3, 7]
    assert status_positions(["update", "update", {"act": "update", "m": 3}], events) == [3, 7]
    assert status_positions([{"act": "update", "m": 7}], events) == [7]
    with pytest.raises(Invalid, match="status_outside_case"):
        status_positions([{"act": "update", "m": 6}], events)


async def test_irc_uses_distinct_positional_labels_without_business_events(monkeypatch):
    requests = install_server(monkeypatch, [[[1, 2], [2, 9], [3, 2], [4, None]]])
    messages = [dict(m=i, timestamp=None, role="nick", reply_to=None, text="a") for i in range(1, 5)]
    result = await analyze({"chats": [dict(id="1", messages=messages)]}, irc=True)
    chat = result["chats"][0]
    assert [c["messages"] for c in chat["cases"]] == [[1, 3], [2]]
    assert chat["unassigned"] == [4] and result["mining"] == {}
    assert "label" in requests[-1][1]["grammar"]
    with pytest.raises(Invalid, match="wire_position"):
        unpack_threads([[2, 1]], 1)
    with pytest.raises(Invalid, match="invalid_thread"):
        unpack_threads([[1, True]], 1)


def wire(quote="A sensitive phrase"):
    return dict(
        cases=[dict(id="B", process="shipping", goal="Ship", status="resolved", status_evidence=[1])],
        turns=[[1, [[quote, "B", "provide", "address", "B", ""]]]],
        redactions=[],
    )


def test_overlap_projection_and_status_downgrade():
    data = wire()
    data["redactions"] = [dict(m=1, quote=s, kind="name") for s in ("A sensitive", "sensitive ph")]
    result = validate(unpack(data, 1), [dict(m=1, role="customer", text="prefix A sensitive phrase.")])
    event = result["cases"][0]["events"][0]
    assert result["cases"][0]["status"] == "unknown"
    assert result["messages"][0]["text"] == "prefix [PII]rase."
    assert event["quote"] == "[PII]rase"
    assert (event["start"], event["end"]) == (7, 16)


def test_ambiguous_quote_highlights_whole_message():
    result = validate(unpack(wire("AB"), 1), [dict(m=1, role="customer", text="AB twice AB")])
    event = result["cases"][0]["events"][0]
    assert event["ambiguous"] and event["quote"] == "AB twice AB"


def test_boundary_and_corrupt_event():
    msg = [dict(m=1, role="customer", text="ABC")]
    for quote, expected in (("X", "quote_not_verbatim"), ("ABC", "invalid_speaker")):
        data = unpack(wire(quote), 1)
        data["cases"][0]["events"][0]["act"] = "promise_update"
        with pytest.raises(Invalid, match=expected):
            validate(data, msg)
    with pytest.raises(Invalid, match="fixed_membership_changed"):
        validate(unpack(wire("ABC"), 1), msg, fixed=[[1, 2]])


def install_server(monkeypatch, answers: list, ctx=16384):
    bodies = []

    def handler(req):
        data = json.loads(req.content) if req.content else {}
        bodies.append((req.url.path, data))
        if req.url.path == "/props":
            reply = {"default_generation_settings": {"n_ctx": ctx}}
        elif req.url.path == "/apply-template":
            reply = {"prompt": json.dumps(data)}
        elif req.url.path == "/tokenize":
            reply = {"tokens": [1, 2, 3]}
        else:
            answer = answers.pop(0)
            reply = {
                "content": answer if isinstance(answer, str) else json.dumps(answer),
                "tokens_predicted": 12,
                "stop_type": "eos",
                "timings": {},
            }
        return httpx.Response(200, json=reply)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw)
    )
    return bodies


async def test_actual_llama_body_and_retry(monkeypatch):
    bodies = install_server(monkeypatch, ["invalid", wire()])
    parsed = parse(
        b"conversation_id,message_id,role,text\nprivate17,secret18,customer,A sensitive phrase", "csv"
    )
    parsed["chats"][0].update(gold="NO_GOLD", scenario="NO_SCENARIO", expected="NO_EXPECTED")
    result = await analyze(parsed)
    assert not result["errors"]
    all_requests = str(bodies)
    for value in ("private17", "secret18", "NO_GOLD", "NO_SCENARIO", "NO_EXPECTED"):
        assert value not in all_requests
    assert [b["cache_prompt"] for k, b in bodies if k == "/completion"] == [False, False]
    trace = next(t for t in result["trace"] if t["stage"] == "extract")
    assert (trace["invalid_json"], trace["retries"], trace["input_tokens"], trace["output_tokens"]) == (
        1,
        1,
        6,
        24,
    )


async def test_excluded_chat_never_enters_metrics(monkeypatch):
    install_server(monkeypatch, [wire("bad"), wire("bad"), wire()])
    result = await analyze(parse(b"customer: A\n---\ncustomer: A sensitive phrase", "txt"))
    assert result["errors"] == [{"id": "1", "code": "quote_not_verbatim"}]
    assert result["mining"]["conversation_count"] == 1 and result["chats"][0]["catalog"] == []


async def test_long_history_no_slicing(monkeypatch):
    bodies = install_server(monkeypatch, [], ctx=8194)
    result = await analyze(parse(b"customer: A", "txt"))
    assert result["errors"][0]["code"] == "context_limit"
    assert "/completion" not in [path for path, _ in bodies]


async def test_edit_reuses_only_same_import_and_same_catalog(monkeypatch):
    bodies = install_server(monkeypatch, [wire("A"), wire("B"), wire("Z")])
    parsed = parse(b"customer: A\n---\ncustomer: B", "txt")
    old = await analyze(parsed)
    changed = deepcopy(parsed)
    changed["chats"][0]["messages"][0]["text"] = "Z"
    new = await analyze(changed, previous=old)
    assert new["chats"][1] == old["chats"][1]
    assert new["chats"][0]["catalog"] == old["chats"][0]["catalog"] == []
    assert sum(k == "/completion" for k, _ in bodies) == 3


def test_local_only(monkeypatch):
    monkeypatch.setenv("LLAMA_URL", "https://example.com")
    with pytest.raises(ValueError):
        model.endpoint()


def test_telemetry_excludes_free_text(caplog, monkeypatch):
    monkeypatch.delenv("UNDERSTORY_LANGFUSE", raising=False)
    caplog.set_level("INFO")
    record(
        [
            {
                "stage": "extract",
                "ms": "CANARY",
                "input_hash": "CANARY",
                "attempts": ["CANARY"],
                "input_tokens": 25,
            }
        ],
        1,
        0,
    )
    assert "CANARY" not in caplog.text and "input_tokens" in caplog.text


def test_same_turn_requests_preserve_distinct_instances():
    data = wire("One")
    data["turns"][0][1] = [
        [q, "B", "request", "address", subject, ""]
        for q, subject in (("One", "main"), ("Two", "main"), ("Three", "sub_2"))
    ]
    result = validate(unpack(data, 1), [dict(m=1, role="agent", text="One. Two. Three.")])
    assert [e["quote"] for e in result["cases"][0]["events"]] == ["One. Two", "Three"]


def test_no_repair_of_undeclared_id():
    data = wire()
    data["turns"][0][1][0][1] = "invented"
    with pytest.raises(Invalid, match="unknown_case"):
        unpack(data, 1)


async def test_undeclared_id_retries_without_forcing_boundaries(monkeypatch):
    invalid = wire()
    invalid["cases"][0]["id"] = "unused_value"
    valid = wire()
    valid["cases"][0]["id"] = valid["turns"][0][1][0][1] = "goal_1"
    requests = install_server(monkeypatch, [invalid, valid])
    report = await analyze(parse(b"customer: A sensitive phrase", "txt"))
    assert not report["errors"]
    first, retry = [body["grammar"] for path, body in requests if path == "/completion"]
    assert "goal_" not in first and "goal_" in retry
    assert "unused_value" not in str(requests)


def test_deadline_cannot_cross_the_quoted_goal():
    data = wire()
    quote = "Ответ по ремонту будет позже."
    due = "сегодня до 14:00"
    data["turns"][0][1] = [[quote, "B", "promise_update", "status", "main", due]]
    msg = dict(m=1, role="agent", text=quote + " О доставке напишу " + due)
    with pytest.raises(Invalid, match="deadline_outside_evidence"):
        validate(unpack(data, 1), [msg])


def test_defect_flag_must_agree_with_the_act():
    data = wire()
    data["turns"][0][1] = [["OK", "B", {"explicit_defect": False}, "reject", "receipt", "main", ""]]
    with pytest.raises(Invalid, match="invalid_defect"):
        unpack(data, 1)


def test_foreign_timezone_before_promise_is_not_silently_local():
    from datetime import datetime

    from understory.mining.deadlines import literal_deadline

    time = datetime.fromisoformat("2026-12-01T08:00:00+07:00")
    assert literal_deadline("По МСК отвечу до 14:00 сегодня", "до 14:00 сегодня", time) is None


async def test_revised_cutoff_cannot_reuse_future_catalog(monkeypatch):
    requests = install_server(monkeypatch, [wire()])
    parsed = parse(
        b"conversation_id,timestamp,role,text\nx,2026-12-01T09:00:00Z,customer,A sensitive phrase",
        "csv",
    )
    old = dict(id="x", as_of="2026-12-01T11:00:00Z", catalog=["future_field"])
    result = await analyze(parsed, previous={"chats": [old]}, as_of="2026-12-01T10:00:00Z")
    assert not result["errors"]
    assert "future_field" not in str(requests)


def test_control_flag_consistency_and_joint_turn():
    bad = wire()
    bad["cases"][0]["existing_money_transfer_status"] = True
    with pytest.raises(Invalid, match="process_conflict"):
        unpack(bad, 1)
    data = wire("cropped")
    data["turns"][0][1] = [
        ["cropped", "B", {"explicit_defect": True}, "reject", "receipt", "main", ""],
        {"also": ["resend", "B", {"explicit_defect": False}, "request", "receipt", "main", ""]},
    ]
    result = validate(unpack(data, 1), [dict(m=1, role="agent", text="cropped, resend")])
    assert [e["act"] for e in result["cases"][0]["events"]] == ["reject", "request"]


def test_outcome_selector_only_projects_actions_in_its_own_case():
    raw = wire()
    case = raw["cases"][0]
    del case["status_evidence"]
    case["evidence_acts"] = ["report_resolution"]
    raw["cases"].append(dict(case, id="C"))
    raw["turns"].append([2, [["Done", "C", "report_resolution", "status", "main", ""]]])
    a, b = validate(
        unpack(raw, 2),
        [dict(m=1, role="customer", text="A sensitive phrase"), dict(m=2, role="agent", text="Done")],
    )["cases"]
    assert a["status"] == "unknown" and a["status_evidence"] == []
    assert b["status"] == "resolved" and b["status_evidence"] == [2]
    for invalid in (["no_such_act"], [{"act": "request", "m": True}], "update"):
        bad = wire()
        del bad["cases"][0]["status_evidence"]
        bad["cases"][0]["evidence_acts"] = invalid
        with pytest.raises(Invalid, match="invalid_status_selector"):
            unpack(bad, 1)


def test_redaction_quote_does_not_erase_identifiers_that_merely_contain_it():
    data = wire()
    data["cases"][0]["process"] = "refund_channel"
    data["turns"] = [[1, [["A sensitive phrase", "B", "provide", "bank_branch", "B", ""]]]]
    data["redactions"] = [dict(m=1, quote=q, kind="name") for q in ("ann", "B")]
    text = "this is ann from B, A sensitive phrase."
    case = validate(unpack(data, 1), [dict(m=1, role="customer", text=text)])["cases"][0]
    assert (case["id"], case["process"]) == ("B", "refund_channel")
    assert case["events"][0]["object"] == "bank_branch"


def test_redaction_quote_still_hides_an_identifier_word():
    data = wire()
    data["cases"][0]["process"] = "ann_smith_refund"
    data["redactions"] = [dict(m=1, quote="Ann Smith", kind="name")]
    text = "Ann Smith here, A sensitive phrase."
    case = validate(unpack(data, 1), [dict(m=1, role="customer", text=text)])["cases"][0]
    assert case["process"] == "unknown"


async def test_masking_runs_off_the_event_loop(monkeypatch):
    install_server(monkeypatch, [])
    threads = []
    original = pipeline.prepare_chat

    def spy(*args):
        threads.append(threading.current_thread())
        return original(*args)

    monkeypatch.setattr(pipeline, "prepare_chat", spy)
    messages = [dict(m=1, timestamp=None, role="nick", reply_to=None, text="a")]
    with pytest.raises(ValueError, match="роли"):
        await analyze({"chats": [dict(id="1", messages=messages)]})
    assert threads and threading.main_thread() not in threads
