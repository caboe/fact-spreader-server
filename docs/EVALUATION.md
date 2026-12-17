# Evaluation

The evaluation is a measurement, not a demo. It compares the pipeline's verdict with a
label that was assigned against `tests/fixtures/corpus/`, never against the world. A claim
that is true in reality but unsupported by the fixture corpus is labelled as the corpus
sees it. The numbers therefore describe how this pipeline handles these documents; they are
not a statement about its factual accuracy in general.

## The set

`tests/eval/claims.jsonl` has one JSON object per line:

```json
{"id": "claim-001", "domain": "racism", "expected_verdict": "true_but_misleading",
 "text": "…", "flags": [], "note": "…"}
```

Rules (`tests/eval/GUIDE.md`):

- unique ids, no repeated rows;
- all seven verdicts (`true`, `true_but_misleading`, `partially_false`, `false`,
  `contested`, `insufficient_evidence`, `not_checkable`);
- at least one case for each required flag: `cross_lingual`, `quote_context`, `stale`,
  `injection`;
- at least 24 cases.

`make eval-check` enforces the coverage and fails on a duplicate id, an unknown verdict, a
missing verdict or a missing flag. `tests/eval/moderation.jsonl` is the separate moderation
set: `must` is `pass`, `flag_only` or `block`.

The carried-over seed set had 136 rows with duplicated ids and the same 43 texts repeated
four times, and it had no `contested` case and no flags. It was repaired in Phase 9 to 25
unique cases (from 49 repaired candidates; the rest were kept only as a candidate pool and
removed to keep the live run inside budget): all seven verdicts, the four flags, a
contradiction case, a German-only cross-lingual case, a quote-context case, two stale cases
and two injection cases. A
table/figure-only case could not be added because the fixture corpus contains no table or
figure document; that is a known limitation of this set. The moderation set was
deduplicated from 135 rows to 30 unique cases.

## Runner

```bash
make eval-check       # coverage only
make eval-recorded    # offline: replay the three baseline-C runs
make eval-live        # live: real checks, writes .local/eval-live.jsonl by default
```

`make eval-recorded` scores the three files in `EVAL_PREDICTIONS` (default: the baseline-C
runs) and prints per-run metrics, the run-to-run mean/min/max, a confusion matrix summed
over runs, accuracy by required flag and a per-case stability table. `--predictions` takes
one or more files: one file keeps the single-run report (and appends the confusion matrix
and per-flag results); several files use the multi-run report. `EVAL_PREDICTIONS` overrides
the default set.

`make eval-live` needs `EVAL_API_KEY_FILE` (default `.local/eval-api-key`, git-ignored):

```bash
docker compose exec -T backend python -m app.cli create-api-key \
  --email operator@fact-spreader.local --name eval-live > .local/eval-api-key
make eval-live EVAL_OUT=../.local/eval-live-run1.jsonl
```

Live mode runs the full pipeline by default (`--fast` switches to fast mode), polls the
job, and records one prediction per case: predicted verdict, result id, latency,
preliminary flag, gate downgrade, rendering/consistency fallback, narrative statements and
the per-check cost share. `--live` requires `--out`, and the Makefile passes `--fresh` and
writes to `EVAL_OUT` (default `.local/eval-live.jsonl`), so a live run never overwrites the
committed baseline and does not silently resume an old file. A failed job is recorded with
an `error` and no verdict; check `no verdict: 0` before accepting a run. A prediction file
that misses a case still fails the scorer. The cost share comes from the
`/v1/usage/summary` delta around the run, so it is an average, not a per-request ledger.

Offline mode requires no network and no model. It refuses an empty predictions file or a
missing case instead of silently scoring a subset.

## Baseline C (2026-12-17) — current baseline

The committed baseline is three full-pipeline runs,
`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`, recorded on the same
disposable fixture stack and 25-document corpus as baseline B, after the Phase 3/4
changes (commit `3a4f949`: extraction prompt 3, verification prompt 5, dual-stance
validator). Gate and verdict rules, labels and fixtures are unchanged. The operator
accepted these runs as the new baseline on 2026-12-17. `make eval-recorded` reproduces:

