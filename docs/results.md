# Understory evaluation record

## Reproduce the run

See [Understory-Bench](../bench/README.md) for pinned data preparation, task definitions, reproducibility, resume behavior and comparison commands. [Source cards](../bench/DATA.md) describe licenses and permitted claims. The protocol separates case discovery, extraction at fixed boundaries, rules at known events and end-to-end inference. Discovery and end-to-end share one actual response. One-chat grouping, collapsing extracted cases and taking the next agent reply each change one decision. There is no combined quality percentage.

The following bounded run covers the demo scope with the two pinned public sources and no TWCS file. The limits select histories by position in this specific preparation. A fresh run skips the 100- and 200-turn diagnostics. The saved quick report also retains measurements completed before the cutoff.

```sh
make bench-prepare
make bench-dev
make benchmark BENCH_LIMIT=42
.venv/bin/python -m bench report --profile quick
make bench-full BENCH_LIMIT=226
make report
```

Use the same checkout and model configuration throughout the test. The quick profile is a subset of full. Matching predictions are reused by content and configuration hash. `make report` needs no inference. [Independent labeling and judging](independent.md) are off by default. No private import can be selected for these tasks.

## Measured results

Inspect the machine-readable [full](../reports/full-6ab7ec2e3627/metrics.json) and [quick](../reports/quick-6ab7ec2e3627/metrics.json) tables. Both use configuration `6ab7ec2e3627` and Qwen prompt `v17-a3fe43664e`. Scores below are micro F1 rounded to three decimal places. Counts are exact. These numbers measure agreement with specified reference tasks. There is no independent expert evaluation of business outcomes in real customer traffic.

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

**Throughput.** Apple M3 Pro, 12 logical cores, 36 GiB, native llama.cpp with Metal. The 100 product calls across 388 synthetic turns consumed 192,247 input and 19,906 output tokens, with no retries or invalid JSON on this slice. Generation throughput was 29.793 tokens/s. Peak process physical footprint through these observations was 5,133,211,648 bytes, a lifetime kernel high-water mark that includes earlier warmup. It is distinct from RSS. The 32k server took 1.274 s from process launch to first successful health check with a warm file cache. The initial 16k launch took 16.551 s. The [mixed fixture](../snapshots/mixed.json) used 4,098 input and 2,046 output tokens and took 111.008 s in the extraction stage.

**Coverage.** No licensed TWCS copy was configured. The 100 random, 100 challenge and 300 mixed support inputs are unavailable. No other source fills those slots. The SGD mixtures and length stress tests are auxiliary. The [quick manifest](../reports/quick-6ab7ec2e3627/manifest.json) records 81 of 82 tasks. Generation on the final 200-turn fixed-membership control was interrupted. Completed long observations remain in quick. The published full profile stops before the four 100- and 200-turn histories. To reproduce the bounded scope with these source revisions, see [the benchmark guide](../bench/README.md). Both reports retain partial status.

**Stability.** On the 12 synthetic quick examples, changing technical IDs, repeating the same input and comparing a prefix with an as-of cutoff yielded 36 successful pairs. No input hashes or normalized outcome signatures differed within a pair. All five [public interventions](../experiments/verification/regression-counterfactuals.json) passed. Two of the [12 edge cases](../experiments/verification/regression-edges.json) failed. Qwen assigned a turn that should have remained ambiguous between two orders. It also missed the intended announcement of a future check. Stability alone does not establish correctness.

## Regression and error analysis

The [mixed snapshot](../snapshots/mixed.json) passed every field of `check_cases.py`. The 50 unique messages have 51 memberships. The overdue case and the late case have different evidence. One was still unanswered in this channel at the cutoff. The other received a reply 17 minutes late.

The [finance snapshot](../snapshots/finance.json) has eight transfer status cases, six eligible first references and three repeats. Editing the first chat to remove its ID produced 2/5 on a live rerun with the other 11 results reused. Asking for the operation time instead produced 2/6. These are open regression cases. No observed difference represents measured financial savings.

The [rental snapshot](../snapshots/rental.json) illustrates an error missed by the citation checks. In R05 and R06, Qwen labels a passport request as a driving licence request. The graph exposes the source turns under each transition. Of 32 messages all received a primary action, yet action-pair F1 is 0.444 (18 TP, 20 FP, 25 FN) and transition-pair F1 is 0.500 (7 TP, 8 FP, 6 FN). Prior terminology from the same import may influence later classifications. Establishing that cause would require a separate catalog ablation.

**Why a high pair score can hide the wrong decision.** In both separate 50-turn stress histories, 46 positions belong to the pricing conversation and four to the other goal. The product merged them. Pairwise F1 was 0.919, exactly the one-chat baseline. Zero of four cases matched exactly. Zero of two expected commitment outcomes matched end to end, versus two of two with the supplied case memberships. The task also exposes a scoring limitation. Qwen repeatedly used `detail_cost` and `part_cost` where the frozen label was `price`. The object map had no such entries. Those differences count as errors even if a reviewer might accept the interpretation. The map was kept frozen.

## Development history

Four archived runs attempted all eight synthetic development histories with matching input and reference hashes, weights, server build, context and host configuration. The table counts event matches across all attempts, including rejected histories. Each link opens the full metrics. These examples were visible during prompt development.

| Prompt | True positives | False positives | False negatives | Input tokens | Output tokens | Retries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [v11-c233b52617](../reports/dev-25c70c60709c/metrics.json) | 24 | 12 | 10 | 15049 | 2117 | 2 |
| [v15-6fb025f97e](../reports/dev-31c273a244d6/metrics.json) | 21 | 22 | 13 | 16195 | 2300 | 2 |
| [v16-9bceba8c94](../reports/dev-63c6adb92a0b/metrics.json) | 26 | 10 | 8 | 17463 | 2257 | 1 |
| [v17-a3fe43664e](../reports/dev-6ab7ec2e3627/metrics.json) | 28 | 15 | 6 | 15513 | 1846 | 0 |

The [first open-fixture response](../experiments/baseline/mixed.json) used 2,721 input tokens and 1,291 output tokens in 48.427 s. It passed JSON Schema validation but grouped the first 20 messages into the transfer case, including unrelated rental turns. It also failed exact evidence checking. The [decoding notes](decoding.md) describe how subsequent versions constrained evidence and case membership. Some changes improved one metric while hurting another. In particular, v15 recovered all eight synthetic partitions while missing both expected redundant requests. V16 recovered the requests but failed validation on one entire history. These are development outcomes.

The [16k tokenizer probe](../experiments/v8/context-16k.json) counted 10,639 input tokens for 200 repeated messages. With 8,192 tokens reserved this exceeded 16,384. A [32k probe](../experiments/context-32k.json) on a later prompt counted 10,827 and allowed the reserve. These probes measure capacity only. Generation and scoring on the independent long histories are reported separately.
