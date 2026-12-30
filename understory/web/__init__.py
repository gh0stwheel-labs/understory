"""HTTP entry point. Run as a single ASGI worker."""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import api, pages
from .i18n import COOKIE, DEFAULT_LANGUAGE, LABELS, LANG, message
from .pages import templates
from .security import Sessions, client_key
from .service import Store

logger = logging.getLogger(__name__)


async def _janitor(sessions: Sessions, store: Store) -> None:
    while True:
        await asyncio.sleep(10)
        try:
            store.cleanup()
            sessions.cleanup()
        except Exception:
            # Expired private data must still be removed on the next pass.
            logger.error('{"event":"cleanup_failed"}')


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = app.state.store = Store()
    sessions = app.state.sessions = Sessions(store.ttl)
    janitor = asyncio.create_task(_janitor(sessions, store))
    try:
        yield
    finally:
        janitor.cancel()
        await asyncio.gather(janitor, return_exceptions=True)
        await store.close()


app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parents[1] / "static"), name="static")
app.include_router(api.api)
app.include_router(pages.pages)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse({"detail": message("Неверные параметры запроса.")}, status_code=422)


@app.exception_handler(HTTPException)
async def error_page(request: Request, exc: HTTPException):
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return templates.TemplateResponse(
            request=request,
            name="error.html",
            context={"message": message(exc.detail)},
            status_code=exc.status_code,
        )
    return JSONResponse({"detail": message(exc.detail)}, status_code=exc.status_code)


@app.middleware("http")
async def protect(request: Request, call_next):
    choice = request.query_params.get("lang")
    language = choice if choice in LABELS else request.cookies.get(COOKIE)
    if language not in LABELS:
        language = DEFAULT_LANGUAGE
    token = LANG.set(language)
    try:
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            sessions = request.app.state.sessions
            sessions.limit(request)
            request.state.owner = sessions.owner(request)
            request.state.origin = client_key(request)
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse({"detail": message(exc.detail)}, status_code=exc.status_code)
    except Exception:
        # Avoid exporting exception text, request bodies, session keys or user paths.
        logger.error('{"event":"request_failed"}')
        response = JSONResponse({"detail": message("Ошибка обработки запроса.")}, status_code=500)
    finally:
        LANG.reset(token)
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Language"] = language
        if choice in LABELS:
            response.set_cookie(COOKIE, choice, max_age=31536000, httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    scripts = "script-src 'self'; "
    if request.url.path == "/live":
        scripts = (
            "script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
            "connect-src 'self' https://huggingface.co https://*.hf.co; "
        )
    response.headers["Content-Security-Policy"] = (
        f"default-src 'self'; {scripts}style-src 'self' 'unsafe-inline'; "
        "base-uri 'none'; object-src 'none'; form-action 'self'; "
        "frame-ancestors 'self'"
    )
    return response
