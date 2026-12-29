"""Pinned public inputs. No training data, network inference or labels in CHAT."""

from __future__ import annotations

import json
import re
import subprocess
import tarfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from random import Random

from .common import PLAN, ROOT, SEED, Row, Sample, checksum, fingerprint, msg

SOURCES = {
    "irc": {
        "repository": "jkkummerfeld/irc-disentanglement",
        "revision": "82ed04f9627a45d0d6f2ec3c8683c88eb408a0d5",
        "sha256": "e67819df93527d7fa07121312124910afaf0dd2feab6705b7bf942d1afaeb10f",
        "license": "CC-BY-4.0",
        "filter": "Ubuntu adjudicated ASCII logs, annotated targets only, 50-line windows",
    },
    "sgd": {
        "repository": "google-research-datasets/dstc8-schema-guided-dialogue",
        "revision": "e852981ae34990f4358979625854259302feaa78",
        "sha256": "ff97a9ab52b4cc9f25e1a093c96431512465e8377f9a1f57dc710a10484d2188",
        "license": "CC-BY-SA-4.0",
        "filter": "one service per source dialogue, without replacement",
    },
}


def archive(name: str, download: bool) -> Path | None:
    source = SOURCES[name]
    path = ROOT / f"{name}.tar.gz"
    if not path.exists() and download:
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://codeload.github.com/{source['repository']}/tar.gz/{source['revision']}"
        partial = path.with_suffix(".part")
        result = subprocess.run(
            ["curl", "-fsSL", "--retry", "2", "--max-time", "300", url, "-o", str(partial)], check=False
        )
        if result.returncode == 0 and checksum(partial) == source["sha256"]:
            partial.replace(path)
    if not path.exists():
        return None
    if checksum(path) != source["sha256"]:
        raise ValueError("source_checksum_mismatch")
    return path


def files(path: Path, pattern: str) -> Iterator[tuple[str, bytes]]:
    # Read only allow-listed regular members directly from the archive.
    with tarfile.open(path, "r|gz") as tar:
        for item in tar:
            name = item.name.partition("/")[2]
            if item.isfile() and re.fullmatch(pattern, name):
                data = tar.extractfile(item)
                if data is None:
                    raise ValueError("missing_archive_member")
                yield name, data.read()


def components(edges: Iterable[tuple[int, int]]) -> dict[int, int]:
    parent: dict[int, int] = {}

    def root(i: int) -> int:
        parent.setdefault(i, i)
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in edges:
        i, j = root(a), root(b)
        parent[max(i, j)] = min(i, j)
    return {i: root(i) for i in parent}


def irc_messages(lines: list[str]) -> list[tuple[str, str]]:
    # Derive the alias vocabulary exclusively from visible senders, never from reply edges.
    parsed = []
    aliases: dict[str, str] = {}
    for line in lines:
        utterance = re.fullmatch(r"\[\d\d:\d\d\] <(\S+?)> ?(.*)", line)
        system = re.fullmatch(r"=== (\S+) (.*)", line)
        if utterance:
            nick, body = utterance.groups()
        elif system:
            nick, body = system.groups()
            body = re.sub(r"\[[^\]]*\]", " ", body).strip()
            body = f"[system] {nick} {body}"
        else:
            nick, body = "system", "[system]"
        key = nick.casefold()
        aliases.setdefault(key, f"u{len(aliases) + 1}")
        parsed.append(("system" if not utterance else aliases[key], body or "[empty]"))
    names = sorted(aliases, key=lambda n: (-len(n), n))
    token = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, names)) + r")(?![\w-])", re.I)

    def clean(body: str) -> str:
        body = re.sub(r"https?://\S+|\S+@\S+|\b(?:\d+\.){3}\d+\b", "[redacted]", body)
        return token.sub(lambda match: aliases.get(match[0].casefold(), "[nick]"), body)

    return [(nick, clean(body)) for nick, body in parsed]


