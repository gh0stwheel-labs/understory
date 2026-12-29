# Independent machine annotation and recommendation review

These two offline commands are optional. They run outside the product and require explicit permission for every model and dataset. The application and its Compose stack contain no evaluator services. The CLI ignores provider keys, never follows redirects and accepts only literal loopback endpoints. It does not access user imports. An absent teacher pair leaves the silver layer blocked. An absent judge leaves the six axes unmeasured.

## Local setup

Prepare the benchmark inputs first. Labeling only uses authorized TWCS support histories. Judging also permits synthetic and long regression slices from the benchmark. Prepare product predictions before judging. Use an ignored file at `.local/bench/evaluation.json`. The following example is intentionally disabled. To enable it, use the real model metadata, replace every placeholder and set `approved` only for an explicitly authorized model and scope.

```json
{
  "teachers": [
    {
      "model_id": "<teacher-a>",
      "family": "<family-a>",
      "revision": "<exact-revision>",
      "weights_sha256": "<64-lowercase-hex-characters>",
      "allowed_slices": ["support_random", "support_challenge"],
      "endpoint": "http://127.0.0.1:19001/v1/chat/completions",
      "source": "import",
      "approved": false
    },
    {
      "model_id": "<teacher-b>",
      "family": "<family-b>",
      "revision": "<exact-revision>",
      "weights_sha256": "<64-lowercase-hex-characters>",
      "allowed_slices": ["support_random", "support_challenge"],
      "endpoint": "http://127.0.0.1:19002/v1/chat/completions",
      "source": "import",
      "approved": false
    }
  ],
  "judge": null
}
```

A judge uses the same model record, with a third family and weights. Set its scope to the approved subset of `synthetic`, `long`, `support_random` and `support_challenge`. All identities, lowercase family names and weight hashes must be different. Qwen is excluded. The operator must verify the model identity and the actual loaded weights. Configuration and response metadata cannot independently attest an endpoint's contents.

`source=loopback` calls the configured local chat-completions endpoint with temperature zero. The endpoint must return the requested model ID and a single message containing a JSON object. `source=import` only reads previous responses. No call is made for a support slice outside either teacher's permitted set.

```bash
make bench-label
make bench-judge
make report
# To run a specific subset
.venv/bin/python -m bench.independent label --profile quick
.venv/bin/python -m bench.independent judge --profile quick
```

The default is the prepared full split when available, otherwise quick. Each command writes its current aggregate to `.local/bench/label.json` or `.local/bench/judge.json`. Select the same profile as the report. An incomplete run records its own coverage. There is no automatic retry or best-of selection.

### Importing previous answers

Place identity-bound JSONL records under `.local/bench/independent/imports/` in `A.jsonl`, `B.jsonl` and `judge.jsonl`, respectively. The exact record for one response is generated with the following functions from `bench.independent`.

```python
payload = teacher_payload(item)  # one prepared inputs.jsonl row
record = provenance(evaluator, TEACHER, payload) | {"answer": answer}
# For an already verified card use judge_payload(card, messages) and JUDGE.
```

The evaluator is a validated `Evaluator` from the configuration. Each record carries the model identity (ID, family, revision and weight digest), the SHA-256 of the blinded input, the task hash and the parsed answer object. Both hashes use `bench.common.digest` and canonical sorted JSON. Duplicate input hashes in the same import are rejected. The hashes detect mismatches. They do not authenticate the source. Keep trusted imported files outside Git under the source owner's retention policy.

The separate role logs under `.local/bench/independent/` hold outcomes, original answers, identity, prompt and input hashes, and per-call elapsed milliseconds. Rows expire after 24 hours and are pruned on the next run of that role. These logs may contain protected text. Keep the directory private and remove the local working set when authorization ends. Public reporting selects only aggregate counts, statuses and input length distributions.

## Acceptance protocol

Both teachers see the same masked prefix and cutoff with local positions. Reply links, source IDs, grouping labels and product outputs are absent. The full task strings are `TEACHER` and `JUDGE` in `bench/independent.py`, built from the supplied task templates and standalone definitions.

1. Require valid, complete position coverage. Unresolved membership leads to abstention. Compare sorted multisets of case memberships and preserve shared turns. Missing, invalid and conflicting partitions produce no dependent signal labels.
2. For each agreed case, validate each signal separately. Enforce roles, exact quotes, case membership, order and computable UTC deadlines. Validate closed and open timing outcomes with the same deterministic clock grammar as the product. Repeated identical case memberships and ambiguous quote locations force abstention for affected units.
3. Accept a positive unit only when both entire episode multisets coincide. Compare state, normalized object, ordered positions, actor roles, exact evidence spans and UTC deadline. Object aliases come from the frozen list in `bench/objects.json`. Different spans can exclude valid paraphrases. Only two explicit absent verdicts give a negative. A conflict removes that case and signal from both sides of scoring.
4. The ignored `silver.jsonl` stores agreed memberships and explicit supported case/signal pairs, bound to the prepared input hash. It contains positions and offsets without quotes. Agreement divides agreed units by agreed, conflicting and abstaining pairs combined. Coverage divides agreed units by all selected units. Partition units are histories. Signal units are cases in agreed histories. Length arrays measure the full visible history for each unit.

Teacher consensus can inherit shared bias and exclude the hardest examples. It measures agreement on the accepted subset. There is no independent human assessment of business accuracy here.

## Blind card review

Only successful end-to-end benchmark predictions are eligible. The reviewer checks the input manifest, prediction cache key, source alignment and recomputed card before preparing a request. The judge sees masked evidence, an available counterexample, counts, limits and the recommendation without the product identifier. Scores of zero, one, two and unknown are counted separately for each axis. A scored axis requires at least one supplied reference and a nonempty rationale. The judge never changes labels or resolves disagreements. A measured business impact requires a separate pilot.
