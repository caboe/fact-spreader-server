# Plan — evaluation recall and precision improvements

**Date:** 2026-12-16.
**Status:** complete and accepted by the operator on 2026-12-17. Phases 0–4 are accepted;
thresholds are confirmed. Configuration 2 (extraction prompt 3, verification prompt 5,
commit `3a4f949`) met every threshold in three runs (mean accuracy 0.907, macro-F1 0.886,
TBM recall 0.944, TBM precision 0.952, `true` and `partially_false` 1.000/1.000, gate
0.000) and was adopted as **Baseline C**
(`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`). `make eval-recorded`
defaults to Baseline C and `docs/EVALUATION.md` is updated. Phase 5 verification is green.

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
- **Baseline B accepted (2026-12-16):** three runs committed as
  `tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl`; the old baseline is
  archived; the offline replay scores multiple runs and reports diagnostics; acceptance
  thresholds proposed for operator confirmation (report, Phase 2).
- **Acceptance thresholds confirmed (2026-12-16):** as proposed in Phase 2/report.
- **Phase 3 (2026-12-16):** dual-stance links approved; implemented with prompt version 3;
  gate rules unchanged. Accepted by the operator.
- **Phase 4 (2026-12-17):** configuration 2 meets all confirmed thresholds; accepted by the
  operator as the new baseline.
- **Baseline C accepted (2026-12-17):** committed as
  `tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`; default `make eval-recorded`
  and `docs/EVALUATION.md` follow it. Baseline B is kept as the previous comparison base.
- **Promo film (2026-12-17):** Cut A was updated (mechanism framing, first-name
  introduction, Baseline C / optimization numbers) and rendered on the separate
  `feat/promo-prototype` branch (commit `c292579`); Cut B remains deferred.

## Baselines

The accepted current baseline is **Baseline C (2026-12-17)**, committed as
`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`: mean accuracy **0.907**,
macro-F1 **0.886**, TBM recall **0.944**, TBM precision **0.952**, `true` and
`partially_false` 1.000/1.000, gate-downgrade 0.000. Details in `docs/EVALUATION.md` and in
the report (Phase 4). The previous comparison base remains baseline B below.

### Baseline B (2026-12-16, 25 cases, three runs) — previous comparison base

Committed as `tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl`; details in
`docs/EVALUATION.md` and `docs/EVAL_IMPROVEMENT_REPORT.md`. Mean (min–max) over the three
runs: accuracy **0.587** (0.560–0.600), macro-F1 **0.549** (0.509–0.571), misleadingness
recall **0.278** (0.167–0.333), TBM precision 0.500, gate-downgrade rate 0.080
(0.040–0.160), cost **$0.0798/run**. Only 13 of 25 cases have the same verdict in all three
runs, so comparisons use the three-run mean and per-case stability. The previous baseline
is archived as `tests/eval/predictions.baseline-2026-11-18.jsonl`.

## Previous baseline (2026-11-18, 25 cases, archived)

Recorded in `docs/EVALUATION.md` (historical section) and
`tests/eval/predictions.baseline-2026-11-18.jsonl`:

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

The offline replay now scores multi-run baselines and reports per-run metrics,
mean/min/max, a confusion matrix (summed over runs), accuracy by required flag and per-case
stability; `--live` requires `--out` and the Makefile writes live runs to
`.local/eval-live.jsonl` with `--fresh` instead of overwriting the baseline (`4fed7ce`).
`make eval-recorded` reproduces baseline B offline.

Confirmed acceptance thresholds (operator, 2026-12-16; full text in the report):

- primary: mean TBM recall over three runs **≥ 0.444** (baseline 0.278), at least two runs
  ≥ 0.333, claim-003/006/009 ≥ 2/3 each, claim-001 ≥ 2/3, no TBM case below 1/3;
- precision/other classes: mean `true` precision ≥ 0.800, `true` recall ≥ 0.667, TBM
  precision ≥ 0.500, accuracy ≥ 0.587, macro-F1 ≥ 0.549; stable anchors ≥ 2/3 each;
  claim-013 and claim-045 correct in ≥ 2/3 each;
- `partially_false`: claim-030 and claim-032 ≥ 2/3 each;
- gate/hygiene: mean gate-downgrade rate ≤ 0.080; no failed jobs (one documented retry
  for `invalid_model_output` allowed); spend and latency reported.

