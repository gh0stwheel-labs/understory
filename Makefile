PY = .venv/bin/python
export PYTHONUNBUFFERED=1
SHELL=/bin/sh

.PHONY: up down pages
up:
	sh scripts/local.sh up

down:
	sh scripts/local.sh down

pages:
	$(PY) -m scripts.pages

.PHONY: setup models server model-smoke demo snapshots lint test smoke bench-smoke bench-prepare bench-dev benchmark bench-full bench-label bench-judge report regression

setup:
	uv sync --frozen --python 3.12

models:
	$(PY) scripts/download.py

server:
	$(PY) scripts/server.py

model-smoke:
	$(PY) -m understory model-smoke

snapshots:
	$(PY) -m understory snapshot

demo:
	$(PY) -m uvicorn understory.web:app --host 127.0.0.1 --port 8000 --no-access-log

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

smoke:
	$(PY) scripts/smoke.py

bench-prepare:
	$(PY) -m bench prepare --download

bench-dev:
	$(PY) -m bench dev

bench-smoke:
	$(PY) -m pytest -q tests/test_mining* tests/test_bench* tests/test_independent.py tests/test_pipeline.py tests/test_regression.py
	$(PY) -m bench smoke

benchmark:
	$(PY) -m bench quick $(if $(BENCH_LIMIT),--limit $(BENCH_LIMIT))
	$(PY) -m bench.regression --counterfactuals

bench-full:
	$(PY) -m bench full $(if $(BENCH_LIMIT),--limit $(BENCH_LIMIT))

bench-label:
	$(PY) -m bench.independent label

bench-judge:
	$(PY) -m bench.independent judge

report:
	$(PY) -m bench report

regression:
	$(PY) -m bench.regression
