# Live regression checks

`make benchmark` runs quick inference and `python -m bench.regression`. Keep the same local server and frozen model configuration throughout. The command needs the synthetic snapshots for the fixture scores. Generate them with `.venv/bin/python -m understory snapshot all` when preparing a new development version.

```bash
# Run the public examples and additional interventions without the quick dataset.
.venv/bin/python -m bench.regression --fixtures-only --counterfactuals
# Run quick pairs as well, reusing completed checkpoints.
.venv/bin/python -m bench.regression --counterfactuals
.venv/bin/python check_cases.py .local/bench/regression-mixed.json
.venv/bin/python check_report.py .local/bench/regression-base.json .local/bench/regression-edited.json
.venv/bin/python check_discovery.py .local/bench/regression-rental.json
```

The supplied checkers compare the actual output against public controls. A failed checker indicates a mismatch. Missing snapshots are reported and do not produce scores. A changed snapshot version, source checksum, weight hash or recomputed mining result stops the run.

## Public fixture controls

The twelve edge cases pass only their messages through CSV import. The scorer checks status, first ID eligibility and matches. The ambiguity control requires the unresolved second turn to remain unassigned. The proposed check must cite the literal future action without claiming a completed check. The financial variants re-extract only the changed history with its prior catalog and recompute populations across the same source import. The second intervention asks for transfer time instead of an ID.

The optional mixed-history edits move the relevant response and confirmation before the deadline, remove the explicit defect, replace the final order ID, remove the concurrent rent goal and remove a timestamp. Each edit traverses the real import and inference path. These named checks test specific effects. Passing them does not establish general model accuracy. The fresh technical value can map to the same local masking marker. That check includes the importer's entity mapping.

## Stability pairs

Use the available quick support histories, or the separately identified synthetic slice when support is unavailable. Each history has a single prior end-to-end quick prediction verified by its input, reference and configuration key.

1. Send the unchanged history through public CSV import with a new inference request.
2. Bijectively rename chat and message IDs and remap every reply. Repeat import and inference independently.
3. For timed histories, exclude the final timestamp group. Compare a direct prefix run with a full-file run cut at the last remaining timestamp. Histories with unknown time or no earlier timestamp are ineligible.

Each of the first two checks compares against the original prediction. The prefix comparison uses two independent calls. Model caching stays disabled. Compare the actual first-request digest separately from case membership, episodes, evidence spans, populations and counts. Local case names and technical source IDs are excluded from output equality. A difference in the repeat control indicates instability that could also affect the rename check. Inference failures are reported as failed pairs and never establish invariance.

`.local/bench/regression-runs/` contains atomic per-invocation checkpoints. Inputs, version, evaluation logic, configured sources and the variant bind the cache key. The quick pairs retain only digests, safe technical outcomes and inference cost. Public synthetic cases can retain complete local outputs. `.local/bench/regression.json` supplies aggregate results to the report. The detailed local edge and intervention outcomes are in `regression-edges.json` and `regression-counterfactuals.json`.
