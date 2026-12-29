"""Short-lived operational counters. Messages and model output stay in RAM."""

import hashlib
import json
import secrets
import sqlite3
from pathlib import Path

import psycopg


class Metadata:
    def __init__(self, url: str):
        self.db: sqlite3.Connection | psycopg.Connection
        if url.startswith("sqlite:///"):
            path = url.removeprefix("sqlite:///")
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path, isolation_level=None)
        else:
            self.db = psycopg.connect(url, autocommit=True)
        self.salt = secrets.token_bytes(32)
        # Single application process. No private snapshots survive a restart.
        for table in ("imports", "runs"):
            self.db.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ("
                "id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, state TEXT NOT NULL, "
                "expires_at DOUBLE PRECISION NOT NULL, counters TEXT NOT NULL)"
            )
            self.db.execute(f"DELETE FROM {table}")

    def save(
        self, table: str, key: str, owner: str, state: str, expires_at: float, **counts: int
    ) -> None:
        if table not in ("imports", "runs") or any(
            type(v) is not int or v < 0 for v in counts.values()
        ):
            raise ValueError("Invalid metadata")
        owner_id = hashlib.sha256(self.salt + owner.encode()).hexdigest()
        self._execute(
            f"INSERT INTO {table} (id,owner_id,state,expires_at,counters) VALUES (?,?,?,?,?) "
            "ON CONFLICT (id) DO UPDATE SET state=excluded.state,counters=excluded.counters",
            (key, owner_id, state, expires_at, json.dumps(counts)),
        )

    def forget(self, import_id: str, run_id: str | None) -> None:
        if run_id:
            self._execute("DELETE FROM runs WHERE id=?", (run_id,))
        self._execute("DELETE FROM imports WHERE id=?", (import_id,))

    def _execute(self, sql: str, params: tuple) -> None:
        if isinstance(self.db, sqlite3.Connection):
            self.db.execute(sql, params)
        else:
            self.db.execute(sql.replace("?", "%s"), params)
