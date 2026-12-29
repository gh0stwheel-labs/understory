"""Lossless, position-major serialization of the supplied extraction contract.

The grammar forces exactly one row per input turn. Every assignment is made by
the model, including overlap and abstention. No post-hoc case repair is allowed.
"""

import json
import re

from .validation import SCHEMA, Invalid, check

CASE = SCHEMA["properties"]["cases"]["items"]["properties"]
ACTS = CASE["events"]["items"]["properties"]["act"]["enum"]


def literal(token: str) -> str:
    return json.dumps(token, ensure_ascii=False)


def choice(values: list[str]) -> str:
    return " | ".join(literal(literal(k)) for k in values)


def grammar(messages: list[dict]) -> str:
    rules = [
        "root ::= "
        + literal('{"redactions":[')
        + ' (redaction ("," redaction)*)? '
        + literal('],"turns":[')
        + " "
        + ' "," '.join(f"turn{i}" for i in range(1, len(messages) + 1))
        + " "
        + literal('],"cases":[')
        + ' (case ("," case)*)? '
        + literal("]}"),
        "case ::= "
        + literal('{"id":')
        + " id "
        + literal(',"process":')
        + " key "
        + literal(',"goal":')
        + " string "
        + literal(',"status":')
        + " status "
        + literal(',"status_evidence":[')
        + ' (num ("," num)*)? '
        + literal("]}"),
        "redaction ::= "
        + literal('{"m":')
        + " num "
        + literal(',"quote":')
        + " string "
        + literal(',"kind":')
        + ' key "}"',
        "id ::= " + literal('"') + " [a-z] [a-z0-9_]{0,15} " + literal('"'),
        "key ::= " + literal('"') + " [a-z] [a-z_]{0,63} " + literal('"'),
        "subject ::= id",
        "num ::= [1-9] [0-9]{0,4}",
        "status ::= " + choice(CASE["status"]["enum"]),
        "act ::= " + choice(ACTS),
        r'string ::= "\"" ([^"\\\x00-\x1f] | "\\" ["\\nrt/])* "\""',
    ]
    for msg in messages:
        i, text = msg["m"], msg["text"]
        # Include all full sentences and explicit clauses as literal quote choices.
        pieces = [text, *re.split(r"(?<=[.!?;])\s+|\n+", text), *re.split(r"[,;:]\s+", text)]
        quotes = list(dict.fromkeys(q for q in pieces if q.strip() and len(q) <= 300))
        options = choice(quotes) if 0 < len(text) <= 300 else "string"
        rules.extend(
            [
                f"turn{i} ::= " + literal(f"[{i},[") + f' (event{i} ("," event{i})*)? ' + literal("]]"),
                f'event{i} ::= "[" quote{i} "," id "," act "," key "," subject "," string "]"',
                f"quote{i} ::= " + options,
            ]
        )
    return "\n".join(rules) + "\n"


def unpack(payload: dict, size: int) -> dict:
    try:
        check(len(payload["turns"]) == size, "wire_length")
        cases = payload["cases"]
        index = {c["id"]: c for c in cases}
        for case in cases:
            case.update(messages=[], events=[])
        unassigned = []
        for m, (number, events) in enumerate(payload["turns"], 1):
            check(type(number) is int and number == m, "wire_position")
            if not events:
                unassigned.append(m)
            for quote, cid, act, obj, subject, due in events:
                check(cid in index, "unknown_case", m)
                case = index[cid]
                if m not in case["messages"]:
                    case["messages"].append(m)
                case["events"].append(
                    dict(m=m, act=act, object=obj, subject=subject, quote=quote, due_text=due)
                )
        return {"cases": cases, "unassigned": unassigned, "redactions": payload["redactions"]}
    except Invalid:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Invalid("wire_format") from exc
