FROM ghcr.io/astral-sh/uv:0.7.13 AS uv
FROM python:3.12-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --no-install-project && useradd --create-home --uid 10001 audit
COPY understory ./understory
COPY configs ./configs
COPY prompts ./prompts
COPY snapshots ./snapshots
COPY fixtures/mixed-50.csv fixtures/understory-demo.csv fixtures/rental.csv ./fixtures/
COPY --chown=audit:audit reports/latest ./reports/latest
USER audit
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["/app/.venv/bin/uvicorn","understory.web:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
