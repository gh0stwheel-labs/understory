import json
from pathlib import Path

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
