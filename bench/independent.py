"""Optional, offline, explicitly authorized teacher consensus and blind card review."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from understory.importer import aware, mask_chat
from understory.mining import mine
from understory.mining.deadlines import literal_deadline, minutes_between
from understory.model import MODEL, MODEL_SHA

from .common import ROOT, Row, digest, encode, read_lines, save, write_lines
from .runner import cache_key, load_set

SIGNALS = ("commitment", "repeat", "rework")
SUPPORT = {"support_random", "support_challenge"}
AXES = ("groundedness", "correctness", "actionability", "relevance", "no_overclaiming", "measurability")
OBJECTS = {
    key: obj for obj, keys in json.loads(Path("bench/objects.json").read_text()).items() for key in keys
}
TEACHER = (
    Path("bench/teacher.txt").read_text()
    + """
CHAT is an array of [position, timestamp or null, speaker, reply or null, text].
A case is an independently resolvable goal. Keep clarifications, retries and handoffs for
one goal together. A new order is a distinct case. Never split by timing alone. Follow
explicit object IDs, reply links and returns to prior goals. A message can belong to
several cases with different actions. Use only the relevant verbatim fragment each time.
Use generic English snake_case object types. Report order_id for a transaction number,
status for an update, receipt for a payment receipt. Do not include order instances in keys.
A valid commitment needs an explicit agent promise, object and literal time phrase.
Support сегодня до HH:MM, до HH:MM сегодня, через N минут, today by HH:MM, by HH:MM today,
in N minutes and within N minutes or hours. Retain the promise's source timezone.
An update exactly at due time counts as on_time. A cutoff exactly at due time without
an update counts as pending. Checking, acknowledgments, customer reminders, handoffs
and unrelated updates do not settle promises. Exclude cancellations and operations
reported resolved by customers without an agent update. Abstain for vague or revised
promises, unknown instances, unreliable time or conflicting evidence.
A repeat requires an earlier valid customer provision and later agent request for the
same object and instance within that case. Use the latest valid provision. A rework
cycle requires a customer submission, an explicit defect identified by an agent, an
agent request and a new customer submission. Rejection and request can share a position.
Do not also count a defect correction as a repeat. No benefit or policy may be inferred.
"""
)
JUDGE = (
    Path("bench/judge.txt").read_text()
    + """
