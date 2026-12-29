"""Local record contract and deterministic serialization for every corpus."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any
from unicodedata import normalize

ROOT = Path(".local/bench")
PLAN = json.loads(Path("bench/plan.json").read_text())
SEED = PLAN["seed"]
Row = dict[str, Any]
LABELS = {
    "synthetic": "synthetic_truth",
    "long": "synthetic_truth",
    "irc": "human_thread",
    "support_random": "reply_proxy",
    "support_challenge": "reply_proxy",
    "mixed_support": "mix_origin",
    "sgd": "mix_origin",
    "silver": "teacher_consensus",
}


def encode(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj: Any) -> str:
    return sha256(encode(obj).encode()).hexdigest()


def checksum(path: Path) -> str:
    with path.open("rb") as fp:
        return file_digest(fp, "sha256").hexdigest()


def save(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(contents, encoding="utf-8")
    temp.replace(path)


def write_lines(path: Path, rows: Iterable[Row]) -> None:
    save(path, "".join(encode(row) + "\n" for row in rows))


def read_lines(path: Path) -> list[Row]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as fp:
        return [json.loads(line) for line in fp if line.strip()]


def msg(m: int, role: str, text: str, timestamp: str | None = None, reply: int | None = None) -> Row:
    return dict(m=m, message_id=f"m{m}", role=role, timestamp=timestamp, text=text, reply_to=reply)


def fingerprint(messages: list[Row]) -> str:
    # Equality after a frozen normalization, never label by lexical resemblance.
    def canonical(text: str) -> str:
        text = normalize("NFKC", text).casefold()
        text = re.sub(r"https?://\S+|@\w+|\d+", " ", text)
        return " ".join(re.findall(r"\w+", text))

    return digest([(m["role"], canonical(m["text"])) for m in messages])


@dataclass
class Sample:
    split: str
    source: str
    identity: str
    language: str
    messages: list[Row]
    cases: list[list[int]]
    as_of: str | None = None
    groups: set[str] = field(default_factory=set)
    annotations: Row = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source not in LABELS or self.split not in ("dev", "test"):
            raise ValueError("unexpected_source_or_split")
        if [m["m"] for m in self.messages] != list(range(1, len(self.messages) + 1)):
            raise ValueError("nonlocal_message_indices")
        if not self.cases or any(
            not c or c != sorted(set(c)) or c[0] < 1 or c[-1] > len(self.messages) for c in self.cases
        ):
            raise ValueError("invalid_reference_cases")
        self.groups.add("text:" + fingerprint(self.messages))

    @property
    def sample_id(self) -> str:
        return digest((SEED, self.source, self.split, self.identity))[:24]

    @property
    def input(self) -> Row:
        return dict(sample_id=self.sample_id, messages=self.messages, as_of=self.as_of)

    @property
    def reference(self) -> Row:
        return dict(
            sample_id=self.sample_id,
            slice=self.source,
            label=LABELS[self.source],
            language=self.language,
            split=self.split,
            cases=self.cases,
            groups=sorted(map(digest, self.groups)),
            **self.annotations,
        )


def assert_disjoint(samples: Iterable[Sample]) -> None:
    seen: dict[str, tuple[str, str]] = {}
    ids: set[str] = set()
    for sample in samples:
        if sample.sample_id in ids:
            raise ValueError("reused_sample")
        ids.add(sample.sample_id)
        pool = "mixed" if sample.source == "mixed_support" else "natural"
        for group in sample.groups:
            assignment = (sample.split, pool)
            if seen.setdefault(group, assignment) != assignment:
                raise ValueError("split_overlap")
