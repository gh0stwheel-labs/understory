# Demo release checks

The measured release uses configuration `6ab7ec2e3627` and prompt `v17-a3fe43664e`. The clean local checkout was `ec884b3`. Results below are for that machine and the bundled fixtures. See the [benchmark manifest](../reports/latest/manifest.json) for the frozen code digests, model, reference hashes and machine details.

## Product walkthrough

Run the [five-minute demo](demo.md) with both local servers running. The Chrome checks use synthetic inputs. The live option spends local inference time and deletes the test imports.

```sh
make smoke
BROWSER_CHANNEL=chrome .venv/bin/python scripts/browser.py --live
```

| Check | Observation |
| --- | --- |
| First screen | At 360 × 640 and 1440 × 890, the first finding and the action to open its evidence were visible without scrolling. |
| Evidence | Message 7 had two case links. The full history restored all 50 messages. The late update was at 10:47. A 10:11 reply concerned another goal. |
| Revision | Removing the initial reference reprocessed one conversation and reused eleven. Both the numerator and the eligible population changed, from 3/6 to 2/5. |
| Upload | Previewed a four-turn TXT, ran Qwen, opened the original turns and deleted the session. The report was inaccessible after deletion. |
| Failure inspection | The rental graph exposed the messages supporting a mislabeled passport request. See the [error analysis](../README.md#measured-results). |
| Evaluation | The final desktop and mobile pass opened the bounded full report, inspected the development series and selected the token chart. |

## Reproduction

The clean checkout used a new virtual environment with the host's uv cache. The browser tests below use the test inference adapter. The separate live browser path above uses llama.cpp.

```sh
make setup
UV_OFFLINE=1 make lint test bench-smoke
BROWSER_CHANNEL=chrome BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_web_browser.py
```

- Lint and formatting passed. The default suite passed 223 tests. Both opt-in browser tests passed separately. The test client dependency emitted a deprecation warning about httpx.
- Benchmark smoke reran 181 selected tests from the same suite. All eight rule runs completed. These overlap the default tests and do not count as model accuracy.
- Rebuilding from the two pinned source archives produced byte-identical inputs, references and manifests for dev, quick and full. All 43 file digests, including preparation and scoring, matched in both test manifests.
- The clean web process served all eight routes checked by `make smoke` with HTTP 200. An unrelated session could not delete the preview. The owner deleted it.
- The local Compose build served the full report over verified local TLS. The app image excluded benchmark code and reference data. PostgreSQL stored metadata and removed it on deletion. See the [separate CPU probe](../experiments/verification/compose.json) for the measured live request.

### Verify before inference

After `make bench-prepare` with TWCS unset, run the following in the original release checkout. Dataset hashes cover the canonical ordered array of records. Hashing the raw JSONL file includes a different delimiter and will produce a different digest. The check compares local contents with the published manifest. It does not rerun Qwen.

```sh
.venv/bin/python - <<'PY'
import json
from pathlib import Path
from bench.common import checksum, digest, read_lines

for profile in ("quick", "full"):
    report = Path(f"reports/{profile}-6ab7ec2e3627/manifest.json")
    data = json.loads(report.read_text())
    hashes = data["files"].copy()
    for step in ("preparation", "scoring"):
        hashes.update({f"bench/{name}.py": h for name, h in data[step].items()})
    for filename, expected in hashes.items():
        assert checksum(Path(filename)) == expected, filename
    for kind in ("input", "reference"):
        path = Path(f".local/bench/{profile}/{kind}s.jsonl")
        assert digest(read_lines(path)) == data[f"{kind}_hash"], path
    print(profile, len(hashes), "file hashes and both dataset hashes match")
PY
```

## Scope

There is no public deployment or remote CI run. The target VPS, Telegram delivery and a connected Langfuse instance still require a deployment environment. TWCS, independent teachers and the judge were unavailable. The [source cards](../bench/DATA.md) define the remaining populations. The full profile excludes the four 100- and 200-turn histories. Existing quick observations remain visible. No claim about production savings or expert agreement follows from these tests.