For every non-null score cite at least one EVIDENCE or COUNTEREXAMPLE reference ID.
Never include a name, identifier, quote or personal data in the reason.
"""
)
LOOPBACK = re.compile(r"http://(?:127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/v1/chat/completions")


def require(condition: object) -> None:
    if not condition:
        raise ValueError("invalid_evaluation_record")


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Evaluator(Strict):
    model_id: str = Field(min_length=1)
    family: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    revision: str = Field(min_length=1)
    weights_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    allowed_slices: list[str] = Field(min_length=1)
    endpoint: str
    source: Literal["import", "loopback"]
    approved: bool

    @property
    def identity(self) -> Row:
        return self.model_dump(include={"model_id", "family", "revision", "weights_sha256"})


class Config(Strict):
    teachers: list[Evaluator] = Field(default_factory=list)
    judge: Evaluator | None = None

    def check(self) -> None:
        models = [*self.teachers, *([self.judge] if self.judge else [])]
        require(len(self.teachers) <= 2)
        for model in models:
            target = LOOPBACK.fullmatch(model.endpoint)
            require(model.approved and target and int(target[1]) <= 65535)
            require(model.model_id.strip() and model.revision.strip())
            require(model.weights_sha256 != MODEL_SHA)
            require(
                model.model_id.strip().casefold()
                not in {
                    MODEL.casefold(),
                    "qwen/qwen3-4b-instruct-2507",
                    "qwen3-4b-instruct-2507",
                    "unsloth/qwen3-4b-instruct-2507-gguf",
                }
            )
            require(model.family != "qwen")
            allowed = SUPPORT | {"synthetic", "long"} if model is self.judge else SUPPORT
            require(set(model.allowed_slices) <= allowed)
        for attr in ("model_id", "family", "weights_sha256"):
            require(len({getattr(m, attr).strip().casefold() for m in models}) == len(models))


class Evidence(Strict):
    m: int = Field(ge=1)
    role: Literal["customer", "agent"]
    quote: str = Field(min_length=1, max_length=300)


class Episode(Strict):
    state: Literal["on_time", "late", "pending", "unobserved", "repeated", "corrected"]
    object_type: str = Field(pattern=r"^[a-z]+(?:_[a-z]+)*$", max_length=64)
    evidence: list[Evidence] = Field(min_length=1, max_length=4)
    due_text: str | None
    due_utc: str | None


class Verdict(Strict):
    verdict: Literal["present", "absent", "unknown"]
    episodes: list[Episode]


class Group(Strict):
    messages: list[int] = Field(min_length=1)
    # Validate each signal independently. One damaged answer must not affect the others.
    signals: dict[str, Row]


class Annotation(Strict):
    cases: list[Group]
    neutral: list[int]
    ambiguous: list[int]


class Rating(Strict):
    score: int | None = Field(ge=0, le=2)
    refs: list[str]
    reason: str = Field(min_length=1, max_length=600)


def teacher_payload(item: Row) -> Row:
    """Allowlist positions, roles, timestamps and masked text. Hide all support links."""
    conversation = item["messages"]
    cutoff = aware(item["as_of"])
    if item["as_of"] is not None:
        require(cutoff)
    elif conversation and all(aware(m["timestamp"]) for m in conversation):
        cutoff = aware(conversation[-1]["timestamp"])
    visible = []
    last = None
    for expected, message in enumerate(conversation, 1):
        require(message["m"] == expected and message["role"] in {"customer", "agent"})
        stamp = aware(message["timestamp"])
        if cutoff:
            require(stamp and (last is None or last <= stamp))
            last = stamp
            if stamp > cutoff:
                continue
        visible.append(message if cutoff else message | {"timestamp": None})
    require(visible)
    return {
        "CHAT": [[m["m"], m["timestamp"], m["role"], None, m["text"]] for m in mask_chat(visible)],
        "AS_OF": cutoff.isoformat() if cutoff else None,
    }


def _groups(answer: Row, size: int) -> Annotation:
    doc = Annotation.model_validate(answer)
    claimed = set()
    for group in doc.cases:
        require(group.messages == sorted(set(group.messages)) and set(group.signals) == set(SIGNALS))
        claimed.update(group.messages)
    extra = doc.neutral + doc.ambiguous
    require(len(extra) == len(set(extra)) and not claimed.intersection(extra))
    require(claimed.union(extra) == set(range(1, size + 1)))
    doc.cases.sort(key=lambda group: group.messages)
    return doc


class Unclear(ValueError):
    """Explicit abstention or non-unique source fragment."""


def _episode(ep: Episode, owner: str, group: Group, signal: str, payload: Row) -> Row:
    positions = [ref.m for ref in ep.evidence]
    roles = [ref.role for ref in ep.evidence]
    refs = []
    for ref in ep.evidence:
        require(ref.m in group.messages)
        _, _, role, _, text = payload["CHAT"][ref.m - 1]
        require(ref.role == role and ref.quote.strip() and ref.quote in text)
        start = text.index(ref.quote)
        if text.find(ref.quote, start + 1) >= 0:
            raise Unclear
        refs.append({"m": ref.m, "actor": role, "start": start, "end": start + len(ref.quote)})
    if ep.object_type == "unknown":
        raise Unclear
    result = dict(
        case_id=owner,
        signal=signal,
        state=ep.state,
        positions=positions,
        evidence=refs,
        object=OBJECTS.get(ep.object_type, ep.object_type),
        urgent=ep.state == "unobserved",
        due_utc=None,
        late_minutes=None,
    )
    if signal == "commitment":
        answered = ep.state in {"on_time", "late"}
        require(ep.state in {"on_time", "late", "pending", "unobserved"})
        require(roles == (["agent", "agent"] if answered else ["agent"]))
        require(not answered or positions[0] < positions[1])
        require(ep.due_text and ep.due_utc)
        promise = payload["CHAT"][positions[0] - 1]
        due = literal_deadline(promise[4], ep.due_text, aware(promise[1]))
        supplied = aware(ep.due_utc)
        require(due and supplied and due == supplied and supplied.utcoffset() == timedelta(0))
        observed = aware(payload["CHAT"][positions[1] - 1][1] if answered else payload["AS_OF"])
        require(observed)
        state = (
            ("late" if answered else "unobserved")
            if observed > due
            else ("on_time" if answered else "pending")
        )
        require(state == ep.state)
        result.update(due_utc=due.astimezone(UTC).isoformat())
        if state == "late":
            result.update(late_minutes=minutes_between(observed, due))
    else:
        require(ep.due_text is None and ep.due_utc is None)
        if signal == "repeat":
            require(ep.state == "repeated" and roles == ["customer", "agent"])
            require(positions[0] < positions[1])
        else:
            require(ep.state == "corrected" and roles == ["customer", "agent", "agent", "customer"])
            require(positions[0] < positions[1] <= positions[2] < positions[3])
    return result


def _signal(group: Group, owner: str, name: str, payload: Row) -> tuple[str, list[Row]]:
    try:
        answer = Verdict.model_validate(group.signals[name])
        require((answer.verdict == "present") == bool(answer.episodes))
        rows = [_episode(ep, owner, group, name, payload) for ep in answer.episodes]
        require(len(set(map(encode, rows))) == len(rows))
        return answer.verdict, sorted(rows, key=encode)
    except Unclear:
        return "unknown", []
    except ValueError:
        return "invalid", []


@dataclass
class Counts:
    states: Counter[str] = field(default_factory=Counter)
    accepted: list[int] = field(default_factory=list)
    excluded: list[int] = field(default_factory=list)

    def record(self, state: str, length: int, positive: bool | None = None) -> None:
        self.states[state] += 1
        (self.accepted if state == "agreed" else self.excluded).append(length)
        if state == "agreed" and positive is not None:
            self.states["positive" if positive else "negative"] += 1

    def summary(self) -> Row:
        valid = sum(self.states[s] for s in ("agreed", "conflict", "abstain"))
        total = len(self.accepted) + len(self.excluded)
        statuses = ("agreed", "conflict", "abstain", "invalid", "missing", "positive", "negative")
        return {
            **{k: self.states[k] for k in statuses},
            "total": total,
            "coverage": len(self.accepted) / total if total else None,
            "agreement_rate": len(self.accepted) / valid if valid else None,
            "accepted_lengths": sorted(self.accepted),
            "excluded_lengths": sorted(self.excluded),
        }


@dataclass
class Consensus:
    partition: Counts = field(default_factory=Counts)
    signals: dict[str, Counts] = field(default_factory=lambda: {name: Counts() for name in SIGNALS})

    def compare(self, item: Row, payload: Row, first: Row | None, second: Row | None) -> Row | None:
        length = len(payload["CHAT"])
        if first is None or second is None:
            self.partition.record("missing", length)
            return None
        try:
            a, b = _groups(first, length), _groups(second, length)
        except ValueError:
            self.partition.record("invalid", length)
            return None
        if a.ambiguous or b.ambiguous:
            self.partition.record("abstain", length)
            return None
        groups = [group.messages for group in a.cases]
        if groups != [group.messages for group in b.cases]:
            self.partition.record("conflict", length)
            return None
        self.partition.record("agreed", length)
        multiplicity = Counter(map(tuple, groups))
        accepted, episodes = [], []
        for index, (left, right) in enumerate(zip(a.cases, b.cases, strict=True)):
            owner = str(index)
            for name, counts in self.signals.items():
                if multiplicity[tuple(left.messages)] > 1:
                    counts.record("abstain", length)
                    continue
                x, y = _signal(left, owner, name, payload), _signal(right, owner, name, payload)
                pair = {x[0], y[0]}
                if "invalid" in pair:
                    counts.record("invalid", length)
                elif "unknown" in pair:
                    counts.record("abstain", length)
                elif x != y:
                    counts.record("conflict", length)
                else:
                    counts.record("agreed", length, positive=x[0] == "present")
                    accepted.append({"case_id": owner, "signal": name})
                    episodes.extend(x[1])
        return dict(
            sample_id=item["sample_id"],
            input_hash=digest(item),
            cases=groups,
            accepted=accepted,
            unknown_positions=sorted(a.neutral) + list(range(length + 1, len(item["messages"]) + 1)),
            episodes=episodes,
        )

    def summary(self) -> Row:
        return {
            "partition": self.partition.summary(),
            **{k: v.summary() for k, v in self.signals.items()},
        }


def judge_payload(card: Row, messages: list[Row]) -> Row:
    """Build blind, local references. The judge receives no grouping labels or run ID."""
    evidence = []
    comparison = []
    for key, rows in (("evidence_refs", evidence), ("counterexample", comparison)):
        for ref in card[key]:
            source = messages[ref["m"] - 1]
            require(source["role"] == ref["actor"] and ref["quote"] in source["text"])
            rows.append(
                {
                    "id": f"E{len(evidence) + len(comparison) + 1}",
                    "position": ref["m"],
                    "role": ref["actor"],
                    "quote": ref["quote"],
                    "text": source["text"],
                    "timestamp": source["timestamp"],
                }
            )
    return {
        "CARD": {k: card[k] for k in ("title", "summary", "proposed_change", "success_metric")},
        "COUNTS": card["measurement"],
        "EVIDENCE": evidence,
        "COUNTEREXAMPLE": comparison,
        "LIMITS": {
            "caveat": card["caveat"],
            "as_of": card["as_of"],
            "excluded_by_reason": card["excluded_by_reason"],
        },
    }


def ratings(answer: Row, payload: Row) -> dict[str, int | None]:
    require(set(answer) == set(AXES))
    provided = {e["id"] for e in payload["EVIDENCE"] + payload["COUNTEREXAMPLE"]}
    result = {}
    for axis in AXES:
        rating = Rating.model_validate(answer[axis])
        require(rating.reason.strip() and set(rating.refs) <= provided)
        require(rating.score is None or rating.refs)
        result[axis] = rating.score
    return result


def provenance(model: Evaluator, instruction: str, payload: Row) -> Row:
    return {
        "identity": model.identity,
        "input_hash": digest(payload),
        "task_hash": digest(
            {"instruction": instruction, "temperature": 0, "response_format": "json_object"}
        ),
    }


class Answers:
    """One configured model, one local log. Imports must match identity, task and input."""

    def __init__(self, folder: Path, role: str, model: Evaluator, instruction: str):
        self.model = model
        self.instruction = instruction
        self.log = folder / f"{role}.jsonl"
        self.imports: dict[str, Row] = {}
        if model.source == "import":
            for row in read_lines(folder / "imports" / f"{role}.jsonl"):
                require(row["input_hash"] not in self.imports)
                self.imports[row["input_hash"]] = row
        # A bounded local audit trail. Never copy per-call responses to public reports.
        now = datetime.now(UTC)
        old = [row for row in read_lines(self.log) if datetime.fromisoformat(row["expires_at"]) > now]
        write_lines(self.log, old)

    def _request(self, payload: Row, stamp: Row) -> Row | None:
        target = LOOPBACK.fullmatch(self.model.endpoint)
        require(self.model.approved and target and int(target[1]) <= 65535)
        if self.model.source == "import":
            row = self.imports.get(stamp["input_hash"])
            if row is None:
                return None
            require(all(row[k] == v for k, v in stamp.items()))
            require(isinstance(row["answer"], dict))
            return row["answer"]
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=1200) as client:
            response = client.post(
                self.model.endpoint,
                json={
                    "model": self.model.model_id,
                    "messages": [
                        {"role": "system", "content": self.instruction},
                        {"role": "user", "content": encode(payload)},
                    ],
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                },
            )
            body = response.raise_for_status().json()
        require(body["model"] == self.model.model_id and len(body["choices"]) == 1)
        answer = json.loads(body["choices"][0]["message"]["content"])
        require(isinstance(answer, dict))
        return answer

    def get(self, payload: Row) -> Row | None:
        stamp = provenance(self.model, self.instruction, payload)
        started = perf_counter()
        try:
            answer = self._request(payload, stamp)
            state = "received" if answer is not None else "missing"
        except httpx.HTTPError:
            answer, state = None, "missing"
        except (KeyError, TypeError, ValueError, IndexError):
            answer, state = {}, "invalid"
        now = datetime.now(UTC)
        record = stamp | {
            "source": self.model.source,
            "status": state,
            "answer": answer,
            "elapsed_ms": (perf_counter() - started) * 1000,
            "at": now.isoformat(),
            "expires_at": (now + timedelta(days=1)).isoformat(),
        }
        with self.log.open("a", encoding="utf-8") as file:
            file.write(encode(record) + "\n")
        return answer


def _summary(status: str, reason: str, selected: int = 0, processed: int = 0) -> Row:
    return dict(status=status, reason=reason, selected=selected, processed=processed)


def _label(root: Path, config: Config, inputs: list[Row], references: dict[str, Row]) -> Row:
    support = [item for item in inputs if references[item["sample_id"]]["slice"] in SUPPORT]
    if not support:
        return _summary("blocked", "no_support")
    consensus = Consensus()
    pair = [
        Answers(root / "independent", role, model, TEACHER)
        for role, model in zip(("A", "B"), config.teachers, strict=True)
    ]
    silver = []
    for item in support:
        ref = references[item["sample_id"]]
        require(ref["label"] == "reply_proxy" and ref["split"] == "test")
        payload = teacher_payload(item)
        if not all(ref["slice"] in model.allowed_slices for model in config.teachers):
            consensus.partition.record("missing", len(payload["CHAT"]))
            continue
        # Each request depends solely on the same allowlisted history.
        left, right = (teacher.get(payload) for teacher in pair)
        accepted = consensus.compare(item, payload, left, right)
        if accepted is not None:
            silver.append(accepted)
    write_lines(root / "silver.jsonl", silver)
    result = consensus.summary()
    stats = result["partition"]
    processed = len(support) - stats["missing"] - stats["invalid"]
    status = "ok" if processed == len(support) else "partial" if processed else "blocked"
    return (
        _summary(status, "complete" if status == "ok" else "incomplete", len(support), processed)
        | result
    )


def _redacted_copy(text: str, masked: str) -> bool:
    """Accept only exact source text or a sequence of nonempty runs replaced by [PII]."""
    if text == masked:
        return True
    pieces = masked.split("[PII]")
    if len(pieces) < 2 or not text.startswith(pieces[0]) or not text.endswith(pieces[-1]):
        return False
    cursor = len(pieces[0])
    for piece in pieces[1:-1]:
        index = text.find(piece, cursor + 1)
        if index < 0:
            return False
        cursor = index + len(piece)
    return cursor < len(text) - len(pieces[-1])


def _verify_source(item: Row, chat: Row) -> None:
    """A cached output cannot introduce unrelated transcripts into judge inputs."""
    visible = teacher_payload(item)
    require(aware(chat["as_of"]) == aware(visible["AS_OF"]))
    for original, masked in zip(visible["CHAT"], chat["messages"], strict=True):
        require(original[:3] == [masked["m"], masked["timestamp"], masked["role"]])
        require(_redacted_copy(original[4], masked["text"]))


def _judge(
    root: Path,
    model: Evaluator,
    folder: Path,
    inputs: list[Row],
    references: dict[str, Row],
    records: list[Row],
) -> Row:
    if not records:
        return _summary("not_run", "missing_predictions")
    config_hash = json.loads((folder / "run.json").read_text())["config_hash"]
    by_id = {item["sample_id"]: item for item in inputs}
    judge = Answers(root / "independent", "judge", model, JUDGE)
    tallies = {axis: Counter() for axis in AXES}
    selected = processed = 0
    scored = set()
    for record in records:
        if record["mode"] != "product" or record["error"]:
            continue
        key = record["sample_id"]
        ref = references[key]
        if ref["slice"] not in model.allowed_slices:
            continue
        require(key not in scored and ref["split"] == "test")
        require(ref["label"] == ("reply_proxy" if ref["slice"] in SUPPORT else "synthetic_truth"))
        require(record["cache_key"] == cache_key(by_id[key], ref, "product", config_hash))
        scored.add(key)
        report = record["report"]
        chats = report["chats"]
        require(len(chats) == 1)
        _verify_source(by_id[key], chats[0])
        cards = report["mining"]["cards"]
        require(cards == mine(chats)["cards"])
        for card in cards:
            selected += 1
            payload = judge_payload(card, chats[0]["messages"])
            answer = judge.get(payload)
            if answer is None:
                continue
            try:
                scores = ratings(answer, payload)
            except ValueError:
                continue
            processed += 1
            for axis, score in scores.items():
                tallies[axis][score] += 1
    if not selected:
        return _summary("not_run", "no_cards")
    status = "ok" if processed == selected else "partial" if processed else "failed"
    result = _summary(status, "complete" if status == "ok" else "incomplete", selected, processed)
    for axis, tally in tallies.items():
        result[axis] = dict(
            zero=tally[0], one=tally[1], two=tally[2], unknown=tally[None], total=tally.total()
        )
    return result


def _evaluate(root: Path, command: str, profile: str) -> Row:
    config_file = root / "evaluation.json"
    disabled = _summary("blocked" if command == "label" else "not_run", "unconfigured")
    if not config_file.is_file():
        return disabled
    config = Config.model_validate_json(config_file.read_text())
    config.check()
    if (command == "label" and len(config.teachers) != 2) or (
        command == "judge" and config.judge is None
    ):
        return disabled
    folder = root / profile
    if not (folder / "manifest.json").is_file():
        return (
            _summary("blocked", "no_support")
            if command == "label"
            else _summary("not_run", "missing_predictions")
        )
    manifest, inputs, refs = load_set(folder)
    require(manifest["profile"] == profile and len(refs) == len(inputs))
    require(set(refs) == {item["sample_id"] for item in inputs})
    if any(ref["slice"] in SUPPORT for ref in refs.values()):
        require(manifest["sources"]["twcs"]["status"] == "ok")
    binding = {k: manifest[k] for k in ("profile", "input_hash", "reference_hash")}
    if command == "label":
        result = _label(root, config, inputs, refs)
        binding["silver_hash"] = digest(read_lines(root / "silver.jsonl"))
    else:
        assert config.judge
        records = read_lines(folder / "predictions.jsonl")
        binding["prediction_hash"] = digest([digest(row) for row in records])
        result = _judge(root, config.judge, folder, inputs, refs, records)
    return result | {"binding": binding}


def evaluate(command: str, root: Path = ROOT, profile: str | None = None) -> Row:
    require(command in {"label", "judge"} and profile in {None, "quick", "full"})
    if profile is None:
        profile = "full" if (root / "full" / "inputs.jsonl").is_file() else "quick"
    try:
        result = _evaluate(root, command, profile)
    except (ValueError, OSError, KeyError, TypeError, IndexError):
        result = _summary("blocked" if command == "label" else "not_run", "invalid_config")
    save(root / f"{command}.json", encode(result))
    return result


def main() -> None:
    import os

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["label", "judge"])
    parser.add_argument("--profile", choices=["quick", "full"])
    args = parser.parse_args()
    os.umask(0o077)
    print(encode(evaluate(args.command, profile=args.profile)))


if __name__ == "__main__":
    main()
