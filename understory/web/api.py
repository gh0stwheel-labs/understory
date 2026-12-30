"""All modifications require a session and its synchronizer token."""

import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser

from .i18n import english, message
from .security import telegram_owner
from .service import MAX_UPLOAD, Store

api = APIRouter()
ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = {"mixed": "mixed-50.csv", "finance": "understory-demo.csv", "rental": "rental.csv"}


class Input(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Text(Input):
    text: str
    kind: Literal["csv", "txt", "json"] = "txt"


class Auth(Input):
    init_data: str = Field(max_length=16384)


class Options(Input):
    roles: dict[str, Literal["customer", "agent"]] = Field(default_factory=dict)
    as_of: str | None = None
    complete_window: bool = False


class Change(Input):
    chat: int = Field(ge=0)
    m: int = Field(ge=1)
    text: str = Field(max_length=4000)


class Revision(Input):
    changes: list[Change] = Field(default_factory=list, max_length=5000)
    as_of: str | None = None


async def _stream(request: Request, maximum: int) -> AsyncGenerator[bytes]:
    seen = 0
    async for chunk in request.stream():
        seen += len(chunk)
        if seen > maximum:
            raise HTTPException(413, "Слишком большой запрос. Лимит файла — 2 МиБ.")
        yield chunk


async def _read[T: Input](request: Request, cls: type[T], limit: int = 65536) -> T:
    data = b"".join([chunk async for chunk in _stream(request, limit)])
    try:
        return cls.model_validate_json(data or b"{}")
    except ValidationError:
        raise HTTPException(422, "Проверьте формат и размер переданных полей.") from None


async def _upload(request: Request) -> tuple[bytes, str]:
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    limit = MAX_UPLOAD + 65536
    if content_type == "text/plain":
        return b"".join([part async for part in _stream(request, MAX_UPLOAD)]), "txt"
    if content_type != "multipart/form-data":
        body = await _read(request, Text, limit)
        return body.text.encode(), body.kind

    # Do not let Starlette spill an unmasked upload to a temporary file.
    parser = MultiPartParser(
        request.headers, _stream(request, limit), max_files=1, max_fields=1, max_part_size=MAX_UPLOAD
    )
    parser.spool_max_size = limit
    try:
        form = await parser.parse()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Не удалось прочитать файл.") from None
    try:
        file = form.get("file")
        if isinstance(file, UploadFile) and len(form) == 1:
            return await file.read(), Path(file.filename or "").suffix[1:].lower()
        plain = form.get("text")
        if isinstance(plain, str) and len(form) == 1:
            return plain.encode(), "txt"
        raise HTTPException(422, "Выберите один файл или вставьте текст.")
    finally:
        await form.close()


def snapshot(name: str) -> dict:
    if name not in EXAMPLES:
        raise HTTPException(404, "Пример не найден.")
    path = ROOT / "snapshots" / f"{name}.json"
    if not path.is_file():
        raise HTTPException(503, "Пример ещё не рассчитан. Вы можете запустить анализ вручную.")
    return json.loads(path.read_text())


@api.get("/healthz")
async def health() -> dict:
    return {"status": "ok"}


@api.get("/readyz")
async def readiness(request: Request) -> JSONResponse:
    from understory.pipeline import ready

    request.app.state.store.meta.db.execute("SELECT 1")
    ok = await ready()
    return JSONResponse({"status": "ok" if ok else "model_unavailable"}, 200 if ok else 503)


@api.get("/session")
async def session(request: Request, response: Response) -> dict:
    sessions = request.app.state.sessions
    sessions.limit(request)
    return {"csrf": sessions.issue(request, response).csrf}


@api.post("/session/telegram")
async def telegram(request: Request, response: Response) -> dict:
    data = await _read(request, Auth)
    session = request.app.state.sessions.issue(request, response, telegram_owner(data.init_data))
    return {"csrf": session.csrf}


@api.post("/imports")
async def create(request: Request) -> dict:
    item = await request.app.state.store.upload(request.state.owner, lambda: _upload(request))
    warnings = item["preview"]["warnings"]
    return {**item, "warnings_en": [english(w) for w in warnings]}


@api.post("/imports/{key}/runs")
async def start(request: Request, key: str) -> dict:
    options = await _read(request, Options)
    return request.app.state.store.start(
        request.state.owner, key, options.roles, options.as_of, complete_window=options.complete_window
    )


@api.get("/runs/{key}")
async def status(request: Request, key: str) -> dict:
    owner = request.app.state.sessions.owner(request)
    data = request.app.state.store.status(owner, key)
    if data["error"]:
        data["error"] = message(data["error"])
    return data


@api.get("/runs/{key}/report")
async def aggregate_report(request: Request, key: str) -> dict:
    """Private download: counters only, including neither source IDs nor arbitrary model fields."""
    owner = request.app.state.sessions.owner(request)
    result = request.app.state.store.report(owner, key)
    mining = result["mining"]
    counts = {
        field: mining[field]
        for field in (
            "conversation_count",
            "message_count",
            "case_count",
            "membership_count",
            "unassigned_count",
        )
    }
    counts["excluded_chats"] = len(result["errors"])
    counts["signals"] = {
        signal: sum(e["signal"] == signal for e in mining["episodes"])
        for signal in ("commitment", "repeat", "rework")
    }
    counts["timeliness"] = {
        field: mining["timeliness"][field]
        for field in ("on_time", "late", "unobserved", "pending", "review")
    }
    return counts


@api.post("/runs/{key}/cancel")
async def cancel(request: Request, key: str) -> dict:
    return request.app.state.store.cancel(request.state.owner, key)


@api.post("/runs/{key}/retry")
async def retry(request: Request, key: str) -> dict:
    return request.app.state.store.retry(request.state.owner, key)


@api.delete("/imports/{key}")
async def delete(request: Request, key: str) -> dict:
    request.app.state.store.delete(request.state.owner, key)
    return {"deleted": True}


@api.delete("/imports")
async def delete_all(request: Request) -> dict:
    request.app.state.store.delete_all(request.state.owner)
    return {"deleted": True}


@api.get("/examples/{name}.csv")
async def example(name: str) -> FileResponse:
    if name not in EXAMPLES:
        raise HTTPException(404, "Пример не найден.")
    return FileResponse(ROOT / "fixtures" / EXAMPLES[name], filename=EXAMPLES[name])


@api.post("/revise/{origin}/{key}")
async def revise(request: Request, origin: Literal["demo", "private"], key: str) -> dict:
    body = await _read(request, Revision, MAX_UPLOAD + 65536)
    store: Store = request.app.state.store
    owner = request.state.owner
    expiry = None
    if origin == "demo":
        report = snapshot(key)
    else:
        report = store.report(owner, key)
        expiry = store.status(owner, key)["expires_at"]
    changes = {(c.chat, c.m): c.text for c in body.changes}
    if len(changes) != len(body.changes):
        raise HTTPException(422, "Нельзя изменить одну реплику дважды.")
    item = store.edit(owner, report, changes, expires_at=expiry)
    try:
        return store.start(owner, item["id"], {}, body.as_of)
    except HTTPException:
        store.delete(owner, item["id"])
        raise
