"""Separate a repeated request from an explicit correction cycle."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import groupby

from .core import PASSIVE, UNKNOWN, Case, Entity, Row, Rows, entity_of, key_of, orders


@dataclass(slots=True)
class Population:
    signal: str
    process: str
    object: str
    kind: str = "process"
    eligible: dict[str, Rows] = field(default_factory=dict)
    episodes: Rows = field(default_factory=list)
    exclusions: dict[str, str] = field(default_factory=dict)

    def include(self, case: Case, source: Row, reaction: Row) -> None:
        self.eligible.setdefault(case.key, [source, reaction])

    def exclude(self, case: Case, reason: str) -> None:
        self.exclusions.setdefault(case.key, reason)

    def measure(self) -> Row:
        eligible = sorted(self.eligible)
        matched = sorted({key_of(episode) for episode in self.episodes})
        reasons = Counter(reason for key, reason in self.exclusions.items() if key not in self.eligible)
        return {
            "signal": self.signal,
            "kind": self.kind,
            "process": self.process,
            "object": self.object,
            "eligible_ids": eligible,
            "matched_ids": matched,
            "episode_count": len(self.episodes),
            "excluded_by_reason": dict(reasons),
            "rate": len(matched) / len(eligible) if eligible else None,
        }


@dataclass(slots=True)
class SupplyLedger:
    populations: dict[tuple[str, str, str], Population] = field(default_factory=dict)
    first_id: Population = field(
        default_factory=lambda: Population("repeat", "transfer_status", "order_id", "first_id")
    )
    status_ids: list[str] = field(default_factory=list)
    unfinished: Rows = field(default_factory=list)
    excluded_requests: Rows = field(default_factory=list)

    def population(self, signal: str, process: str, obj: str) -> Population:
        key = signal, process, obj
        if key not in self.populations:
            self.populations[key] = Population(*key)
        return self.populations[key]

    def classify(self, case: Case) -> None:
        reactions = _reactions(case)
        supplied: dict[Entity, Row] = {}
        defects: dict[Entity, Rows] = {}
        marked: dict[Entity, str] = {}
        for _, turn in groupby(case.events, key=lambda row: row["m"]):
            # A rejection and a request can share a message, in either textual order.
            for event in sorted(turn, key=lambda row: row["act"] == "request"):
                key = entity_of(event)
                obj = event["object"]
                act = event["act"]
                m = event["m"]
                customer = event["actor"] == "customer"
                if UNKNOWN.intersection(key) and act in {"reject", "correct", "cancel", "provide"}:
                    # A correction with ambiguous scope cannot support any affected prior fact.
                    for prior in set(supplied) | set(defects):
                        if obj in UNKNOWN or prior[0] == obj:
                            supplied.pop(prior, None)
                            defects.pop(prior, None)
                if act == "cancel" or (customer and act == "correct"):
                    supplied.pop(key, None)
                    defects.pop(key, None)
                    continue
                if customer and act == "provide":
                    repeat = self.population("repeat", case.process, obj)
                    rework = self.population("rework", case.process, obj)
                    markers = orders(case.history.messages[m])
                    reason = None
                    if UNKNOWN.intersection(key):
                        reason = "unknown_subject"
                    elif obj == "order_id":
                        if len(markers) != 1 or not any(marker in event["quote"] for marker in markers):
                            reason = "unverified_order"
                        elif key in marked and marked[key] not in markers:
                            reason = "conflicting_orders"
                        else:
                            marked[key] = next(iter(markers))
                    if reason:
                        repeat.exclude(case, reason)
                        rework.exclude(case, reason)
                        supplied.pop(key, None)
                        defects.pop(key, None)
                        continue

                    chain = defects.pop(key, [])
                    if len(chain) == 3:
                        rework.episodes.append(case.episode("rework", "corrected", [*chain, event]))
                    supplied[key] = event
                    reaction = reactions[m]
                    if reaction is None:
                        repeat.exclude(case, "no_agent_reaction")
                        rework.exclude(case, "no_agent_reaction")
                    else:
                        rework.include(case, event, reaction)
                        if any(
                            turn["m"] == reaction["m"]
                            and turn["act"] in {"reject", "correct"}
                            and entity_of(turn) == key
                            for turn in case.events
                        ):
                            repeat.exclude(case, "invalid_data")
                        else:
                            repeat.include(case, event, reaction)
                elif not customer and act in {"reject", "correct"}:
                    if provision := supplied.pop(key, None):
                        defects[key] = [provision, event]
                elif not customer and act in {"request", "confirm"}:
                    reason = None
                    if act == "confirm":
                        reason = "verification"
                    elif UNKNOWN.intersection(key):
                        reason = "unknown_subject"
                    elif key in defects:
                        reason = "correction_requested"
                        if len(defects[key]) == 2:
                            defects[key].append(event)
                    elif key not in supplied:
                        reason = "no_prior_provision"
                    elif obj == "order_id" and orders(case.history.messages[m]) - {marked[key]}:
                        reason = "different_order"
                    if reason:
                        self.excluded_requests.append({"reason": reason, "ref": event})
                    else:
                        prior = supplied[key]
                        population = self.population("repeat", case.process, obj)
                        population.episodes.append(case.episode("repeat", "repeated", [prior, event]))
        self.unfinished.extend(
            case.episode("rework", "unfinished", chain) for chain in defects.values() if len(chain) == 3
        )
        if case.process == self.first_id.process:
            self._transfer(case)

    def _transfer(self, case: Case) -> None:
        """Compatibility control: first substantive customer turn and an agent response."""
        by_position: dict[int, Rows] = defaultdict(list)
        for event in case.events:
            by_position[event["m"]].append(event)
        first = next(
            (
                m
                for m in case.positions
                if case.history.messages[m]["role"] == "customer"
                and not (by_position[m] and all(ref["act"] == "acknowledge" for ref in by_position[m]))
            ),
            None,
        )
        if first is None:
            self.first_id.exclude(case, "no_customer_turn")
            return
        agent = next(
            (m for m in case.positions if m > first and case.history.messages[m]["role"] == "agent"),
            None,
        )
        if agent is None:
            self.first_id.exclude(case, "no_agent_reply")
            return
        markers = orders(case.history.messages[first])
        if len(markers) > 1:
            self.first_id.exclude(case, "ambiguous_orders")
            return
        self.status_ids.append(case.key)
        facts = [
            ref
            for ref in by_position[first]
            if ref["act"] == "provide"
            and ref["object"] == "order_id"
            and ref["subject"] not in UNKNOWN
            and markers
            and next(iter(markers)) in ref["quote"]
        ]
        if len({ref["subject"] for ref in facts}) != 1:
            self.first_id.exclude(case, "no_single_first_id")
            return
        proof = facts[0]
        # The leading marker alone cannot assign a generic response to this subject.
        self.first_id.eligible[case.key] = [proof, *by_position[agent][:1]]
        population = self.population("repeat", case.process, "order_id")
        matches = [
            ep
            for ep in population.episodes
            if key_of(ep) == case.key
            and ep["subject"] == proof["subject"]
            and ep["positions"][-1] > first
        ]
        self.first_id.episodes.extend(matches)


def _reactions(case: Case) -> dict[int, Row | None]:
    """Locate the next substantive operator turn after each message."""
    reactions: dict[int, Row | None] = {}
    following = None
    for m, turn in groupby(reversed(case.events), key=lambda event: event["m"]):
        items = list(turn)
        reactions[m] = following
        for event in items:
            if event["actor"] == "agent" and event["act"] not in PASSIVE:
                following = event
    return reactions