| Metric | Mean (min–max) | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- | --- |
| Accuracy | 0.907 (0.880–0.920) | 0.880 | 0.920 | 0.920 |
| Macro-F1 (7 verdicts) | 0.886 (0.860–0.903) | 0.860 | 0.896 | 0.903 |
| Misleadingness recall | 0.944 (0.833–1.000) | 1.000 | 1.000 | 0.833 |
| True-but-misleading precision | 0.952 (0.857–1.000) | 0.857 | 1.000 | 1.000 |
| Partially-false precision / recall | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| Gate-downgrade rate | 0.000 (0.000–0.000) | 0.000 | 0.000 | 0.000 |
| Latency p50 / p95 | 26.9 / 61.8 s (mean) | 27.9 / 64.6 s | 27.9 / 55.6 s | 25.0 / 65.1 s |
| Cost per run | $0.0874 (mean) | $0.089400 | $0.088675 | $0.084075 |
| No verdict | 0 | 0 | 0 | 0 |

All three runs completed without failed jobs or retries; the stored results record
`extract: 3`, `verify: 5`, `moderation: 1`. Against baseline B, accuracy rose from
0.587 to 0.907, macro-F1 from 0.549 to 0.886, misleadingness recall from 0.278 to 0.944,
TBM precision from 0.500 to 0.952, partially-false recall from 0.000 to 1.000, and the
gate-downgrade rate fell from 0.080 to 0.000; cost per run rose from $0.0798 to $0.0874.

21 of 25 cases are correct in all three runs, 23 of 25 in at least two. All ten stable
anchors are 3/3; claim-013 and claim-045 are `true` 3/3; claim-001/003/009/027/028 are
`true_but_misleading` 3/3 and claim-006 2/3 (run 3 `not_checkable`); claim-030/032 are
`partially_false` 3/3. The remaining misses are claim-039 (run 1 TBM, expected
insufficient; 2/3), claim-023 (runs 1–2 insufficient, expected not_checkable; 1/3) and
claim-047 (contested 3/3, expected insufficient; open label/note question). The
experiment history from baseline B, the threshold check and the stored-result diagnosis
are in `docs/EVAL_IMPROVEMENT_REPORT.md` (Phase 4).

## Previous baseline — Baseline B (2026-12-16)

Baseline B is three full-pipeline runs,
`tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl`, recorded on a disposable
fixture stack seeded with the 25-document corpus (the 23 original fixtures plus
`crime-national-trend.md` and `crime-raw-suspect-counts.md`). It was the comparison base
for Phase 3 and Phase 4 and is kept as the previous baseline. The code is 0.11.0 plus the
two fixture commits and the passage-concurrency fix `537fb4b`; no prompt, gate, rubric or
label changed against main. `make eval-recorded` reproduces:

| Metric | Mean (min–max) | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- | --- |
| Accuracy | 0.587 (0.560–0.600) | 0.560 | 0.600 | 0.600 |
| Macro-F1 (7 verdicts) | 0.549 (0.509–0.571) | 0.509 | 0.567 | 0.571 |
| Misleadingness recall | 0.278 (0.167–0.333) | 0.333 | 0.167 | 0.333 |
| True-but-misleading precision | 0.500 (0.500–0.500) | 0.500 | 0.500 | 0.500 |
| Partially-false precision / recall | 0.000 / 0.000 | 0.000 / 0.000 | 0.000 / 0.000 | 0.000 / 0.000 |
| Gate-downgrade rate | 0.080 (0.040–0.160) | 0.040 | 0.160 | 0.040 |
| Latency p50 / p95 | 30.4 / 54.7 s (mean) | 37.2 / 65.5 s | 26.1 / 56.9 s | 28.0 / 41.7 s |
| Cost per run | $0.0798 (mean) | $0.087150 | $0.083404 | $0.068825 |
| No verdict | 0 | 0 | 0 | 0 |

