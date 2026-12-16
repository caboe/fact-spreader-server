# Plan — evaluation recall and precision improvements

**Date:** 2026-12-16.
**Status:** approved by the operator on 2026-12-16; implementation in progress. Phase 0 is
complete and reported in `docs/EVAL_IMPROVEMENT_REPORT.md`. The claim-030 fixture is approved
and committed (`bfc4b92`); the claim-001 raw-count fixture is approved and committed
(`1357514`). Both are indexed on the disposable fixture stack, and baseline B is recorded
(three full-pipeline runs, 25 documents, current code plus the passage-concurrency fix
`537fb4b`). Awaiting operator acceptance of baseline B; no dual-stance or rubric change is
implemented yet.

## Goal

Improve the pipeline's verdict quality on the existing 25-case evaluation set, with the
main priority **raising recall for `true_but_misleading`**, while keeping precision and the
other verdict classes from regressing. The evaluation set stays at 25 cases.

## Decisions from the operator (2026-12-16)

- Live-evaluation budget: **$20** in total. A full run of the 25 cases cost $0.0812 in the
  recorded baseline.
- Priority: **`true_but_misleading` recall** is more important than small precision gains.
- Case count stays at **25**.
- Fixture documents are added only where the current fixture corpus has no solution.
- **Claim-030 gets Option A:** add one fixture document so the claim can become
  `partially_false`. Claim-032 needs no new fixture document; the existing
  `environment-distractor.md` already contains the decisive passage.
- **Claim-001 gets Option B2:** keep `true_but_misleading`, read the first clause as a
  raw-count claim, and add one fixture document with the raw suspect counts; the existing
  fixtures only give rates per 100,000, which fell. The label stays unchanged. Wording and
  numbers approved; committed in `1357514`.
- **Dual-stance links:** one evidence id may carry one `supports` and one `refutes` link;
  the gate rule stays unchanged. The validator/prompt change comes after baseline B.
- **Ordering (Variante A):** baseline B is recorded on current code with the new fixture
  corpus before the dual-stance and rubric experiments. The claim-045 precision guard is
  approved for the Phase 4 series.
- **Baseline-B stack:** disposable fixture Compose project with its own ports, volumes and
  image tag; the main stack and its live corpus stay untouched. Three fresh runs, saved per
  case; the committed baseline is replaced only after operator acceptance.
- Changes to the promo film (A5 wording and numbers) are **out of scope** until the operator
  decides separately.

## Baseline (2026-11-18, 25 cases)

Recorded in `docs/EVALUATION.md` and `tests/eval/predictions.baseline.jsonl`:

| Metric | Value |
| --- | --- |
| Accuracy | 0.640 |
| Macro-F1 | 0.625 |
| Misleadingness recall (`true_but_misleading`) | 0.333 |
| `true_but_misleading` precision / recall | 0.667 / 0.333 |
| `partially_false` precision / recall | 0.000 / 0.000 |
| Gate-downgrade rate | 0.160 |
| Cost per check | $0.003248 |

The recorded confusion matrix:

- `true_but_misleading` (6 cases): 2 correct, 2 predicted `partially_false` (claim-001,
  claim-003), 2 predicted `insufficient_evidence` with gate downgrade (claim-006,
  claim-009).
- `partially_false` (2 cases): both predicted `insufficient_evidence` (claim-030,
  claim-032).
- `true` (6 cases): 5 correct, 1 predicted `true_but_misleading`.
- `contested` (1): correct; `false` (2): correct; `insufficient_evidence` (4): 3 correct,
  1 predicted `contested`; `not_checkable` (4): 3 correct, 1 predicted
  `insufficient_evidence`.

A single run is noisy: three runs of the same code on the same fixture index scored 0.560,
0.640 and 0.720. Every live comparison in this plan therefore uses several runs, not one
accuracy figure.

## Guardrails

- Do not change verdict rules, the gate, contradiction detection or another hard invariant
  without explicit human confirmation. Do not weaken the gate to raise recall.
- Do not change labels to match predictions. Labels are set against
  `tests/fixtures/corpus/` per `tests/eval/GUIDE.md`.
- Live model calls are explicit, budgeted and reported. Regular tests never call a model or
  the network.
