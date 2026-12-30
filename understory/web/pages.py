"""HTML reports share a view model, with different access rules for snapshots and uploads."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.templating import Jinja2Templates

from .api import ROOT, snapshot
from .development import history
from .presentation import build_view, clock, date_time, label, percent, plural, run_time, step_label

pages = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parents[1] / "templates")
templates.env.filters.update(
    clock=clock,
    date_time=date_time,
    label=label,
    plural=plural,
    percent=percent,
    run_time=run_time,
    step_label=step_label,
)


def _render(request: Request, result: dict, name: str, run: dict | None = None):
    data = build_view(result, dict(request.query_params), name)
    return templates.TemplateResponse(
        request=request,
        name="report.html",
        context={
            **data,
            "result": result,
            "mining": result["mining"],
            "source": name,
            "run": run,
            "base": f"/r/{run['id']}" if run else f"/demo/{name}",
        },
    )


@pages.get("/")
@pages.get("/demo")
@pages.get("/demo/{name}")
async def demo(request: Request, name: str = "mixed"):
    return _render(request, snapshot(name), name)


@pages.get("/r/{key}")
async def private(request: Request, key: str):
    owner = request.app.state.sessions.owner(request)
    store = request.app.state.store
    return _render(request, store.report(owner, key), "private", store.status(owner, key))


@pages.get("/telegram/{key}")
async def miniapp(request: Request, key: str):
    return templates.TemplateResponse(request=request, name="telegram.html", context={"key": key})


@pages.get("/upload")
async def upload(request: Request):
    return templates.TemplateResponse(request=request, name="upload.html")


@pages.get("/benchmarks/development")
def development(request: Request, metric: str = "event"):
    return templates.TemplateResponse(
        request=request, name="development.html", context=history(ROOT / "reports", metric)
    )


@pages.get("/benchmarks")
@pages.get("/benchmarks/{file}")
async def benchmark(file: str = "index.html"):
    if file not in ("index.html", "manifest.json", "metrics.json", "metrics.csv", "errors.jsonl"):
        raise HTTPException(404, "Файл недоступен.")
    path = ROOT / "reports" / "latest" / file
    if not path.is_file():
        raise HTTPException(503, "Нет опубликованного отчёта. Выполните make report.")
    return FileResponse(path)
