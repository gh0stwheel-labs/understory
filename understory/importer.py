"""Parse one bounded export. Only redacted text may leave the import boundary."""

import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
ROLES = {
    "клиент": "customer",
    "менеджер": "agent",
    "оператор": "agent",
    "customer": "customer",
    "agent": "agent",
}
ALIASES = {
    "ticket_id": "conversation_id",
    "sender_type": "role",
    "body": "text",
    "created_at": "timestamp",
}
ORDER = re.compile(r"\[ORDER_[1-9]\d*\]")
MARKER = re.compile(r"\[(ORDER|EMAIL|CARD|PHONE)_([1-9]\d*)\]")
# Explicit accepted grammars. No fuzzy matching or external address lookup.
# Keep one whitespace run per position: adjacent optional runs backtrack quadratically.
PII = re.compile(
    r"(?P<EMAIL>(?<![^\s@\[\],;<>])[^\s@\[\],;<>]+@[-\w.]+\.[a-zA-Z]{2,})"
    r"|(?P<CARD>(?<![+\d])(?:\d[ -]?){12,18}\d(?!\d))"
    r"|(?P<PHONE>(?<!\w)(?:\+\d|8|\d{3}[- (])(?:[ ()-]*\d){9,14}(?!\d))"
    r"|(?P<LOCALPHONE>(?<!\w)\d{3}[- (](?:[ ()-]*\d){7,8}(?!\d))"
    r"|(?P<ORDER>\b[A-Za-zА-Яа-я]{2,12}-\d{1,20}\b)"
    r"|(?P<context>(?i:\b(?:за(?:явк[аеуи]|каз[ауе]?)|операци[яию]|перевод[ауе]?|"
    r"order|ticket|reference|transaction|transfer)(?:\s+(?:id|no\.?|number))?\s*(?:[#:№-]\s*)?))"
    r"(?P<NUM>\d{2,18})(?![\d:]|\s*(?:руб|бат|usd|thb|₽|\$|€))",
    re.I,
)


def mask_chat(messages: list[dict]) -> list[dict]:
    """Assign chat-local markers without letting a later turn renumber a prefix."""
    indices: Counter = Counter()
    used: set[str] = set()
    aliases: dict[str, str] = {}
    markers: dict[tuple[str, str], str] = {}

    def allocate(kind: str) -> str:
        while True:
            indices[kind] += 1
            name = f"[{kind}_{indices[kind]}]"
            if name not in used:
                used.add(name)
                return name

    def reserve(match: re.Match) -> str:
        # Literal input markers and raw values have separate identities. A new
        # literal can collide with a label already assigned to an earlier value.
        name, kind, number = match[0], match[1], match[2]
        if len(number) > 9:
            raise ValueError("Недопустимый номер маркера.")
        if name not in aliases:
            aliases[name] = allocate(kind) if name in used else name
            used.add(aliases[name])
        return aliases[name]

    def replace(match: re.Match) -> str:
        key = match.lastgroup
        assert key
        kind = {"NUM": "ORDER", "LOCALPHONE": "PHONE"}.get(key, key)
        value = match[key].casefold()
        if kind in ("CARD", "PHONE"):
            value = re.sub(r"\D", "", value)
        if (kind, value) not in markers:
            markers[kind, value] = allocate(kind)
        return (match["context"] or "") + markers[kind, value]

    masked = []
    for msg in messages:
        text = PII.sub(replace, MARKER.sub(reserve, msg["text"]))
        # An exact isolated repetition of a previously given numeric reference.
        number = text.strip().removesuffix(".")
        if number.isdecimal() and ("ORDER", number) in markers:
            text = text.replace(number, markers["ORDER", number])
        masked.append({**msg, "text": text, "orders": list(dict.fromkeys(ORDER.findall(text)))})
    return masked


