"""Export only bounded numeric observations. No prompt, output, ID or exception."""

import json
import logging
import os
from functools import lru_cache

from .model import VERSION

logger = logging.getLogger("understory")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
STAGES = {"import", "mask", "extract", "validate", "mine", "report", "reuse"}
MEASURES = {"ms", "input_tokens", "output_tokens", "invalid_json", "retries", "context"}


@lru_cache
def _client():
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider

    return Langfuse(
        public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
        secret_key=os.environ["LANGFUSE_SECRET_KEY"],
        base_url=os.environ["LANGFUSE_BASE_URL"],
        mask=lambda **kwargs: None,
        tracer_provider=TracerProvider(),
    )


def record(trace: list[dict], ok: int, excluded: int) -> None:
    counts = {"processed": ok, "excluded": excluded}
    rows = [
        (step["stage"], {k: v for k, v in step.items() if k in MEASURES and type(v) in (float, int)})
        for step in trace
        if step["stage"] in STAGES
    ]
    logger.info(json.dumps(dict(event="audit", version=VERSION, **counts, timings=rows)))
    if os.getenv("UNDERSTORY_LANGFUSE") != "1":
        return
    try:
        sink = _client()
        with sink.start_as_current_observation(name="audit", version=VERSION, metadata=counts):
            for stage, metrics in rows:
                with sink.start_as_current_observation(name=stage, metadata=metrics):
                    pass
    except Exception:
        logger.warning('{"event":"telemetry_unavailable"}')
