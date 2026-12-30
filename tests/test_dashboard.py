"""Counts and navigation must use case-local keys, never translated captions."""

from test_mining import FILE, REJECT, chat
from test_web import _report

from understory.web.api import snapshot
from understory.web.dashboard import dashboard, ontology
from understory.web.i18n import LANG, TERMS, phrase, term
from understory.wire import ACTS


def test_real_examples_cover_every_case_and_only_its_messages():
    for name in ("mixed", "finance", "rental"):
        result = snapshot(name)
        seen = []
        data = dashboard(result, {})
        for idx, item in enumerate(data["catalog"]):
            board = dashboard(result, {"process": str(idx)})["board"]
            assert item["size"] == len(board["members"])
            assert len(board["routes"]) == item["count"]
            assert set(board["members"]) == set(board["skipped"]).union(
                *(route["cases"] for route in board["routes"])
            )
            for route in board["routes"]:
                for i in route["cases"]:
                    row = board["cases"][i]
                    raw = result["chats"][row["chat"]]["cases"][row["index"]]
                    assert [s["m"] for s in row["steps"]] == raw["messages"]
                    assert tuple(s["key"] for s in row["steps"]) == route["path"]
            seen.extend(board["members"])
        assert sorted(seen) == list(range(result["mining"]["case_count"]))


def test_simultaneous_acts_are_unordered_and_translations_do_not_define_identity():
    left = chat(FILE, cid="left")
    right = chat(FILE, cid="right")
    for row in (left, right):
        events = row["cases"][0]["events"]
        events.extend([dict(events[0], act="request"), events[0].copy()])
    right["cases"][0]["events"].reverse()
    extra = chat(FILE, cid="extra")
    extra["cases"][0]["events"][0]["object"] = "rent_amount"
    other = chat(FILE, cid="other")
    other["cases"][0]["events"][0]["object"] = "rental_amount"
    board = dashboard(_report([left, right, extra, other]), {})["board"]
    assert len(board["routes"]) == 3
    assert board["routes"][0]["cases"] == [0, 1]
    assert len(board["routes"][0]["path"]) == 1


def test_unassigned_turn_cuts_path_but_keeps_case_accessible():
    item = chat(FILE, REJECT, FILE)
    item["unassigned"] = [2]
    raw = item["cases"][0]
    raw["messages"].remove(2)
    raw["events"].pop(1)
    data = dashboard(_report([item]), {})
    assert data["route_count"] == 0
    assert data["board"]["skipped"] == [0]
    assert data["board"]["cases"][0]["positions"] == (1, 3)


def test_elapsed_median_excludes_undated_histories_and_preserves_precision():
    inputs = [chat(FILE, REJECT, cid=str(i)) for i in range(3)]
    inputs[0]["messages"][1]["timestamp"] = "2026-02-03T09:10:00.000001+02:00"
    inputs[-1]["messages"][0]["timestamp"] = None
    data = dashboard(_report(inputs), {})
    route = data["board"]["routes"][0]
    assert data["undated"] == 1
    assert route["timed"] == 2
    assert route["median"] == "10 min 0.0000005 s"


def test_cross_process_projection_preserves_roles_objects_and_case_boundaries():
    lab = chat(("agent", "request", "specimen_code", "Which vial?"), cid="lab", process="genomics")
    ship = chat(("agent", "request", "berth", "Which berth?"), cid="ship", process="docking")
    client = chat(("customer", "request", "berth", "Which berth?"), cid="client", process="docking")
    result = _report([lab, ship, client])
    detail = dashboard(result, {})
    assert detail["route_count"] == 3
    assert [p["name"] for p in detail["catalog"]] == ["Docking", "Genomics"]
    general = dashboard(result, {"view": "actions"})
    assert general["route_count"] == 2
    board = general["board"]
    assert board["members"] == [0, 1, 2]
    assert board["routes"][0]["cases"] == [0, 1]
    assert board["activities"][board["routes"][0]["path"][0]]["name"] == "Request"
    original = board["cases"][0]["steps"][0]["key"]
    assert board["activities"][original]["name"] == "Request for specimen code"


def test_ontology_links_exact_occurrences_across_sources_and_compound_steps():
    item = chat(("agent", "request", "berth", "Berth? Date?"), process="docking")
    event = item["cases"][0]["events"][0]
    event["quote"] = "Berth?"
    item["cases"][0]["events"].extend([event.copy(), dict(event, object="date", quote="Date?")])
    result = _report([item])
    entries = ontology({"/a": result, "/b": result})
    assert len(entries) == 1 and entries[0]["size"] == 2
    assert len(entries[0]["actions"]) == 2
    entry = entries[0]["actions"][1]
    assert entry["size"] == 2
    assert entry["sources"][1] == {"href": "/b?process=0&activity=1", "base": "/b", "size": 1}
    focus = dashboard(result, {"process": "0", "activity": "1"})["board"]["focus"]
    assert focus["highlights"] == {0: {1: [[7, 12]]}}


def test_both_languages_cover_the_action_contract_without_conflating_ui_and_open_terms():
    assert set(TERMS["actions"]) == set(ACTS)
    assert phrase("request", "payment") == "Request for payment"
    assert phrase("request", "dock_number") == "Request for dock number"
    assert phrase("request") == "Request"
    token = LANG.set("ru")
    try:
        assert term("open") == "Open"
        assert term("report") == "Report"
        assert phrase("request", "payment") == "Запрос оплаты"
        assert phrase("request", "specimen_code") == "Запрос «specimen code»"
    finally:
        LANG.reset(token)