def windows(
    lines: list[str], edges: list[tuple[int, int]], split: str, identity: str, width: int = 50
) -> Iterator[Sample]:
    graph = components(edges)
    targets = {max(edge) for edge in edges}
    sizes: dict[int, int] = defaultdict(int)
    for component in graph.values():
        sizes[component] += 1
    parsed = irc_messages(lines)
    for start in range(1000, len(lines) - width + 1, width):
        groups: dict[int, list[int]] = defaultdict(list)
        messages = []
        unknown = []
        for m, i in enumerate(range(start, start + width), 1):
            messages.append(msg(m, *parsed[i]))
            if i in targets:
                groups[graph[i]].append(m)
            else:
                unknown.append(m)
        if groups:
            yield Sample(
                split,
                "irc",
                f"{identity}:{start}",
                "en",
                messages,
                list(groups.values()),
                groups={f"irc:{identity}:{group}" for group in groups},
                annotations=dict(
                    cut_threads=sum(sizes[k] > len(g) for k, g in groups.items()),
                    unknown_positions=unknown,
                ),
            )


def irc(path: Path) -> list[Sample]:
    by_log: dict[str, dict[str, str]] = defaultdict(dict)
    for name, data in files(path, r"data/(dev|test)/[^/]+\.(ascii|annotation)\.txt"):
        identity, kind, _ = name.rsplit(".", 2)
        by_log[identity][kind] = data.decode("ascii")
    result = []
    for identity, items in sorted(by_log.items()):
        split = identity.split("/")[1]
        edges = []
        for line in items["annotation"].splitlines():
            a, b, _ = line.split()
            edges.append((int(a), int(b)))
        result.extend(windows(items["ascii"].splitlines(), edges, split, identity))
    Random(SEED).shuffle(result)
    return result


def mix(threads: list[list[Row]], layout: str) -> tuple[list[Row], list[list[int]]]:
    """Ignore all origin metadata. Only the scorer receives the position map."""
    order = []
    if layout == "sequential":
        order = [i for i, t in enumerate(threads) for _ in t]
    elif layout == "return":
        mid = len(threads[0]) // 2
        order = (
            [0] * mid
            + [i for i, t in enumerate(threads[1:], 1) for _ in t]
            + [0] * (len(threads[0]) - mid)
        )
    elif layout in {"interleaved", "similar_goals"}:
        order = [i for j in range(max(map(len, threads))) for i, t in enumerate(threads) if j < len(t)]
    else:
        raise ValueError("invalid_mix_layout")
    messages = []
    groups: list[list[int]] = [[] for _ in threads]
    for m, i in enumerate(order, 1):
        row = threads[i][len(groups[i])]
        messages.append(msg(m, row["role"], row["text"]))
        groups[i].append(m)
    return messages, groups


def sgd(path: Path) -> list[Sample]:
    speakers = {"USER": "customer", "SYSTEM": "agent"}
    pools: dict[str, list[tuple[str, list[Row]]]] = defaultdict(list)
    used = set()
    for name, data in files(path, r"(dev|test)/dialogues_\d+\.json"):
        split = name.split("/")[0]
        for dialogue in json.loads(data):
            if len(dialogue["services"]) != 1:
                continue
            turns = [
                msg(m, speakers[t["speaker"]], t["utterance"])
                for m, t in enumerate(dialogue["turns"], 1)
            ]
            signature = fingerprint(turns)
            if signature in used:
                continue
            used.add(signature)
            pools[split].append((split + "." + dialogue["dialogue_id"], turns))
    result = []
    for split, limit in PLAN["auxiliary_sgd"].items():
        pool = pools[split]
        Random(SEED).shuffle(pool)
        for i in range(min(len(pool) // 2, limit)):
            pair = pool[i * 2 : i * 2 + 2]
            layout = ("sequential", "interleaved", "return")[i % 3]
            messages, groups = mix([rows for _, rows in pair], layout)
            keys = {f"sgd:{name}" for name, _ in pair} | {f"text:{fingerprint(t)}" for _, t in pair}
            result.append(
                Sample(
                    split,
                    "sgd",
                    ".".join(name for name, _ in pair),
                    "en",
                    messages,
                    groups,
                    groups=keys,
                    annotations=dict(layout=layout),
                )
            )
    return result
