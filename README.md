# Understory

**[Open the interactive demo](https://gh0stwheel-labs.github.io/understory/)** · [Русская версия](https://gh0stwheel-labs.github.io/understory/ru.html) · [Watch a local run](#from-csv-to-report) · [Benchmark report](https://gh0stwheel-labs.github.io/understory/benchmarks/en.html) · [Run locally](#quickstart)

An agent replied at 10:11, but the reply concerned rent. The promised transfer update was due at 10:30 and arrived at 10:47. [Inspect the 17-minute delay](https://gh0stwheel-labs.github.io/understory/en-mixed-process-0.html) in the process map and follow the finding to the chat. One message belongs to both requests.

**[Live chat](https://gh0stwheel-labs.github.io/understory/en-live.html) · [Живой чат](https://gh0stwheel-labs.github.io/understory/ru-live.html)** runs T-Decision 0.8B in your browser. Use Chrome with WebGPU and WebAssembly JSPI. Choose **Download and run** or open the [pinned GGUF](https://huggingface.co/t-tech/T-Decision-1-0.8B-GGUF/resolve/03bbed48a65b0df9afcba4e767935ca888fa46e3/T-Decision-1-0.8B-Q5_K_M.gguf?download=true) from disk. The browser verifies all 1,055,569,792 bytes by SHA-256 and caches the model when possible. Write both sides of a conversation to see probabilities over the available cases and actions. Messages stay in the tab.

GitHub Pages also serves three precomputed Qwen analyses of synthetic conversations. Explore branches, switch languages and download PDF or JSON directly in your browser. File uploads and edits run in the local application.

**Which support processes recur, where do their paths diverge and which steps need attention?**

Understory audits exported Russian and English support histories. It follows parallel customer goals through interruptions, extracts a case-local event log and turns verified evidence into three operational checks. A missed update, a request for information the customer already supplied and a correction after an explicit defect each lead back to the source messages. Nothing is sent to customers.

The interface opens in English by default. Switch to Russian in the header. The browser remembers your language choice. The bundled examples are synthetic. File analysis uses one local Qwen model. Python computes route groups, timings and recommendations. The browser builds a prefix tree and counts the cases at each step.

## Try the product

Use the [five-minute walkthrough](docs/demo.md) to demonstrate one operational decision and one concrete model failure. The [release checks](docs/verification.md) document what was reproduced locally and what still needs a deployment target.

Start at [Home](http://127.0.0.1:8787/) to paste text, upload a file or download a sample CSV. Open the [financial services dashboard](http://127.0.0.1:8787/demo/finance) and choose a process. Select any step or branch to see the relevant cases. “Весь чат” restores the surrounding chat. “Маршруты” lists every distinct sequence. “Все пути” expands a paged map. The numbers on steps cover the entire process even when only some branches are visible.

Switch datasets in the header to explore [interleaved requests](http://127.0.0.1:8787/demo/mixed) or [car rentals](http://127.0.0.1:8787/demo/rental). [Upload de-identified chats](http://127.0.0.1:8787/upload) or choose “Изменить чаты” to rerun a report. Completed uploads remain in the same session’s dataset menu until deleted, expired or the server restarts. Benchmark results are in [Evaluation](#measured-results).

### From CSV to report

The customer said “Small, please.” At 11:30, 28 minutes later, the agent asked for the size again. This Playwright walkthrough follows four synthetic print shop chats through the local Docker app. It condenses the wait for Qwen and shows both downloads at the end.

![Upload a print shop CSV, review the import, follow local inference, explore process routes and download JSON and PDF reports](docs/images/printing.gif)

1. Follow the [quickstart](#quickstart) to run `make up`. Open [Upload chats](http://127.0.0.1:8787/upload), select [fixtures/custom-printing.csv](fixtures/custom-printing.csv) from your clone and choose **Preview data**.
2. Check that the preview shows **4 chats**, **22 messages** and both customer and agent roles. Choose **Run analysis**.
3. Open **Routes** to compare the paths. This run found one process with four routes. Select **Repeated request** and open **Chat 3** to verify messages 3 and 4. Check whether policy requires reconfirmation before changing the workflow.
4. Choose **Download report** to save the PDF and JSON separately. The last frame shows the first PDF page and the JSON totals.

### Download an analysis

Choose **Download report** (Скачать отчёт) on the Processes or Chats page. On mobile, use the download icon next to the heading. Both formats cover the entire selected dataset in the current interface language, including routes on other pages and cases without a complete route.

- **PDF** includes a linked process index, counts, recommendations with references, individual process maps, the combined map and a case register. Each route shows its median duration and sample size when reliable times exist.
- **JSON** includes the same analysis, structured events, status evidence and recommendation references. In schema version 1, case IDs are one-based across the report. Message numbers are local to each chat. Each map has its own node and route IDs. A route’s `path` lists node IDs in order. `count` and `from_count` give the exact transition fraction. An `end` node marks a route ending before another branch continues.

The browser generates both files from the existing analysis. Downloading does not rerun the model. Files exclude message bodies, quotes, original chat IDs and session identifiers. They still contain process terms and dates. Deleting the upload or ending the session leaves downloaded copies on your device. The aggregate API remains separate.

The PDF writer loads the bundled [jsPDF 4.2.1](understory/static/pdf/jsPDF-LICENSE.txt) and static regular and bold instances of [Manrope](understory/static/Manrope-OFL.txt) on demand. It requires no third-party network requests.

### What counts as a route

The [dashboard adapter](understory/web/dashboard.py) reads the same validated reports for uploads and bundled snapshots. It groups cases by the extracted process key. Within a case, each message contributes one step containing the set of actor, act and object triples. Only identical sequences share a route. Only identical prefixes share a map node. An early end is a separate branch. Cases with missing actions or intervening unassigned messages remain accessible outside the complete routes.

Use [Across processes](http://127.0.0.1:8787/demo/finance?view=actions) (“Общая схема”) to compare different services in one dataset. Each step uses the exact set of role and action pairs. The projection drops process and object keys only for grouping. Open a case for the original action objects and messages. A repeated action type can concern different objects.

The [process ontology](http://127.0.0.1:8787/ontology) indexes every observed process and its role, action and object combinations. Search labels or keys and filter by dataset. Each link opens the matching cases in one report. A case contributes once per combination even if it repeats. A new analysis is a separate dataset. The index is rebuilt from the public reports and the current owner’s available uploads on each visit. Deleted and expired uploads leave no permanent vocabulary.

The [display vocabulary](understory/web/terms.json) gives noun phrases in both languages. Model-generated process and object keys are open-ended. Untranslated keys keep their original words with spaces in place of underscores. Chat text and case goals remain in their original language. Labels never define identity. Different model terms for equivalent actions can split detailed routes.

A repeated step alone does not establish a defect. Recommendations and deadline flags come from the existing detectors. Route medians use elapsed time between first and last steps in dated histories with at least two steps. See each route for the number of usable observations.

The checked-in reports are timestamped model results. Reading them requires no GPU, registration or external inference. Live edits and uploads require llama-server. A quickstart without a model can stop after setup and use `make demo` for read-only exploration of the supplied reports.

## Quickstart

Install Docker with Compose v2, Git, Make, curl and OpenSSL. On macOS start Docker Desktop first. From a terminal on macOS or Linux run

```sh
git clone https://github.com/gh0stwheel-labs/understory.git
cd understory
make up
```

Open **[http://127.0.0.1:8787](http://127.0.0.1:8787)** once the readiness check succeeds. Try [an editable financial example](http://127.0.0.1:8787/demo/finance) or [upload a de-identified conversation](http://127.0.0.1:8787/upload). The walkthrough below also uses port 8000 for the optional native installation.

The first run downloads the pinned GGUF from Hugging Face, verifies its SHA-256, builds the CPU runtime and app, creates a random local database password and starts PostgreSQL. Only the web port is published, on loopback. Remote telemetry is disabled in this profile. No API key or host Python installation is required. Use `make up LOCAL_PORT=8788` to change the port. Stop with `make down`. The model, database volume and corresponding password in `.local/local-db-password` persist. In-memory uploads and sessions expire on restart.

### Native development and Metal

Use Python 3.12, uv, Make and curl. The artifact installer supports Apple Silicon and Linux x86-64/arm64 on compatible systems. macOS uses the command line developer tools for a kernel memory probe. Linux requires a compatible glibc, libcurl and OpenMP runtime. The [Compose deployment](docs/deploy.md) packages the CPU runtime separately.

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

Open [127.0.0.1:8000](http://127.0.0.1:8000). Run `make smoke` in a separate terminal to check liveness, model readiness, the start page, demos, preview ownership and deletion. The local launch binds to loopback. Use a modern browser on localhost or 127.0.0.1 so that Secure cookies work. For a remote machine use HTTPS. See [.env.example](.env.example) for optional settings. The local commands read exported environment variables. Compose reads its env file.

### Input formats and CLI

- UTF-8 CSV accepts comma or semicolon, an optional BOM, quoted multiline fields and string IDs. Required columns are conversation_id, role and text. Optional fields are message_id, timestamp, reply_to and participant_id. Supported aliases are ticket_id, sender_type, body and created_at.
- TXT accepts customer, agent, Клиент, Менеджер and Оператор followed by a colon. Lines without a prefix continue the current message. A line containing three hyphens separates conversations.
- **Telegram Desktop** — export a single chat as JSON and select `result.json` in [Upload chats](http://127.0.0.1:8787/upload). Try the [sample export](fixtures/result.json). Choose **Preview data** and assign customer and agent roles in order of first appearance. The importer reads the file locally without connecting to Telegram. Only plain text and text fragments are read. Media and service messages are counted and skipped.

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

## Deployment

The public demo uses GitHub Pages. [The build](scripts/pages.py) renders the same Jinja templates for both languages, every sample chat, case, process and ontology link. It exports only bundled examples, browser assets and public benchmark artifacts. The [workflow](.github/workflows/pages.yml) deploys that directory on pushes to main. To preview after `make setup`, run `make pages` then `.venv/bin/python -m http.server 18784 --bind 127.0.0.1 --directory build`. Open [the project subpath](http://127.0.0.1:18784/understory/). Run `BROWSER_CHANNEL=chrome .venv/bin/python scripts/check_pages.py` with Chrome installed.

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

An 8 vCPU, 16 GiB Linux machine is a candidate for load testing. Measure cold start, p95 and peak memory on that host before committing to a plan. Keep model storage outside the checkout. Use [Dokploy with Traefik](docs/dokploy.md) or [standalone Compose with Caddy](docs/deploy.md) for HTTPS, network isolation, secrets, health checks and rollback. Keep database and model ports private.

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

Qwen reads all rows in one request with an initially empty catalog. A bounded set of validated generic keys can carry forward within an import. The positional decoding grammar projects back to [the strict schema](configs/extraction.schema.json). The code checks membership, source speaker, exact quotes, offsets and status evidence. A failed generation has one full retry. Unusable chats are excluded explicitly. See [decoding experiments](docs/decoding.md).

A directly-follows graph connects successive steps within each case and process. Simultaneous actions form a single step. Each node uses role, act and object type. Subjects distinguish instances locally. Edges retain transition frequencies, distinct supporting cases and both source positions. An unclear gap interrupts the path.

### Business signals

| Decision | Evidence and population | Proposed intervention and guardrail |
| --- | --- | --- |
| Who needs a reply? | A literal commitment, first substantive update about the same object and observation cutoff. Timeliness uses observed replies only. Pending, overdue without a visible answer and uncertain cases stay separate. | Check the operation and other channels before contacting anyone. Pilot reminders. Track on-time replies, repeat pings and observation coverage. |
| Did we ask twice? | Valid supply followed by another request for the same object. Confirmations and explicit defects are excluded. A narrower transfer control asks whether one ID was present at first contact. | Surface known fields to the operator. Track repeats per 100 eligible cases and wrong-order links. |
| Did a defect cause resubmission? | Provision, explicit rejection, request, new provision. An unfinished correction is separate. | Explain requirements at first request. Track resubmissions and unanswered initial requests. |

Dates must have a reliable offset. The default cutoff is the last reliable timestamp in each chat. An earlier explicit cutoff removes future messages **before** inference. For the 24-hour nonresponse observation, `--complete-window` additionally requires an explicit cutoff. Customer waiting time does not measure staff labor. No revenue, savings or causal effect is inferred. [Measurement definitions](docs/mining.md) include the additional observational checks.

## Evaluation

See [Understory-Bench](bench/README.md) for pinned data preparation, task definitions, reproducibility, resume behavior and comparison commands. [Source cards](bench/DATA.md) describe licenses and permitted claims. The protocol separates case discovery, extraction at fixed boundaries, rules at known events and end-to-end inference. Discovery and end-to-end share one actual response. One-chat grouping, collapsing extracted cases and taking the next agent reply each change one decision. There is no combined quality percentage.

The following bounded run covers the demo scope with the two pinned public sources and no TWCS file. The limits select histories by position in this specific preparation. A fresh run skips the 100- and 200-turn diagnostics. The saved quick report also retains measurements completed before the cutoff.

```sh
make bench-prepare
make bench-dev
make benchmark BENCH_LIMIT=42
.venv/bin/python -m bench report --profile quick
make bench-full BENCH_LIMIT=226
make report
```

Use the same checkout and model configuration throughout the test. The quick profile is a subset of full. Matching predictions are reused by content and configuration hash. `make report` needs no inference. [Independent labeling and judging](docs/independent.md) are off by default. No private import can be selected for these tasks.

### Measured results

Inspect the machine-readable [full](reports/full-6ab7ec2e3627/metrics.json) and [quick](reports/quick-6ab7ec2e3627/metrics.json) tables. Both use configuration `6ab7ec2e3627` and Qwen prompt `v17-a3fe43664e`. Scores below are micro F1 rounded to three decimal places. Counts are exact. These numbers measure agreement with specified reference tasks. There is no independent expert evaluation of business outcomes in real customer traffic.

**Bilingual synthetic test.** All 100 histories completed, including the 12 cached quick observations. The generator produced 50 Russian and 50 English scenarios. They include paired variants and translations, so the 100 histories are not statistically independent. Only 14 contained multiple goals. On those 14 histories Membership F1 was **0.974 versus 0.684** for one case per chat. The all-history comparison was 0.995 versus 0.938.

| Product task | TP | FP | FN | F1 |
| --- | ---: | ---: | ---: | ---: |
| Exact case | 110 | 3 | 4 | 0.969 |
| Events | 364 | 59 | 32 | 0.889 |
| Events on shared turns only | 2 | 6 | 6 | 0.250 |
| Commitment outcomes | 40 | 4 | 4 | 0.909 |
| Unanswered overdue queue | 14 | 0 | 2 | 0.933 |
| Redundant requests | 17 | 4 | 1 | 0.872 |
| Document correction cycles | 18 | 0 | 0 | 1.000 |

The shared-turn subset overlaps the event row. Its low score is a material limitation for interleaved histories. Russian and English event F1 were 0.883 and 0.894. Fixing memberships at the reference partition yielded event F1 of 0.901. With reference events, all three rule detectors reached F1 of 1.000. Replacing the update rule with the next agent reply reduced commitment F1 from 0.909 to 0.636. Merging already extracted cases added 20 cross-case transitions and did not change the episode counts in this sample. All 63 candidate cards passed the internal evidence gate. The gate checks consistency with extracted events, so it can pass incorrect interpretations.

**Case discovery by source.** Full covered 226 histories in 430 tasks. These include the reusable quick observations. In the table, both baseline columns assign the whole history to one case.

| Source and label type | Histories | Pairwise F1 | Baseline | Membership F1 | Baseline | Product p50 / p95, s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Controlled scenarios, generated truth | 100 | 0.997 | 0.938 | 0.995 | 0.938 | 10.549 / 15.549 |
| Ubuntu IRC, human discussion links | 100 | 0.658 | 0.399 | 0.674 | 0.402 | 11.489 / 12.447 |
| SGD, simulated dialogue origin | 24 | 0.822 | 0.669 | 0.868 | 0.590 | 41.166 / 79.477 |
| 50-turn stress, generated truth | 2 | 0.919 | 0.919 | 0.920 | 0.920 | 67.655 / 71.384 |

On the 100 IRC windows, Exact Case F1 is only 0.261. At least one incorrect merge occurred in 93 windows and at least one split or omission in 97. IRC tests discussion structure in a multi-party channel. It cannot validate business alerts.

**Throughput.** Apple M3 Pro, 12 logical cores, 36 GiB, native llama.cpp with Metal. The 100 product calls across 388 synthetic turns consumed 192,247 input and 19,906 output tokens, with no retries or invalid JSON on this slice. Generation throughput was 29.793 tokens/s. Peak process physical footprint through these observations was 5,133,211,648 bytes, a lifetime kernel high-water mark that includes earlier warmup. It is distinct from RSS. The 32k server took 1.274 s from process launch to first successful health check with a warm file cache. The initial 16k launch took 16.551 s. The [mixed fixture](snapshots/mixed.json) used 4,098 input and 2,046 output tokens and took 111.008 s in the extraction stage.

**Coverage.** No licensed TWCS copy was configured. The 100 random, 100 challenge and 300 mixed support inputs are unavailable. No other source fills those slots. The SGD mixtures and length stress tests are auxiliary. The [quick manifest](reports/quick-6ab7ec2e3627/manifest.json) records 81 of 82 tasks. Generation on the final 200-turn fixed-membership control was interrupted. Completed long observations remain in quick. The published full profile stops before the four 100- and 200-turn histories. To reproduce the bounded scope with these source revisions, see [the benchmark guide](bench/README.md). Both reports retain partial status.

**Stability.** On the 12 synthetic quick examples, changing technical IDs, repeating the same input and comparing a prefix with an as-of cutoff yielded 36 successful pairs. No input hashes or normalized outcome signatures differed within a pair. All five [public interventions](experiments/verification/regression-counterfactuals.json) passed. Two of the [12 edge cases](experiments/verification/regression-edges.json) failed. Qwen assigned a turn that should have remained ambiguous between two orders. It also missed the intended announcement of a future check. Stability alone does not establish correctness.

### Regression and error analysis

The [mixed snapshot](snapshots/mixed.json) passed every field of `check_cases.py`. The 50 unique messages have 51 memberships. The overdue case and the late case have different evidence. One was still unanswered in this channel at the cutoff. The other received a reply 17 minutes late.

The [finance snapshot](snapshots/finance.json) has eight transfer status cases, six eligible first references and three repeats. Editing the first chat to remove its ID produced 2/5 on a live rerun with the other 11 results reused. Asking for the operation time instead produced 2/6. These are open regression cases. No observed difference represents measured financial savings.

The [rental snapshot](snapshots/rental.json) illustrates an error missed by the citation checks. In R05 and R06, Qwen labels a passport request as a driving licence request. The graph exposes the source turns under each transition. Of 32 messages all received a primary action, yet action-pair F1 is 0.444 (18 TP, 20 FP, 25 FN) and transition-pair F1 is 0.500 (7 TP, 8 FP, 6 FN). Prior terminology from the same import may influence later classifications. Establishing that cause would require a separate catalog ablation.

**Why a high pair score can hide the wrong decision.** In both separate 50-turn stress histories, 46 positions belong to the pricing conversation and four to the other goal. The product merged them. Pairwise F1 was 0.919, exactly the one-chat baseline. Zero of four cases matched exactly. Zero of two expected commitment outcomes matched end to end, versus two of two with the supplied case memberships. The task also exposes a scoring limitation. Qwen repeatedly used `detail_cost` and `part_cost` where the frozen label was `price`. The object map had no such entries. Those differences count as errors even if a reviewer might accept the interpretation. The map was kept frozen.

### Development history

Four archived runs attempted all eight synthetic development histories with matching input and reference hashes, weights, server build, context and host configuration. The table counts event matches across all attempts, including rejected histories. Each link opens the full metrics. These examples were visible during prompt development.

| Prompt | True positives | False positives | False negatives | Input tokens | Output tokens | Retries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [v11-c233b52617](reports/dev-25c70c60709c/metrics.json) | 24 | 12 | 10 | 15049 | 2117 | 2 |
| [v15-6fb025f97e](reports/dev-31c273a244d6/metrics.json) | 21 | 22 | 13 | 16195 | 2300 | 2 |
| [v16-9bceba8c94](reports/dev-63c6adb92a0b/metrics.json) | 26 | 10 | 8 | 17463 | 2257 | 1 |
| [v17-a3fe43664e](reports/dev-6ab7ec2e3627/metrics.json) | 28 | 15 | 6 | 15513 | 1846 | 0 |

The [first open-fixture response](experiments/baseline/mixed.json) used 2,721 input tokens and 1,291 output tokens in 48.427 s. It passed JSON Schema validation but grouped the first 20 messages into the transfer case, including unrelated rental turns. It also failed exact evidence checking. The [decoding notes](docs/decoding.md) describe how subsequent versions constrained evidence and case membership. Some changes improved one metric while hurting another. In particular, v15 recovered all eight synthetic partitions while missing both expected redundant requests. V16 recovered the requests but failed validation on one entire history. These are development outcomes.

The [16k tokenizer probe](experiments/v8/context-16k.json) counted 10,639 input tokens for 200 repeated messages. With 8,192 tokens reserved this exceeded 16,384. A [32k probe](experiments/context-32k.json) on a later prompt counted 10,827 and allowed the reserve. These probes measure capacity only. Generation and scoring on the independent long histories are reported separately.

### Langfuse

The web app exposes no benchmark pages or downloads. For local review, open `reports/latest/index.html` after generating a report. The [benchmark guide](bench/README.md) describes the files and cohorts.

Export `UNDERSTORY_LANGFUSE=1`, `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` in the environment of each process that should export measurements. Restart the web worker after changing its environment. A separate benchmark shell needs its own settings. Export is off by default.

- Live analyses emit an `audit` trace with processed and excluded counts. Stage events carry measured milliseconds, token counts, retries, invalid JSON counts and context size when available. Opening an existing example performs no inference.
- Publishing a report, for example with `python -m bench report --profile quick` after a quick run, emits a `benchmark` trace versioned by the public run ID. Each publication creates a new trace. Check the [manifest](reports/latest/manifest.json) for coverage and completion before comparing runs.
- Event metadata under `<source>.<mode>.<metric>` comes from `attempted.all` and includes TP, FP, FN, support, precision, recall and F1 when defined. For example, compare `synthetic.product.event` with `slices.synthetic.metrics.product.attempted.all.event` in the matching metrics file. `performance.<mode>` includes available sample counts, token counts, retries and latency in milliseconds. Missing values stay absent. Message text, prompts and model responses are excluded.

## Privacy and operations

The [local Compose check](experiments/verification/compose.json) on an ARM Linux VM covered Caddy TLS with a local CA, PostgreSQL, an actual CPU generation, cross-session denial, log and export canaries and immediate deletion. One two-turn request took 45.432 s in the model stage with 1,793 input and 172 output tokens. The host was also processing native regression cases. This is a single functional check. Target VPS capacity remains unverified.

Public demos and uploads are intended for synthetic or previously de-identified material. Format-based masking and local model redactions are incomplete. Names, atypical identifiers, or sensitive facts can remain visible in an owner session. The raw upload and reverse mapping are never written to persistent application storage. Default limits are 2 MiB, 200 conversations, 5,000 messages and 4,000 characters per message. Use “Удалить данные” or let the session expire after 60 minutes. On restart re-import the data.

The web adapter enforces owner checks, Secure HttpOnly cookies, CSRF tokens, rate and queue limits, and output escaping. No link or attachment from a conversation is fetched. Optional Langfuse receives numeric stage measurements through an isolated tracer. The same timings are available locally without credentials. [Deployment and rollback](docs/deploy.md) cover HTTPS, network isolation and operating limits.

## Design decisions and trade-offs

- **One local model.** [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) targets a small bilingual installation with constrained generation. The [Unsloth GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9) is UD-Q4_K_XL, Apache-2.0, SHA-256 `4bbe1f2f8ebe69fad3be8e15d69f220b06448a9dd26f82d7d81cce88ebfc39fd`. The [server](https://github.com/ggml-org/llama.cpp/releases/tag/b13808) uses temperature 0, seed 42, one slot, disabled prompt caching and no context shifting. The measured setup uses 32,768 context tokens with 8,192 reserved for output. Different runtimes and hardware can still change predictions.
- **Whole histories.** This preserves cross-topic replies and returns after a pause. Long inputs can exceed context or output capacity. There is no silent truncation, retrieval or remote fallback.
- **Deterministic measurement.** A model proposes semantics. Code computes time, case populations and evidence. Inspectable arithmetic can still describe the wrong event if the model misunderstood it.
- **No fine-tuning.** This iteration has no independent expert labels of business goals in real support traffic. Public regressions are visible during development. Tuning weights on these examples would make the demonstration less informative.
- **Automatic labels have limits.** Human IRC links describe discussion structure. Mixed history origin is a construction fact. Synthetic event truth describes controlled scenarios. A reply graph is an indirect proxy. Agreement between two teachers is conditional on agreement and can inherit shared errors. A separate judge can review claims but cannot validate operational impact.

## Future work

Collect a permitted, unseen sample of real support histories. Freeze a double-annotation guide, adjudicate disputed units, report agreement and evaluate on untouched conversations. Measure the proposed reminder policy in a controlled pilot with a predeclared observation window, coverage and wrong-recipient guardrails. Revisit model capacity, long-context strategy or fine-tuning only with a documented failure analysis.
