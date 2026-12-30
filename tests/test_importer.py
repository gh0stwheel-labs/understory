import json
from pathlib import Path
from time import perf_counter

import pytest

from understory.importer import mask_chat, parse
from understory.pipeline import prepare_chat
from understory.validation import Invalid


def test_semicolon_utc_order_and_relationships():
    rows = parse(
        (
            '\ufeff"ticket_id";sender_type;body;created_at;message_id;reply_to\n'
            '007;agent;"first; line\nsecond";2025-01-01T11:01:00+02:00;002;001\n'
            "007;customer;ask;2025-01-01T09:00:00Z;001;\n"
        ).encode(),
        "csv",
    )["chats"][0]
    assert rows["id"] == "007"
    question, answer = rows["messages"]
    assert question["message_id"] == "001" and answer["reply_to"] == 1
    assert answer["text"] == "first; line\nsecond" and answer["source_order"] == 1
    prefix = prepare_chat(rows, {}, "2025-01-01T09:00:00Z")
    assert prefix["messages"] == [question]


def test_undated_text():
    rows = parse("Клиент: первый\nдалее\nОператор: принято\n---\ncustomer: second".encode(), "txt")
    assert rows["preview"]["conversation_count"] == 2
    assert rows["chats"][0]["messages"][0]["text"] == "первый\nдалее"
    with pytest.raises(Invalid, match="missing_time"):
        prepare_chat(rows["chats"][0], {}, "2025-01-01T09:00:00Z")


def test_duplicate_and_conflict():
    data = b"conversation_id,message_id,role,text\na,0,customer,x\na,0,customer,x\nb,0,customer,x\nb,0,customer,y\n"
    preview = parse(data, "csv")["preview"]
    assert preview["message_count"] == 1
    assert preview["skipped"] == dict(duplicate=1, conflicting_chats=1)


def test_telegram():
    data = json.loads(Path("fixtures/result.json").read_text())
    data["messages"] += [{"type": "message", "text": []}, {"type": "service"}]
    result = parse(json.dumps(data).encode(), "json")
    assert result["preview"]["skipped"] == {"service": 1, "media": 1}
    assert result["preview"]["participants"] == ["p1", "p2"]
    assert "user100" not in str(result)
    rows = prepare_chat(result["chats"][0], dict(p1="customer", p2="agent"), None)["messages"]
    assert rows[0]["text"].count("[ORDER_1]") == 1 and rows[0]["role"] == "customer"
    assert rows[0]["timestamp"].endswith("+00:00")
    data["messages"][0]["date_unixtime"] = "PRIVATE_TEST_STRING"
    with pytest.raises(ValueError) as err:
        parse(json.dumps(data).encode(), "json")
    assert "PRIVATE_TEST_STRING" not in str(err.value)


def test_markers_and_values():
    rows = mask_chat(
        [
            dict(text=s)
            for s in (
                "номер заявки 47291. 5000 бат. карта *4321, 10:40",
                "47291.",
                "AB-0001 и ab-0001, OP-501",
                "5000 бат, счёт за декабрь",
                "Почта a@b.com и +7 (495) 111-22-33",
                "4111 1111 1111 1111",
            )
        ]
    )
    assert [r["orders"] for r in rows] == [
        ["[ORDER_1]"],
        ["[ORDER_1]"],
        ["[ORDER_2]", "[ORDER_3]"],
        [],
        [],
        [],
    ]
    assert "5000 бат" in rows[0]["text"] and "10:40" in rows[0]["text"]
    assert rows[4]["text"] == "Почта [EMAIL_1] и [PHONE_1]"
    assert rows[5]["text"] == "[CARD_1]"
    assert mask_chat(rows) == rows


