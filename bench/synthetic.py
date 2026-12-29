"""Paired counterfactuals. Independent state machines define truth before text."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

from .common import Row, Sample, msg

# The primary object in the first turn can be identified from the order marker.
DOMAINS = [
    ("transfer_status", "перевода", "transfer"),
    ("parcel_tracking", "посылки", "parcel"),
    ("repair", "ремонта", "repair"),
    ("hotel_booking", "бронирования", "reservation"),
    ("refund", "возврата", "refund"),
]
FAMILIES = (
    "interleaved",
    "open",
    "repeat",
    "document",
    "withdraw",
    "missing_time",
    "two_orders",
    "invalid",
    "private_channel",
    "incomplete",
    "resubmission",
    "delayed_return",
    "first_id",
    "relative",
    "boundary",
    "unidentified",
    "new_order",
    "combined",
    "first_contact",
    "handoff",
    "followup",
    "explicit_due",
    "unclear_document",
    "resolved",
    "two_goals",
)


@dataclass(frozen=True)
class Action:
    owner: str
    act: str
    obj: str
    phrase: str
    subject: str = ""


@dataclass
class Plan:
    name: str
    domain: int
    variant: int
    cutoff: int = 60
    dated: bool = True
    turns: list[tuple[int, str, tuple[Action, ...], int | None]] = field(default_factory=list)
    episodes: list[Row] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    denominator: int = 0
    numerator: int = 0
    due: str = "clock"

    def add(self, minute: int, role: str, *actions: Action, reply: int | None = None) -> int:
        self.turns.append((minute, role, actions, reply))
        return len(self.turns)

    def episode(
        self,
        signal: str,
        state: str,
        owner: str,
        positions: list[int],
        obj: str,
        *,
        late: int | None = None,
    ) -> None:
        self.episodes.append(
            dict(
                case_id=owner,
                signal=signal,
                state=state,
                positions=positions,
                object=obj,
                late_minutes=late,
                urgent=state == "unobserved",
            )
        )

    def promise(self, state: str, update: int | None = None, late: int | None = None) -> None:
        self.episode("commitment", state, "A", [2, update] if update else [2], "status", late=late)


def act(verb: str, text: str, obj: str = "status", owner: str = "A", subject: str = "") -> Action:
    return Action(owner, verb, obj, text, subject)


def plan(name: str, domain: int, variant: int, length: int = 0) -> Plan:
    """Apply exactly one intervention per contrast. Times are minutes after 09:00."""
    p = Plan(name, domain, variant)
    c, a = "customer", "agent"
    number = "order_id"
    receipt = "receipt"
    start = act("provide", "initial", number)
    ask = act("request", "ask", number)
    verify = act("confirm", "verify", number)
    update = act("update", "update")
    reminder = act("reminder", "nudge")
    first = act("provide", "receipt", receipt)
    reject = act("reject", "reject", receipt)
    request = act("request", "resend", receipt)
    second = act("provide", "second", receipt)
    other = act("request", "other", "price", "B")
    other_reply = act("update", "other_reply", "price", "B")
    alt = bool(variant)
    has_id = name != "first_id" or alt
    p.add(0, c, start if has_id else act("request", "no_id"))
    p.denominator = int(domain == 0 and has_id)
    if name in {"repeat", "first_id", "first_contact", "followup", "unidentified", "new_order"}:
        if name == "unidentified" and alt:
            p.add(1, a, act("request", "unclear", number, subject="unknown"))
            p.unknown.append("repeat")
        elif name == "new_order" and alt:
            p.add(1, a, act("request", "new", number, "B"))
            p.add(2, c, act("provide", "provide_new", number, "B"))
            p.denominator = 0
        elif name != "first_id" and alt:
            p.add(1, a, verify if name != "first_contact" else act("request", "when", "date"))
        else:
            p.add(1, a, ask)
            if has_id:
                p.episode("repeat", "repeated", "A", [1, 2], number)
                p.numerator = p.denominator
        if name == "followup":
            p.add(2, c, act("acknowledge", "wait"))
            p.add(3, a, ask)
            p.episode("repeat", "repeated", "A", [1, 4], number)
            p.numerator = p.denominator
        return p
    if name in {"document", "invalid", "incomplete", "resubmission", "combined", "unclear_document"}:
        p.add(1, a, act("request", "upload", receipt))
        p.add(3, c, first)
        defect = name != "document" or not alt
        unclear = name == "unclear_document" and alt
        if name == "combined" and not alt:
            p.add(6, a, reject, request)
        else:
            p.add(6, a, reject if defect else act("acknowledge", "seen", receipt))
            p.add(
                7, a, act("request", "unclear_doc", receipt, subject="unknown") if unclear else request
            )
        end = len(p.turns)
        if not defect:
            p.episode("repeat", "repeated", "A", [3, end], receipt)
        if unclear or (name in {"incomplete", "invalid"} and alt):
            p.unknown.append("rework")
            if unclear:
                p.unknown.append("repeat")
            return p
        p.add(9, c, second)
        if defect:
            p.episode("rework", "corrected", "A", [3, 4, end, end + 1], receipt)
        if name == "resubmission" and alt:
            p.add(10, a, act("reject", "blur", receipt), request)
            p.add(12, c, second)
            p.episode("rework", "corrected", "A", [6, 7, 7, 8], receipt)
        return p

    if name == "relative":
        p.due = "relative"
    if name == "explicit_due" and alt:
        p.due = "vague"
    p.add(1, a, act("promise_update", p.due))
    if name in {"interleaved", "two_goals", "long"}:
        p.add(2, c, other)
        p.add(3, a, other_reply)
        for i in range(length - 6):
            p.add(
                4 + i // 8,
                c if i % 2 == 0 else a,
                act(
                    "request" if i % 2 == 0 else "provide",
                    f"item{i // 2}" if i % 2 == 0 else f"amount{i // 2}",
                    "price",
                    "B",
                    f"line{i // 2}",
                ),
            )
        p.add(29, c, reminder, reply=2)
        pos = p.add(40 if alt else 30, a, update, reply=2)
        p.promise("late" if alt else "on_time", pos, 10 if alt else 0)
    elif name == "two_orders":
        p.add(4, c, act("provide", "another", number, "B"))
        p.add(6, a, act("acknowledge", "checking"), act("update", "updated_b", "status", "B"))
        if domain == 0:
            p.denominator += 1
        if alt:
            p.add(31, c, reminder, reply=2)
            p.promise("unobserved")
        else:
            p.promise("on_time", p.add(24, a, update, reply=2), 0)
    elif name in {"open", "boundary"}:
        p.add(20, c, reminder)
        p.cutoff = (31 if alt else 30) if name == "boundary" else (60 if alt else 25)
        p.promise("unobserved" if alt else "pending")
    elif name in {"withdraw", "resolved"}:
        if alt:
            p.add(
                35,
                c,
                act("cancel", "cancel") if name == "withdraw" else act("report_resolution", "resolved"),
            )
        else:
            p.add(35, c, reminder)
            p.promise("unobserved")
    elif name in {"private_channel", "handoff"}:
        if alt:
            p.add(7, a, act("announce_handoff", "dm" if name == "private_channel" else "handoff"))
            p.promise("unobserved")
        else:
            p.promise("on_time", p.add(7, a, update), 0)
    elif name == "delayed_return":
        p.cutoff = 1500
        p.add(1440, c, reminder, reply=2)
        if alt:
            p.promise("late", p.add(1442, a, update, reply=2), 1412)
        else:
            p.promise("unobserved")
    else:
        p.dated = not (name == "missing_time" and alt)
        pos = p.add(38 if name == "relative" and alt else 18, a, update)
        if not p.dated or p.due == "vague":
            p.unknown.append("commitment")
        elif name == "relative" and alt:
            p.promise("late", pos, 8)
        else:
            p.promise("on_time", pos, 0)
    return p


PHRASES = {
    "initial": ("Проверьте статус {domain} [ORDER_1].", "Please check my {domain} [ORDER_1]."),
    "no_id": ("Как узнать статус {domain}?", "Can you check the status of my {domain}?"),
    "ask": ("Назовите номер заявки.", "Please send the order ID."),
    "verify": (
        "По регламенту подтвердите, что номер [ORDER_1] верный.",
        "Policy requires confirmation. Is [ORDER_1] correct?",
    ),
    "when": ("В какой день оформили?", "When did you place it?"),
    "new": ("Назовите номер другой заявки.", "Please give me the other order number."),
    "provide_new": ("Другая заявка [ORDER_2].", "My other order is [ORDER_2]."),
    "unclear": ("Какой из двух номеров нужен?", "Which of your two numbers is relevant?"),
    "unclear_doc": ("Какой из ваших чеков выслать снова?", "Which of your receipts should we resend?"),
    "upload": ("Отправьте чек.", "Send your receipt."),
    "receipt": ("Загружаю чек.", "Here is my receipt."),
    "reject": ("На чеке срезана дата.", "The date on the receipt is cut off."),
    "blur": ("Не видно сумму, фото нечёткое.", "The total is blurry."),
    "seen": ("Чек получен.", "I've got the receipt."),
    "resend": ("Пришлите чек ещё раз.", "Please resend your receipt."),
    "second": ("Вот новый снимок чека.", "Here's a new copy of the receipt."),
    "clock": (
        "Сообщу статус [ORDER_1] до 09:30 сегодня.",
        "I will update you on [ORDER_1] by 09:30 today.",
    ),
    "relative": ("Дам ответ через 29 минут.", "I will give you an update in 29 minutes."),
    "vague": ("Обещаю скоро сообщить статус.", "I promise to update you soon."),
    "update": ("По [ORDER_1] получено одобрение.", "[ORDER_1] was approved."),
    "other": ("Ещё нужен прайс на монтаж.", "Also, how much is installation?"),
    "other_reply": ("Монтаж стоит сто евро.", "Installation costs a hundred euros."),
    "nudge": ("Всё ещё жду ответ по [ORDER_1].", "Still waiting for an update on [ORDER_1]."),
    "another": (
        "А ещё проверьте статус {domain} [ORDER_2].",
        "Also check my other {domain}, [ORDER_2].",
    ),
    "checking": ("По [ORDER_1] пока проверяю.", "I'm still checking [ORDER_1]."),
    "updated_b": ("По [ORDER_2] уже есть одобрение.", "[ORDER_2] has been approved."),
    "cancel": ("Отменяю запрос, ответ уже не нужен.", "I cancel my request. No update needed."),
    "resolved": ("Всё уже решено, спасибо.", "It's all resolved now, thanks."),
    "dm": ("Продолжим разговор в личных сообщениях.", "Let's move to direct messages."),
    "handoff": ("Передам запрос специалисту.", "I'll pass this to a specialist."),
    "wait": ("Подожду.", "I'll wait."),
}
# Reserved development family with different wording from the test templates.
DEV = {
    "initial": (
        "По заявке [ORDER_1] нет известий. Что со статусом {domain}?",
        "No news for [ORDER_1]. What's happening with that {domain}?",
    ),
    "ask": ("Нужен ID операции.", "Could I have the reference number?"),
    "verify": (
        "Обязательная проверка. Номер [ORDER_1], так?",
        "Mandatory ID check. Your reference is [ORDER_1], right?",
    ),
    "clock": ("Напишу о результате сегодня до 09:30.", "I'll report back today by 09:30."),
    "update": ("Подтверждаю одобрение операции.", "Your request has approval."),
    "nudge": ("Ну что там с заявкой?", "Any news about my request?"),
    "other": (
        "Отдельный вопрос. Сколько стоит сборка?",
        "Separately, what do you charge for assembly?",
    ),
    "other_reply": ("За сборку берём десять евро.", "Our assembly fee is ten euros."),
    "upload": ("Можно увидеть чек?", "Could you provide the receipt?"),
    "receipt": ("Направляю вам чек.", "Attached is my receipt."),
    "reject": ("Не читается дата в чеке.", "The receipt date isn't legible."),
    "resend": ("Нужен ещё один снимок чека.", "Could you take another receipt photo?"),
    "second": ("Пересылаю полный чек.", "Resubmitting the full receipt."),
    "seen": ("Вижу ваш чек.", "Receipt received."),
}
DEADLINES = {
    "relative": ("через 29 минут", "in 29 minutes"),
    "clock": ("до 09:30 сегодня", "by 09:30 today"),
    "dev": ("сегодня до 09:30", "today by 09:30"),
}

OPENINGS = (
    ("Проверьте статус {domain} [ORDER_1].", "Please check my {domain} [ORDER_1]."),
    ("Есть информация о статусе {domain} [ORDER_1]?", "Any news on my {domain} [ORDER_1]?"),
    ("Уточняю статус {domain}, номер [ORDER_1].", "Following up on {domain} [ORDER_1]."),
    (
        "Жду подтверждения {domain}. Код [ORDER_1].",
        "Waiting for confirmation of my {domain} [ORDER_1].",
    ),
    ("Статус {domain} [ORDER_1] не меняется. Почему?", "My {domain} [ORDER_1] status is stuck. Why?"),
    ("Как узнать статус {domain} [ORDER_1]?", "Can you check the status of my {domain} [ORDER_1]?"),
)


def render(p: Plan, split: str, language: str, day: int) -> Sample:
    locale = int(language == "en")
    process, *domains = DOMAINS[p.domain]
    start = datetime(2025, 4, day, 9, tzinfo=timezone(timedelta(hours=7)))

    def at(minute: int) -> str | None:
        return (start + timedelta(minutes=minute)).isoformat() if p.dated else None

    def phrase(key: str) -> str:
        if key == "initial" and split == "test":
            selection = {"repeat": 0, "first_contact": 1, "new_order": 2, "followup": 3, "first_id": 5}
            variant = selection.get(p.name, (day - 1) // 5)
            return OPENINGS[variant][locale].format(domain=domains[locale])
        if key.startswith(("item", "amount")):
            n = int(key.removeprefix("item").removeprefix("amount")) + 1
            if key.startswith("item"):
                return (f"Монтаж детали №{n} сколько стоит?", f"Installation cost for part #{n}?")[
                    locale
                ]
            return (f"За деталь №{n} берём {n + 12} евро.", f"Part #{n} costs {n + 12} euros.")[locale]
        return (DEV if split == "dev" else PHRASES)[key][locale].format(domain=domains[locale])

    messages: list[Row] = []
    parts: dict[str, list[int]] = defaultdict(list)
    events: dict[str, list[Row]] = defaultdict(list)
    for m, (minute, role, actions, reply) in enumerate(p.turns, 1):
        quotes = [phrase(action.phrase) for action in actions]
        text = " ".join(quotes)
        messages.append(msg(m, role, text, at(minute), reply))
        for action, quote in zip(actions, quotes, strict=True):
            parts[action.owner].append(m)
            due = ""
            if action.phrase in DEADLINES:
                due = DEADLINES["dev" if split == "dev" else action.phrase][locale]
                assert due in text
            events[action.owner].append(
                dict(
                    m=m,
                    act=action.act,
                    object=action.obj,
                    subject=action.subject or action.owner,
                    quote=quote,
                    due_text=due,
                    actor=role,
                    start=text.index(quote),
                    end=text.index(quote) + len(quote),
                    ambiguous=False,
                )
            )
    cases = [
        dict(
            id=owner,
            process=process
            if owner == "A" or p.name in {"two_orders", "new_order"}
            else "installation",
            goal="Audit",
            messages=sorted(set(ids)),
            events=events[owner],
            status="cancelled" if any(e["act"] == "cancel" for e in events[owner]) else "open",
            status_evidence=[ids[-1]],
        )
        for owner, ids in parts.items()
    ]
    episodes = [
        dict(
            ep,
            due_utc=(start + timedelta(minutes=30)).astimezone(UTC).isoformat()
            if ep["signal"] == "commitment"
            else None,
        )
        for ep in p.episodes
    ]
    family = f"{split}.{p.name}.{len(messages) if p.name == 'long' else 0}"
    return Sample(
        split,
        "long" if p.name == "long" else "synthetic",
        f"{language}.{family}.{p.variant}",
        language,
        messages,
        [case["messages"] for case in cases],
        at(p.cutoff),
        {"templates:" + split, "family:" + family},
        dict(
            pair=family + "." + language,
            variant=p.variant,
            truth_cases=cases,
            episodes=episodes,
            unknown=p.unknown,
            N=p.numerator,
            D=p.denominator,
        ),
    )


def generate(split: str, *, include_long: bool = True) -> list[Sample]:
    families = FAMILIES if split == "test" else ("interleaved", "repeat", "document", "open")
    result = []
    for day, name in enumerate(families, 1):
        domain = (
            0 if name in {"repeat", "first_id", "first_contact", "new_order", "followup"} else day % 5
        )
        for variant in [0, 1] if split == "test" else [int(name in {"interleaved", "open"})]:
            state = plan(name, domain, variant)
            for language in ("ru", "en"):
                result.append(render(state, split, language, day))
    if split == "test" and include_long:
        for length in (50, 100, 200):
            for language in ("ru", "en"):
                result.append(render(plan("long", 2, 1, length), split, language, 28))
    return result
