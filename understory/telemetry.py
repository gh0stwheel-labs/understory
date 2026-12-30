"""Export only bounded numeric observations. No prompt, output, ID or exception."""

import json
import logging
import math
import os
from functools import lru_cache

from .model import VERSION

logger = logging.getLogger("understory")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
STAGES = {"import", "mask", "extract", "validate", "mine", "report", "reuse"}
MEASURES = {"ms", "input_tokens", "output_tokens", "invalid_json", "retries", "context"}
COUNTS = {"processed", "excluded"}
QUALITY = {"tp", "fp", "fn", "support", "precision", "recall", "f1"}
PERFORMANCE = MEASURES | {"p50_ms", "p95_ms", "wall_ms", "valid", "n", "messages"}


def _numbers(data: dict, allowed: set[str]) -> dict:
    return {
        key: value
        for key, value in data.items()
        if key in allowed
        and (type(value) is int or (type(value) is float and math.isfinite(value)))
        and value >= 0
    }


def _mask(*, data: object, **_) -> dict | None:
    """Langfuse applies the same callback to metadata, input and output."""
    return (_numbers(data, PERFORMANCE | QUALITY | COUNTS) or None) if isinstance(data, dict) else None


@lru_cache
def _client():
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider

    return Langfuse(
        public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
        secret_key=os.environ["LANGFUSE_SECRET_KEY"],
        base_url=os.environ["LANGFUSE_BASE_URL"],
        mask=_mask,
        tracer_provider=TracerProvider(),
    )


def record(trace: list[dict], ok: int, excluded: int) -> None:
    counts = _numbers({"processed": ok, "excluded": excluded}, COUNTS)
    rows = [(step["stage"], _numbers(step, MEASURES)) for step in trace if step["stage"] in STAGES]
    logger.info(json.dumps(dict(event="audit", version=VERSION, **counts, timings=rows)))
    if os.getenv("UNDERSTORY_LANGFUSE") != "1":
        return
    try:
        sink = _client()
        with sink.start_as_current_observation(name="audit", version=VERSION, metadata=counts):
            # These are measured durations collected before export. A new span
            # around an already finished stage would time the exporter itself.
            for stage, metrics in rows:
                sink.create_event(name=stage, metadata=metrics)
    except Exception:
        logger.warning('{"event":"telemetry_unavailable"}')


def record_benchmark(run_id: str, events: list[tuple[str, dict]]) -> None:
    """Only called with public run names and fixed event names from bench.report."""
    if os.getenv("UNDERSTORY_LANGFUSE") != "1":
        return
    try:
        sink = _client()
        with sink.start_as_current_observation(name="benchmark", version=run_id, metadata={}):
            for name, values in events:
                if metrics := _numbers(values, QUALITY | PERFORMANCE):
                    sink.create_event(name=name, metadata=metrics)
    except Exception:
        logger.warning('{"event":"telemetry_unavailable"}')