def test_future_marker_cannot_change_cutoff_input():
    prefix = (
        "conversation_id,message_id,role,text,timestamp\n"
        "a,1,customer,номер TT-100,2026-01-01T10:01:00+07:00\n"
    )
    future = "a,2,customer,[ORDER_99] и [ORDER_1],2026-01-01T10:02:00+07:00\n"
    cutoff = "2026-01-01T10:01:00+07:00"
    short = parse(prefix.encode(), "csv")["chats"][0]
    full = parse((prefix + future).encode(), "csv")["chats"][0]
    assert prepare_chat(short, {}, cutoff) == prepare_chat(full, {}, cutoff)
    assert full["messages"][0]["orders"] == ["[ORDER_1]"]
    second = full["messages"][1]["orders"]
    assert len(second) == 2 and "[ORDER_1]" not in second


@pytest.mark.parametrize(
    "kind,raw",
    [
        ("ORDER", "TT-123"),
        ("EMAIL", "example@company.org"),
        ("CARD", "4111 1111 1111 1111"),
        ("PHONE", "+7 (495) 111-22-33"),
    ],
)
def test_mixed_marker_collisions_preserve_type_and_distinct_values(kind, raw):
    first = f"[{kind}_1]"
    second = f"[{kind}_2]"
    masked = mask_chat([{"text": text} for text in (raw, first, second, first, raw, second)])
    a, b, c, *copies = [msg["text"] for msg in masked]
    assert a == first
    assert len({a, b, c}) == 3 and copies == [b, a, c]
    assert all(text.startswith(f"[{kind}_") for text in (a, b, c))
    assert mask_chat(masked) == masked


def test_masked_edits_reserve_only_observed_marker_names():
    existing = "[ORDER_999999999] [ORDER_1] [EMAIL_1] [PHONE_1]"
    rows = mask_chat([{"text": existing}, {"text": "новый заказ TT-102 и [ORDER_2]"}])
    assert rows[0]["text"] == existing
    assert len(set(rows[0]["orders"] + rows[1]["orders"])) == 4
    assert "[ORDER_2]" in rows[1]["orders"]
    assert mask_chat(rows) == rows
    with pytest.raises(ValueError, match="маркер"):
        mask_chat([{"text": "[ORDER_1234567890]"}])


@pytest.mark.parametrize(
    "data,kind",
    [
        (b"{}", "json"),
        (b"\xff", "txt"),
        (b"x" * 2097153, "txt"),
        (b"customer: " + b"a" * 4001, "txt"),
        (b"customer: a\n---\n" * 201, "txt"),
        (b"agent: b\n" * 5001, "txt"),
    ],
)
def test_limits(data, kind):
    with pytest.raises(ValueError):
        parse(data, kind)


def test_masking_stays_linear_on_long_whitespace_runs():
    rows = [{"text": "order" + " " * 3990 + "x"} for _ in range(50)]
    started = perf_counter()
    assert mask_chat(rows)[0]["text"] == rows[0]["text"]
    assert perf_counter() - started < 0.5
    spaced = mask_chat([{"text": "order  №  12345 and ticket number: 777"}])[0]["text"]
    assert spaced == "order  №  [ORDER_1] and ticket number: [ORDER_2]"


@pytest.mark.parametrize(
    "rows", ["a,m2,customer,first\na,,agent,second\n", "a,,customer,first\na,m1,agent,second\n"]
)
def test_generated_ids_never_collide_with_explicit_ids(rows):
    parsed = parse(("conversation_id,message_id,role,text\n" + rows).encode(), "csv")
    assert [m["text"] for m in parsed["chats"][0]["messages"]] == ["first", "second"]
    assert "conflicting_chats" not in parsed["preview"]["skipped"]


@pytest.mark.parametrize("stamp", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"])
def test_timestamps_outside_utc_range_leave_the_chat_undated(stamp):
    parsed = parse(f"conversation_id,role,text,timestamp\n1,customer,hi,{stamp}\n".encode(), "csv")
    assert parsed["chats"][0]["messages"][0]["timestamp"] is None
    assert any("без надёжных дат" in w for w in parsed["preview"]["warnings"])
