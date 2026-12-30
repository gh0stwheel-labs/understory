"""Read public measurements only. Never mix smoke or test runs with development."""

import json
from pathlib import Path

METRICS = {
    "event": (
        "События",
        "F1 событий",
        "Сравниваем позицию, автора, действие и объект внутри сопоставленных обращений.",
    ),
    "pair": (
        "Пары",
        "F1 пар сообщений",
        "Проверяем, относятся ли два сообщения хотя бы к одному общему обращению.",
    ),
    "membership": (
        "Принадлежность",
        "Membership F1",
        "Сопоставляем обращения по максимальному пересечению множеств сообщений.",
    ),
    "commitment": (
        "Сроки",
        "F1 обещаний",
        "Должны совпасть обещание, срок, исход и подтверждающие реплики.",
    ),
    "repeat": (
        "Повторы",
        "F1 повторных запросов",
        "Важны и исходная передача данных, и запрос тех же данных оператором.",
    ),
    "rework": (
        "Исправления",
        "F1 повторных подач",
        "Для совпадения нужны все четыре звена от первой отправки до исправления.",
    ),
    "valid": (
        "Охват",
        "Принято чатов из 8",
        "После двух неудачных попыток чат исключается из отчёта. В оценке он остаётся с пустым прогнозом.",
    ),
    "p50_ms": (
        "Время",
        "Медиана времени на чат, с",
        "Время от старта до завершения обработки, включая повторные попытки. Меньше — быстрее.",
    ),
    "tokens": (
        "Токены",
        "Сумма токенов за 8 чатов",
        "Вход и выход по всем попыткам. Время и токены зависят от длины сообщений и ответов.",
    ),
}


def _read(directory: Path) -> dict | None:
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest["profile"] != "dev":
        return None
    sample = json.loads((directory / "metrics.json").read_text())["slices"]["synthetic"]
    if sample["attempted"] != 8 or sample["selected"] != 8:
        return None
    perf = sample["performance"]["product"]
    scores = sample["metrics"]["product"]["attempted"]["all"]
    model = manifest["model"]
    version = model["version"]
    return {
        "cohort": (
            manifest["input_hash"],
            manifest["reference_hash"],
            model["sha256"],
            manifest["machine"],
            model["context"],
            model["server"],
        ),
        "version": version.split("-")[0],
        "prompt": version,
        "date": manifest["started_at"],
        "commit": manifest["commit"],
        "run": manifest["run_id"],
        "scores": {
            key: scores[key]
            for key in METRICS
            if key in scores and isinstance(scores[key], dict) and "f1" in scores[key]
        },
        "values": {
            key: scores[key]["f1"]
            for key in METRICS
            if key in scores and isinstance(scores[key], dict) and "f1" in scores[key]
        }
        | {
            "valid": perf["valid"],
            "p50_ms": perf["p50_ms"] / 1000,
            "tokens": perf["input_tokens"] + perf["output_tokens"],
        },
        "input": perf["input_tokens"],
        "output": perf["output_tokens"],
        "retries": perf["retries"],
        "p95": perf["p95_ms"] / 1000,
    }


def history(root: Path, metric: str) -> dict:
    metric = metric if metric in METRICS else "event"
    rows = []
    for directory in root.glob("dev-*"):
        if (directory / "metrics.json").is_file() and (directory / "manifest.json").is_file():
            item = _read(directory)
            if item is not None:
                rows.append(item)
    rows.sort(key=lambda item: item["date"])
    if rows:
        rows = [row for row in rows if row["cohort"] == rows[-1]["cohort"]]
    maximum = 8 if metric == "valid" else 1
    if metric in {"p50_ms", "tokens"}:
        maximum = max((row["values"][metric] for row in rows), default=0)
    for row in rows:
        value = row["values"].get(metric)
        row["height"] = value / maximum * 100 if maximum and value is not None else None
        row["display"] = (
            "—"
            if value is None
            else f"{value:.3f}".replace(".", ",")
            if isinstance(value, float)
            else f"{value:,}".replace(",", " ")
        )
    return dict(rows=rows, metric=metric, metrics=METRICS, title="История экспериментов")
