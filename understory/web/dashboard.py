"""Presentation of validated cases. Route identity never depends on translated text."""

from collections import defaultdict
from datetime import UTC, timedelta
from decimal import Decimal

from understory.mining.core import Case, key_of, read_cases
from understory.mining.graph import _sequence

from .i18n import LANG, label, message, phrase, t, term
from .presentation import date_time, select

type Identity = tuple[tuple[str, str, str | None], ...]


def _activity(key: Identity) -> dict:
    return {"role": key[0][0], "name": " + ".join(phrase(act, obj) for _, act, obj in key)}


def _elapsed(case: Case) -> int | None:
    times = case.history.times
    if not times or len(case.positions) < 2:
        return None
    delta = times[case.positions[-1]] - times[case.positions[0]]
    return delta // timedelta(microseconds=1)


def _duration(values: list[int]) -> str | None:
    """Median elapsed time, including half-microseconds for even groups."""
    if not values:
        return None
    values = sorted(values)
    mid = len(values) // 2
    total = values[mid] + values[(len(values) - 1) // 2]
    minutes, rest = divmod(total, 120_000_000)
    seconds = Decimal(rest) / 2_000_000
    rest_text = f"{seconds:f} " + t("с", "s")
    if not minutes:
        return rest_text
    return f"{minutes} " + t("мин", "min") + (" " + rest_text if seconds else "")


def _findings(cards: list[dict], ids: dict[str, int], messages: dict) -> list[dict]:
    findings = []
    for card in cards:
        hits = defaultdict(set)
        markers = defaultdict(set)
        for ref in card["evidence_refs"]:
            hits[ids[key_of(ref)]].add(ref["m"])
        for episode in card["episodes"]:
            # Mark the repeated request, resubmission, late update or outstanding promise.
            markers[ids[key_of(episode)]].add(episode["positions"][-1])
        details = []
        summary = message(card["summary"])
        if card["signal"] == "commitment":
            ep = card["episodes"][0]
            due = date_time(ep["due"])
            details.append(t("Обещанный срок", "Promised by") + " · " + due)
            if LANG.get() == "en":
                if ep["state"] == "late":
                    summary = f"Reply arrived {ep['late_minutes']} min after the deadline."
                elif ep["state"] == "pending":
                    summary = "The agent promised an update. No reply on this topic yet."
                else:
                    summary = f"No update in this chat {ep['overdue_minutes']} min after the deadline."
            if ep["update"]:
                update = ep["evidence"][-1]
                stamp = messages[update["conversation_id"]][ep["update"] - 1]["timestamp"]
                details.append(t("Ответ по теме", "Relevant reply") + " · " + date_time(stamp))
            else:
                details.append(t("Конец наблюдения", "Observed until") + " · " + date_time(ep["as_of"]))
        findings.append(
            {
                "title": message(card["title"]),
                "summary": summary,
                "badge": label(card["state"]),
                "state": card["state"],
                "process": term(card["scope"]["process"]),
                "action": message(card["proposed_change"]),
                "metric": message(card["success_metric"]),
                "caveat": message(card["caveat"]),
                "details": details,
                "cases": list(hits),
                "eligible": [ids[k] for k in card["eligible_ids"]],
                "hits": {i: sorted(ms) for i, ms in hits.items()},
                "markers": {i: sorted(ms) for i, ms in markers.items()},
            }
        )
    return findings


class ProcessIndex:
    """Index observed steps by exact keys. A None scope projects all cases onto role + act."""

    def __init__(self, result: dict, *, general: bool = False):
        self.histories, self.cases = read_cases(result["chats"])
        self.groups = defaultdict(list)
        self.routes = defaultdict(lambda: defaultdict(list))
        self.skipped = defaultdict(list)
        self.activities = []
        self.rows = []
        self.observed = defaultdict(lambda: defaultdict(set))
        keys: dict[Identity, int] = {}

        def register(identity: Identity) -> int:
            if identity not in keys:
                keys[identity] = len(self.activities)
                self.activities.append(_activity(identity))
            return keys[identity]

        chat_index = {h.id: i for i, h in enumerate(self.histories)}
        local = defaultdict(int)
        for i, case in enumerate(self.cases):
            chat = chat_index[case.history.id]
            index = local[chat]
            local[chat] += 1
            raw = result["chats"][chat]["cases"][index]
            self.groups[case.process].append(i)
            sequence = _sequence(case)
            steps = []
            for step in sequence:
                if step is None:
                    continue
                actions = {(e["actor"], e["act"], e["object"]) for e in step.refs}
                identity = tuple(sorted(actions))
                for action in identity:
                    self.observed[case.process][action].add(i)
                steps.append(
                    {
                        "m": step.m,
                        "key": register(identity),
                        "spans": [[e["start"], e["end"]] for e in step.refs],
                    }
                )
                if general:
                    steps[-1]["kind"] = register(tuple(sorted({(r, a, None) for r, a, _ in identity})))
            for scope in [case.process, None] if general else [case.process]:
                if not steps or None in sequence:
                    self.skipped[scope].append(i)
                else:
                    field = "kind" if scope is None else "key"
                    self.routes[scope][tuple(step[field] for step in steps)].append(i)
            self.rows.append(
                {
                    "chat": chat,
                    "index": index,
                    "goal": raw["goal"].replace("_", " "),
                    "process": term(case.process),
                    "status": label(case.status),
                    "positions": case.positions,
                    "steps": steps,
                }
            )
        self.processes = sorted(self.groups, key=lambda p: -len(self.groups[p]))

    def variants(self, process: str | None) -> list[dict]:
        variants = []
        for path, members in sorted(self.routes[process].items(), key=lambda pair: -len(pair[1])):
            times = [v for i in members if (v := _elapsed(self.cases[i])) is not None]
            variants.append(dict(path=path, cases=members, timed=len(times), median=_duration(times)))
        return variants

    def focus(self, process: str, index: int) -> dict:
        """A link from the ontology selects just the matching fragments, even within a multi-act turn."""
        key = list(self.observed[process])[index]
        highlights = {}
        for i in sorted(self.observed[process][key]):
            spans = defaultdict(list)
            for e in self.cases[i].events:
                if (e["actor"], e["act"], e["object"]) == key:
                    spans[e["m"]].append([e["start"], e["end"]])
            highlights[i] = dict(spans)
        return dict(name=phrase(*key[1:]), role=label(key[0]), highlights=highlights)


def ontology(reports: dict[str, dict]) -> list[dict]:
    """Process → observed actor/act/object → datasets with source-local evidence."""
    entries = {}
    for base, result in reports.items():
        index = ProcessIndex(result)
        for idx, key in enumerate(index.processes):
            entry = entries.setdefault(
                key, dict(name=term(key), key=key, sources=[], actions={}, size=0)
            )
            size = len(index.groups[key])
            entry["size"] += size
            href = f"{base}?process={idx}"
            entry["sources"].append(
                dict(base=base, href=href, size=size, routes=len(index.routes[key]))
            )
            for n, (identity, members) in enumerate(index.observed[key].items()):
                role, act, obj = identity
                action = entry["actions"].setdefault(
                    identity,
                    dict(
                        role=label(role),
                        name=phrase(act, obj),
                        act=act,
                        obj=obj,
                        actor=role,
                        sources=[],
                        size=0,
                    ),
                )
                action["sources"].append(
                    dict(base=base, href=f"{href}&activity={n}", size=len(members))
                )
                action["size"] += len(members)
    for entry in entries.values():
        entry["actions"] = sorted(entry["actions"].values(), key=lambda a: -a["size"])
    return sorted(entries.values(), key=lambda p: -p["size"])


def dashboard(result: dict, query: dict) -> dict:
    general = query.get("view") == "actions"
    index = ProcessIndex(result, general=general)
    histories, cases = index.histories, index.cases
    lookup = {case.key: i for i, case in enumerate(cases)}
    processes = index.processes
    catalog = [
        dict(name=term(p), size=len(index.groups[p]), count=len(index.routes[p])) for p in processes
    ]
    dated = [h for h in histories if h.times]
    period = ""
    if dated:
        dates = [dt for h in dated for dt in h.times.values()]
        zones = {dt.utcoffset() for dt in dates}
        if len(zones) > 1:
            dates = [dt.astimezone(UTC) for dt in dates]
        period = " – ".join(dict.fromkeys(dt.strftime("%d.%m.%Y") for dt in (min(dates), max(dates))))
        if len(zones) > 1:
            period += " UTC"
    data = dict(
        catalog=catalog,
        general=general,
        period=period,
        undated=len(histories) - len(dated),
        route_count=len(index.routes[None]) if general else sum(item["count"] for item in catalog),
    )
    if not processes:
        return data
    selected = select(query, "process", len(processes))
    process = None if general else processes[selected]
    variants = index.variants(process)
    if general and query.get("part") == "report":
        # The general index already has both projections. Share its activity table.
        data["maps"] = [
            dict(
                name=term(p),
                members=index.groups[p],
                routes=index.variants(p),
                skipped=index.skipped[p],
            )
            for p in processes
        ]
    cards = [c for c in result["mining"]["cards"] if general or c["scope"]["process"] == process]
    scope = (
        catalog[selected]
        if not general
        else dict(name=t("Все процессы", "All processes"), size=len(cases), count=len(variants))
    )
    focus = select(query, "activity", len(index.observed[process]), -1)
    data.update(
        selected=selected,
        process=scope,
        board=dict(
            cases=index.rows,
            activities=index.activities,
            general=general,
            focus=index.focus(process, focus) if focus >= 0 else None,
            members=list(range(len(cases))) if general else index.groups[process],
            routes=variants,
            skipped=index.skipped[process],
            findings=_findings(cards, lookup, {c["id"]: c["messages"] for c in result["chats"]}),
        ),
    )
    return data
