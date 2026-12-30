"""Formatting and navigation only. Detector outputs are never inferred in this module."""

from collections import defaultdict
from datetime import datetime
from fractions import Fraction

NAMES = {
    "mixed": "Переводы и аренда",
    "finance": "Статус перевода",
    "rental": "Прокат автомобилей",
    "private": "Ваши диалоги",
}
LABELS = {
    "agent": "Оператор",
    "customer": "Клиент",
    "commitment": "Срок ответа",
    "repeat": "Повторный запрос",
    "rework": "Исправление",
    "unobserved": "Ответа не видно",
    "pending": "Срок не наступил",
    "review": "Нужна проверка",
    "late": "Ответ с задержкой",
    "on_time": "Вовремя",
    "resolved": "Есть результат",
    "waiting_customer": "Ждём клиента",
    "waiting_agent": "Ждём оператора",
    "open": "Открыто",
    "unknown": "Неясно",
    "cancelled": "Отменено",
    "transfer_status": "Статус перевода",
    "check_transfer_status": "Статус перевода",
    "pay_rent": "Оплата аренды",
    "rent_payment": "Оплата аренды",
    "check_payment_status": "Статус платежа",
    "rental_period": "Период аренды",
    "rental_amount": "Сумма аренды",
    "rent_amount": "Сумма аренды",
    "send_receipt": "Чек отправки",
    "send_receipt_full": "Полный чек отправки",
    "transfer_time": "Время перевода",
    "license_possession": "Наличие прав",
    "rental_payment": "Оплата аренды",
    "car_rental": "Прокат автомобиля",
    "booking": "Бронирование",
    "vehicle_rental": "Прокат транспорта",
    "booking_vehicle": "Бронирование транспорта",
    "goal": "Цель обращения",
    "аренда_автомобиля": "Аренда автомобиля",
    "запрос_даты_взятия": "Запрос даты получения",
    "забронировать_авто": "Забронировать авто",
    "аренда_1": "Аренда",
    "booking_1": "Бронирование",
    "availability": "Наличие",
    "order_type": "Тип заявки",
    "date_pickup": "Дата получения",
    "cash_pickup_in_foreign_country": "Наличные за границей",
    "cash_pickup_in_foreign_country_1": "Наличные за границей",
    "rental_payment_setup": "Оформление оплаты аренды",
    "rental_payment_setup_1": "Оформление оплаты аренды",
    "transfer_status_check": "Проверка статуса перевода",
    "transfer_receipt": "Чек перевода",
    "rental_receipt": "Чек аренды",
    "invoice_link": "Ссылка на счёт",
    "invoice_details": "Состав счёта",
    "amount_inclusive": "Итоговая сумма",
    "rent": "Аренда",
    "request": "Запрос",
    "provide": "Предоставление",
    "confirm": "Подтверждение",
    "reject": "Замечание",
    "correct": "Уточнение",
    "acknowledge": "Получение",
    "promise_update": "Обещание",
    "update": "Обновление",
    "reminder": "Напоминание",
    "report_resolution": "Результат",
    "cancel": "Отмена",
    "announce_handoff": "Объявлена передача",
    "other": "Другое",
    "order_id": "Номер заявки",
    "status": "Статус",
    "receipt": "Чек",
    "passport": "Паспорт",
    "driving_license": "Водительские права",
    "pickup_date": "Дата получения",
    "amount": "Сумма",
    "period": "Период",
    "import": "Импорт",
    "mask": "Маскирование",
    "extract": "Извлечение",
    "validate": "Проверка",
    "mine": "Расчёт",
    "report": "Отчёт",
    "reuse": "Из прежнего расчёта",
    "ok": "готово",
    "context_limit": "Чат превышает доступное окно модели",
    "output_limit": "Ответ модели прерван по лимиту",
    "model_unavailable": "Локальная модель недоступна",
    "missing_time": "Нет надёжной даты для среза",
    "empty_prefix": "Нет сообщений к выбранному времени",
    "invalid_json": "Модель вернула некорректный JSON",
    "schema": "Не пройдена проверка структуры ответа",
    "quote_not_verbatim": "Цитата не найдена в исходной реплике",
    "deadline_outside_evidence": "В цитате нет указанного срока",
    "deadline_not_verbatim": "Не удалось подтвердить срок после маскирования",
    "unknown_case": "Событие ссылается на отсутствующее обращение",
    "invalid_speaker": "Действие не соответствует роли автора",
    "invalid_redaction": "Не подтверждён фрагмент для маскирования",
    "duplicate_case_id": "Модель повторила номер обращения",
    "status_outside_case": "Свидетельство статуса относится к другой теме",
    "invalid_status_selector": "Модель некорректно указала подтверждения статуса",
    "position_out_of_range": "Указано отсутствующее сообщение",
    "duplicate_positions": "Позиция сообщения продублирована",
    "process_conflict": "Описание процесса противоречиво",
    "uncovered": "Часть сообщений не распределена моделью",
    "unknown_subject": "Объект не установлен",
    "unknown_time": "Время неизвестно",
    "unsupported_deadline": "Неоднозначный срок",
    "conflicting_promises": "Противоречивые обещания",
    "customer_reported_resolution": "Клиент уже подтвердил результат",
    "unverified_order": "Номер не подтверждён",
    "conflicting_orders": "Несколько номеров",
    "no_agent_reaction": "Нет содержательной реакции оператора",
    "invalid_data": "Сведения нуждаются в исправлении",
    "verification": "Подтверждение",
    "correction_requested": "Запрошено исправление",
    "no_prior_provision": "Нет данных до запроса",
    "different_order": "Другая заявка",
    "no_customer_turn": "Нет реплики клиента",
    "no_agent_reply": "Нет ответа оператора",
    "ambiguous_orders": "Неясная привязка к заявке",
    "no_single_first_id": "Один номер в первой реплике не подтверждён",
    "unconfirmed_window": "Полнота наблюдения не подтверждена",
    "short_window": "Прошло менее суток",
    "early_closure": "Обращение завершилось раньше",
}


