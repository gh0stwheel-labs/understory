"""Single-process import and execution boundary for the web application."""

import asyncio
import logging
import os
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from time import time

from fastapi import HTTPException

from .metadata import Metadata, Unavailable

MAX_UPLOAD = 2 * 1024 * 1024
MISSING = "Данные недоступны. После удаления, истечения сессии или перезапуска загрузите файл заново."
ACTIVE = ("queued", "running")
logger = logging.getLogger(__name__)


@dataclass
class Import:
    owner: str
    parsed: dict
    expires_at: float
    previous: dict | None = None
    # Client address behind the session. Sessions are free, so quotas also count this.
    origin: str = ""
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    run_id: str | None = None

    def __post_init__(self):
        self.origin = self.origin or self.owner


@dataclass
class Run:
    source: Import
    roles: dict[str, str]
    as_of: str | None
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    state: str = "queued"
    done: int = 0
    task: asyncio.Task | None = None
    result: dict | None = None
    error: str | None = None

    def status(self) -> dict:
        return {
            "id": self.id,
            "import_id": self.source.id,
            "state": self.state,
            "done": self.done,
            "total": len(self.source.parsed["chats"]),
            "expires_at": self.source.expires_at,
            "error": self.error,
        }


class Store:
    """Mutate state only on the application's event loop, without await between checks."""

    def __init__(self):
        self.ttl = int(os.getenv("PRIVATE_TTL_MINUTES", "60")) * 60
        self.queue_limit = int(os.getenv("QUEUE_LIMIT", "4"))
        if self.ttl <= 0 or self.queue_limit < 0:
            raise ValueError("Invalid memory limits")
        self.meta = Metadata(os.getenv("DATABASE_URL", "sqlite:///.local/understory.sqlite"))
        self.imports: dict[str, Import] = {}
        self.runs: dict[str, Run] = {}
        self.reading: dict[str, asyncio.Task[dict]] = {}
        self.reading_origin: dict[str, str] = {}
        # One client address may hold at most half of the shared queue.
        self.share = max(1, (self.queue_limit + 1) // 2)
        self.slot = asyncio.Lock()

    def _record(self, action: Callable[..., None], *args, **counts: int) -> None:
        """Counters are best-effort. Their storage must not block uploads or deletion."""
        try:
            action(*args, **counts)
        except Unavailable:
            logger.error('{"event":"metadata_failed"}')

    def cleanup(self) -> None:
        for item in list(self.imports.values()):
            if time() >= item.expires_at:
                self._drop(item)

    def _source(self, owner: str, key: str) -> Import:
        self.cleanup()
        item = self.imports.get(key)
        if not item or item.owner != owner:
            raise HTTPException(404, MISSING)
        return item

    def _run(self, owner: str, key: str) -> Run:
        self.cleanup()
        run = self.runs.get(key)
        if not run or run.source.owner != owner:
            raise HTTPException(404, MISSING)
        return run

    def _add(self, item: Import) -> dict:
        self.cleanup()
        held = list(self.imports.values())
        if (
            len(held) >= 32
            or sum(i.owner == item.owner for i in held) >= 8
            or sum(i.origin == item.origin for i in held) >= 8
        ):
            raise HTTPException(
                429, "Достигнут лимит загрузок. Удалите прежние данные или повторите позже."
            )
        preview = item.parsed["preview"]
        self._record(
            self.meta.save,
            "imports",
            item.id,
            item.owner,
            "preview",
            item.expires_at,
            chats=preview["conversation_count"],
            messages=preview["message_count"],
        )
        self.imports[item.id] = item
        return {"id": item.id, "preview": preview, "state": "preview", "expires_at": item.expires_at}

    @staticmethod
    def _parse(data: bytes, kind: str) -> dict:
        from understory.importer import parse

        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "Размер файла превышает 2 МиБ.")
        if kind not in ("csv", "txt", "json"):
            raise HTTPException(415, "Нужен файл CSV, TXT или JSON из Telegram.")
        try:
            return parse(data, kind)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    def create(self, owner: str, data: bytes, kind: str, origin: str = "") -> dict:
        parsed = self._parse(data, kind)
        return self._add(Import(owner, parsed, time() + self.ttl, origin=origin))

    async def upload(
        self,
        owner: str,
        data: bytes | Callable[[], Awaitable[tuple[bytes, str]]],
        kind: str = "",
        *,
        origin: str = "",
    ) -> dict:
        """Reserve the slot before the HTTP body is read."""
        origin = origin or owner
        if (
            owner in self.reading
            or len(self.reading) >= self.queue_limit + 1
            or sum(o == origin for o in self.reading_origin.values()) >= self.share
        ):
            raise HTTPException(429, "Уже обрабатывается загрузка. Попробуйте позже.")

        async def decode() -> dict:
            blob, extension = await data() if callable(data) else (data, kind)
            if self.reading.get(owner) is not asyncio.current_task():
                raise HTTPException(410, MISSING)
            return await asyncio.to_thread(self._parse, blob, extension)

        ticket = self.reading[owner] = asyncio.create_task(decode())
        self.reading_origin[owner] = origin
        try:
            try:
                parsed = await ticket
            except asyncio.CancelledError:
                if self.reading.get(owner) is not ticket:
                    raise HTTPException(410, MISSING) from None
                raise
            if self.reading.get(owner) is not ticket:
                raise HTTPException(410, MISSING)
            return self._add(Import(owner, parsed, time() + self.ttl, origin=origin))
        finally:
            if self.reading.get(owner) is ticket:
                self.reading.pop(owner)
                self.reading_origin.pop(owner)

    def edit(
        self,
        owner: str,
        report: dict,
        changes: dict[tuple[int, int], str],
        *,
        expires_at: float | None = None,
        origin: str = "",
    ) -> dict:
        """Fork an immutable report. Never allow a private fork to extend its parent's TTL."""
        from understory.importer import mask_chat

        chats = []
        remaining = set(changes)
        for index, chat in enumerate(report["chats"]):
            messages = []
            for message in chat["messages"]:
                key = (index, message["m"])
                text = changes.get(key, message["text"])
                if not text.strip() or len(text) > 4000:
                    raise HTTPException(422, "Нужна непустая реплика до 4000 символов.")
                messages.append({**message, "text": text})
                remaining.discard(key)
            try:
                masked = mask_chat(messages)
            except ValueError:
                raise HTTPException(422, "Проверьте номера маркеров в сообщениях.") from None
            chats.append(
                {
                    "id": chat["id"],
                    "messages": masked,
                    "as_of": chat["as_of"],
                    "complete_window": chat.get("complete_window", False),
                }
            )
        if remaining or not chats:
            raise HTTPException(422, "Сообщение или чат недоступны.")
        total = sum(len(c["messages"]) for c in chats)
        if sum(len(m["text"].encode()) for c in chats for m in c["messages"]) > MAX_UPLOAD:
            raise HTTPException(413, "Текст чата превышает 2 МиБ.")
        preview = {"conversation_count": len(chats), "message_count": total, "participants": []}
        parsed = {"chats": chats, "preview": preview, "trace": []}
        previous = report if changes else None
        return self._add(Import(owner, parsed, expires_at or time() + self.ttl, previous, origin))

    def _save(self, run: Run) -> None:
        item = run.source
        self._record(
            self.meta.save,
            "runs",
            run.id,
            item.owner,
            run.state,
            item.expires_at,
            done=run.done,
            total=len(item.parsed["chats"]),
        )

    def start(
        self,
        owner: str,
        import_id: str,
        roles: dict[str, str],
        as_of: str | None = None,
        *,
        complete_window: bool = False,
    ) -> dict:
        source = self._source(owner, import_id)
        if source.run_id:
            return self.status(owner, source.run_id)
        if complete_window and not as_of:
            raise HTTPException(422, "Для проверки полного окна укажите конец наблюдения.")
        if not source.parsed["chats"]:
            raise HTTPException(422, "После исключений не осталось чатов для анализа.")
        if set(source.parsed["preview"]["participants"]) != set(roles) or not set(roles.values()) <= {
            "customer",
            "agent",
        }:
            raise HTTPException(422, "Назначьте роль каждому участнику.")
        if as_of is not None:
            try:
                stamp = datetime.fromisoformat(as_of)
                if stamp.utcoffset() is None:
                    raise ValueError()
            except ValueError:
                raise HTTPException(
                    422, "Укажите дату, время и часовой пояс в формате ISO 8601."
                ) from None
        run = Run(source, roles.copy(), as_of)
        self._schedule(run)
        for chat in source.parsed["chats"]:
            if complete_window:
                chat["complete_window"] = True
            elif as_of is not None and chat.get("as_of") != as_of:
                # A prior confirmation applies only to its original observation window.
                chat["complete_window"] = False
        source.run_id = run.id
        self.runs[run.id] = run
        return run.status()

    def _schedule(self, run: Run) -> None:
        active = [r for r in self.runs.values() if r.state in ACTIVE]
        if (
            len(active) >= self.queue_limit + 1
            or sum(r.source.origin == run.source.origin for r in active) >= self.share
        ):
            raise HTTPException(429, "Все места в очереди заняты. Повторите запуск позже.")
        run.state = "queued"
        run.error = None
        run.done = 0
        self._save(run)
        run.task = asyncio.create_task(self._execute(run))

    def retry(self, owner: str, key: str) -> dict:
        run = self._run(owner, key)
        if run.state in {"failed", "cancelled"}:
            self._schedule(run)
        return run.status()

    def _current(self, run: Run) -> bool:
        return (
            self.runs.get(run.id) is run
            and run.task is asyncio.current_task()
            and run.state in ACTIVE
            and time() < run.source.expires_at
        )

    async def _execute(self, run: Run) -> None:
        async with self.slot:
            if not self._current(run):
                return

            def progress(done: int, total: int) -> None:
                if self._current(run):
                    run.done = done

            try:
                from understory.pipeline import analyze

                run.state = "running"
                self._save(run)
                result = await analyze(
                    run.source.parsed,
                    roles=run.roles,
                    as_of=run.as_of,
                    progress=progress,
                    previous=run.source.previous,
                )
                if not self._current(run):
                    return
                if (
                    not result["chats"]
                    and result["errors"]
                    and all(error["code"] == "model_unavailable" for error in result["errors"])
                ):
                    run.state = "failed"
                    run.error = (
                        "Локальная модель недоступна. Повторите запуск после восстановления связи."
                    )
                    self._save(run)
                    return
                if previous := run.source.previous:
                    control = previous["mining"]["repeat_order_id"]
                    result["revision"] = {
                        "reused": sum(t["stage"] == "reuse" for t in result["trace"]),
                        "extracted": sum(t["stage"] == "extract" for t in result["trace"]),
                        "previous_d": len(control["eligible_ids"]),
                        "previous_n": len(control["matched_ids"]),
                        "previous_errors": len(previous["errors"]),
                        "previous_version": previous["version"],
                    }
                run.done = len(run.source.parsed["chats"])
                run.result = result
                run.state = "partial" if result["errors"] else "ready"
                run.source.previous = None
            except Exception:
                if not self._current(run):
                    return
                logger.error('{"event":"analysis_failed"}')
                run.error = "Не удалось завершить анализ. Проверьте доступность локальной модели."
                run.state = "failed"
            self._save(run)

    def status(self, owner: str, run_id: str) -> dict:
        return self._run(owner, run_id).status()

    def report(self, owner: str, run_id: str) -> dict:
        result = self._run(owner, run_id).result
        if result is None:
            raise HTTPException(409, "Отчёт пока недоступен.")
        return result

    def cancel(self, owner: str, key: str) -> dict:
        run = self._run(owner, key)
        if run.task and run.state in ACTIVE:
            run.state = "cancelled"
            run.task.cancel()
            self._save(run)
        return run.status()

    def _drop(self, item: Import) -> None:
        self.imports.pop(item.id)
        if item.run_id:
            run = self.runs.pop(item.run_id)
            if run.task and not run.task.done():
                run.task.cancel()
        self._record(self.meta.forget, item.id, item.run_id)

    def delete(self, owner: str, import_id: str) -> None:
        self._drop(self._source(owner, import_id))

    def delete_all(self, owner: str) -> None:
        if reader := self.reading.pop(owner, None):
            self.reading_origin.pop(owner)
            reader.cancel()
        for item in list(self.imports.values()):
            if item.owner == owner:
                self._drop(item)

    async def close(self) -> None:
        pending = list(self.reading.values())
        for reader in pending:
            reader.cancel()
        self.reading.clear()
        self.reading_origin.clear()
        pending.extend(r.task for r in self.runs.values() if r.task and not r.task.done())
        for item in list(self.imports.values()):
            self._drop(item)
        await asyncio.gather(*pending, return_exceptions=True)
        self.meta.db.close()
