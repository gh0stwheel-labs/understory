# Understory engineering guide

[Quickstart](../README.md#quickstart) · [Benchmark results](results.md) · [Data flow](#architecture-and-data-flow) · [Privacy](#privacy-and-operations)

## Live chat on WebGPU

In the [live demo](https://gh0stwheel-labs.github.io/understory/en-live.html), “JEV-like” describes the way the model scores a set of choices. The browser runs [T-Decision 0.8B](https://huggingface.co/t-tech/T-Decision-1-0.8B-GGUF). It uses the last six messages and a summary of each case to [score the current turn](../understory/static/live/dialogue.js). If the model chooses to ignore the message, the app skips the action question.

The [runner](../understory/static/live/model.js) normalizes the scores across the [available options](../configs/live.json). Adding an action changes that set for one speaker role. A high score alone cannot establish that the right action was available. The benchmark results for file analysis cover a different pipeline.

Use Chrome with WebGPU and WebAssembly JSPI over HTTPS or localhost. The browser verifies the 1,055,569,792-byte GGUF by SHA-256 and caches it when possible. The [runtime build script](../scripts/build_webgpu.sh) reproduces the WebAssembly build on Apple Silicon.

## Native development and Metal

Use Python 3.12, uv, Make and curl. The artifact installer supports Apple Silicon and Linux x86-64/arm64 on compatible systems. macOS uses the command line developer tools for a kernel memory probe. Linux requires a compatible glibc, libcurl and OpenMP runtime. The [Compose deployment](deploy.md) packages the CPU runtime separately.

```sh
make setup
make test
make bench-smoke
make models
make server
```

Keep the local server running. In another terminal, from the repository root, run the following.

```sh
make model-smoke
make demo
```

Open [127.0.0.1:8000](http://127.0.0.1:8000). Run `make smoke` in a separate terminal to check liveness, model readiness, the start page, demos, preview ownership and deletion. The local launch binds to loopback. Use a modern browser on localhost or 127.0.0.1 so that Secure cookies work. For a remote machine use HTTPS. See [.env.example](../.env.example) for optional settings. The local commands read exported environment variables. Compose reads its env file.

## Input formats and CLI

- UTF-8 CSV accepts comma or semicolon, an optional BOM, quoted multiline fields and string IDs. Required columns are conversation_id, role and text. Optional fields are message_id, timestamp, reply_to and participant_id. Supported aliases are ticket_id, sender_type, body and created_at.
- TXT accepts customer, agent, Клиент, Менеджер and Оператор followed by a colon. Lines without a prefix continue the current message. A line containing three hyphens separates conversations.
- **Telegram Desktop** — export a single chat as JSON and select `result.json` in [Upload chats](http://127.0.0.1:8787/upload). Try the [sample export](../fixtures/result.json). Choose **Preview data** and assign customer and agent roles in order of first appearance. The importer reads the file locally without connecting to Telegram. Only plain text and text fragments are read. Media and service messages are counted and skipped.

Public compatibility outputs are deliberately limited to bundled fixture bytes. General CLI exports contain counts and bounded outcome fields. The CLI uses the same importer, cutoffs, validator and mining code as the web process. Evaluation scripts read references separately.

```sh
source .venv/bin/activate
python -m understory analyze fixtures/mixed-50.csv --as-of 2026-12-04T14:30:00+07:00 --cases-output /tmp/cases.json
python check_cases.py /tmp/cases.json
python -m understory analyze fixtures/understory-demo.csv --output /tmp/base.json
python -m understory analyze fixtures/understory-edited.csv --output /tmp/edit.json
python check_report.py /tmp/base.json /tmp/edit.json
python -m understory analyze fixtures/rental.csv --primary-output /tmp/rental.json
python check_discovery.py /tmp/rental.json
python -m understory analyze fixtures/result.json --roles '{"p1":"customer","p2":"agent"}'
```

An exact checker can exit nonzero on a valid but inaccurate model response. Compare the checker breakdown with the independent deterministic tests. Rebuilding public reports with `make snapshots` makes new local model calls and replaces the corresponding synthetic snapshot files. Preserve the original Git revision when comparing runs.

## Download an analysis

Choose **Download report** (Скачать отчёт) on the Processes or Chats page. On mobile, use the download icon next to the heading. Both formats cover the entire selected dataset in the current interface language, including routes on other pages and cases without a complete route.

- **PDF** includes a linked process index, counts, recommendations with references, individual process maps, the combined map and a case register. Each route shows its median duration and sample size when reliable times exist.
- **JSON** includes the same analysis, structured events, status evidence and recommendation references. In schema version 1, case IDs are one-based across the report. Message numbers are local to each chat. Each map has its own node and route IDs. A route’s `path` lists node IDs in order. `count` and `from_count` give the exact transition fraction. An `end` node marks a route ending before another branch continues.

The browser generates both files from the existing analysis. Downloading does not rerun the model. Files exclude message bodies, quotes, original chat IDs and session identifiers. They still contain process terms and dates. Deleting the upload or ending the session leaves downloaded copies on your device. The aggregate API remains separate.

The PDF writer loads the bundled [jsPDF 4.2.1](../understory/static/pdf/jsPDF-LICENSE.txt) and static regular and bold instances of [Manrope](../understory/static/Manrope-OFL.txt) on demand. It requires no third-party network requests.

## What counts as a route

The [dashboard adapter](../understory/web/dashboard.py) reads the same validated reports for uploads and bundled snapshots. It groups cases by the extracted process key. Within a case, each message contributes one step containing the set of actor, act and object triples. Only identical sequences share a route. Only identical prefixes share a map node. An early end is a separate branch. Cases with missing actions or intervening unassigned messages remain accessible outside the complete routes.

Use [Across processes](http://127.0.0.1:8787/demo/finance?view=actions) (“Общая схема”) to compare different services in one dataset. Each step uses the exact set of role and action pairs. The projection drops process and object keys only for grouping. Open a case for the original action objects and messages. A repeated action type can concern different objects.

The [process ontology](http://127.0.0.1:8787/ontology) indexes every observed process and its role, action and object combinations. Search labels or keys and filter by dataset. Each link opens the matching cases in one report. A case contributes once per combination even if it repeats. A new analysis is a separate dataset. The index is rebuilt from the public reports and the current owner’s available uploads on each visit. Deleted and expired uploads leave no permanent vocabulary.

The [display vocabulary](../understory/web/terms.json) gives noun phrases in both languages. Model-generated process and object keys are open-ended. Untranslated keys keep their original words with spaces in place of underscores. Chat text and case goals remain in their original language. Labels never define identity. Different model terms for equivalent actions can split detailed routes.

A repeated step alone does not establish a defect. Recommendations and deadline flags come from the existing detectors. Route medians use elapsed time between first and last steps in dated histories with at least two steps. See each route for the number of usable observations.

The checked-in reports are timestamped model results. Reading them requires no GPU, registration or external inference. Live edits and uploads require llama-server. A quickstart without a model can stop after setup and use `make demo` for read-only exploration of the supplied reports.

## Architecture and data flow

```mermaid
flowchart LR
    Web[FastAPI + Jinja] --> Import
    CLI[Local CLI] --> Import
    Import[Parse, validate roles, mask] --> Prefix[Whole history through cutoff]
    Prefix --> Q[Local Qwen via llama.cpp]
    Q --> V[Schema, coverage, exact evidence]
    V -->|validated cases| M[DFG and three deterministic detectors]
    V -->|invalid twice| E[Explicit exclusions]
    M --> Gate[Recheck facts and arithmetic]
    Gate --> Report[Owner report or public synthetic snapshot]
    E --> Report
    Web --> Meta[(SQLite or PostgreSQL counters)]
    V -. generic keys within this import .-> Prefix
    subgraph Offline evaluation
        Inputs[Masked public inputs] --> CLI
        Refs[Separated labels] --> Score[Scoring]
        Score --> Public[Allowlisted aggregates]
    end
    Report -. benchmark samples only .-> Score
```

One web worker owns expiring RAM state, a bounded in-process queue and a single active analysis. The model server is a separate local process with one slot. HTTP inference is asynchronous. The only persistent private service data are opaque keys, salted owners, lifecycle states, expiry and counters. Reports with quoted messages are owner-only and volatile. The application never loads the benchmark references.

### Case discovery

A conversation is a container. A case is a goal the customer can resolve or cancel independently. A message may belong to more than one goal. A new order may start another case in the same business process. Message references and entity markers are local to one chat. Unassignable messages stay visible. No timer splits the conversation.

Qwen reads all rows in one request with an initially empty catalog. A bounded set of validated generic keys can carry forward within an import. The positional decoding grammar projects back to [the strict schema](../configs/extraction.schema.json). The code checks membership, source speaker, exact quotes, offsets and status evidence. A failed generation has one full retry. Unusable chats are excluded explicitly. See [decoding experiments](decoding.md).

A directly-follows graph connects successive steps within each case and process. Simultaneous actions form a single step. Each node uses role, act and object type. Subjects distinguish instances locally. Edges retain transition frequencies, distinct supporting cases and both source positions. An unclear gap interrupts the path.

### Business signals

| Decision | Evidence and population | Proposed intervention and guardrail |
| --- | --- | --- |
| Who needs a reply? | A literal commitment, first substantive update about the same object and observation cutoff. Timeliness uses observed replies only. Pending, overdue without a visible answer and uncertain cases stay separate. | Check the operation and other channels before contacting anyone. Pilot reminders. Track on-time replies, repeat pings and observation coverage. |
| Did we ask twice? | Valid supply followed by another request for the same object. Confirmations and explicit defects are excluded. A narrower transfer control asks whether one ID was present at first contact. | Surface known fields to the operator. Track repeats per 100 eligible cases and wrong-order links. |
| Did a defect cause resubmission? | Provision, explicit rejection, request, new provision. An unfinished correction is separate. | Explain requirements at first request. Track resubmissions and unanswered initial requests. |

Dates must have a reliable offset. The default cutoff is the last reliable timestamp in each chat. An earlier explicit cutoff removes future messages **before** inference. For the 24-hour nonresponse observation, `--complete-window` additionally requires an explicit cutoff. Customer waiting time does not measure staff labor. No revenue, savings or causal effect is inferred. [Measurement definitions](mining.md) include the additional observational checks.

## Deployment

The public demo uses GitHub Pages. [The build](../scripts/pages.py) renders the same Jinja templates for both languages, every sample chat, case, process and ontology link. It exports only bundled examples, browser assets and public benchmark artifacts. The [workflow](../.github/workflows/pages.yml) deploys that directory on pushes to main. To preview after `make setup`, run `make pages` then `.venv/bin/python -m http.server 18784 --bind 127.0.0.1 --directory build`. Open [the project subpath](http://127.0.0.1:18784/understory/). Run `BROWSER_CHANNEL=chrome .venv/bin/python scripts/check_pages.py` with Chrome installed.

For a private live deployment, the following is a **proposed single-host topology**. The CPU Compose stack was exercised locally. No Hetzner instance was provisioned and no Dokploy production deployment or SLA is claimed.

```mermaid
flowchart LR
    Git[GitHub main] -->|source| Dokploy
    Browser -->|HTTPS| Traefik
    subgraph VPS[Hetzner VPS]
        Dokploy -->|Compose| App[FastAPI · one worker]
        Traefik -->|8000| App
        App -->|private| DB[(PostgreSQL 17)]
        App -->|private| Llama[llama.cpp · one CPU slot]
        Llama --> Model[Read-only GGUF]
    end
```

An 8 vCPU, 16 GiB Linux machine is a candidate for load testing. Measure cold start, p95 and peak memory on that host before committing to a plan. Keep model storage outside the checkout. Use [Dokploy with Traefik](dokploy.md) or [standalone Compose with Caddy](deploy.md) for HTTPS, network isolation, secrets, health checks and rollback. Keep database and model ports private.

## Langfuse

The web app exposes no benchmark pages or downloads. For local review, open `reports/latest/index.html` after generating a report. The [benchmark guide](../bench/README.md) describes the files and cohorts.

Export `UNDERSTORY_LANGFUSE=1`, `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` in the environment of each process that should export measurements. Restart the web worker after changing its environment. A separate benchmark shell needs its own settings. Export is off by default.

- Live analyses emit an `audit` trace with processed and excluded counts. Stage events carry measured milliseconds, token counts, retries, invalid JSON counts and context size when available. Opening an existing example performs no inference.
- Publishing a report, for example with `python -m bench report --profile quick` after a quick run, emits a `benchmark` trace versioned by the public run ID. Each publication creates a new trace. Check the [manifest](../reports/latest/manifest.json) for coverage and completion before comparing runs.
- Event metadata under `<source>.<mode>.<metric>` comes from `attempted.all` and includes TP, FP, FN, support, precision, recall and F1 when defined. For example, compare `synthetic.product.event` with `slices.synthetic.metrics.product.attempted.all.event` in the matching metrics file. `performance.<mode>` includes available sample counts, token counts, retries and latency in milliseconds. Missing values stay absent. Message text, prompts and model responses are excluded.

## Privacy and operations

The [local Compose check](../experiments/verification/compose.json) on an ARM Linux VM covered Caddy TLS with a local CA, PostgreSQL, an actual CPU generation, cross-session denial, log and export canaries and immediate deletion. One two-turn request took 45.432 s in the model stage with 1,793 input and 172 output tokens. The host was also processing native regression cases. This is a single functional check. Target VPS capacity remains unverified.

Public demos and uploads are intended for synthetic or previously de-identified material. Format-based masking and local model redactions are incomplete. Names, atypical identifiers, or sensitive facts can remain visible in an owner session. The raw upload and reverse mapping are never written to persistent application storage. Default limits are 2 MiB, 200 conversations, 5,000 messages and 4,000 characters per message. Use “Удалить данные” or let the session expire after 60 minutes. On restart re-import the data.

The web adapter enforces owner checks, Secure HttpOnly cookies, CSRF tokens, rate and queue limits, and output escaping. No link or attachment from a conversation is fetched. Optional Langfuse receives numeric stage measurements through an isolated tracer. The same timings are available locally without credentials. [Deployment and rollback](deploy.md) cover HTTPS, network isolation and operating limits.

## Design decisions and trade-offs

- **One local model.** [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) targets a small bilingual installation with constrained generation. The [Unsloth GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9) is UD-Q4_K_XL, Apache-2.0, SHA-256 `4bbe1f2f8ebe69fad3be8e15d69f220b06448a9dd26f82d7d81cce88ebfc39fd`. The [server](https://github.com/ggml-org/llama.cpp/releases/tag/b13808) uses temperature 0, seed 42, one slot, disabled prompt caching and no context shifting. The measured setup uses 32,768 context tokens with 8,192 reserved for output. Different runtimes and hardware can still change predictions.
- **Whole histories.** This preserves cross-topic replies and returns after a pause. Long inputs can exceed context or output capacity. There is no silent truncation, retrieval or remote fallback.
- **Deterministic measurement.** A model proposes semantics. Code computes time, case populations and evidence. Inspectable arithmetic can still describe the wrong event if the model misunderstood it.
- **No fine-tuning.** This iteration has no independent expert labels of business goals in real support traffic. Public regressions are visible during development. Tuning weights on these examples would make the demonstration less informative.
- **Automatic labels have limits.** Human IRC links describe discussion structure. Mixed history origin is a construction fact. Synthetic event truth describes controlled scenarios. A reply graph is an indirect proxy. Agreement between two teachers is conditional on agreement and can inherit shared errors. A separate judge can review claims but cannot validate operational impact.

## Future work

Collect a permitted, unseen sample of real support histories. Freeze a double-annotation guide, adjudicate disputed units, report agreement and evaluate on untouched conversations. Measure the proposed reminder policy in a controlled pilot with a predeclared observation window, coverage and wrong-recipient guardrails. Revisit model capacity, long-context strategy or fine-tuning only with a documented failure analysis.
