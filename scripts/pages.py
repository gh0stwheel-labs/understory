"""Compile read-only snapshots with the product's actual templates, without inference."""

import hashlib
import html
import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from fastapi.testclient import TestClient

from understory.web import app
from understory.web.api import EXAMPLES, snapshot
from understory.web.dashboard import ProcessIndex
from understory.web.i18n import LANG, t
from understory.web.pages import templates

SITE = Path("build/understory")
ROOT = "/understory/"
REPO = "https://github.com/gh0stwheel-labs/understory"
ATTR = re.compile(r'((?:href|src|<option value)=")([^"]+)"')


def route(path, language, query):
    query = {k: str(v) for k, v in query.items()}
    if path == "/":
        return "index.html" if language == "en" else "ru.html"
    if path == "/ontology":
        return f"{language}-ontology.html"
    if path == "/live":
        return f"{language}-live.html"
    if path == "/benchmarks":
        return "benchmarks/en.html" if language == "en" else "benchmarks/index.html"
    if path.startswith(("/benchmarks/", "/examples/", "/static/")):
        return path[1:]
    name = path.removeprefix("/demo/")
    if name not in EXAMPLES:
        raise ValueError(path)
    stem = f"{language}-{name}"
    if query.get("view") == "chat":
        stem += "-chat-" + query.get("chat", "0")
        if "case" in query:
            stem += "-case-" + query["case"]
    else:
        stem += "-process-" + query.get("process", "0")
        if query.get("view") == "actions":
            stem += "-actions"
        elif "activity" in query:
            stem += "-activity-" + query["activity"]
    return stem + ".html"


def render_links(body, current, language):
    def rewrite(match):
        attr, raw = match.groups()
        if not raw.startswith(("/", "?")) or (attr.startswith("<option") and "?" not in raw):
            return match[0]
        url = urlsplit(html.unescape(raw))
        query = dict(parse_qsl(url.query))
        file = route(url.path or current, query.get("lang", language), query)
        return attr + ROOT + file + ("#" + url.fragment if url.fragment else "") + '"'

    return ATTR.sub(rewrite, body)


def compile_site(client):
    def page(path, **query):
        body = client.get(path, params=dict(query, lang=lang)).raise_for_status().text
        if path.startswith("/demo/"):
            stem = lang + "-" + path.split("/")[-1]
            body = body.replace(
                'id="export"', f'id="export" data-chats="{stem}-chat-" data-report="{stem}.json"'
            )
        target = SITE / route(path, lang, query)
        target.write_text(render_links(body, path, lang))

    for lang in ("en", "ru"):
        page("/")
        page("/live")
        page("/ontology")
        for name in EXAMPLES:
            path = "/demo/" + name
            report = snapshot(name)
            payload = (
                client.get(path, params=dict(lang=lang, view="actions", part="report"))
                .raise_for_status()
                .json()
            )
            assert payload["maps"]
            (SITE / f"{lang}-{name}.json").write_text(json.dumps(payload, ensure_ascii=False))
            index = ProcessIndex(report, general=False)
            for i, key in enumerate(index.processes):
                page(path, process=i)
                page(path, view="actions", process=i)
                for n in range(len(index.observed[key])):
                    page(path, process=i, activity=n)
            for i, chat in enumerate(report["chats"]):
                page(path, view="chat", chat=i)
                for j in range(len(chat["cases"])):
                    page(path, view="chat", chat=i, case=j)


