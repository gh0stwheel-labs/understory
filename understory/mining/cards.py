"""Render business claims from detector outputs and audit their evidence before release."""

from __future__ import annotations

from collections import Counter
from datetime import UTC

from .core import Case, Row, Rows, entity_of, instant, iso, key_of
from .deadlines import literal_deadline, minutes_between
from .supply import Population, SupplyLedger

VERSION = "1.0.0"
SMALL_SAMPLE = 10
_CAVEATS = {
    "unobserved": "Экспорт мог оборваться. Ответ в другом канале здесь не виден.",
    "pending": "На момент среза срок ещё не прошёл.",
    "late": "Измерена пауза до ответа по теме в этом чате. Ответы в других каналах неизвестны.",
    "repeated": "Повтор мог быть обязательной проверкой. Сверьте регламент и привязку к заявке.",
    "corrected": "Повторная подача видна в чате. Причину дефекта стоит проверить с оператором.",
}


def _measurement(n: int, d: int, count: int, *, individual: bool = False) -> Row:
    return {
        "n": n,
        "d": d,
        "episode_count": count,
        "small_sample": d < SMALL_SAMPLE,
        "rate": n / d if d and not individual else None,
    }


def _commitment_copy(episode: Row) -> Row:
    due = instant(episode["due"])
    cutoff = instant(episode["as_of"])
    assert due and cutoff
    precision = "auto" if due.second or due.microsecond else "minutes"
    when = due.time().isoformat(timespec=precision)
    if due.date() != cutoff.date():
        when = f"{due:%d.%m.%Y} в {when}"
    if episode["state"] == "late":
        title = "Ответ по теме пришёл позже срока"
        summary = f"Срок ответа — {when}. Задержка в минутах — {episode['late_minutes']}."
        action = "Проверить, как оператор отслеживает сроки при смене темы. Испытать напоминание перед сроком."
    elif episode["state"] == "pending":
        title = "Срок ответа ещё впереди"
        summary = f"Оператор пообещал ответить к {when}. В этом чате обновления пока нет."
        action = "Проверить состояние операции и поставить оператору напоминание перед сроком."
    else:
        title = (
            "Клиент напомнил об ответе" if episode["reminders"] else "Срок прошёл, ответа в чате нет"
        )
        summary = (
            f"Срок ответа — {when}. До среза прошло ещё {episode['overdue_minutes']} мин. "
            "Обновления по этому вопросу в чате не видно."
        )
        action = "Проверить операцию и другие каналы. Если вопрос открыт, ответить клиенту и настроить напоминание."
    return {
        "title": title,
        "summary": summary,
        "proposed_change": action,
        "success_metric": (
            "Сравнить долю ответов в срок среди наблюдаемых ответов и число напоминаний клиента. "
            "Отдельно проверить полноту наблюдения."
        ),
    }


def _commitment_refs(episode: Row, case: Case) -> Rows:
    refs = list(episode["evidence"])
    positions = set(episode["reminders"])
    for ref in case.events:
        if ref["m"] in positions and ref["act"] == "reminder" and entity_of(ref) == entity_of(episode):
            refs.append(ref)
    if episode["state"] in {"unobserved", "pending"}:
        last = next(
            (m for m in reversed(case.positions) if case.history.messages[m]["role"] == "customer"),
            None,
        )
        if last is not None and all(ref["m"] != last for ref in refs):
            source = case.history.messages[last]["text"]
            refs.append(
                {
                    "conversation_id": case.history.id,
                    "case_id": case.id,
                    "m": last,
                    "actor": "customer",
                    "act": "message",
                    "subject": "unknown",
                    "object": "unknown",
                    "quote": source,
                    "start": 0,
                    "end": len(source),
                    "ambiguous": False,
                    "due_text": "",
                }
            )
    return sorted(refs, key=lambda ref: ref["m"])


def _individual(episode: Row, case: Case, exclusions: Row) -> Row:
    return {
        "signal": "commitment",
        "state": episode["state"],
        "detector_version": VERSION,
        "scope": {"kind": "case", "process": case.process, "object": episode["object"]},
        "eligible_ids": [case.key],
        "matched_ids": [case.key],
        "evidence_refs": _commitment_refs(episode, case),
        "counterexample": [],
        "as_of": episode["as_of"],
        "measurement": _measurement(1, 1, 1, individual=True),
        "excluded_by_reason": exclusions,
        "episodes": [episode],
        "caveat": _CAVEATS[episode["state"]],
        **_commitment_copy(episode),
    }


