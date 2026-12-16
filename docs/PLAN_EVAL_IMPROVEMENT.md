# Plan — evaluation recall and precision improvements

**Date:** 2026-12-16.
**Status:** approved by the operator on 2026-12-16; implementation in progress. Phase 0 is
complete and reported in `docs/EVAL_IMPROVEMENT_REPORT.md`; the Phase 1 fixture is proposed
there and awaits operator approval before indexing.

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

## Phase 1 — Fixture and label changes for claim-030 (Option A)

**Fixture document (proposed):** `tests/fixtures/corpus/crime-national-trend.md`

- Title: "Registered crime: national totals, reporting year 2025 (fixture)".
- Publisher: Federal Criminal Police Office (BKA), or another fixture publisher.
- English, domain target `racism` / `politics`, fixture licence metadata as in the other
  fixture documents.
- Content must do both things:
  1. support the direction: nationwide registered crime **rose** in 2025 compared with 2024;
  2. refute the magnitude: the rise was **not twelve percent** (for example 3.8 percent),
     with a note on recording changes and on suspects not being convictions.
- `claim-030` keeps `expected_verdict: partially_false`; its `note` is updated to cite the
  new fixture document.
- Stop for operator approval of the wording, number and label before indexing. `[human]`

After approval: seed the fixture stack with the new 24-document corpus and record a new
reference baseline (three live runs, saved per case). This new baseline replaces the old
comparison base for every later experiment because the corpus changed.

**Done when:** the fixture document is approved and indexed; three baseline-B runs are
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
   classified as `partially_false`. Target claim-001 and claim-003 first.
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
- Any fixture document other than the one approved in Phase 1, unless Phase 0/3 proves
  the current corpus has no solution for a specific case and the operator approves it.

## Budget estimate

At ~$0.081 per full 25-case live run: three control runs + three baseline-B runs + three
runs per tested configuration. Five configurations cost under $1.70 in model spend of the
$20 budget. Stop and report if experiments approach $5, and do not exceed $20. Latency per
full run matters more than cost: budget time for repeated runs on the fixture stack.

The $0.081 figure is the recorded 2026-11-18 baseline. A full-pipeline run on 2026-12-15
(0.9.0, including narratives) cost $0.213575; measure the first baseline-B run and use the
actual figure for the rest of the budget. The $20 ceiling and the $5 stop threshold stand.

## First actions after approval

1. Phase 0: read the stored results and write the cause report. `[agent]`
2. Draft the claim-030 fixture document and the updated note for approval. `[agent]` then
   `[human]`