def build():
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir(parents=True)
    (SITE / ".nojekyll").touch()
    for rel in (
        "app.js",
        "style.css",
        "dashboard.css",
        "live/chat.css",
        "live/chat.js",
        "live/dialogue.js",
        "live/sha256.js",
        "live/model.js",
        "live/labels.json",
        "live/LICENSE.txt",
        "live/wllama.js",
        "live/td.wasm",
        "dashboard.js",
        "process-tree.js",
        "export.js",
        "report-pdf.js",
        "manrope.ttf",
        "Manrope-OFL.txt",
        "leaf.svg",
        "icons.svg",
        "pdf/regular.ttf",
        "pdf/bold.ttf",
        "pdf/jspdf.umd.min.js",
        "pdf/jsPDF-LICENSE.txt",
    ):
        source = Path("understory/static") / rel
        dest = SITE / "static" / rel
        dest.parent.mkdir(exist_ok=True, parents=True)
        if source.suffix in {".css", ".js"} and "/" not in rel:
            dest.write_text(source.read_text().replace("/static/", ROOT + "static/"))
        else:
            shutil.copyfile(source, dest)
    shutil.copyfile("docs/images/printing.gif", SITE / "static/printing.gif")
    (SITE / "examples").mkdir()
    shutil.copyfile("fixtures/custom-printing.csv", SITE / "examples/custom-printing.csv")
    for key, file in EXAMPLES.items():
        shutil.copyfile(Path("fixtures") / file, SITE / "examples" / f"{key}.csv")
    folder = SITE / "benchmarks"
    folder.mkdir()
    shutil.copyfile("reports/decision-comparison.json", folder / "comparison.json")
    for file in ("metrics.json", "manifest.json", "errors.jsonl", "metrics.csv"):
        shutil.copyfile(Path("reports/latest") / file, folder / file)
    slices = json.loads((folder / "metrics.json").read_text())["slices"]
    context = dict(
        comparison=json.loads((folder / "comparison.json").read_text()),
        manifest=json.loads((folder / "manifest.json").read_text()),
        slices=slices,
        scores={
            name: data["metrics"]["product"]["attempted"]["all"]
            for name, data in slices.items()
            if data["attempted"]
        },
    )
    for lang in ("en", "ru"):
        token = LANG.set(lang)
        try:
            body = templates.env.get_template("benchmark_summary.html").render(
                lang=lang,
                view="benchmarks",
                showcase=REPO,
                title=t("Качество анализа", "Benchmarks"),
                **context,
            )
        finally:
            LANG.reset(token)
        (SITE / route("/benchmarks", lang, {})).write_text(render_links(body, "/benchmarks", lang))
    os.environ.update(DATABASE_URL="sqlite:///:memory:", UNDERSTORY_LANGFUSE="0")
    templates.env.globals["showcase"] = REPO
    with TestClient(app) as client:
        compile_site(client)
    versions = {
        asset: hashlib.sha256((SITE / asset).read_bytes()).hexdigest()[:16]
        for asset in (
            "static/app.js",
            "static/dashboard.js",
            "static/dashboard.css",
            "static/style.css",
            "static/live/chat.css",
            "static/live/chat.js",
            "static/live/model.js",
            "static/live/sha256.js",
        )
    }
    # Pages caches each HTML URL independently. Keep navigation within a single build.
    pages = sorted(SITE.rglob("*.html"))
    digest = hashlib.sha256(json.dumps(versions, sort_keys=True).encode())
    for file in pages:
        digest.update(file.read_bytes())
    revision = digest.hexdigest()[:16]
    for file in pages:
        body = file.read_text()
        body = re.sub(
            rf'((?:href|<option value)="{re.escape(ROOT)}[^"?#]+\.html)(?=["#])',
            rf"\g<1>?v={revision}",
            body,
        )
        body = body.replace('data-chats="', f'data-revision="{revision}" data-chats="')
        for asset, version in versions.items():
            body = body.replace(f'"{ROOT}{asset}"', f'"{ROOT}{asset}?v={version}"')
        file.write_text(body)
        assert 'id="editor"' not in body and "/upload" not in body, file
        for _, url in ATTR.findall(body):
            if url.startswith(ROOT):
                if urlsplit(url).path.endswith(".html"):
                    assert urlsplit(url).query == f"v={revision}", (file, url)
                assert (SITE / urlsplit(url).path.removeprefix(ROOT)).is_file(), (file, url)
    print("Pages revision", revision)
    print("Generated", len(list(SITE.rglob("*.html"))), "pages")


if __name__ == "__main__":
    build()