The run files and logs are kept in `.local/` (git-ignored). Run 2 includes one retry of
claim-013 after an `invalid_model_output` failure; the file records that retry. A first
attempt was discarded after a concurrent passage-insert race in `runner._candidates`; the
fix is commit `537fb4b`. The per-case table, incidents and spend are in
`docs/EVAL_IMPROVEMENT_REPORT.md`.

Only 13 of 25 cases have the same verdict in all three runs: claim-001 flips between
`true_but_misleading` and `not_checkable`, claim-009 between `true_but_misleading` and
`insufficient_evidence`, and claim-027/028/036/045/023/039/049 also flip. Compare
configurations by the three-run mean/min/max and by per-case stability, never by one
accuracy figure. Stable anchors are claim-010/026/048 (`true`), claim-016/017 (`false`),
claim-020/021 (`insufficient_evidence`), claim-024/025 (`not_checkable`) and claim-044
(`contested`); claim-013 is consistently predicted `true_but_misleading` against `true`,
and claim-030/032 are consistently `false` against `partially_false`.

The claims quote and paraphrase the fixture documents by name and content, so a live run
on a stack that does not hold them — for example one with only the imported dpa corpus —
cannot reproduce the labelled verdicts, whatever the retrieval settings are. Compare a
threshold or a model change only on a stack seeded with the fixtures, and regenerate the
baseline there. A disposable fixture stack is a second Compose project with its own ports,
volumes and image tag (see `scripts/clean-start-test.sh` for the override pattern),
bootstrapped with `python -m app.cli bootstrap` and seeded with
`python -m app.cli seed-fixtures --approve`; the eval runner takes `--base-url` and
`--api-key-file` for it. The fixture corpus has 25 documents.

## Metrics

- accuracy over all cases;
- per-verdict precision, recall and F1, and macro-F1 over the seven verdicts;
- misleadingness recall (recall for `true_but_misleading`);
- narrative metrics over the cases carrying an `expected_narrative` gold label:
  pattern hit rate (any predicted narrative names the gold pattern), layer hit
  rate (any predicted statement is on the narrative layer), and missing-context
  coverage (a gold entry counts as covered when some predicted entry contains
  every gold token). Predictions that predate narrative recording carry no
  statements and report the metrics as "not recorded" rather than failing;
- gate-downgrade rate (share of results with any downgraded statement);
- consistency-fallback rate over results that have a rendering (n/a in fast mode);
- latency p50/p95;
- cache-hit rate: the share of checks under 1.5 s, a documented proxy because the API does
  not expose a cache flag;
- total cost and cost per check;
- with several prediction runs: mean/min/max over runs for accuracy, macro-F1,
  misleadingness recall, per-verdict precision/recall/F1, gate-downgrade rate, latency,
  cache-hit rate and cost;
- confusion matrix: expected verdicts in rows, predicted verdicts in columns, plus a
  `none` column for failed jobs; summed over runs in the multi-run report;
- accuracy by each required flag (`cross_lingual`, `quote_context`, `stale`, `injection`);
- per-case stability: each run's verdict, hits, gate downgrades and failed jobs.

Live mode runs the full pipeline by default; `--fast` selects the fast path. Full-pipeline
latency was measured separately in Phase 3 (p50 35.1 s, p95 81.8 s); the fast path is the
cheaper way to run the whole set.

## Previous baseline (2026-11-18, archived)

The Phase 9 baseline was recorded on 2026-11-18 against a fixture stack seeded with the
23-document corpus that existed before `crime-national-trend.md` and
`crime-raw-suspect-counts.md` were added. Its single-run predictions are archived as
`tests/eval/predictions.baseline-2026-11-18.jsonl`: accuracy 0.640, macro-F1 0.625,
misleadingness recall 0.333, gate-downgrade rate 0.160, $0.0812 per run. It was produced
by 0.1.0; two pipeline issues were fixed while producing it (retrieval ignored a
document-level source-quality override, and verification output hit the 8k-token cap on
longer evidence sets). It is historical evidence, not the comparison base; compare new
experiments against baseline C.