**Done when:** the diagnostics are reproducible offline; the operator confirms the
acceptance thresholds. `[human]` — done; thresholds confirmed on 2026-12-16.

## Phase 3 — Fix claim-032 without a new fixture (existing data)

**Done (2026-12-16, commit `b2ddc20`).** Baseline B showed claim-032 (and claim-030) `false` in all three
runs: verification recorded the supported part in `what_is_true` (particulate matter
declined; registered crime rose 3.8 percent) but proposed `false` with its only relevant
passage linked as `refutes`. The fix is in `verification.py`:

- prompt version 3 asks for `partially_false` when the statement itself has a supported
  material part and a contradicted material part (a rise supported but the magnitude
  wrong; a trend holding for one measured item but not all; a failing universal qualifier
  over a supported core), with `supports` and `refutes` links; one passage may carry one
  `supports` and one `refutes` link for the same evidence id; `false` is reserved for a
  wholly contradicted core;
- `_validate` dedupes links by `(evidence_id, stance)` so both stances survive;
- the gate is unchanged; `PROTOCOL.md` §2.5/§3.4 states the same-source rule explicitly;
  `DECISIONS.md` D160; tests in `test_verification_links.py` and `test_gate.py`.

Three fresh runs on the same fixture stack and index (prompt version 3): claim-032
`partially_false` **3/3** (run 1 stored result has E1 `supports` + E1 `refutes`,
`independent_sources = 1`, no downgrade) and claim-030 `partially_false` **3/3**. Run
metrics, target cases, threshold check and spend are in the report (Phase 3). The full
threshold set is not yet met: mean TBM recall 0.389 < 0.444; claim-001/006/009 are 1/3 each;
claim-013 is 0/3 and claim-045 1/3 against the ≥ 2/3 precision guards.

**Done when:** claim-032 reaches `partially_false` in repeated runs and the gate rule is
unchanged. `[agent]` / acceptance `[human]` — met; awaiting operator acceptance.

## Phase 4 — Raise `true_but_misleading` recall (main goal)

Diagnosis-driven experiments, one configuration at a time:

Starting point is the Phase 3 configuration (dual-stance links, prompt version 3), measured
against baseline B; the confirmed thresholds apply to every candidate.

1. **Truth core versus conclusion / claim stability:** claim-003 is TBM 2/3 (run 3 became
   `contested`: one extracted statement with supports and refutes from different documents);
   claim-001 is TBM 1/3 (not_checkable in run 2, insufficient with gate downgrade in run
   3). Diagnose the stored results; consider the extraction fact/implied-conclusion split
   and prompt guidance, and a measure-matching clarification if rate evidence refutes the
   raw-count core. Keep the raw-count fixture.
2. **Gate downgrades on missing context:** claim-006 and claim-009 are TBM 1/3 each,
   otherwise insufficient (claim-009 gate downgraded in runs 1 and 3; claim-001 also gate
   downgraded in run 3). Inspect which `what_is_missing` item lacks a qualifying source;
   improve source mapping and, if cross-lingual, evidence linking for German documents.
   Keep the gate's source requirement unchanged.
3. **Precision guards:** claim-013 (expected `true`, TBM 3/3) and claim-045 (`true`, 1/3 in
   Phase 3, 2/3 in baseline B). Require every missing-context item to be source-backed and
   material to the conclusion; do not borrow a more absolute conclusion than the claim
   states; check translation/qualifier handling. Both must reach ≥ 2/3.
4. **Other TBM cases:** claim-027 and claim-028 are TBM 1/3 each (stale/injection); inspect
   their stored results. TBM mean ≥ 0.444 needs these plus claim-001/006/009 stability.
5. Only if the diagnosis shows retrieval cannot reach a decisive fixture passage: add a
   targeted retrieval change (query expansion, translation, chunk selection). Any new model
   call goes through the LLM gateway and counts against the budget.

For each candidate configuration:

- run offline checks and targeted unit/integration tests first;
- run three live evaluations on the same fixture stack and compare per-case results and
  mean values against baseline B;
- stop and report after each configuration; do not silently replace the baseline.

