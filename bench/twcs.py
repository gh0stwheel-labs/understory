"""Authorized TWCS CSV only. Missing or inconsistent edges invalidate the pair."""

from __future__ import annotations

import csv
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from itertools import groupby
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from .common import PLAN, SEED, Row, Sample, digest, fingerprint, msg
from .sources import mix

FIELDS = (
    "tweet_id",
    "author_id",
    "inbound",
    "created_at",
    "text",
    "in_response_to_tweet_id",
    "response_tweet_id",
)
ADDRESS = re.compile(r"@\w+|https?://\S+")
CODE = re.compile(r"\b[A-Za-z]{2,12}-\d+\b")
DM = re.compile(r"\b(?:dms?|direct messages?|private messages?)\b", re.I)


@dataclass
class Thread:
    customer: str
    brand: str
    key: str
    rows: list[Row]

    @property
    def group(self) -> set[str]:
        return {"twcs:" + self.key, "customer:" + self.customer, "text:" + fingerprint(self.rows)}


def _scan(path: Path, db: sqlite3.Connection, stats: Counter) -> None:
    db.executescript("""
        CREATE TABLE tweets (tid TEXT PRIMARY KEY, author TEXT, role TEXT, at TEXT,
            body TEXT, parent TEXT, replies TEXT, invalid INTEGER DEFAULT 0);
        CREATE TABLE links (p TEXT, c TEXT, flags INTEGER, PRIMARY KEY(p,c));
    """)
    with path.open(newline="", encoding="utf-8-sig") as fp:
        reader = csv.DictReader(fp)
        if not set(FIELDS).issubset(reader.fieldnames or []):
            raise ValueError("twcs_columns")
        for item in reader:
            stats["rows"] += 1
            tid, who, inbound, created, body, parent, children = (item.get(k) or "" for k in FIELDS)
            try:
                when = parsedate_to_datetime(created)
                if not when or not when.tzinfo:
                    raise ValueError
                role = {"true": "customer", "false": "agent"}[inbound.casefold()]
                if not all((tid, who, body.strip())):
                    raise ValueError
            except (ValueError, KeyError, TypeError, OverflowError):
                stats["malformed"] += 1
                if tid:
                    db.execute("UPDATE tweets SET invalid=1 WHERE tid=?", (tid,))
                continue
            values = (tid, who, role, when.astimezone(UTC).isoformat(), body, parent, children)
            try:
                db.execute("INSERT INTO tweets VALUES(?,?,?,?,?,?,?,0)", values)
            except sqlite3.IntegrityError:
                if db.execute("SELECT * FROM tweets WHERE tid=?", (tid,)).fetchone()[:7] == values:
                    stats["duplicates"] += 1
                    continue
                stats["conflicts"] += 1
                db.execute("UPDATE tweets SET invalid=1 WHERE tid=?", (tid,))
            edges = [(tid, x.strip(), 1) for x in children.split(",") if x.strip()]
            if parent:
                edges.append((parent, tid, 2))
            db.executemany(
                """INSERT INTO links VALUES (?,?,?)
                ON CONFLICT(p,c) DO UPDATE SET flags=flags|excluded.flags""",
                edges,
            )
    db.commit()


def _threads(path: Path, db: sqlite3.Connection, stats: Counter) -> list[Thread]:
    _scan(path, db, stats)
    # Retain only numeric connectivity in memory. Text stays in a private temporary file.
    ids = {tid: i for i, (tid,) in enumerate(db.execute("SELECT tid FROM tweets ORDER BY tid"))}
    forest = list(range(len(ids)))

    def root(node: int) -> int:
        while forest[node] != node:
            forest[node] = forest[forest[node]]
            node = forest[node]
        return node

    bad = set()
    for a, b, flags in db.execute("SELECT * FROM links"):
        i, j = ids.get(a), ids.get(b)
        if i is None or j is None:
            stats["missing_target"] += 1
            bad.update(x for x in (i, j) if x is not None)
            continue
        if flags != 3:
            stats["one_sided"] += 1
            bad.add(i)
        if i == j:
            stats["self_link"] += 1
            bad.add(i)
        left, right = root(i), root(j)
        forest[max(left, right)] = min(left, right)
    broken = {root(i) for i in bad}
    db.execute("ALTER TABLE tweets ADD COLUMN component INTEGER")
    db.executemany(
        "UPDATE tweets SET component=? WHERE tid=?", ((root(i), tid) for tid, i in ids.items())
    )
    ids.clear()
    forest.clear()
    query = (
        "SELECT component,author,role,body,tid,at,invalid,parent FROM tweets ORDER BY component,at,tid"
    )
    excluded = set()
    results = []
    for comp, group in groupby(db.execute(query), key=lambda x: x[0]):
        rows = list(group)
        customers = {r[1] for r in rows if r[2] == "customer"}
        brands = {r[1] for r in rows if r[2] == "agent"}
        pairs = {(c, b) for c in customers for b in brands}
        if len(pairs) != 1:
            stats["ambiguous" if pairs else "one_role"] += 1
            excluded.update(pairs)
            continue
        times = {r[4]: r[5] for r in rows}
        if (
            comp in broken
            or any(r[6] or (r[7] and times.get(r[7], "") > r[5]) for r in rows)
            or sum(not r[7] for r in rows) != 1
        ):
            stats["broken"] += 1
            excluded.update(pairs)
            continue
        c, b = next(iter(pairs))
        messages = []
        for m, row in enumerate(rows, 1):
            if DM.search(row[3]):
                stats["dm_mentions"] += 1
            body = ADDRESS.sub(" ", row[3]).strip()
            messages.append(msg(m, row[2], body, row[5]))
        if any(not r["text"] for r in messages):
            stats["empty_after_mask"] += 1
            excluded.update(pairs)
            continue
        results.append(Thread(c, b, digest(sorted(times)), messages))
    stats["excluded_pairs"] = len(excluded)
    return [t for t in results if (t.customer, t.brand) not in excluded]


