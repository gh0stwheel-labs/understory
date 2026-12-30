# Single-host deployment and rollback

The Compose stack runs Caddy, a single FastAPI worker, PostgreSQL and a private CPU llama-server. Only Caddy publishes ports. The local Python quickstart uses SQLite and the native llama.cpp binary instead. A system with eight vCPUs and 16 GiB is a candidate target, not a measured capacity guarantee. Measure it with the actual distribution of histories before offering an SLA.

## Prerequisites

Use a dedicated Linux host with Docker Engine, Compose v2, curl, Python 3.12, uv, and enough free disk for both images and weights. Point an authorized domain at the host. Open inbound TCP 80 and 443 to Caddy. Restrict administrative access separately. Do not expose port 8080, 8000, 5432 or Caddy's admin interface. All examples below assume the root of a trusted release checkout.

1. Choose a release commit and record its hash. Inspect the packaged snapshots and review the benchmark separately under reports/latest. The web image excludes benchmark reports. Both are generated on the evaluation host. Only public synthetic data and safe aggregates belong there.
2. Copy .env.example to .env, set permissions to 0600, set DOMAIN to the bare hostname and POSTGRES_PASSWORD to a unique URL-safe secret. Leave BOT_TOKEN empty unless a bot has been authorized. Compose constructs the container database URL and model address directly. Use a **dedicated** database. On restart the app clears transient import and run metadata because its in-memory content and sessions are gone.
3. Retrieve the pinned GGUF. The host download checks its digest. Compose builds its own Ubuntu CPU server from the signed-off release digests in deploy/llama.Dockerfile. The weight bind mount must be a file readable by container UID 10001. Leave the directory private and never grant write access to the container.

```sh
make setup
make models
docker compose config --quiet
docker compose build
docker compose up -d --wait --wait-timeout 240
docker compose ps
docker compose exec -T app /app/.venv/bin/python - < scripts/verify_compose.py
```

The verifier exercises the server health endpoint, checks the image fixture allowlist and inserts then immediately deletes a synthetic PostgreSQL metadata record. Check the actual HTTPS path using the configured host. Inspect the browser's certificate and open the three examples.

```sh
PUBLIC_URL=https://YOUR_DOMAIN make smoke
```

To exercise local TLS only, set DOMAIN=localhost, BIND_ADDRESS=127.0.0.1, HTTP_PORT=18085, HTTPS_PORT=18445, and a fresh local-only database password in an ignored env file. Use a separate Compose project name and pass the env file to each command. Caddy uses an internal CA for localhost. Use its public root certificate for validation. Never install the private CA key into a browser. Keep production certificate verification enabled.

## Live service

- The edge network defaults to `172.30.243.0/28`. If this conflicts with existing networks or a second local deployment, set `EDGE_PREFIX` to the first three octets of a free private subnet before starting Compose. Caddy owns `.14` outside the dynamic allocation range. Uvicorn trusts forwarded headers only from that address, so request limits apply to the client address seen by Caddy. Keep the app port unpublished. Never set the forwarded trust list to a wildcard.
- One process owns the RAM store and the in-process queue. Never scale this release to multiple replicas. QUEUE_LIMIT limits waiting runs. One analysis uses the sole generation slot. A queue position is not a duration estimate.
- Private histories are only available until deletion, expiry or restart. A restart requires the user to upload again. A rejected chat contributes no business evidence. An interrupted run must not publish late results. Do not take process dumps or configure request-body logging. Disable swap or use encrypted swap if RAM-only privacy is required.
- Set BOT_TOKEN only after explicit approval. The adapter starts long polling in the web process and uses the HTTPS Mini App. No webhook endpoint is required. Telegram itself processes messages and files. Run only one poller for the token. Configure the authorized site in BotFather, then verify the signed Mini App link in a private chat. Never paste the token into a URL, issue or screenshot.
- Optional Langfuse requires UNDERSTORY_LANGFUSE=1 and an authorized LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY. Leave it disabled by default. Only numeric observations, version and stage names are passed to the isolated SDK tracer. Each audit records one trace with stage events. Read stage duration from the measured `ms` metadata field. The outer span covers telemetry export after analysis. Verify the received events on the authorized instance before enabling real uploads.
- Deleting all imports cancels outstanding upload reads and invalidates late previews. A total model outage marks the run failed. Owners can retry it from the progress dialog or with `/retry` in Telegram while the import remains active. A changed observation cutoff clears the previous completeness confirmation.
- Use the same pinned model, context and build as the published report for comparisons. Run a separate benchmark checkout on the target hardware, away from live traffic. Record actual cold start, latency and memory. Do not infer CPU throughput from Apple Metal measurements.

## CPU and privacy check

With the containers healthy, run the following from the checkout. The probe uses a two-turn synthetic request and does not require Telegram. Run on a quiet installation. The elapsed time includes the one-second status polling interval.

```sh
docker compose exec -T app /app/.venv/bin/python - --live < scripts/verify_compose.py
```

The probe checks the image fixture allowlist, reaches the local model through FastAPI, verifies that another session cannot read the export and confirms that a unique test string is absent from both database rows and the owner's aggregate export. Finally it checks deletion. Inspect logs locally for the same sentinel before allowing private material.

## Upgrade and rollback

Record the current Git hash, image IDs, model digest, environment and Caddy data volume. Verify that a rollback checkout has its own matching reports and snapshots. Use a maintenance window, stop new imports, finish or cancel active work and warn users that in-memory sessions expire on restart. Keep a protected backup of the dedicated PostgreSQL database and Caddy state according to retention policy. Rebuild and verify the candidate with a fresh local project name before replacing the deployment.

For rollback, return to the last known-good release in a clean checkout, restore its matching model, saved environment and image versions, use the same Compose project name and recreate the services. Run the verifier and HTTPS smoke again. Do not use a volume-deleting shutdown for an upgrade or rollback. This release persists technical counters only. Future schema changes require a separately tested migration and downgrade plan.
