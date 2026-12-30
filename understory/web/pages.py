"""HTML reports share a view model, with different access rules for snapshots and uploads."""

import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.templating import Jinja2Templates

from .api import EXAMPLES, snapshot
from .dashboard import dashboard, ontology
from .i18n import label, language_link, phrase, t, term
from .presentation import clock, conversation, date_time, plural, select

# Dataset metadata only. Process names and counts come from validated cases.
SOURCES = {
    "finance": ("Финансовые услуги", "Financial services"),
    "mixed": ("Переводы и аренда", "Transfers and rent"),
    "rental": ("Прокат автомобилей", "Car rental"),
}

pages = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parents[1] / "templates")
templates.env.globals.update(t=t, language_link=language_link, phrase=phrase)
templates.env.filters.update(
    term=term,
    clock=clock,
    date_time=date_time,
    label=label,
    plural=plural,
)


@pages.get("/live")
async def live(request: Request):
    # Pairs preserve the option order used for assigning T-Decision token IDs.
    config = json.loads(Path("configs/live.json").read_text())
    return templates.TemplateResponse(
        request=request,
        name="live.html",
        context=dict(title=t("Живой чат", "Live chat"), view="live", config=config),
    )


def _private_reports(request: Request) -> dict[str, dict]:
    reports = {}
    try:
        owner = request.app.state.sessions.owner(request)
    except HTTPException:
        return reports
    store = request.app.state.store
    store.cleanup()
    for job in store.runs.values():
        if job.source.owner == owner and job.result is not None:
            reports[f"/r/{job.id}"] = job.result
    return reports


def _sources(private: dict) -> dict[str, str]:
    sources = {f"/demo/{key}": t("Демо", "Demo") + " · " + t(*name) for key, name in SOURCES.items()}
    for url, report in private.items():
        stamp = datetime.fromisoformat(report["created_at"])
        sources[url] = t("Загрузка", "Upload") + f" · {stamp:%d.%m %H:%M:%S %:z}"
    return sources


def _render(request: Request, result: dict, name: str, run: dict | None = None):
    query = dict(request.query_params)
    if query.get("view") == "chat" and result["chats"]:
        idx = select(query, "chat", len(result["chats"]))
        chat = result["chats"][idx]
        data = conversation(chat, idx, select(query, "case", len(chat["cases"]), -1))
        data.update(view="chat", title=t("Чаты", "Chats"))
    else:
        data = dashboard(result, query)
        data.update(view="processes", title=t("Бизнес-процессы", "Business processes"))
    return templates.TemplateResponse(
        request=request,
        name="report.html",
        media_type="application/json"
        if query.get("part") == "report" and data["view"] == "processes"
        else None,
        context={
            **data,
            "sources": _sources(_private_reports(request)),
            "result": result,
            "mining": result["mining"],
            "source": name,
            "run": run,
            "base": f"/r/{run['id']}" if run else f"/demo/{name}",
        },
    )


@pages.get("/")
async def home(request: Request):
    private = _private_reports(request)
    sources = _sources(private)
    examples = []
    for key, name in SOURCES.items():
        try:
            mining = snapshot(key)["mining"]
        except HTTPException:
            mining = None
        examples.append(dict(name=t(*name), key=key, mining=mining))
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context=dict(
            title=t("Анализ чатов", "Chat analysis"),
            examples=examples,
            uploads={url: sources[url] for url in private},
            view="home",
        ),
    )


@pages.get("/ontology")
async def registry(request: Request):
    private = _private_reports(request)
    reports = {}
    for name in EXAMPLES:
        try:
            reports[f"/demo/{name}"] = snapshot(name)
        except HTTPException:
            continue
    reports.update(private)
    entries = ontology(reports)
    return templates.TemplateResponse(
        request=request,
        name="ontology.html",
        context=dict(
            title=t("Онтология процессов", "Process ontology"),
            view="ontology",
            entries=entries,
            datasets=_sources(private),
        ),
    )


@pages.get("/demo")
@pages.get("/demo/{name}")
async def demo(request: Request, name: str = "mixed"):
    return _render(request, snapshot(name), name)


@pages.get("/r/{key}")
async def private(request: Request, key: str):
    owner = request.app.state.sessions.owner(request)
    store = request.app.state.store
    return _render(request, store.report(owner, key), "private", store.status(owner, key))


@pages.get("/upload")
async def upload(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context={
            "sources": _sources(_private_reports(request)),
            "title": t("Загрузить чаты", "Upload chats"),
        },
    )
