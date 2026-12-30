"""Position-major serialization of the extraction contract.

The grammar forces exactly one row per input turn. Every assignment is made by
the model, including overlap and abstention. No post-hoc case repair is allowed.
"""

import json
import re

from .importer import ORDER
from .validation import SCHEMA, Invalid, check

DEADLINE = re.compile(
    r"\b(?:сегодня до \d{1,2}:\d\d|до \d{1,2}:\d\d сегодня|через \d+ минут(?:у|ы)?|"
    r"(?:in|within) \d+ (?:minutes?|hours?)|today by \d{1,2}:\d\d(?: ?[ap]m)?|"
    r"by \d{1,2}:\d\d(?: ?[ap]m)? today)\b",
    re.I,
)

CASE = SCHEMA["properties"]["cases"]["items"]["properties"]
ACTS = CASE["events"]["items"]["properties"]["act"]["enum"]


def literal(token: str) -> str:
    return json.dumps(token, ensure_ascii=False)


def choice(values: list[str]) -> str:
    return " | ".join(literal(literal(k)) for k in values)


def thread_grammar(size: int) -> str:
    """Only the separate IRC task has one thread label or abstention per position."""
    rows = ' "," '.join(literal(f"[{i},") + ' label "]"' for i in range(1, size + 1))
    return 'root ::= "[" ' + rows + ' "]"\nlabel ::= [1-9] [0-9]{0,4} | "null"\n'


def unpack_threads(rows: list, size: int) -> dict:
    check(isinstance(rows, list) and len(rows) == size, "wire_length")
    groups: dict[int, list[int]] = {}
    unassigned = []
    for i, row in enumerate(rows, 1):
        check(isinstance(row, list) and len(row) == 2, "wire_format")
        position, label = row
        check(type(position) is int and position == i, "wire_position")
        if label is None:
            unassigned.append(i)
        else:
            check(type(label) is int and label > 0, "invalid_thread")
            groups.setdefault(label, []).append(i)
    return {"threads": list(groups.values()), "unassigned": unassigned}


def grammar(
    messages: list[dict], fixed: list[list[int]] | None = None, *, numbered: bool = False
) -> str:
    # Only the isolated extraction experiment supplies known memberships.
    # No service, act, object, episode, or source identifier is included.
    fixed_ids = {f"case_{k}": set(positions) for k, positions in enumerate(fixed or [], 1)}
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
        + literal(',"existing_money_transfer_status":')
        + " ("
        + literal('true,"process":"transfer_status"')
        + " | "
        + literal('false,"process":')
        + " key) "
        + literal(',"goal":')
        + " string "
        + literal(',"status":')
        + " status "
        + literal(',"evidence_acts":[')
        + ' (selector ("," selector)*)? '
        + literal("]}"),
        "redaction ::= "
        + literal('{"m":')
        + " num "
        + literal(',"quote":')
        + " string "
        + literal(',"kind":')
        + ' key "}"',
        "id ::= "
        + (literal('"goal_') if numbered else literal('"') + " [a-z]{1,11} " + literal("_"))
        + " [1-9] [0-9]{0,2} "
        + literal('"'),
        "key ::= " + literal('"') + " [a-z] [a-z_]{0,63} " + literal('"'),
        "subject ::= "
        + choice(["main", "unknown"])
        + " | "
        + literal('"sub_')
        + " [1-9] [0-9]? "
        + literal('"'),
        "num ::= [1-9] [0-9]{0,4}",
        "status ::= " + choice(CASE["status"]["enum"]),
        "basis ::= " + choice(ACTS),
        "selector ::= basis | " + literal('{"act":') + " basis " + literal(',"m":') + ' num "}"',
        "agent ::= "
        + choice([a for a in ACTS if a not in ("promise_update", "reminder", "correct", "reject")]),
        "customer ::= " + choice([a for a in ACTS if a not in ("promise_update", "announce_handoff")]),
        "reference ::= " + choice(["provide", "confirm", "correct", "other"]),
        r'string ::= "\"" ([^"\\\x00-\x1f] | "\\" ["\\nrt/])* "\""',
    ]
    if fixed is not None:
        definitions = []
        for k, cid in enumerate(fixed_ids):
            definitions.append(f"known{k}")
            rules.append(
                rules[1].replace("case ::=", f"known{k} ::=").replace(" id ", " " + choice([cid]) + " ")
            )
        rules[0] = rules[0].replace('(case ("," case)*)?', ' "," '.join(definitions))
    seen = set()
    for msg in messages:
        i, text = msg["m"], msg["text"]
        owner = "id"
        if fixed is not None:
            possible = [name for name, positions in fixed_ids.items() if i in positions]
            if not possible:
                rules.append(f"turn{i} ::= " + literal(f"[{i},[]]"))
                continue
            owner = "(" + choice(possible) + ")"
        clauses = [p for p in re.split(r"(?<=[.!?;])\s+|\n+", text) if p.strip()]
        order_ids = ORDER.findall(text) if msg["role"] == "customer" else []
        # An explicit first reference is itself a classification question. The model
        # can invalidate it or abstain. Never infer an event from a regex match.
        primary = len(order_ids) == 1 and order_ids[0] not in seen
        seen.update(order_ids)
        events = []
        for j, clause in enumerate(clauses):
            name = f"event{i}x{j}"
            quotes = [clause, *re.split(r"[,;:]\s+", clause)]
            options = (
                choice(list(dict.fromkeys(q for q in quotes if q.strip())))
                if len(clause) <= 300
                else "string"
            )
            due = DEADLINE.findall(clause)
            deadline = "(" + choice(due) + ")" if due else "string"
            ordinary = msg["role"] + ' "," key "," subject ' + literal(',""')
            promise = literal('"promise_update","status",') + ' subject "," ' + deadline
            detail = ordinary
            if msg["role"] == "agent":
                defect = (
                    literal('{"explicit_defect":true},"reject",') + ' key "," subject ' + literal(',""')
                )
                normal = literal('{"explicit_defect":false},') + f" ({ordinary} | {promise})"
                detail = f"({defect} | {normal})"
            prefix = f'"[" ({options}) "," {owner} "," '
            rules.append(f'{name} ::= {prefix}{detail} "]"')
            if primary and order_ids[0] in clause:
                citation = clause if len(clause) <= 300 else order_ids[0]
                ref = (
                    literal("[" + literal(citation) + ",")
                    + f' {owner} "," reference '
                    + literal(',"order_id",')
                    + " subject "
                    + literal(',""]')
                )
                events.append(ref)
            else:
                events.append(name)
        # Keep simultaneous actions possible without presenting the same
        # literal repeatedly at a required comma between adjacent clauses.
        more = " | ".join(f"event{i}x{j}" for j in range(len(clauses)))
        row = ' "," '.join(events)
        row += " (" + literal(',{"also":') + f" ({more}) " + literal("}") + ")*"
        optional = "?" if fixed is None else ""
        rules.append(f"turn{i} ::= " + literal(f"[{i},[") + f" ({row}){optional} " + literal("]]"))
    return "\n".join(rules) + "\n"