def _process_copy(population: Population) -> Row:
    if population.signal == "rework":
        return {
            "title": "Данные прислали заново после замечания",
            "summary": "Оператор указал на дефект, попросил исправление и получил новый вариант.",
            "proposed_change": "Указать требование уже в первой просьбе и показать пример корректного оформления.",
            "success_metric": (
                "Сравнить долю повторных подач по той же причине. "
                "Следить за долей клиентов, не ответивших на первую просьбу."
            ),
        }
    first_id = population.kind == "first_id"
    return {
        "title": "Номер заявки запросили повторно"
        if population.object == "order_id"
        else "Данные запросили повторно",
        "summary": (
            "При проверке статуса перевода оператор запросил номер, указанный в первом сообщении."
            if first_id
            else "Оператор запросил данные, которые клиент уже передал по этому вопросу."
        ),
        "proposed_change": "Показать известное поле в карточке обращения и проверить обязательность подтверждения.",
        "success_metric": (
            "Сравнить число повторов на 100 подходящих обращений. "
            "Следить за ошибками привязки к чужой операции."
        ),
    }


def _aggregate(population: Population) -> Row:
    stats = population.measure()
    matches = set(stats["matched_ids"])
    other = next((refs for key, refs in population.eligible.items() if key not in matches), [])
    state = "repeated" if population.signal == "repeat" else "corrected"
    samples = population.episodes
    cutoffs = {sample["as_of"] for sample in samples}
    return {
        "signal": population.signal,
        "state": state,
        "detector_version": VERSION,
        "scope": {"kind": population.kind, "object": population.object, "process": population.process},
        "eligible_ids": stats["eligible_ids"],
        "matched_ids": stats["matched_ids"],
        "evidence_refs": [ref for ep in samples for ref in ep["evidence"]],
        "counterexample": other,
        "as_of": next(iter(cutoffs)) if len(cutoffs) == 1 else None,
        "measurement": _measurement(len(matches), len(population.eligible), len(samples)),
        "excluded_by_reason": stats["excluded_by_reason"],
        "episodes": samples,
        "caveat": _CAVEATS[state],
        **_process_copy(population),
    }


def _check_ref(ref: Row, case: Case) -> str | None:
    if ref["m"] not in case.positions or key_of(ref) != case.key:
        return "outside_case"
    msg = case.history.messages[ref["m"]]
    text = msg["text"]
    if ref["actor"] != msg["role"]:
        return "wrong_actor"
    if not ref["quote"] or ref["quote"] not in text:
        return "unsupported_quote"
    start, end = ref["start"], ref["end"]
    if ref["ambiguous"]:
        if (start, end) != (0, len(text)):
            return "ambiguous_offset"
    elif not (0 <= start < end <= len(text)) or text[start:end] != ref["quote"]:
        return "wrong_offset"
    if ref["act"] != "message" and ref not in case.events:
        return "unverified_event"
    return None


def _check_chain(episode: Row, case: Case) -> str | None:
    refs = episode["evidence"]
    positions = [ref["m"] for ref in refs]
    if positions != episode["positions"] or sorted(positions) != positions:
        return "wrong_order"
    if any(key_of(ref) != case.key or entity_of(ref) != entity_of(episode) for ref in refs):
        return "wrong_entity"
    signal = episode["signal"]
    if signal == "repeat":
        if len(refs) != 2 or not positions[0] < positions[1]:
            return "wrong_order"
        if [(r["actor"], r["act"]) for r in refs] != [("customer", "provide"), ("agent", "request")]:
            return "unverified_repeat"
    elif signal == "rework":
        if len(refs) != 4 or not positions[0] < positions[1] <= positions[2] < positions[3]:
            return "wrong_order"
        if [r["actor"] for r in refs] != ["customer", "agent", "agent", "customer"]:
            return "wrong_actor"
        if refs[1]["act"] not in {"reject", "correct"} or [refs[i]["act"] for i in (0, 2, 3)] != [
            "provide",
            "request",
            "provide",
        ]:
            return "unverified_defect"
    else:
        history = case.history
        start = positions[0]
        if history.as_of is None or refs[0]["act"] != "promise_update" or refs[0]["actor"] != "agent":
            return "unverified_promise"
        due = literal_deadline(
            history.messages[start]["text"], refs[0]["due_text"], history.times[start]
        )
        if not due or iso(due) != episode["due"] or iso(due.astimezone(UTC)) != episode["due_utc"]:
            return "unsupported_deadline"
        if len(refs) == 2:
            if positions[1] <= start or positions[1] != episode["update"]:
                return "wrong_order"
            if refs[1]["actor"] != "agent" or refs[1]["act"] not in {"update", "report_resolution"}:
                return "unverified_update"
            end = history.times[positions[1]]
            state = "late" if end > due else "on_time"
        elif len(refs) == 1 and episode["update"] is None:
            end = history.as_of
            state = "unobserved" if end > due else "pending"
        else:
            return "invalid_commitment"
        if state != episode["state"] or (state == "unobserved") != episode["urgent"]:
            return "wrong_outcome"
        if state in {"late", "unobserved"}:
            key = "late_minutes" if state == "late" else "overdue_minutes"
            if minutes_between(end, due) != episode[key]:
                return "wrong_delay"
    return None