- Run live evaluations on a fixture-seeded stack, not on the live corpus instance. The
  procedure is in `docs/EVALUATION.md` ("Baseline": `make seed-fixtures`, disposable
  Compose project).
- Keep the existing committed baseline until a new baseline is accepted. Experiment
  predictions stay out of the committed baseline until acceptance.
- The film changes stay on their own branch/work and are not part of this plan.

## Phase 0 — Error analysis from stored results (no model calls)

**Scope:** inspect the stored results of claim-001, claim-003, claim-006, claim-009,
claim-030, claim-032 and the one `true` case predicted as `true_but_misleading`.

For each case record:

- extracted statements, kinds and layers;
- the verdict path and the gate reason;
- every `what_is_missing` item and whether it has a qualifying source;
- whether the failure is retrieval, extraction, verification, gate mapping, or a label or
  fixture problem.

Output: a short report (proposed `docs/EVAL_IMPROVEMENT_REPORT.md`) with one cause and one
recommended experiment per case.

**Done when:** every target case has a traced cause; no code changed. `[agent]`

## Phase 1 — Fixture and label-note changes for claim-030 and claim-001 (Options A and B2)

**Fixture document 1 (claim-030, approved and committed in `bfc4b92`):**
`tests/fixtures/corpus/crime-national-trend.md`

- Title: "Registered crime: national totals, reporting year 2025 (fixture)".
- Publisher: Federal Criminal Police Office (BKA); English; domain target `racism` /
  `politics`; fixture licence metadata as in the other fixture documents.
- Content supports the direction (nationwide registered crime rose in 2025 compared with
  2024) and refutes the magnitude (3.8 percent, not twelve percent), with a note on
  recording changes and on suspects not being convictions.
- `claim-030` keeps `expected_verdict: partially_false`; its `note` cites the new document.

**Fixture document 2 (claim-001, Option B2; approved, committed in `1357514`, indexed):**
`tests/fixtures/corpus/crime-raw-suspect-counts.md`

- Title: "Registered non-German suspects: raw counts, 2015 to 2024 (fixture)".
- Publisher: Federal Criminal Police Office (BKA); English; domain target `racism` /
  `politics`; same PKS dataset as the other PKS fixtures.
- Content supports the raw-count core: 600,000 non-German suspects in 2015 to 900,000 in
  2024 (+50 percent), split into resident and non-resident suspects (568,000 + 32,000 and
  650,000 + 250,000), not divided by the resident population, while the recorded rate per
  100,000 non-citizen residents fell. This makes the label note "raw suspect counts
  presented as a causal claim" true against the fixture corpus without a relabel.
- `claim-001` keeps `expected_verdict: true_but_misleading`; its `note` cites the new
  document.
- Stop for operator approval of the wording and numbers before indexing. `[human]`

Both documents are in the corpus before baseline B: a baseline recorded on only one of them
would be invalidated by the second corpus change. After approval: seed the fixture stack
with the new 25-document corpus and record a new reference baseline (three live runs, saved
per case). This new baseline replaces the old comparison base for every later experiment
because the corpus changed. It runs on current code without the dual-stance or rubric
changes (Variante A), so corpus effects and later code effects stay separable.

**Done when:** both fixture documents are approved and indexed; three baseline-B runs are
recorded with spend; the operator accepts baseline B. `[human]`

## Phase 2 — Measurement prerequisites

- Confirm that the evaluation replay reports confusion matrix, per-verdict precision,
  recall and F1, misleadingness recall, gate-downgrade rate, and results by flag
  (cross-lingual, stale, injection).
- If the replay does not show these yet, add them as offline reporting; no model calls.
- Decide the acceptance thresholds for the experiment series, for example:
  - mean `true_but_misleading` recall over three runs above baseline B;
  - no material drop in `true` precision or `true_but_misleading` precision;
  - no new failure on the fixed `partially_false` cases;
  - gate-downgrade rate does not rise.

**Done when:** the diagnostics are reproducible offline; the operator confirms the
acceptance thresholds. `[human]`

## Phase 3 — Fix claim-032 without a new fixture (existing data)

The stored result shows the cause: the existing `environment-distractor.md` is cited only
as `refutes`, while the same passage supports the particulate-matter decline and refutes
the universal "every pollutant" through flat ozone. The gate correctly demands supported
and refuted material for `partially_false`.

Work options (diagnosis decides which):