def status_positions(selectors: list, events: list[dict]) -> list[int]:
    """A selector names a local act class or one exact message with that act."""
    check(type(selectors) is list, "invalid_status_selector")
    positions = set()
    for item in selectors:
        if isinstance(item, str):
            act, position = item, None
        else:
            check(
                type(item) is dict and set(item) == {"act", "m"} and type(item["m"]) is int,
                "invalid_status_selector",
            )
            act, position = item["act"], item["m"]
        # Selection is a set union. Repeating a valid predicate cannot create
        # an additional event, status position or unit of business evidence.
        check(act in ACTS, "invalid_status_selector")
        occurrences = {e["m"] for e in events if e["act"] == act}
        if position is not None:
            check(position in occurrences, "status_outside_case")
            positions.add(position)
        else:
            positions.update(occurrences)
    return sorted(positions)


def unpack(payload: dict, size: int) -> dict:
    try:
        check(len(payload["turns"]) == size, "wire_length")
        cases = payload["cases"]
        index = {c["id"]: c for c in cases}
        for case in cases:
            control = case.pop("existing_money_transfer_status", None)
            if control is not None:
                check(
                    type(control) is bool and control == (case["process"] == "transfer_status"),
                    "process_conflict",
                )
            case.update(messages=[], events=[])
        unassigned = []
        for m, (number, events) in enumerate(payload["turns"], 1):
            check(type(number) is int and number == m, "wire_position")
            if not events:
                unassigned.append(m)
            for item in events:
                parts = item["also"] if isinstance(item, dict) else item
                if len(parts) == 7:
                    quote, cid, flag, act, obj, subject, due = parts
                    check(
                        flag == {"explicit_defect": True}
                        and act in {"reject", "correct"}
                        or flag == {"explicit_defect": False}
                        and act not in {"reject", "correct"},
                        "invalid_defect",
                        m,
                    )
                else:
                    quote, cid, act, obj, subject, due = parts
                check(cid in index, "unknown_case", m)
                case = index[cid]
                # These aliases describe the same type in this specific process only.
                if case["process"] == "transfer_status":
                    obj = {
                        "transfer_status": "status",
                        "operation_id": "order_id",
                        "transfer_id": "order_id",
                        "transaction_id": "order_id",
                        "order_number": "order_id",
                    }.get(obj, obj)
                if m not in case["messages"]:
                    case["messages"].append(m)
                case["events"].append(
                    dict(m=m, act=act, object=obj, subject=subject, quote=quote, due_text=due)
                )
        for case in cases:
            if "evidence_acts" in case:
                # An act selector denotes every cited occurrence in THIS case.
                # Never look up positions across the enclosing conversation.
                check("status_evidence" not in case, "invalid_status_selector")
                case["status_evidence"] = status_positions(case.pop("evidence_acts"), case["events"])
        return {"cases": cases, "unassigned": unassigned, "redactions": payload["redactions"]}
    except Invalid:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Invalid("wire_format") from exc