def _csv(source: str) -> list[dict]:
    for sep in (",", ";"):
        reader = csv.reader(io.StringIO(source, newline=""), delimiter=sep, strict=True)
        try:
            header = [ALIASES.get(k.strip(), k.strip()) for k in next(reader, [])]
        except csv.Error:
            continue
        if {"conversation_id", "role", "text"} <= set(header):
            if len(set(header)) != len(header):
                raise ValueError("Названия столбцов повторяются.")
            rows = []
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise ValueError(f"Проверьте число столбцов в строке {reader.line_num}.")
                rows.append(dict(zip(header, row, strict=True)))
            return rows
    raise ValueError("В CSV нужны столбцы conversation_id, role и text.")


def _txt(source: str) -> list[dict]:
    rows: list[dict] = []
    chat = 1
    for i, line in enumerate(source.splitlines(), 1):
        if line.strip() == "---":
            chat += 1
            continue
        match = re.match(r"^\s*(Клиент|Менеджер|Оператор|customer|agent)\s*:\s?(.*)$", line, re.I)
        if match:
            rows.append({"conversation_id": str(chat), "role": match[1], "text": match[2]})
        elif rows and rows[-1]["conversation_id"] == str(chat):
            rows[-1]["text"] += "\n" + line
        elif line.strip():
            raise ValueError(f"Строка {i} должна начинаться с роли и двоеточия.")
    return rows


def _telegram(source: str, skipped: Counter) -> list[dict]:
    try:
        data = json.loads(source)
    except ValueError:
        raise ValueError("Проверьте формат JSON.") from None
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list) or "chats" in data:
        raise ValueError("Нужен JSON одного чата Telegram Desktop.")
    rows = []
    for item in data["messages"]:
        if not isinstance(item, dict):
            raise ValueError("Повреждённая запись Telegram.")
        if item.get("type") != "message":
            skipped["service"] += 1
            continue
        parts = item.get("text", "")
        if isinstance(parts, list):
            parts = "".join(x if isinstance(x, str) else x["text"] for x in parts)
        if not isinstance(parts, str):
            raise ValueError("Неверный тип текста Telegram.")
        if not parts.strip():
            skipped["media"] += 1
            continue
        if not item.get("from_id"):
            raise ValueError("В сообщении Telegram отсутствует from_id.")
        ts = item.get("date")
        if item.get("date_unixtime") is not None:
            try:
                ts = datetime.fromtimestamp(int(item["date_unixtime"]), UTC).isoformat()
            except ValueError:
                raise ValueError("Неверное время сообщения Telegram.") from None
        if ts is not None and not isinstance(ts, str):
            raise ValueError("Неверная дата сообщения Telegram.")
        rows.append(
            dict(
                conversation_id="1",
                message_id=str(item.get("id", "")),
                timestamp=ts,
                role="tg/" + str(item["from_id"]),
                text=parts,
                reply_to=str(item.get("reply_to_message_id", "")),
            )
        )
    return rows


def aware(value: str | None) -> datetime | None:
    if value:
        try:
            dt = datetime.fromisoformat(value)
            if dt.utcoffset() is not None:
                dt.astimezone(UTC)
                return dt
        except (ValueError, OverflowError):
            # A boundary date can be valid locally and still have no UTC equivalent.
            pass
    return None