def _verify(card: Row, cases: dict[str, Case], expected: Population | None) -> str | None:
    episodes = card["episodes"]
    if not episodes or card["caveat"] != _CAVEATS.get(card["state"]):
        return "wrong_caveat"
    matches = {key_of(ep) for ep in episodes}
    eligible = set(card["eligible_ids"])
    if (
        not matches <= eligible
        or sorted(matches) != card["matched_ids"]
        or sorted(eligible) != card["eligible_ids"]
    ):
        return "population_mismatch"
    measurement = _measurement(len(matches), len(eligible), len(episodes), individual=expected is None)
    if measurement != card["measurement"]:
        return "measurement_mismatch"
    if expected is not None:
        if eligible != set(expected.eligible) or episodes != expected.episodes:
            return "population_mismatch"
        if card["evidence_refs"] != [ref for ep in episodes for ref in ep["evidence"]]:
            return "missing_evidence"
        if any(key_of(ref) not in eligible - matches for ref in card["counterexample"]):
            return "invalid_counterexample"
    elif len(episodes) != 1 or matches != eligible:
        return "population_mismatch"
    for ref in [*card["evidence_refs"], *card["counterexample"]]:
        if key_of(ref) not in cases:
            return "missing_case"
        if reason := _check_ref(ref, cases[key_of(ref)]):
            return reason
    for ep in episodes:
        if ep["signal"] != card["signal"] or ep["state"] != card["state"]:
            return "wrong_outcome"
        if ep["object"] != card["scope"]["object"] or ep["process"] != card["scope"]["process"]:
            return "wrong_scope"
        if key_of(ep) not in cases:
            return "missing_case"
        case = cases[key_of(ep)]
        if ep["as_of"] != iso(case.history.as_of):
            return "wrong_cutoff"
        if expected is None and card["as_of"] != ep["as_of"]:
            return "wrong_cutoff"
        if expected is None and card["evidence_refs"] != _commitment_refs(ep, case):
            return "missing_evidence"
        if reason := _check_chain(ep, case):
            return reason
    return None


def _priority(row: Row) -> tuple:
    priority = {"unobserved": 0, "pending": 1, "late": 2}
    return (priority[row["state"]], not row["reminders"], row["due_utc"])


def publish(
    cases: list[Case], ledger: SupplyLedger, promises: Rows, exclusions: Row
) -> tuple[Rows, Row]:
    indexed = {case.key: case for case in cases}
    candidates: list[tuple[Row, Population | None]] = []
    reasons: Counter[str] = Counter()
    queue = [ep for ep in promises if ep["state"] in {"unobserved", "pending", "late"}]
    for ep in sorted(queue, key=_priority):
        candidates.append((_individual(ep, indexed[key_of(ep)], exclusions), None))
    groups = [ledger.first_id]
    for group in ledger.populations.values():
        if group.episodes and group.episodes != ledger.first_id.episodes:
            groups.append(group)
    improvements = [(group, group.measure()) for group in groups if group.episodes]
    improvements.sort(key=lambda pair: (-len(pair[1]["matched_ids"]), -len(pair[1]["eligible_ids"])))
    for group, _ in improvements:
        candidates.append((_aggregate(group), group))

    released: Rows = []
    decisions: list[tuple[Row, str | None]] = []
    for card, population in candidates:
        reason = _verify(card, indexed, population)
        decisions.append((card, reason))
        if reason:
            reasons[reason] += 1
        else:
            released.append(card)
    published_ids = {id(card) for card in released}
    published_errors = sum(1 for card, reason in decisions if reason and id(card) in published_ids)
    return released, {
        "candidates": len(candidates),
        "rejected": reasons.total(),
        "published": len(released),
        "published_errors": published_errors,
        "reasons": dict(reasons),
        "candidate_error_rate": reasons.total() / len(candidates) if candidates else None,
        "published_error_rate": published_errors / len(released) if released else None,
    }