def _natural(threads: list[Thread], source: str) -> Sample:
    order = sorted(
        ((row["timestamp"], j, row) for j, t in enumerate(threads) for row in t.rows),
        key=lambda x: x[0],
    )
    groups: list[list[int]] = [[] for _ in threads]
    messages = []
    for m, (_, i, row) in enumerate(order, 1):
        groups[i].append(m)
        messages.append(msg(m, row["role"], row["text"], row["timestamp"]))
    return Sample(
        "test",
        source,
        digest([t.key for t in threads]),
        "und",
        messages,
        groups,
        as_of=messages[-1]["timestamp"],
        groups=set.union(*(t.group for t in threads)),
    )


def _same_question(t: Thread) -> tuple[str, str] | None:
    question = next(r["text"] for r in t.rows if r["role"] == "customer")
    matches = CODE.findall(question)
    if len(matches) == 1:
        return CODE.sub("[ORDER]", question).casefold(), matches[0].casefold()
    return None


def _mixtures(pool: list[Thread]) -> list[Sample]:
    targets = PLAN["mixed_support_test"]
    used: set[str] = set()
    result = []
    for layout in ("similar_goals", "interleaved", "return", "sequential"):
        count = 0
        pending: dict[tuple[str, str], Thread] = {}
        for t in pool:
            if t.key in used or count == targets[layout]:
                continue
            criterion = _same_question(t) if layout == "similar_goals" else ("", "")
            if criterion is None:
                continue
            key = t.brand, criterion[0]
            if key not in pending:
                pending[key] = t
                continue
            prev = pending[key]
            if prev.customer == t.customer or (
                layout == "similar_goals" and criterion == _same_question(prev)
            ):
                continue
            pending.pop(key)
            rows, cases = mix([prev.rows, t.rows], layout)
            blind = count % 2 == 0
            if blind:
                for row in rows:
                    row["text"] = CODE.sub("[ID]", row["text"])
            sample = Sample(
                "test",
                "mixed_support",
                digest([prev.key, t.key]),
                "und",
                rows,
                cases,
                groups=prev.group | t.group,
                annotations=dict(layout=layout, blind=blind),
            )
            result.append(sample)
            used.update([prev.key, t.key])
            count += 1
    return result


def twcs(path: Path) -> tuple[list[Sample], Row]:
    stats: Counter = Counter()
    with TemporaryDirectory() as directory:
        db = sqlite3.connect(str(Path(directory) / "twcs.db"))
        try:
            threads = _threads(path, db, stats)
        finally:
            db.close()
    # Keep all components of a client and all equivalent conversations on a single side.
    rng = Random(SEED)
    clients = sorted({t.customer for t in threads})
    rng.shuffle(clients)
    support = set(clients[::2])
    pairs: dict[tuple[str, str], list[Thread]] = defaultdict(list)
    reserve = []
    for thread in threads:
        if thread.customer in support:
            pairs[thread.customer, thread.brand].append(thread)
        elif not any(DM.search(r["text"]) for r in thread.rows):
            reserve.append(thread)
    support_keys = set().union(*(t.group for pool in pairs.values() for t in pool))
    reserve = [t for t in reserve if not t.group & support_keys]
    keys = sorted(pairs)
    rng.shuffle(keys)
    stats["population"] = len(keys)
    k = PLAN["profiles"]["full"]["support_random"]
    challenge = [
        pair
        for pair in keys[k:]
        if any(
            kw in row["text"].casefold()
            for t in pairs[pair]
            for row in t.rows
            for kw in PLAN["support_challenge_keywords"]
        )
    ]
    chosen = [_natural(pairs[pair], "support_random") for pair in keys[:k]]
    limit = PLAN["profiles"]["full"]["support_challenge"]
    chosen.extend(_natural(pairs[pair], "support_challenge") for pair in challenge[:limit])
    rng.shuffle(reserve)
    groups = set().union(*(x.groups for x in chosen))
    mixtures = [s for s in _mixtures(reserve) if not s.groups & groups]
    all_stamps = [row["timestamp"] for s in chosen for row in s.messages]
    summary = dict(stats)
    if all_stamps:
        summary.update(first=min(all_stamps), last=max(all_stamps))
    return chosen + mixtures, summary