def parse(data: bytes, kind: str) -> dict[str, Any]:
    """Reject malformed input instead of silently truncating a chat."""
    started = perf_counter()
    if len(data) > MAX_BYTES:
        raise ValueError("Превышен лимит файла в 2 МиБ.")
    if kind not in ("csv", "txt", "json"):
        raise ValueError("Поддерживаются только CSV, TXT и JSON.")
    skipped: Counter = Counter()
    try:
        source = data.decode("utf-8-sig")
        if "\x00" in source:
            raise ValueError("Бинарные файлы не поддерживаются.")
        rows = (
            _csv(source)
            if kind == "csv"
            else _txt(source)
            if kind == "txt"
            else _telegram(source, skipped)
        )
        # Reject lone escaped surrogates before serialization.
        if kind == "json":
            json.dumps(rows, ensure_ascii=False).encode()
    except (
        csv.Error,
        UnicodeError,
        json.JSONDecodeError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
        RecursionError,
    ):
        raise ValueError("Проверьте формат файла и кодировку UTF-8.") from None
    if len(rows) > 5000:
        raise ValueError("Превышен лимит в 5000 сообщений.")
    groups: dict[str, dict[str, dict]] = defaultdict(dict)
    conflicts = set()
    # A generated ID must not claim a name that the file assigns to another row.
    explicit: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        explicit[row["conversation_id"].strip()].add(row.get("message_id", "").strip())
    for row in rows:
        cid = row["conversation_id"].strip()
        if not cid or not row["role"].strip() or not row["text"].strip():
            raise ValueError("Пустой чат, роль или текст сообщения.")
        if len(row["text"]) > 4000:
            raise ValueError("Сообщение длиннее 4000 символов.")
        group = groups[cid]
        mid = row.get("message_id", "").strip()
        if not mid:
            number = len(group) + 1
            while (mid := f"m{number}") in group or mid in explicit[cid]:
                number += 1
        record = dict(
            message_id=mid,
            role=row["role"].strip(),
            text=row["text"],
            timestamp=row.get("timestamp") or None,
            reply_to=row.get("reply_to", "").strip() or None,
            participant_id=row.get("participant_id") or None,
        )
        if mid in group:
            if record != {k: group[mid][k] for k in record}:
                conflicts.add(cid)
            else:
                skipped["duplicate"] += 1
            continue
        group[mid] = {**record, "source_order": len(group) + 1}
    if len(groups) > 200:
        raise ValueError("Превышен лимит в 200 диалогов.")
    warnings = []
    if conflicts:
        skipped["conflicting_chats"] = len(conflicts)
        warnings.append(f"Исключены чаты с конфликтом ID сообщений — {len(conflicts)}.")
    elapsed = (perf_counter() - started) * 1000
    start_mask = perf_counter()
    participants: dict[str, str] = {}
    samples: dict[str, str] = {}
    chats = []
    for cid, group in groups.items():
        if cid in conflicts:
            continue
        messages = list(group.values())
        if all(aware(x["timestamp"]) for x in messages):
            messages.sort(key=lambda x: datetime.fromisoformat(x["timestamp"]).astimezone(UTC))
        else:
            warnings.append(
                "Есть чаты без надёжных дат и часовых поясов. Для них сроки не рассчитываются."
            )
            for item in messages:
                item["timestamp"] = None
        positions = {x["message_id"]: i for i, x in enumerate(messages, 1)}
        speakers: dict[str, str] = {}
        messages = mask_chat(messages)
        for i, item in enumerate(messages, 1):
            item["m"] = i
            if item["reply_to"] and item["reply_to"] not in positions:
                skipped["missing_reply"] += 1
            item["reply_to"] = positions.get(item["reply_to"])
            sender = item.pop("participant_id")
            if sender:
                item["participant_id"] = speakers.setdefault(sender, f"s{len(speakers) + 1}")
            role = item["role"]
            if role.casefold() in ROLES:
                item["role"] = ROLES[role.casefold()]
            else:
                key = participants.setdefault(role, f"p{len(participants) + 1}")
                item["role"] = key
                samples.setdefault(key, item["text"][:180])
        chats.append({"id": cid, "messages": messages})
    if not chats:
        raise ValueError("Нет доступных сообщений. Проверьте роли, тип экспорта и уникальность ID.")
    preview = dict(
        conversation_count=len(chats),
        message_count=sum(len(c["messages"]) for c in chats),
        participants=list(participants.values()),
        samples=samples,
        skipped=dict(skipped),
        warnings=list(dict.fromkeys(warnings)),
    )
    return {
        "chats": chats,
        "preview": preview,
        "trace": [
            {"stage": "import", "ms": elapsed},
            {"stage": "mask", "ms": (perf_counter() - start_mask) * 1000},
        ],
    }