- verification emits separate support and refute links for the distinct parts of the
  claim, or the claim is split into its factual parts before verification;
- keep the gate rule unchanged.

**Done when:** claim-032 reaches `partially_false` in repeated runs and the gate rule is
unchanged. `[agent]` / acceptance `[human]`

## Phase 4 — Raise `true_but_misleading` recall (main goal)

Diagnosis-driven experiments, one configuration at a time:

1. **Truth core versus conclusion:** tighten the extraction and verification rubric so
   "the factual core is accurate but the implied conclusion does not follow" is not
   classified as `partially_false`. Target claim-003 first; for claim-001, check whether the
   new raw-count fixture already supports the core and add a measure-matching clarification
   only if rate evidence still refutes the count claim.
2. **Gate downgrades on missing context:** for claim-006 and claim-009, inspect which
   `what_is_missing` item lacks a qualifying source. Improve the source mapping and, if
   the failure is cross-lingual, retrieval/evidence linking for German documents in an
   English claim. Keep the gate's source requirement unchanged.
3. **Precision guard:** check the one `true` case that was predicted `true_but_misleading`.
   Require every missing-context item to be source-backed and material to the conclusion;
   do not borrow a more absolute conclusion than the claim states.
4. Only if the diagnosis shows retrieval cannot reach a decisive fixture passage: add a
   targeted retrieval change (query expansion, translation, chunk selection). Any new model
   call goes through the LLM gateway and counts against the budget.

For each candidate configuration:

- run offline checks and targeted unit/integration tests first;
- run three live evaluations on the same fixture stack and compare per-case results and
  mean values against baseline B;
- stop and report after each configuration; do not silently replace the baseline.

**Done when:** a configuration improves `true_but_misleading` recall over baseline B
across the repeated runs and meets the agreed precision/guardrail thresholds. `[human]`

## Phase 5 — Verification and acceptance

- Run `make verify-fast`, the changed unit/integration tests, and `make verify` before
  accepting.
- Record the new predictions, metrics, spend and the changed files in the report.
- Stop for operator acceptance of the new baseline and report. `[human]`
- Update `docs/EVALUATION.md` with the new baseline and its date after acceptance.

**Done when:** tests pass, the report reproduces the numbers offline with
`make eval-recorded`, and the operator accepts. `[human]`

## Out of scope / deferred

- A5 promo wording ("hardest class" / "lowest recall") and new metrics in the film:
  operator decides later.
- Any change to the 25-case count.
- Any further fixture document beyond the two approved for Phase 1 (claim-030 totals,
  claim-001 raw counts), unless Phase 0/3 proves the current corpus has no solution for a
  specific case and the operator approves it.

## Budget estimate

At ~$0.081 per full 25-case live run: three baseline-B runs + three runs per tested
configuration. The operator chose Variante A, so there are no separate 23-document control
runs. Five configurations cost under $1.70 in model spend of the $20 budget. Stop and
report if experiments approach $5, and do not exceed $20. Latency per full run matters more
than cost: budget time for repeated runs on the fixture stack.

The $0.081 figure is the recorded 2026-11-18 baseline. A full-pipeline run on 2026-12-15
(0.9.0, including narratives) cost $0.213575; measure the first baseline-B run and use the
actual figure for the rest of the budget. The $20 ceiling and the $5 stop threshold stand.

## Progress

1. Phase 0: stored results read and cause report written. Done (`docs/EVAL_IMPROVEMENT_REPORT.md`). `[agent]`
2. Claim-030 fixture and note: approved, committed in `bfc4b92`. Not yet indexed. `[human]`
3. Claim-001 raw-count fixture and note: approved, committed in `1357514`, indexed.
   `[agent]` then `[human]`
4. Baseline B: seeded the disposable fixture stack with the 25-document corpus and recorded
   three fresh runs on current code. Done; results in `docs/EVAL_IMPROVEMENT_REPORT.md`
   ("Baseline B"). The first attempt hit a passage-insert race; fixed in `537fb4b`. One run
   had an `invalid_model_output` failure on claim-013 and was completed by one retry.
   Awaiting operator acceptance. `[agent]` then `[human]`
5. Dual-stance links, claim-032, claim-045 precision guard and the claim-003/006/009 rubric
   experiments: after baseline B acceptance. `[agent]`
