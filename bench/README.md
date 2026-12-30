# Understory-Bench

Understory-Bench tests four distinct operations. Can a model separate concurrent goals? Can it identify events when grouping is known? Do the rules work given correct events? Are the resulting alerts supported by evidence? There is no single aggregate "quality percentage".

The package is offline by default. The application never imports it. Only dedicated source adapters supply data. Neither web sessions nor Telegram uploads enter the benchmark.

## Run it

From the repository root, after `make setup`, check the deterministic contracts first.

```sh
make bench-smoke
.venv/bin/python -m bench report --profile smoke
```

Smoke needs no server, credentials or network once dependencies are installed. It runs regression tests and applies the detectors to eight development scenarios. It does **not** measure Qwen.

The only opt-in public downloads are the pinned archives in the [data cards](DATA.md) and the model download in the main quickstart. To supply an authorized TWCS CSV, set `TWCS_PATH` to its local path **before** preparation. Leave it unset otherwise.

```sh
make bench-prepare
make models
make server
```

In another terminal run the following sequence from the same working directory. The runner reads the GGUF path and slot count from the server. It requires exactly one slot and a file visible at that path with the registered SHA-256. Avoid simultaneous web or CLI analysis while timing.

```sh
make bench-dev
.venv/bin/python -m bench report --profile dev
# Freeze the application, inference settings, rule code and samples.
make benchmark
.venv/bin/python -m bench report --profile quick
make bench-full
make bench-label
make bench-judge
make report
```

`make bench-prepare` explicitly enables the two GitHub downloads. Use `.venv/bin/python -m bench prepare` for local-only preparation. Missing sources are reported independently. `make benchmark` runs the quick inference profile plus separate [regression and stability checks](../docs/regression.md). Run `.venv/bin/python -m bench quick` to resume inference alone. Use `--limit 8` on a dev run to process the scenario subset first. Omitting the limit resumes on the remaining examples. The runner exits nonzero on an unavailable model, a configuration mismatch or an empty successful run. The manifest records the configured sample even if no inference was possible.

An independent pair of teachers and a separate judge are **optional**. The commands record `blocked` or `not_run` unless the explicit offline configuration in [Independent evaluation](../docs/independent.md) is present. The server does not start these tools. Agreement measures a selected subset of machine labels and can overrepresent easy examples. The judge evaluates each recommendation axis separately. Neither result is independent expert accuracy or evidence of business impact.

## Evaluation populations

For a bounded run, `make benchmark BENCH_LIMIT=42` or `make bench-full BENCH_LIMIT=226` passes a count of histories to the runner. These values select the prefix before the first 100-turn group **only in the published source configuration without TWCS**. Inspect the prepared lengths before choosing a limit for different sources. Completed observations are retained and the planned denominator stays unchanged. A partial result remains explicitly marked. Omit the limit to resume missing keys later.

| Profile | Synthetic | Human IRC | TWCS random | TWCS challenge | TWCS mixtures | Extra SGD | Long regression |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| smoke · dev rules | 8 | — | — | — | — | — | — |
| dev · development | 8 | 2 | — | — | — | 8 | — |
| quick · test subset | 12 | 4 | 4 | 4 | 6 | 24 | 6 |
| full · test | 100 | 100 | 100 | 100 | 300 | 24 | 6 |

The primary full target is 700 histories. The extra 24 SGD mixtures and six stress cases stay outside this count. With no TWCS, the remaining primary target is 200 histories. Never fill unavailable commercial support slices with other data. The first 12 synthetic quick cases are bilingual pairs from three families. Results on them do not characterize the distribution of the full set.

| Pass | Visible to the model | What the scorer observes |
| --- | --- | --- |
| Discovery | Masked chronological turns, local reply positions, empty catalog | Pair, exact case and membership overlap |
| Fixed cases | Same turns, plus sets of positions only | Events, shared turns, quotes, literal deadlines and downstream detector outcomes. Any changed membership invalidates the answer. |
| Rules | No model call | Independent scenario events versus deterministic episodes and denominator counts |
| End to end | Reuses the discovery response | Episodes, urgent queue, evidence audit and control populations |

Only synthetic stories support all four passes. The fixed and product calls each use the same whole-chat validation and retry policy as the application. The IRC adapter instead asks for discussion threads, keeps pseudonymous speakers, and disables mining. Public replies in TWCS are a structural proxy. SGD and TWCS mixtures have known thread origin only. No artificial mixture is scored for deadlines. The supplied mixed-history fixture checks a partial set of specified events and never defines general event recall.

## Reproducibility and separation