**Done (2026-12-17, configuration 2; accepted).** Two configurations were run on
the same stack/index, three runs each. Configuration 1 (extraction prompt 2, verification
prompt 4) gave mean accuracy 0.853, macro-F1 0.843, TBM recall 0.667 and TBM precision
1.000, but claim-001 and claim-028 stayed 0/3. Configuration 2 (extraction prompt 3,
verification prompt 5, commit `3a4f949`) added narrow rules for explicit conclusions and
instruction-like input, explicit causal denial versus alternative explanations, and
unnamed "the claim" antecedents; it meets every threshold: mean accuracy **0.907**,
macro-F1 **0.886**, TBM recall **0.944**, TBM precision **0.952**, `true` and
`partially_false` 1.000/1.000, gate-downgrade 0.000; claim-001/003/006/009/027/028 are each
≥ 2/3 and claim-013/045 are 3/3. Diagnosis, tables, remaining non-threshold misses
(claim-023, claim-039, claim-047) and spend are in the report (Phase 4). The operator
accepted the runs on 2026-12-17; they are committed as Baseline C
(`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`), `make eval-recorded`
defaults to them, and `docs/EVALUATION.md` is updated. `make verify-fast` (409 passed, 239
deselected) and `make verify` are green.

**Done when:** a configuration improves `true_but_misleading` recall over baseline B
across the repeated runs and meets the agreed precision/guardrail thresholds. `[human]` —
met by configuration 2 and accepted by the operator on 2026-12-17.

## Phase 5 — Verification and acceptance

- Run `make verify-fast`, the changed unit/integration tests, and `make verify` before
  accepting.
- Record the new predictions, metrics, spend and the changed files in the report.
- Stop for operator acceptance of the new baseline and report. `[human]`
- Update `docs/EVALUATION.md` with the new baseline and its date after acceptance.

**Done (2026-12-17):** tests pass, the report reproduces the numbers offline with
`make eval-recorded`, Baseline C is committed and `docs/EVALUATION.md` is updated; the
operator accepted the runs. The Baseline C files are
`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`, and `make eval-recorded`
defaults to them.

**Done when:** tests pass, the report reproduces the numbers offline with
`make eval-recorded`, and the operator accepts. `[human]` — done.

## Out of scope / deferred

- Promo-film Cut B (B1–B7) remains deferred; Cut A was updated on
  `feat/promo-prototype` (`c292579`: mechanism framing, first-name introduction,
  Baseline C figures).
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

The $0.081 figure is the recorded 2026-11-18 baseline. Baseline B cost $0.0798 per run on
average; the Phase 3 three-run configuration cost $0.259750. Phase 4 configuration 1 cost
$0.245000 and configuration 2 cost $0.262150. Total stack spend to date is **$1.172267**
(seed, baseline attempts, baseline-B runs, Phase 3 and Phase 4 runs), leaving **$18.83 of
the $20 budget**. The $5 stop threshold stands.

## Progress

1. Phase 0: stored results read and cause report written. Done (`docs/EVAL_IMPROVEMENT_REPORT.md`). `[agent]`
2. Claim-030 fixture and note: approved, committed in `bfc4b92`, indexed. `[human]`
3. Claim-001 raw-count fixture and note: approved, committed in `1357514`, indexed.
   `[agent]` then `[human]`
4. Baseline B: seeded the disposable fixture stack with the 25-document corpus and recorded
   three fresh runs on current code. Done; results in `docs/EVAL_IMPROVEMENT_REPORT.md`
   ("Baseline B"). The first attempt hit a passage-insert race; fixed in `537fb4b`. One run
   had an `invalid_model_output` failure on claim-013 and was completed by one retry.
   Accepted by the operator and committed as three run files in `4fed7ce`. `[agent]` then
   `[human]`
5. Phase 2 diagnostics: multi-run replay, confusion matrix, per-flag results and per-case
   stability implemented in `4fed7ce`; thresholds proposed in the report and confirmed by
   the operator. Done. `[agent]` then `[human]`
6. Phase 3: dual-stance links, prompt version 3 and `_validate` (id, stance) implemented;
   claim-032 and claim-030 reach `partially_false` 3/3 in three runs with the gate
   unchanged. Done and accepted. `[agent]` then `[human]`
7. Phase 4: configurations 1 and 2 evaluated (three runs each). Configuration 2 met all
   confirmed thresholds (commit `3a4f949`); results in the report. Accepted by the operator.
   `[agent]` then `[human]`
8. Phase 5: `make verify-fast` (409 passed, 239 deselected) and `make verify` green; the
   three runs committed as Baseline C
   (`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`), default
   `make eval-recorded` re-run, `docs/EVALUATION.md` updated, operator acceptance recorded.
   Done. `[human]`
