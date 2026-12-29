"""HTTP and Mini App entry point. Run as a single ASGI worker."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import api, pages
from .pages import templates
from .security import Sessions
from .service import Store

logger = logging.getLogger(__name__)


async def _janitor(sessions: Sessions, store: Store) -> None:
    while True:
        await asyncio.sleep(10)
        store.cleanup()
        sessions.cleanup()


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = app.state.store = Store()
    sessions = app.state.sessions = Sessions(store.ttl)
    tasks = [asyncio.create_task(_janitor(sessions, store))]
    if os.getenv("BOT_TOKEN"):
        from understory.bot import poll

        tasks.append(asyncio.create_task(poll(store)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await store.close()


app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parents[1] / "static"), name="static")
app.include_router(api.api)
app.include_router(pages.pages)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse({"detail": "Неверные параметры запроса."}, status_code=422)


@app.exception_handler(HTTPException)
async def error_page(request: Request, exc: HTTPException):
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return templates.TemplateResponse(
            request=request,
            name="error.html",
            context={"message": exc.detail},
            status_code=exc.status_code,
        )
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.middleware("http")
async def protect(request: Request, call_next):
    try:
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            sessions = request.app.state.sessions
            sessions.limit(request)
            request.state.owner = sessions.owner(request)
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    except Exception:
        # Avoid exporting exception text, request bodies, session keys or user paths.
        logger.error('{"event":"request_failed"}')
        response = JSONResponse({"detail": "Ошибка обработки запроса."}, status_code=500)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "base-uri 'none'; object-src 'none'; form-action 'self'; "
        "frame-ancestors 'self' https://web.telegram.org"
    )
    return response