1. `bench/plan.json` freezes the seed, slice targets and selection terms. `prepare.py` locks archive digests, licenses, code hashes, original splits and filters before constructing inputs. Source reuse and normalized text equality are checked before writing the splits.
2. `.local/bench/<profile>/inputs.jsonl` contains only an opaque sample ID, masked messages and an optional cutoff. `references.jsonl` keeps membership, grouping keys, eligibility and expected events separate. `manifest.json` binds both files to their hashes. Do not commit this directory, especially any licensed text or derived model responses. Check local retention requirements before preparing restricted data and remove the local workspace when the approved evaluation window ends.
3. `runner.py` checks the hashes. It passes only local turns to the product. The scorer-only ID, split, template, filters, origins, expected events and predictions from other models never enter the prompt. Synthetic labels are visible only to the fixed-membership and rules controls within their explicitly defined scope. Product inference always starts with an empty catalog. The fixture runs use the normal accumulating catalog separately.
4. `run.json` records commit, runtime, hardware, server version, context, weight hash, source and configuration hashes, start, progress and cold-start latency where available. `predictions.jsonl` appends each finished mode, elapsed time, trace, validation outcome and cache key. Every report recomputes scores from these records without inference. Keep the model file mounted where the host runner can hash it.
5. Quick is a strict subset of full with identical sample IDs. A key covers the inputs, references, mode and configured system. Existing common observations are reused before generating missing predictions. The independent rules pass runs before new model calls. Failed validations are recorded once. No best-of-N selection is used. An interrupted process resumes on the missing keys. A server outage leaves the interrupted key unscored. Never run concurrent writers to one workspace.
6. The first run of a different dev configuration archives the prior local records. The old report is built automatically only when scorers and detectors still match. Publish before editing those files. Reports replay the baselines and refuse a different detector or scorer revision. Test settings are locked. After reviewing test outputs, treat every seen ID as reviewed. If a changed configuration is necessary, archive the entire old local workspace and label any subsequent measurement on the seen IDs separately. A clean rerun of the same corpus is not a new holdout.
7. The implementation checks exact equality after deterministic normalization and declared grouping constraints. Arbitrary semantic paraphrases cannot be proven absent. Seen fixture examples and the dev split are explicitly non-independent.
8. Teacher and judge summaries are bound to the profile, inputs and references. Teachers also bind the silver rows and the judge binds the exact prediction file contents after JSON normalization. After extending a partial run, repeat the judge step for that profile. An incompatible summary is excluded.

## Counting conventions

- **Pairwise** counts distinct unordered message pairs sharing at least one case. Extra pairs indicate merges and missing pairs indicate splits or omissions. Chat-level rates count at least one such error. **Exact Case** compares multisets of complete position sets.
- **Membership** sorts both sets of cases by positions and applies deterministic Hungarian assignment to maximize the total intersection W. Zero matches are dropped. With G reference and P predicted memberships, the count triple is `[W, P-W, G-W]`. Shared messages contribute once per membership. Unassigned positions remain in the reference. Empty denominators yield JSON null and a dash in the page.
- **Events** use the aligned case, position, author, action and canonical object type. The equivalence classes are frozen in [objects.json](objects.json). Quote offsets are checked against the final masked text. Literal deadline support and exact deadline phrase F1 are separate. A semantically similar term outside the declared equivalence classes is scored as different.
- **Episodes** are multisets inside aligned cases. The key includes signal, outcome, ordered evidence positions, and normalized UTC due time or null. Distinct simultaneous episodes at one start also use the source fragment and object. Duplicates are extra predictions. The commitment matrix includes missing starts and missed outcomes. Latency MAE uses comparable closed outcomes and treats an on-time delay as zero. Urgent queue counts match starts independently of closure. Unassessable units are excluded from that signal only.
- **Denominators** include per-history N and D absolute errors and rate differences in percentage points for first-turn transfer IDs. Independent scenario populations also check repeated order references, repeated receipts and corrected receipts. Multiple corrections to one receipt remain one affected case. No-response and rejected submissions do not establish a valid repeat opportunity.
- **Baselines** operate on each same sample. `one_chat` assigns one group. `merged_events` replays the extracted event journal after collapsing case boundaries and removing exact duplicate events. Counts expose changes in transitions and episodes. Cross-case errors are named only where independent membership is available. `next_agent_reply` changes the update selection alone. Its cross-case answers are never published as business evidence.
- **Missing predictions** are empty on all attempted labeled units, including context and validation failures. They cannot earn a true negative. The successful-only view is reported separately. Pending jobs are neither scored nor marked as completed failures. Every group records successful, attempted and selected counts. No run gives an empty metric object rather than zero F1.
- **Performance** reports observed wall time per chat, summed token counts across retries, exact measured decoding duration and p50/p95 of both elapsed and server prefill plus generation times. Percentiles use the inclusive linear quantile convention. Wall time includes queueing. Per-message time is summed elapsed milliseconds divided by messages across observed runs. macOS peak physical footprint is the kernel's lifetime process high-water mark through the observation, including warmup. Linux VmHWM is a distinct RSS field. Missing measurements stay absent. Teacher and judge costs are excluded.

## Artifacts

`python -m bench report --profile quick` selects a specific run. Without an explicit profile the order is full, quick, dev, smoke. The static report and downloads are written to `reports/<profile>-<hash-prefix>/` and `reports/latest/`. Use `--no-latest` when archiving a separate comparison without changing the latest files. Open the generated index locally. See [Langfuse export](../README.md#langfuse) for optional telemetry.

- `manifest.json` is an allowlisted reproduction record. It contains no file paths of private sources, API tokens or chat IDs.
- `metrics.json` contains `slices.<source>.metrics.<mode>.<attempted|successful>.<stratum>`. Strata include all, single, multi, language, length and where applicable mixture type. The interchange counts, support, optional layer coverage, paired variants, error reasons and performance remain separate.
- `metrics.csv` flattens the precision, recall and F1 count tables. A blank fraction is undefined.
- `errors.jsonl` includes bounded codes and safe synthetic counts only. The original local prediction files are required for deeper protected-data error analysis.

The observed precision of business findings in private Russian Telegram conversations is unknown. Both teacher agreement and the effect of a proposed change on KPIs require separate evidence. A pilot with explicit observation windows, independent annotators and intervention controls belongs after this evaluation.