def label(value: str) -> str:
    return LABELS.get(value, value if " " in value else value.replace("_", " "))


def step_label(value: str) -> str:
    return " + ".join(" · ".join(map(label, step.split(":"))) for step in value.split("+"))


def run_time(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    return f"{stamp:%d.%m.%Y · %H:%M:%S %:z}"


def clock(value: str | None) -> str:
    if not value:
        return "—"
    stamp = datetime.fromisoformat(value)
    return stamp.time().isoformat(timespec="auto" if stamp.second or stamp.microsecond else "minutes")


def date_time(value: str | None) -> str:
    if not value:
        return "Без надёжного времени"
    stamp = datetime.fromisoformat(value)
    zone = stamp.strftime("%:z")
    return f"{stamp:%d.%m.%Y} · {clock(value)} {zone}".strip()


def plural(count: int, one: str, few: str, many: str) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and count % 100 not in (12, 13, 14):
        return few
    return many


def percent(n: int, d: int) -> str:
    """Preserve exact frequencies, including repeating decimal ratios."""
    if d == 0:
        return "не определена"
    whole, remainder = divmod(100 * n, d)
    if not remainder:
        return f"{whole} %"
    part = Fraction(remainder, d)
    return (f"{whole} " if whole else "") + f"{part} %"


def select(query: dict, name: str, length: int, default: int = 0) -> int:
    try:
        index = int(query.get(name, default))
        if 0 <= index < length:
            return index
    except ValueError:
        pass
    return default


def fragments(text: str, events: list[tuple[int, dict]]) -> list[tuple[str, list[int]]]:
    """Split exact Unicode offsets, including overlap. No HTML construction."""
    cuts = sorted({0, len(text), *(e[key] for _, e in events for key in ("start", "end"))})
    return [
        (text[a:b], sorted({i for i, e in events if e["start"] <= a and e["end"] >= b}))
        for a, b in zip(cuts, cuts[1:], strict=False)
    ]


def _conversation(chat: dict, index: int, focus: int) -> dict:
    tags: dict[int, list[int]] = defaultdict(list)
    events: dict[int, list[tuple[int, dict]]] = defaultdict(list)
    for case_index, case in enumerate(chat["cases"]):
        for m in case["messages"]:
            tags[m].append(case_index)
        for event in case["events"]:
            events[event["m"]].append((case_index, event))
    messages = []
    for msg in chat["messages"]:
        m = msg["m"]
        if focus != -1 and focus not in tags[m]:
            continue
        parts = fragments(msg["text"], events[m])
        messages.append(
            {
                **msg,
                "tags": tags[m],
                "parts": parts,
                "events": events[m],
                "ambiguous": any(e["ambiguous"] for _, e in events[m]),
            }
        )
    return {
        "history": chat,
        "history_index": index,
        "messages": messages,
        "all_tags": tags,
        "overlaps": sorted(m for m, indices in tags.items() if len(indices) > 1),
        "focus": focus,
    }


def _evidence(chat: dict, index: int, refs: list[dict], case_id: str) -> list[dict]:
    case_index = next(i for i, c in enumerate(chat["cases"]) if c["id"] == case_id)
    rows = []
    for m in sorted({ref["m"] for ref in refs}):
        message = chat["messages"][m - 1]
        events = [(case_index, ref) for ref in refs if ref["m"] == m]
        rows.append(
            {
                **message,
                "case_index": case_index,
                "chat_index": index,
                "parts": fragments(message["text"], events),
                "ambiguous": any(e["ambiguous"] for _, e in events),
            }
        )
    return rows


def _finding(result: dict, query: dict, source: str, by_chat: dict) -> dict:
    cards = result["mining"]["cards"]
    if not cards:
        return {"card": None}
    control = next((i for i, c in enumerate(cards) if c["scope"]["kind"] == "first_id"), None)
    default = control if control is not None and source == "finance" else 0
    index = select(query, "card", len(cards), default)
    card = cards[index]
    which = select(query, "episode", len(card["episodes"]))
    ep = card["episodes"][which]
    chat_idx = by_chat[ep["conversation_id"]]
    chat = result["chats"][chat_idx]
    proof = card["evidence_refs"] if card["signal"] == "commitment" else ep["evidence"]
    rows = _evidence(chat, chat_idx, proof, ep["case_id"])
    comparison = []
    if refs := card["counterexample"]:
        first = refs[0]
        idx = by_chat[first["conversation_id"]]
        other_refs = [
            ref
            for ref in refs
            if ref["conversation_id"] == first["conversation_id"] and ref["case_id"] == first["case_id"]
        ]
        comparison = _evidence(result["chats"][idx], idx, other_refs, first["case_id"])
    timeline = rows.copy()
    if ep["next_agent"] and ep["next_agent"] != ep["update"]:
        next_agent = chat["messages"][ep["next_agent"] - 1]
        timeline.append(
            {
                **next_agent,
                "interruption": True,
                "topics": [c["process"] for c in chat["cases"] if next_agent["m"] in c["messages"]],
            }
        )
        timeline.sort(key=lambda message: message["m"])
    return {
        "card": card,
        "card_index": index,
        "episode_index": which,
        "episode": ep,
        "proof": rows,
        "comparison": comparison,
        "timeline": timeline,
    }


def build_view(result: dict, query: dict[str, str], source: str) -> dict:
    chats = result["chats"]
    by_chat = {chat["id"]: i for i, chat in enumerate(chats)}
    view = query.get("view")
    if view not in {"issues", "chat", "flow", "method"}:
        view = "flow" if source == "rental" else "issues"
    data = {
        "title": NAMES[source],
        "view": view,
        "by_chat": by_chat,
    }
    if not chats:
        return data
    index = select(query, "chat", len(chats))
    chat = chats[index]
    focus = select(query, "case", len(chat["cases"]), -1)
    if view == "chat":
        data.update(_conversation(chat, index, focus if view == "chat" else -1))
    if view == "issues":
        data.update(_finding(result, query, source, by_chat))
    if view == "flow":
        groups: dict[str, list[dict]] = defaultdict(list)
        for edge in result["mining"]["graph"]:
            groups[edge["process"]].append(edge)
        selected = select(query, "process", len(groups))
        edges = list(groups.values())[selected] if groups else []
        data.update(
            {
                "processes": list(groups),
                "process_index": selected,
                "edges": sorted(edges, key=lambda x: (-x["case_count"], -x["count"])),
            }
        )
    return data
