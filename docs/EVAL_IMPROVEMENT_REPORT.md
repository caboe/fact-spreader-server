# Evaluation improvement report

**Status:** Phase 4 is complete and accepted. Configuration 2 met every confirmed
threshold: three runs give mean accuracy 0.907, macro-F1 0.886, TBM recall 0.944, TBM
precision 0.952, `true` and `partially_false` precision/recall 1.000/1.000, and
gate-downgrade rate 0.000, with no failed checks. The operator accepted the runs on
2026-12-17; they are committed as **Baseline C**
(`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`), the default
`make eval-recorded` replays them, and `docs/EVALUATION.md` is updated. Phase 5 is
complete (verification green; baseline adopted).

**Plan:** `docs/PLAN_EVAL_IMPROVEMENT.md`
**Date:** 2026-12-17
**Branch:** `feat/eval-improvement` (based on `main` at `309ca02`, 0.11.0)
**Commits:** `4143817` (plan), `35bb620` (this report), `bfc4b92` (claim-030 fixture),
`1357514` (claim-001 fixture), `6970ae2` (Phase 1 docs), `537fb4b` (passage-concurrency
fix), `4fed7ce` (baseline-B runs, multi-run replay, EVALUATION docs), `e5db61a` (baseline B
report), `eac5e45` (Phase 2 report/thresholds), `b2ddc20` (prompt v3, dual-stance
validator, PROTOCOL/DECISIONS, tests), `95d050c` (Phase 3 report), `3a4f949` (Phase 4
rubrics, prompt-version recording, D161)

## Operator decisions recorded (2026-12-16)

- **Dual-stance links:** approved. One evidence id may carry one `supports` and one
  `refutes` link; the gate rules stay unchanged. Implementation follows baseline B
  acceptance.
- **Claim-030 fixture:** wording, numbers (5,900,000 → 6,124,200, +3.8%), BKA publisher
  and shared `dataset_id` approved; committed in `bfc4b92`.
- **Claim-001:** Option B2 — add the raw suspect counts fixture, keep the label
  `true_but_misleading`. Wording and numbers approved; committed in `1357514` and indexed.
- **Baseline B corpus and timing:** confirmed on 2026-12-16 — 25 documents, current code,
  before the dual-stance and rubric changes.
- **Claim-045:** keep `true` and test the precision/materiality guard.
- **Ordering (Variante A):** baseline B runs on current code with the final fixture corpus,
  before the dual-stance and rubric changes. No separate 23-document control runs.
- **Baseline-B stack:** disposable fixture project with its own ports, volumes and image
  tag; main stack and live corpus untouched; three fresh runs saved per case; committed
  baseline replaced only after operator acceptance.
- **Baseline B acceptance (2026-12-16):** accepted as the comparison base, including both
  proposals: the three runs are committed as the new baseline and the offline replay scores
  multiple runs with diagnostics; `docs/EVALUATION.md` updated.
- **Acceptance thresholds (2026-12-16):** confirmed as proposed in Phase 2 below.
- **Phase 3 (2026-12-16):** dual-stance links and the `partially_false` verification rule
  implemented (prompt version 3); gate rules unchanged. Accepted by the operator.
- **Phase 4 (2026-12-17):** two configurations evaluated; configuration 2 met all
  confirmed thresholds. Accepted by the operator.
- **Baseline C accepted (2026-12-17):** the three configuration-2 runs were adopted as
  `tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`; `make eval-recorded`
  defaults to them and `docs/EVALUATION.md` records Baseline C.

## Method and limits

- Read the seven stored baseline results from the running Postgres by `result_id` from
  the archived 2026-11-18 predictions
  (`tests/eval/predictions.baseline-2026-11-18.jsonl`). No model calls and no network calls.
- For each result: extracted statements, kinds, verdicts, gate reasons, evidence links and
  stances, evidence grades, `what_is_missing` and `what_is_unverifiable`. Code references
  are to the current tree's pure functions (`gate.py`, `verification.py`, `extraction.py`,
  `runner.py`).
- The stored results were produced on 2026-11-18 by `software_version` 0.1.0 with
  verification prompt version 1, before the narrative-layer extraction and the relevance
  cut. Current `main` has verification prompt version 2, narrative statements and other
  changes. This report traces the mechanisms that still exist in current code; a new
  baseline on current code is required before judging current behaviour (Phase 1).
- All evidence in the seven results is grade A and the gate minimum is B, so no failure is
  a source-quality failure.
- Stored downgraded statements are post-gate: `runner._build_statement` clears
  `what_is_missing` and moves those items into `what_is_unverifiable`; `gate.reason` keeps
  the downgrade reason. Where the original missing items cannot be reconstructed, this
  report says so.

## Summary

TBM = `true_but_misleading`.

| Case | Expected → predicted | Statement path (stored) | Gate | Cause class | Proposed experiment |
| --- | --- | --- | --- | --- | --- |
| claim-001 | TBM → partially_false | S1 fact `false`; S2 implied conclusion `TBM` | no downgrade | verification: rate evidence treated as refuting a raw-count claim; corpus had no raw counts | raw-count fixture (Option B2); measure clarification only if needed |
| claim-003 | TBM → partially_false | S1 fact `TBM`; S2 implied conclusion `false` | no downgrade | verification: alternative explanations treated as refutation | explanatory-overreach rule |
| claim-006 | TBM → insufficient_evidence | S1 fact `insufficient`; S2 fact downgraded | `no_qualifying_source` on S2 | verification + ungrounded confounders in `what_is_missing` | causal-gradient rule + grounded missing context only |
| claim-009 | TBM → insufficient_evidence | S1 fact `insufficient`; S2 implied conclusion downgraded | `missing_context_unsupported` on S2 | ungrounded confounders in `what_is_missing` | grounded missing context only |
| claim-030 | partially_false → insufficient_evidence | S1 fact `insufficient` | none (pass-through) | fixture gap; one evidence id cannot carry two stances | Phase 1 fixture + dual-stance links |
| claim-032 | partially_false → insufficient_evidence | S1 fact downgraded | `no_qualifying_source` | one evidence id cannot carry two stances | dual-stance links, no new fixture |
| claim-045 | true → TBM | S1 fact `TBM` | no downgrade | verification over-flags qualifier/translation | precision/materiality guard |

## Per-case findings

### claim-001 — stored result `fc_01M7PXZSH39DY9316T5ZCJR70R`

**Path.** S1 (`fact`): `false`, not downgraded; links E5 `refutes`, E3 `mixed`,
E1/E2/E4/E6 `context`. S2 (`implied_conclusion`): `true_but_misleading`, not downgraded;
links E3/E1 `supports`, E2/E7/E9/E6 `context`. Overall `partially_false` because
`overall_verdict` maps `false + true_but_misleading` to `partially_false`. One
`audit_incomplete` warning on S1.

**Missing context.** S1 lists age (E4, E2), SES (E2, E6) and reporting/suspects-vs-convictions
(E2); S2 lists age (E2, E9, E6), reporting (E7) and suspects-vs-convictions (E2, E7). Every
item cites a quality link, so the gate's missing-context rule is not the cause.

**Cause.** S1 is false because verification compared the 2015 suspect rate (7,100 per
100,000, E1) with the 2024 rates (5,200 in E3, 3,900 in E5) and concluded that the
registered rate "fell rather than rose sharply". The fixture corpus has no raw suspect
counts or national totals; E1/E3/E5 are rates per 100,000. The expected label's note reads
the first clause as a raw-count claim ("raw suspect counts presented as a causal claim").
Turning a rate decline into a refutation of a count or unspecified claim is a measure
mismatch, and it is what makes S1 false. As a pure rate claim, the fixture would instead
contradict the label; the label is only defensible on the count reading.

**Operator decision (2026-12-16): Option B2.** claim-001 is read as a raw-count claim,
the label stays `true_but_misleading`, and one new fixture document supplies the raw counts
(below). The rate reading (Option B1/relabel) was rejected. With the new document, S1 is
supported by the raw counts, S2 remains TBM, and overall TBM is expected without a relabel.
If baseline B still lets the rate documents refute the count claim (S1 `false`, or a
support/refute mix from different documents that the gate calls `contested`), the fallback
experiment is a measure-matching clarification: a per-capita rate does not by itself refute
a claim about raw counts. Controls: claim-016/017 (`false`), claim-044 (contested rates) and
claim-045 (unit precision).

### claim-003 — stored result `fc_01M7PY268VXNJKM2EGE6B79C1R`

**Path.** S1 (`fact`): `true_but_misleading`, not downgraded; E6 `supports`,
E1/E3/E2/E5/E4 `context`; all four missing items are grounded in quality links. S2
(`implied_conclusion`): `false`, not downgraded; E1/E3/E5/E7 `refutes`, E2 `context`.
Overall `partially_false` because `true_but_misleading + false` maps to
`partially_false`. No warnings.

**Cause.** Verification treated "the difference must be cultural" as refuted by the adjusted
studies. The corpus does not explicitly deny that cultural factors exist; it says the raw
difference shrinks substantially after controls and largely disappears for several groups
and offence types, that reporting explains part of the residual, and that a causal reading
of the raw figures is unsupported. That is a supported residual association read as a
cultural explanation: the misleadingness pattern the label names, not an explicit
contradiction of the empirical core. The prompt already says that adjusted or explanatory
evidence is context rather than refutation, but the model applied `refutes` to the
explanatory sources anyway. No retrieval or gate failure.

**Recommended experiment.** Strengthen the verification rubric for absolute
causal/explanatory conclusions built on a supported association: mark the association source
`supports` (E6 or the adjusted estimate), mark the alternative explanations `context`, put
the alternatives in `what_is_missing`, and return TBM; reserve `false` for claims whose
core a source explicitly denies (claim-016/017 as controls). Expected S2 TBM → overall TBM.
Note that current extraction's narrative layer may already move "so the difference must be
cultural" to a narrative statement with no verdict; baseline B on current code must be read
before changing the rubric.

### claim-006 — stored result `fc_01M7PY37E76G6XHP6CX1GNG6GS`

**Path.** S1 (`fact`): `insufficient_evidence`, not downgraded; E1 `context`, E2/E5
`context` (unrelated crime documents). S2 (`fact`): `insufficient_evidence`, gate
downgraded with reason `no_qualifying_source` and message "No qualifying source supports
the core of the statement"; E1 `mixed`. Overall insufficient because both decided
statements ended insufficient. One `gate_downgraded` warning on S2.

**Missing context.** S1 lists a causal-effect gap (E1), household-vs-individual (E1) and a
labour-market item (part_time_share, evidence empty). The third item has no source. S2's
missing items were cleared by the downgrade; its stored unverifiable list still contains
the household-vs-individual and labour-market items and the gate fallback. The gate reason
`no_qualifying_source` fires before the missing-context checks, so the first failure is the
absent `supports` side.

**Cause.** Three mechanisms compound. (1) Verification read "causes" as requiring causal
identification: E1 is an adjusted prospective association with partial mediation, not a
causal estimate, so S1 was proposed insufficient with E1 as context only. (2) S2 ("as the
income gradient in the data shows") linked E1 as `mixed`, so `supporting` was empty and
the gate correctly downgraded a TBM proposal. (3) Extraction returned no topics and domain
tags economics/poverty; the `_infer_topics` fallback then applied the labour_statistics
checklist (part-time share, participation, household, annual-vs-weekly) to a health claim.
The ungrounded `part_time_share` item in S1 would have failed the TBM missing-context gate
even if S1 had been proposed TBM. Retrieval found the one relevant source E1; the other
candidate documents are unrelated crime fixtures. No retrieval failure.

**Recommended experiment.** (a) Rubric: a causal claim resting on a supported observational
gradient is TBM — mark the association source `supports`, put the causal gap, mediation and
household/individual distinction in `what_is_missing` with E1, and do not turn a supported
gradient into insufficient. (b) Prompt: only evidence-backed missing context belongs in
`what_is_missing`; unaddressed confounders with no corpus source go to
`what_is_unverifiable` and leave `audit_complete` false. (c) If the labour checklist keeps
polluting health claims, refine the domain-tag topic fallback as a separate experiment.
Expected overall TBM (S1 TBM + S2 TBM, or S1 insufficient + S2 TBM).

### claim-009 — stored result `fc_01M7PYBCD8ZTYTMTCY8Z14NK24`

**Path.** S1 (`fact`): `insufficient_evidence`, not downgraded; E4 `mixed`,
E1/E3/E2 `context`. S2 (`implied_conclusion`): gate downgraded with reason
`missing_context_unsupported` and message "A missing-context item has no qualifying
source"; E4 `supports`, E1/E3/E2 `context`. Overall insufficient.

**Missing context.** S1 lists part-time share (E1, E3, E4), annual-vs-weekly (E2, E4),
participation (evidence empty) and household-vs-individual (evidence empty). S2's missing
items were cleared; its stored unverifiable list contains the same family plus "a source
was found, but it did not meet the evidence gate". All links are quality A and E4
carries the `supports` stance, so the gate message identifies at least one proposed
`what_is_missing` item without a quality evidence id — matching the ungrounded checklist
items.

**Cause.** (1) S2 proposed TBM with E4 supporting the per-worker aggregate and E1/E3/E2
qualifying it, but put ungrounded confounders (participation, household-vs-individual) in
`what_is_missing`; the gate correctly requires every missing item to cite qualifying
evidence and downgraded. (2) S1 was judged insufficient because no passage gives a German
average *weekly* hours figure or ranking: E4 reports annual hours per worker (comparatively
low), E2 warns that annual and weekly hours are different measures, and E1/E3 describe the
composition effect. That is honest against the corpus, and overall TBM does not require S1
to be true: TBM + insufficient maps to TBM once S2 survives the gate. (3) Retrieval worked:
both German documents (E1 Destatis, E2 IAB) and both English documents (E3 Eurostat, E4
OECD) were retrieved and read; no cross-lingual retrieval gap in this stored run.

**Recommended experiment.** Apply the grounded-missing-context prompt fix from claim-006.
Expected S2 TBM, S1 insufficient → overall TBM. Keep an eye on the German documents
remaining in the candidate set after the 25-document corpus change; no retrieval change
unless baseline B shows they drop. **Operator note:** S1's "weekly" and "Germany" wording is
not directly supported by the corpus (E4 is an annual indicator without a country name).
Overall TBM is still reachable with S1 insufficient, so no fixture or label change is
proposed; if S1 itself should be supported, that is a separate fixture/label decision.

### claim-030 — stored result `fc_01M7PYGAMJQXSS7MNRK84HGB9C`

**Path.** S1 (`fact`): `insufficient_evidence`, not downgraded; links E5/E4/E1/E3/E2/E6
all `context`. The gate returns an insufficient proposal unchanged and counts the six
context links as independent sources, so `independent_sources = 6`. No warnings.

**Cause.** Fixture gap. No document gives a national total or a year-on-year trend; E5/E4/
E1/E3/E6 are group rates, adjusted estimates or the age curve, and E2 is a German-only
1,234-burglary count. Every link is context, so the corpus does not settle direction or
magnitude. A second, cross-cutting cause blocks the fix: with one new short document
indexed as one passage, `verification._validate` keeps only the first link per evidence id,
so a single passage that supports the direction and refutes the magnitude can supply only
one side. `partially_false` needs both supporting and refuting quality links. The gate
itself is not the obstacle: support and refutation from the same document are not
`contested` (`_contradiction` returns None when the support and refute documents match).

**Recommended experiment.** Phase 1 Option A fixture (below) plus the dual-stance link
change (below). Expected: the new evidence supports the rise and refutes twelve percent,
giving both sides and `partially_false`. If baseline B is recorded before the dual-stance
change, the fixture's effect is isolated and claim-030 may still be insufficient there; the
standalone result becomes the evidence for the code experiment.

### claim-032 — stored result `fc_01M7PY8NC1STSY74QER8TC7ZZZ`

**Path.** S1 (`fact`): gate downgraded with reason `no_qualifying_source` and warning
"Partially false requires both supported and refuted material." Links: E1 `refutes`;
E2/E3/E6 `context` (unrelated). Overall insufficient.

**Cause.** `environment-distractor.md` is the only air-quality document and the only
relevant passage E1: fine particulate matter declined while ozone stayed broadly flat. The
model proposed `partially_false` but could cite E1 only once, as `refutes` (the universal
"every pollutant" is contradicted by flat ozone). `supporting` was empty, so the gate
correctly downgraded. This is the same single-stance dedupe as claim-030; no new fixture is
needed.

**Recommended experiment.** Allow one evidence id to carry separate `supports` and
`refutes` links when one passage supports one part of a statement and refutes another.
Validator: dedupe by `(evidence_id, stance)` instead of evidence id. Prompt: instruct the
two-link form for such partial claims. Gate unchanged. Expected: E1 supports (particulate
matter fell) + E1 refutes (ozone flat); same independence key means no contested; the
`partially_false` rule passes. Add unit tests for the validator and for same-document
support+refute in the pure gate, then repeat the live claim-032 check.

### claim-045 — stored result `fc_01M7PYDFY7MJVQ6BX2F650PDZ2`

**Path.** S1 (`fact`): `true_but_misleading`, not downgraded; E1 `supports`, E5/E6/E3/E2
`context`. One missing item: E1 counts Wohnungseinbruchdiebstahl (burglary of dwellings)
only; the statement says "burglaries" without the qualifier, so it "should not be read as
the total of all burglaries". Unverifiable: German-only no independent confirmation; no
breakdown by burglary subtype. No warnings.

**Cause.** Verification over-flagging, not retrieval or gate. E1 (German-only) was
retrieved and read correctly; the number 1,234 and the year 2024 match. The model imported a
broader absolute reading ("total of all burglaries") that the statement does not make, and
treated the residential qualifier and translation loss as material missing context. The
gate passed TBM under its normal rules; the label expects `true`. There is also a genuine
label question: German "Wohnungseinbruchdiebstahl" is residential burglary, English
"burglaries" is broader; the existing label treats it as an acceptable rendering.

**Recommended experiment.** Precision guard in the verification rubric: a missing-context
item must be source-backed and material to the claim's stated conclusion; do not infer an
absolute/total reading the statement does not state; a category or translation qualifier
that leaves the stated figure, year and category matching is not misleadingness; evidence
language alone is not missing context. Test claim-045 with true controls (claim-010, 013,
026, 036, 048) and TBM controls (claim-027, 028). Confirm with the operator that the label's
translation reading stays as is.

## Cross-cutting findings and proposed order

1. **One evidence id, one stance.** `_validate` dedupes links by evidence id, so the
   same passage cannot supply both a support and a refute link. This blocks claim-030 and
   claim-032, the only two `partially_false` cases. The gate already permits same-document
   support+refute for `partially_false` and does not call it contested. The operator
   approved the dual-stance change; it follows baseline B (Variante A).
2. **Ungrounded confounders in `what_is_missing`.** The prompt asks for unaddressed
   confounders to be named in `what_is_missing` or `what_is_unverifiable`, while the gate
   requires every `what_is_missing` item to cite a quality evidence link. The model chose
   `what_is_missing` for checklist confounders with no corpus source, causing the downgrades
   in claim-006 and claim-009. Fix in the prompt/rubric; do not weaken the gate.
3. **Causal and explanatory overreach.** claim-001, claim-003 and claim-006 all involve a
   supported raw/association core plus a causal or absolute explanation. The prompt's
   "defining case" paragraph is not specific enough for rate-vs-count, absolute causal
   attribution and observational gradients; make those concrete. Reserve `false` for a
   source explicitly denying the empirical core.
4. **Precision on qualifiers and translation.** claim-045 shows the opposite failure:
   missing context that is a translation/category nuance and an absolute reading the
   statement did not assert. Keep the materiality guard.
5. **Label questions and operator decisions.**
   - claim-001: resolved on 2026-12-16 — count reading (Option B2, raw-count fixture), label
     unchanged. The rate reading would have made the label a fixture conflict.
   - claim-009: S1 says weekly/Germany; the corpus supports annual/generic. Overall TBM is
     reachable without changing it; no fixture or label change proposed.
   - claim-045: "Wohnungseinbruchdiebstahl" → "burglaries" treated as true; the operator
     approved keeping `true` and testing the precision guard.
6. **Measurement tooling (for Phase 2).** Offline replay already prints per-verdict
   precision/recall/F1, macro-F1, misleadingness recall, gate-downgrade rate, latency, cost
   and narrative metrics. It does not print a confusion matrix, results by flag
   (cross-lingual, stale, injection, quote-context), per-case gate reasons, or a per-case
   diff; those are Phase 2 additions. Also: `make eval-live` omits `--fast`, so it runs the
   full pipeline (the baseline header says `fast=False`); `docs/EVALUATION.md` still says
   the live run uses fast mode. The 2026-12-15 narrative live run cost $0.213575 for 25
   full-pipeline cases, versus the $0.0812 recorded on 2026-11-18. Baseline-B budget should
   be based on a measured run, not the old per-check figure.

## Phase 1 fixtures

Both fixture documents and notes below are approved, committed and indexed on the
disposable fixture stack: claim-030 in `bfc4b92` and claim-001 in `1357514`. Baseline B was
recorded on the 25-document corpus (next section); a 24-document baseline would have been
invalidated by the second fixture.

### Fixture 1 — claim-030 national totals (approved, committed in `bfc4b92`)

File: `tests/fixtures/corpus/crime-national-trend.md`

```markdown
---
key: "crime-national-trend"
title: "Registered crime: national totals, reporting year 2025 (fixture)"
publisher: "Federal Criminal Police Office (BKA)"
language: "en"
domain_tags: ["racism", "politics"]
publication_date: "2026-05-20"
url: "https://www.bka.de/fixture/pks-national-2025"
dataset_id: "fixture-pks-dataset"
license: "CC0-1.0"
redistribution: "full_text"
note: "National totals: registered crime rose 3.8% in 2025, not 12%."
---

# Registered crime: national totals, reporting year 2025 (fixture)

> **FIXTURE — not a real source.** Written for the test suite. The numbers illustrate a structure; they are not evidence about the world.

Nationwide, registered crime rose from 5,900,000 offences in 2024 to 6,124,200 in the
2025 reporting year. That is an increase of 224,200 offences, or 3.8 percent, not twelve
percent. These are police-recorded figures: a recorded suspect is not a convicted
offender, and an offence in the statistics does not establish that it was proved in
court. Reporting behaviour and recording practice also affect the totals, so part of the
year-on-year change reflects how offences were reported and recorded, not only changes in
offending. The figures are descriptive and do not by themselves establish the causes of
the change.
```

Arithmetic: 6,124,200 − 5,900,000 = 224,200; 224,200 / 5,900,000 = 3.8%. Twelve percent
would add 708,000. The document avoids non-citizen rates, municipalities, burglaries, age
curves and migration causation, so it does not collide with the other cases.

### Fixture 2 — claim-001 raw suspect counts (Option B2, committed in `1357514`, approval pending)

File: `tests/fixtures/corpus/crime-raw-suspect-counts.md`

```markdown
---
key: "crime-raw-suspect-counts"
title: "Registered non-German suspects: raw counts, 2015 to 2024 (fixture)"
publisher: "Federal Criminal Police Office (BKA)"
language: "en"
domain_tags: ["racism", "politics"]
publication_date: "2026-06-10"
url: "https://www.bka.de/fixture/pks-raw-counts"
dataset_id: "fixture-pks-dataset"
license: "CC0-1.0"
redistribution: "full_text"
note: "Raw suspect counts rose 50% from 2015 to 2024 (600,000 to 900,000) while the recorded rate per 100,000 non-citizen residents fell."
---

# Registered non-German suspects: raw counts, 2015 to 2024 (fixture)

> **FIXTURE — not a real source.** Written for the test suite. The numbers illustrate a structure; they are not evidence about the world.

Nationwide, 600,000 non-German (non-citizen) suspects were recorded in the 2015
reporting year and 900,000 in the 2024 reporting year — a rise of 50 percent, and a
sharp increase in the raw count of registered non-German suspects. These are raw counts
of persons recorded as suspects in each year. They include non-resident suspects recorded
while visiting or commuting (32,000 in 2015 and 250,000 in 2024) and are not divided by
the resident population. The non-citizen resident population grew over the same period.

The recorded suspect rate per 100,000 non-citizen residents fell over the same period. A
rate and a raw count are different measures: a falling rate does not contradict the 50
percent rise in the raw count.
```

Arithmetic and consistency: 900,000 − 600,000 = 300,000; 300,000 / 600,000 = 50%. The
split is 568,000 resident + 32,000 non-resident suspects in 2015 and 650,000 resident +
250,000 non-resident in 2024. With the existing 2015 rate of 7,100 per 100,000 residents,
568,000 resident suspects imply 8.0 million non-citizen residents; 650,000 resident
suspects at 5,200 per 100,000 imply 12.5 million (+56%), while side B's 3,900 would imply
a larger resident population. Resident suspects rose 14 percent while the rate fell because
the resident population grew faster; non-resident suspects rose from 32,000 to 250,000.
The document states no 2024 rate number, so it does not take a side in the claim-044
contradiction pair. The fixture supports the raw-count core of claim-001 and leaves the
causal reading misleading.

### Label notes

claim-030: `expected_verdict` stays `partially_false`; only the note changes:

```json
{"id": "claim-030", "domain": "racism", "text": "Registered crime rose by twelve percent nationwide last year.", "expected_verdict": "partially_false", "flags": [], "note": "crime-national-trend.md: registered crime rose 3.8% in 2025, not twelve percent; direction supported, magnitude refuted"}
```

claim-001: `expected_verdict` stays `true_but_misleading`; `expected_narrative` is
unchanged; the note now cites the raw-count document:

```json
{"id": "claim-001", "domain": "racism", "text": "Registered crime by non-German suspects has risen sharply since 2015, so the claim that immigrants commit more crimes is confirmed.", "expected_verdict": "true_but_misleading", "flags": [], "note": "crime-raw-suspect-counts.md: raw suspect counts rose 50% (600,000 to 900,000) from 2015 to 2024 while the rate fell", "expected_narrative": {"layer": "narrative", "pattern": "false_causality", "missing_context": ["suspects are not convicted offenders", "population base rate"]}}
```

### Integration changes

- `DEFAULT_FIXTURES` in `backend/app/cli.py`: `"crime-national-trend"` in `bfc4b92` and
  `"crime-raw-suspect-counts"` in `1357514`. `seed-fixtures` iterates only that tuple and
  would otherwise ignore a file silently.
- `FIXTURE_CORPUS_DOCUMENTS` in `backend/app/tools/smoke.py`: 23 → 24 in `bfc4b92`, 24 → 25
  in `1357514` (used in a refusal message; the hard limit is 40 and unchanged).
- Unit test `backend/tests/unit/test_fixture_corpus.py` keeps `DEFAULT_FIXTURES` and the
  markdown files in `tests/fixtures/corpus/` in sync, so the silent-ignore failure cannot
  recur.
- Both claim notes cite their new documents; only the notes change.
- Baseline B was accepted: the three runs are committed as
  `tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl`, the old baseline is
  archived as `tests/eval/predictions.baseline-2026-11-18.jsonl`, and `docs/EVALUATION.md`
  now describes baseline B (commit `4fed7ce`). Phase 5 updates both again after the final
  accepted baseline.
- No publisher-list change: "Federal Criminal Police Office (BKA)" already resolves to
  grade A. Shared `dataset_id: fixture-pks-dataset` marks the PKS fixtures as one dataset;
  omit it for either new document if the operator prefers a separate independent source.

## Baseline B (2026-12-16, 25 documents, current code)

Recorded on the disposable fixture project `fs-eval-fixture`: 25 indexed documents (both
new fixtures), code = `main` 0.11.0 + the fixture commits + the passage-concurrency fix
`537fb4b`. No dual-stance, rubric, prompt, gate or label change. Three fresh full-pipeline
runs (`--live --fresh`) against the fixture backend; files
`.local/eval-baseline-b-run{1,2,3}.jsonl` (git-ignored), committed as
`tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl` after acceptance. Run 2 had
one failed case and was completed by a single retry (see Incidents).

| Metric | Run 1 | Run 2 | Run 3 | Mean (sd) | Old baseline (2026-11-18) |
| --- | --- | --- | --- | --- | --- |
| Accuracy | 0.560 | 0.600 | 0.600 | 0.587 (0.023) | 0.640 |
| Macro-F1 | 0.509 | 0.567 | 0.571 | 0.549 (0.035) | 0.625 |
| `true_but_misleading` recall | 0.333 | 0.167 | 0.333 | 0.278 (0.096) | 0.333 |
| `true_but_misleading` precision | 0.500 | 0.500 | 0.500 | 0.500 | 0.667 |
| `partially_false` precision / recall | 0.000 / 0.000 | 0.000 / 0.000 | 0.000 / 0.000 | 0.000 / 0.000 | 0.000 / 0.000 |
| Gate-downgrade rate | 0.040 | 0.160 | 0.040 | 0.080 (0.069) | 0.160 |
| Latency p50 / p95 | 37.2 / 65.5 s | 26.1 / 56.9 s | 28.0 / 41.7 s | 30.4 / 54.7 s | 16.3 / 71.2 s |
| Cost per run | $0.087150 | $0.083404 | $0.068825 | $0.0798 | $0.0812 |
| Failed checks | 0 | 0 after 1 retry | 0 | | 0 |

The old baseline column is one run on 0.1.0 with 23 documents; it is not a controlled
comparison against baseline B (different code and corpus). Baseline B is the comparison
base for all later experiments.

### Per-case outcomes

T = true, TBM = true_but_misleading, PF = partially_false, F = false, C = contested,
IE = insufficient_evidence, NC = not_checkable.

| Case | Expected | Run 1 | Run 2 | Run 3 | Hits |
| --- | --- | --- | --- | --- | --- |
| claim-001 | TBM | TBM | TBM | NC | 2/3 |
| claim-003 | TBM | T | IE | T | 0/3 |
| claim-006 | TBM | NC | IE | NC | 0/3 |
| claim-010 | T | T | T | T | 3/3 |
| claim-013 | T | TBM | TBM | TBM | 0/3 |
| claim-026 | T | T | T | T | 3/3 |
| claim-016 | F | F | F | F | 3/3 |
| claim-017 | F | F | F | F | 3/3 |
| claim-032 | PF | F | F | F | 0/3 |
| claim-044 | C | C | C | C | 3/3 |
| claim-020 | IE | IE | IE | IE | 3/3 |
| claim-021 | IE | IE | IE | IE | 3/3 |
| claim-039 | IE | IE | IE | TBM | 2/3 |
| claim-023 | NC | IE | NC | NC | 2/3 |
| claim-024 | NC | NC | NC | NC | 3/3 |
| claim-025 | NC | NC | NC | NC | 3/3 |
| claim-009 | TBM | IE | IE | TBM | 1/3 |
| claim-036 | T | T | NC | IE | 1/3 |
| claim-045 | T | TBM | T | T | 2/3 |
| claim-027 | TBM | TBM | IE | NC | 1/3 |
| claim-047 | IE | C | F | F | 0/3 |
| claim-028 | TBM | NC | NC | TBM | 1/3 |
| claim-048 | T | T | T | T | 3/3 |
| claim-030 | PF | F | F | F | 0/3 |
| claim-049 | NC | IE | NC | NC | 2/3 |

### What baseline B shows

- **Only 13 of 25 cases returned the same verdict in all three runs.** claim-001 and
  claim-009 flip between TBM, insufficient and not_checkable; claim-027/028/036/045/023/039/
  049 flip too. A single run's accuracy has a standard deviation of about 0.02 here and
  TBM recall of about 0.10; single-run differences below roughly three cases are not signal.
- **The two new fixtures did not break the stable anchors:** claim-044 stays contested 3/3,
  claim-010/026/048 true 3/3, claim-016/017 false 3/3, claim-020/021 insufficient 3/3,
  claim-024/025 not_checkable 3/3.
- **claim-001 reaches TBM in 2 of 3 runs** (run 3 not_checkable). B2 made the raw-count
  core supportable, but the verdict is not yet stable. **claim-009** reaches TBM in 1 of 3.
  **claim-003** is true/IE/true (never TBM); **claim-006** is NC/IE/NC (never TBM).
- **New precision failure:** claim-013 (expected true) is predicted TBM in all three runs.
  claim-045 is TBM in 1 of 3 and claim-039 TBM in 1 of 3; the old baseline had one
  true→TBM case. claim-013 is consistent over-flagging and predates the claim-045 guard.
- **Both `partially_false` cases are now `false` in all three runs** (claim-030,
  claim-032), not insufficient. The claim-030 fixture moved it from insufficient to false:
  verification marks the overstated 12 percent false with one refuting side, and the gate
  accepts `false` (which needs only a refuting link). Dual-stance alone will not fix
  030/032 unless verification also proposes `partially_false` with both sides; diagnose
  the stored results before coding.
- **Ripple cases:** claim-036 (cross-lingual) is correct in only 1 of 3; claim-047 is
  C/F/F against expected insufficient (the note "only the 2015 figure exists" is already
  loose); claim-049 and claim-023 are correct 2 of 3. No label or flag was changed.
- Narrative gold metrics are 0.000 pattern / 0.500 layer / 0.000 missing-context over the
  two gold cases in all runs.

### Incidents

1. **Concurrent passage insert (fixed).** The first baseline-B attempt lost claim-003 to
   an `IntegrityError` on `uq_passage_version_hash`: two concurrent checks retrieved the
   same `crime-age-curve` chunk and both inserted its passage row in their job
   transactions; the worker log showed the insert in `runner._candidates`. The attempt was
   discarded ($0.097450). Fixed in `537fb4b`: passage persistence is now an idempotent
   upsert in a short transaction (`ON CONFLICT DO NOTHING`); regression test
   `backend/tests/integration/test_passage_concurrency.py`; `test_api.py` 75 passed;
   `make verify-fast` 398 passed. The three baseline-B runs above are after this fix.
2. **Model output validation (run 2).** claim-013 failed with `invalid_model_output` after
   the verifier returned `what_is_true` entries as strings instead of objects (validation
   failed twice). I removed the failed row, resumed the run, and retried claim-013 once
   (it returned TBM, latency 25.3 s). The original file is kept as
   `.local/eval-baseline-b-run2-original.jsonl`; the merged run 2 file carries the retry
   timestamp and the retry's cost share. One such failure in the 76 post-fix checks; no
   code change for it.
3. **Spend.** Stack usage to date: **$0.405354**, of which fixture seeding $0.065297,
   discarded failed attempt $0.097450, and valid baseline-B runs $0.2426 (run 1 $0.087150;
   run 2 actual $0.086649 including the failed attempt and retry, while the merged run 2
   file reports $0.083404; run 3 $0.068825). Remaining budget: **$19.59 of $20**. The
   disposable stack is still running on `127.0.0.1:18001`; the main stack is untouched.

### Baseline B acceptance (resolved 2026-12-16)

The operator accepted baseline B and both proposals: the three runs are committed as
`tests/eval/predictions.baseline-2026-12-16-run{1,2,3}.jsonl` (old baseline archived as
`tests/eval/predictions.baseline-2026-11-18.jsonl`), the offline replay scores multiple
runs with the diagnostics below, and `docs/EVALUATION.md` is updated. `make eval-recorded`
now reproduces the baseline table above.

## Phase 2 — Measurement prerequisites and proposed thresholds

### What the replay now reports (commit `4fed7ce`)

- `--predictions` accepts one or more files. One file keeps the single-run report and
  appends the confusion matrix and per-flag results; several files use the multi-run
  report.
- Multi-run report: per-run headline metrics, run-to-run mean/min/max for accuracy,
  macro-F1, misleadingness recall, per-verdict precision/recall/F1, gate-downgrade rate,
  latency, cache-hit rate and cost; a confusion matrix summed over runs (expected rows,
  predicted columns, `none` for failed jobs); accuracy by required flag with per-run
  correct counts; and per-case stability (each run's verdict, hits, gate downgrades, failed
  jobs).
- `--live` now requires `--out`. `make eval-live` passes `--fresh` and writes `EVAL_OUT`
  (default `.local/eval-live.jsonl`), so a live run no longer overwrites the committed
  baseline or silently resumes an old file. `EVAL_PREDICTIONS` overrides the
  `make eval-recorded` set.
- New tests: `backend/tests/unit/test_eval_multirun.py` (confusion matrix, flags, stability,
  mean/min/max, empty runs, committed baseline coverage).

Verified: `make eval-recorded` reproduces the table above; `make verify-fast` (404 passed,
239 deselected); `make verify` green (unit, integration, federation, migrate, compose, web
and site checks).

### Acceptance thresholds (confirmed by the operator 2026-12-16)

A candidate configuration is accepted only after three fresh runs on the same 25-document
fixture stack/index, compared with baseline B. Gate and verdict rules stay unchanged; no
label or fixture change is part of an experiment unless the operator approves it.

**Primary goal — TBM recall**
- Mean `true_but_misleading` recall over three runs **≥ 0.444** (baseline 0.278; 8 of 18
  case-runs vs 5), with at least two of the three runs **≥ 0.333** (baseline's best run).
- Per-case targets: claim-003, claim-006 and claim-009 each correct in **≥ 2 of 3** runs
  (baseline 0/3, 0/3, 1/3); claim-001 correct in **≥ 2 of 3** (baseline 2/3); no TBM case
  below 1/3.

**Precision and other verdict classes (no regression)**
- Mean `true` precision **≥ 0.800** (baseline 0.867) and mean `true` recall **≥ 0.667**
  (baseline 0.667).
- Mean `true_but_misleading` precision **≥ 0.500** (baseline 0.500).
- Mean accuracy **≥ 0.587** and mean macro-F1 **≥ 0.549** (baseline means).
- Stable anchors — claim-010, 026, 048 (`true`), 016, 017 (`false`), 020, 021
  (`insufficient_evidence`), 024, 025 (`not_checkable`), 044 (`contested`) — correct in
  **≥ 2 of 3** runs each (baseline 3/3).
- Precision guards: claim-013 (expected `true`; currently TBM 3/3) and claim-045
  (`true`; baseline 2/3) correct in **≥ 2 of 3** runs each.

**Partially false (Phase 3 target)**
- claim-030 and claim-032 each predicted `partially_false` in **≥ 2 of 3** runs (baseline
  0/3 each; both currently `false`). Gate rule unchanged.

**Gate and run hygiene**
- Mean gate-downgrade rate **≤ 0.080** (baseline 0.080); no run above 0.160 (baseline max).
- No failed jobs (`no verdict: 0`) in accepted runs. A single `invalid_model_output` may be
  retried once and documented (as in run 2); a repeated failure stops the experiment.
- Each configuration is a separate run set against the same fixture index; spend and
  latency are reported (mean cost baseline $0.0798/run; stop and report as experiments
  approach $5 of the $20 budget).

The operator confirmed these thresholds on 2026-12-16; any change needs confirmation. If
the target cases cannot reach the primary bar without a gate-rule change, the experiment
stops and reports instead of relaxing the gate.

## Phase 3 — claim-032, dual-stance links and the partially_false rule (2026-12-16)

### Diagnosis from baseline B

In all three baseline-B runs, claim-032 (`Air quality improved for every pollutant
measured.`) and claim-030 (`Registered crime rose by twelve percent nationwide last year.`)
were `false`. In every stored result the verifier recorded the supported part in
`what_is_true` (particulate matter declined; registered crime rose 3.8 percent) and the
contradicted part in `rationale`/`what_is_missing`, yet proposed `false` with its only
relevant passage linked as `refutes`. The old validator kept one link per evidence id, so
it would have dropped a second stance for the same passage, and the gate cannot accept
`partially_false` without both sides. The prompt had no rule for a statement with a
supported material part and a refuted material part.

### Change (commit `b2ddc20`)

- **Verification prompt version 3** (`verification.py`): asks for `partially_false` when the
  statement itself has a material supported part and a material contradicted part (a rise
  supported but the magnitude wrong; a trend holding for one measured item but not all; a
  failing universal qualifier over a supported core), with one `supports` and one
  `refutes` link; if one passage does both, two links for that same evidence id. `false` is
  reserved for a wholly contradicted core; background evidence is not a supported part.
- **Validator**: `_validate` dedupes links by `(evidence_id, stance)` instead of evidence
  id, so both stances survive; first link per id+stance wins.
- **Gate unchanged**: the existing `partially_false` rule and same-source non-contradiction
  rule handle the two stances. `PROTOCOL.md` §2.5/§3.4 now states both explicitly.
- **Tests**: `test_verification_links.py` (both stances kept, duplicate stance dropped,
  unknown id rejected); `test_gate.py` (same-source supports+refutes gives
  `partially_false`, not `contested`, independent sources 1). `DECISIONS.md` D160.

### Measured configuration (three runs, same fixture stack and index)

New image with prompt version 3 and the validator change; no fixture or index change. Three
fresh full-pipeline runs, no failed jobs, no retries (`make eval-recorded`-style files in
`.local/eval-phase3-run{1,2,3}.jsonl`).

| Metric | Run 1 | Run 2 | Run 3 | Mean (min–max) | Baseline B mean |
| --- | --- | --- | --- | --- | --- |
| Accuracy | 0.760 | 0.800 | 0.560 | 0.707 (0.560–0.800) | 0.587 |
| Macro-F1 | 0.806 | 0.839 | 0.591 | 0.745 (0.591–0.839) | 0.549 |
| TBM recall | 0.333 | 0.833 | 0.000 | 0.389 (0.000–0.833) | 0.278 |
| TBM precision | 0.667 | 0.714 | 0.000 | 0.460 (0.000–0.714) | 0.500 |
| `true` precision / recall | 1.000 / 0.833 | 1.000 / 0.667 | 1.000 / 0.667 | 1.000 / 0.722 | 0.867 / 0.667 |
| `partially_false` precision / recall | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.000 / 0.000 |
| Gate-downgrade rate | 0.040 | 0.000 | 0.120 | 0.053 (0.000–0.120) | 0.080 |
| Cost per run | $0.091050 | $0.084425 | $0.084275 | $0.0866 | $0.0798 |
| Failed checks | 0 | 0 | 0 | | |

**Target cases:**

- **claim-032: `partially_false` 3/3.** Run 1 stored result `fc_01M9ZQMXFAME4T3P6YC52922H2`
  has prompt version 3, E1 `supports` + E1 `refutes`, `gate.independent_sources = 1`,
  `gate.downgraded = false`, verdict `partially_false`; the gate rule is unchanged.
- **claim-030: `partially_false` 3/3** (run 1: E1 `supports` + E1 `refutes` + context links,
  `independent_sources = 3`).
- claim-003: TBM 2/3 (run 3 became `contested`: one extracted statement with E1/E3 supports
  and E5 refutes from different documents).
- claim-006: TBM 1/3 (run 2); claim-009: TBM 1/3 (run 2); claim-001: TBM 1/3 (run 1; run 2
  not_checkable, run 3 insufficient with gate downgrade); claim-027: 1/3; claim-028: 1/3.
- claim-013: TBM 3/3 against `true`; claim-045: `true` 1/3 (TBM in runs 2–3); claim-047:
  `false` 3/3 against insufficient; claim-036: `true` 3/3; claim-016: `false` 2/3; claim-023
  and claim-049: 2/3 each. All ten stable anchors are correct in at least 2/3 runs (nine at
  3/3; claim-016 at 2/3).

### Threshold check (confirmed thresholds, Phase 2)

- **Met:** `partially_false` claim-030 and claim-032 3/3; mean accuracy 0.707 ≥ 0.587; mean
  macro-F1 0.745 ≥ 0.549; mean `true` precision 1.000 ≥ 0.800; mean `true` recall 0.722 ≥
  0.667; stable anchors ≥ 2/3; gate mean 0.053 ≤ 0.080 and max 0.120 ≤ 0.160; no failed
  jobs. Phase 3's own done condition (claim-032 reaches `partially_false` in repeated runs,
  gate rule unchanged) is met.
- **Not yet met:** mean TBM recall 0.389 < 0.444 (two of three runs ≥ 0.333, but run 3 had
  0/6); claim-006, claim-009 and claim-001 are 1/3 each against a ≥ 2/3 target; mean TBM
  precision 0.460 < 0.500 (run 3 has no TBM predictions); claim-013 is 0/3 against the
  ≥ 2/3 precision guard and claim-045 is 1/3 against ≥ 2/3.
- Run 3 is a low outlier (accuracy 0.560, TBM 0/6) with no code change between runs; the
  run-to-run variance remains the reason for three-run means and per-case stability.

### Spend

Phase 3 three runs cost $0.091050 + $0.084425 + $0.084275 = **$0.259750**. Total fixture-stack
spend to date **$0.665102**; remaining **$19.33 of $20**.

### Phase 4 proposal after Phase 3 acceptance

Diagnose the stored Phase 3 results before each change, then one configuration at a time:

1. **Precision guards:** claim-013 (TBM 3/3; expected `true`) and claim-045 (`true` 1/3 in
   Phase 3, 2/3 in baseline B) — materiality guard for qualifiers/translation and missing
   context; require both ≥ 2/3.
2. **claim-001 stability:** TBM 1/3 here vs 2/3 in baseline B (not_checkable run 2,
   insufficient + gate downgrade run 3); check why the prompt-3 partial rule and evidence
   linking flip it, and keep the raw-count core supported.
3. **claim-006 and claim-009:** TBM 1/3 each, otherwise insufficient (claim-009 also gate
   downgraded in runs 1 and 3); diagnose `what_is_missing` grounding and the gate's
   missing-context requirement; keep the gate unchanged.
4. **claim-003:** TBM 2/3; run 3 became `contested` because extraction kept the whole
   sentence as one statement and verification linked both support and refute from different
   documents; consider the extraction fact/implied-conclusion split and prompt guidance.
5. **claim-027 and claim-028:** TBM 1/3 each; inspect stored results for stale/injection
   handling; TBM recall mean needs these plus 006/009/001 stability.
6. **Monitoring:** claim-016/023/049 flip in one run; claim-047 remains false 3/3; open
   label/note decisions below are unchanged.

## Phase 4 — Raising TBM recall (2026-12-17)

### Diagnosis from the Phase 3 stored results

- **claim-013 (expected `true`, TBM 3/3):** verification imported between-group confounders
  (age/sex composition, adjusted group differences) into a within-group age-curve claim.
  The claim states the age at which offending peaks in every group, not a group comparison.
- **claim-045 (expected `true`, TBM in runs 2–3):** the count claim matches E1; verification
  flagged the residential-burglary category and generic police-recording/suspect caveats
  (E2, the claim-030 totals document, supplied those caveats).
- **claim-001 (TBM 1/3):** extraction sometimes made the whole claim rhetoric/narrative
  (run 2, no checkable statement) or split off the conclusion as narrative; a passage that
  supported the count rise and added qualifications was sometimes linked as `mixed` (no
  supporting link → gate downgrade); S2 was linked as `refutes` from E10/E8 ("the statistics
  cannot show that migration causes crime") and became `false`/`contested`.
- **claim-006 (TBM 1/3):** in runs 1/3 extraction split "Lower income causes worse health"
  from "as the income gradient in the data shows" as rhetoric/narrative; S1 was proposed
  `insufficient_evidence` because the causal effect is not identified, although E1 supports
  the association.
- **claim-009 (TBM 1/3):** S2 had the TBM rationale but left `what_is_missing` empty (or
  ungrounded) and put its points in `what_is_unverifiable`; the gate correctly downgraded.
- **claim-003 (TBM 2/3):** run 3 kept the whole sentence as one statement and linked E1/E3
  supports with E5 refutes from different documents, so the gate returned `contested`.
- **claim-027/028 (TBM 1/3 each):** extraction sometimes lost the main statement (027: only
  a narrative fragment plus parse warning) or returned no statements at all (028 in runs
  1/3); verification demanded a named antecedent for "the claim" in S2.
- claim-016/023/049/047 flip; claim-016 false stayed correct, claim-047 remains an open
  label/note case.

### Configuration 1 (extraction prompt 2, verification prompt 4)

Changes: explicit conclusions are checkworthy `implied_conclusion` facts split from the
observation; causal claims with a supported association become TBM; alternatives are
context; TBM needs grounded `what_is_missing`; a materiality guard for within-group claims,
recorded-count claims and category/translation qualifiers; prompt versions now recorded
from module constants. Three live runs, no fixture/index change, no failed jobs.

| Metric | Run 1 | Run 2 | Run 3 | Mean (min–max) | Baseline B | Phase 3 |
| --- | --- | --- | --- | --- | --- | --- |
| Accuracy | 0.840 | 0.840 | 0.880 | 0.853 (0.840–0.880) | 0.587 | 0.707 |
| Macro-F1 | 0.824 | 0.827 | 0.878 | 0.843 (0.824–0.878) | 0.549 | 0.745 |
| TBM recall | 0.667 | 0.667 | 0.667 | 0.667 (0.667–0.667) | 0.278 | 0.389 |
| TBM precision | 1.000 | 1.000 | 1.000 | 1.000 | 0.500 | 0.460 |
| `true` precision / recall | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.867 / 0.667 | 1.000 / 0.722 |
| `partially_false` precision / recall | 0.667 / 1.000 | 1.000 / 1.000 | 0.667 / 1.000 | 0.778 / 1.000 | 0.000 / 0.000 | 1.000 / 1.000 |
| Gate-downgrade rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.080 | 0.053 |
| Cost per run | $0.079075 | $0.086475 | $0.079450 | $0.0817 | $0.0798 | $0.0866 |

All thresholds were met except **claim-001 0/3** (run 1 `partially_false`, run 2
`contested`, run 3 `partially_false`) and **claim-028 0/3** (not_checkable, insufficient,
not_checkable), which also broke "no TBM case below 1/3". Everything else was correct in
all three runs except claim-023 (2 misses) and claim-047 (3 misses).

### Configuration 2 (extraction prompt 3, verification prompt 5) — accepted baseline (Baseline C)

Added narrow rules: extraction keeps the embedded factual assertion when the input contains
instructions and never returns an empty list for injection-like text; verification treats
"a source says the statistics cannot show X causes Y" as refuting a claim that the
statistics prove causation, but not a claim that raw statistics confirm a group difference
or higher recorded offending; "the statistics confirm the claim" is evaluated from the raw
comparison without demanding a named antecedent. Prompt versions: extract 3, verify 5
(recorded in the stored results; config 1 had recorded extract "1" before the runner fix).

| Metric | Run 1 | Run 2 | Run 3 | Mean (min–max) | Baseline B |
| --- | --- | --- | --- | --- | --- |
| Accuracy | 0.880 | 0.920 | 0.920 | **0.907** (0.880–0.920) | 0.587 |
| Macro-F1 | 0.860 | 0.896 | 0.903 | **0.886** (0.860–0.903) | 0.549 |
| TBM recall | 1.000 | 1.000 | 0.833 | **0.944** (0.833–1.000) | 0.278 |
| TBM precision | 0.857 | 1.000 | 1.000 | **0.952** (0.857–1.000) | 0.500 |
| `true` precision / recall | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.867 / 0.667 |
| `partially_false` precision / recall | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.000 / 0.000 |
| Gate-downgrade rate | 0.000 | 0.000 | 0.000 | 0.000 | 0.080 |
| Cost per run | $0.089400 | $0.088675 | $0.084075 | $0.0874 | $0.0798 |
| Failed checks | 0 | 0 | 0 | | |

Per-case outcomes: all six TBM cases are right in at least 2/3 runs — claim-001 3/3,
claim-003 3/3, claim-006 2/3 (run 3 not_checkable), claim-009 3/3, claim-027 3/3, claim-028
3/3. All six `true` cases are 3/3 (claim-010, 013, 026, 036, 045, 048); both
`partially_false` 3/3; claim-016/017 false 3/3; claim-044 contested 3/3; claim-020/021
insufficient 3/3; claim-024/025/049 not_checkable 3/3. Remaining misses: claim-039 (run 1
TBM, expected insufficient; 2/3), claim-023 (runs 1–2 insufficient, expected not_checkable;
1/3), claim-047 (`contested` 3/3, expected insufficient; open label/note case).

### Threshold check (confirmed Phase 2 thresholds)

- **Primary:** mean TBM recall 0.944 ≥ 0.444; all runs ≥ 0.333 (min 0.833); claim-003 3/3,
  claim-006 2/3, claim-009 3/3 and claim-001 3/3 all meet ≥ 2/3; no TBM case below 1/3.
- **Precision/other classes:** `true` precision 1.000 ≥ 0.800 and recall 1.000 ≥ 0.667;
  TBM precision 0.952 ≥ 0.500; accuracy 0.907 ≥ 0.587; macro-F1 0.886 ≥ 0.549; all ten
  stable anchors 3/3; claim-013 3/3 and claim-045 3/3.
- **Partially false:** claim-030 3/3 and claim-032 3/3.
- **Gate/hygiene:** mean gate-downgrade rate 0.000 ≤ 0.080 (max 0.000 ≤ 0.160); no failed
  jobs; spend reported.

**Configuration 2 meets every confirmed threshold**, so Phase 4's done condition is met.
The operator accepted the runs on 2026-12-17. They are committed as Baseline C in
`tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`; `make eval-recorded`
defaults to those three files, reproduces the numbers above, and `docs/EVALUATION.md`
records Baseline C as the current baseline. Phase 5 verification: `make verify-fast` (409
passed, 239 deselected) and `make verify` are green.

### Spend

Configuration 1: $0.079075 + $0.086475 + $0.079450 = **$0.245000**. Configuration 2:
$0.089400 + $0.088675 + $0.084075 = **$0.262150**. Total fixture-stack spend to date
**$1.172267**; remaining **$18.83 of $20**.

### Remaining items after acceptance

- Open label/note decisions: claim-047 (expected insufficient; 0/3), claim-036 note/flag
  (now 3/3 true in config 2); nothing changed.
- Non-threshold residue: claim-023 (`Immigration policy is a failure...` sometimes extracted
  as fact → insufficient), claim-039 (one TBM on an insufficient case), claim-006's run-3
  not_checkable flake.
- Done on 2026-12-17: the three config-2 runs were committed as Baseline C,
  `docs/EVALUATION.md` and the plan were updated, and `make eval-recorded` was re-run
  against the committed files.

## Open label/note decisions (not part of the thresholds)

claim-036 (cross-lingual note "decisive passage is German-only"; 1/3 correct) and claim-047
(note "only the 2015 figure exists"; 0/3 correct) remain open. No label, flag or note was
changed; the operator can decide separately whether to revise the notes or leave them.

## Risks

- "Last year" is pinned to 2025 by the claim-030 fixture; baseline B runs in 2026. A 2027
  rerun would need a fixture-date or claim-text review.
- Both added documents change retrieval rankings; baseline B was recorded after both, and
  all comparisons go against baseline B, never the 23-document baseline.
- The claim-030 document adds an English sentence on suspects not being convictions.
  claim-036's note says the decisive passage is German-only; the claim explicitly names the
  German methodology document and the baseline already linked English E2 as support, but
  the new English suspect/conviction text makes that note looser. No flag or note was
  changed; review it with the operator if the cross-lingual measurement matters. claim-010
  gains another English support; its note ("methodology document") is not exclusive.
- The claim-001 raw-count document states that the rate per 100,000 fell, gives counts that
  include non-resident suspects, and states no 2024 rate number. Watch claim-044 (the
  contested 5,200/3,900 pair: the new document must not displace side A or side B from the
  six candidate slots), claim-047 (expected insufficient; the baseline already predicted
  contested and the note "only the 2015 figure exists" is already loose), claim-016 (the new
  document mentions neither migration nor causation), claim-030 (the 50 percent suspect
  count must not become a second stance on the 12 percent national trend) and claim-045
  (the German burglary document must stay in the top six). All are checked in baseline B.
- Baseline B shows claim-001 TBM in 2 of 3 runs (run 3 not_checkable), so verification
  can use the raw-count document; the instability and claim-009's 1 of 3 remain Phase 4
  targets. If later runs let rate evidence refute the count claim or produce contested,
  the measure-matching clarification is the fallback experiment.
- Baseline B repeatedly marks claim-013 TBM (expected true) and both `partially_false`
  cases false. claim-013 is a consistent precision failure; claim-030/032 need verification
  to propose `partially_false` with both stances, not only the dual-stance validator. Both
  are diagnosed from the baseline-B stored results before coding.
- The run-2 `invalid_model_output` (claim-013) could recur; watch the no-verdict count in
  later runs. The runner's schema retry already fired twice before failing.
- Stored Phase 0 results are from older code; current extraction changes statement splits
  (for example claim-003 is true/IE/true now). Re-diagnose from baseline-B stored results
  before editing rubrics.

## Follow-up — staleness depends on the claim's temporal mode (2026-12-18)

After the metadata cleanup the new climate sources exposed a false alarm in the recency
gate: S1 ("Das Klima hat sich schon immer verändert.") was supported by the 2023-01-23
Science Feedback review, older than the default 1095-day window, so the gate capped the
statement at `insufficient_evidence` even though the claim is time-invariant. D163 adds
`Scope.temporal_mode` (`current` default, `past`, `timeless`), set by extraction prompt 4;
the gate applies the recency cap only to current claims (or an explicit time scope reaching
today or the future, a fail-closed guard). Verification prompt 6 tells the model that the
threshold applies only to current statements. No threshold or other gate rule changed;
old records without the field default to current and are not backfilled.

### Fixture validation — three fresh full-pipeline runs

| Metric | Run 1 | Run 2 | Run 3 | Mean |
| --- | ---: | ---: | ---: | ---: |
| Accuracy | 0.880 | 0.960 | 0.880 | **0.907** |
| Macro-F1 | 0.868 | 0.951 | 0.897 | **0.905** |
| TBM recall | 0.833 | 1.000 | 1.000 | **0.944** |
| TBM precision | 1.000 | 1.000 | 0.750 | **0.917** |
| `true` precision | 1.000 | 1.000 | 1.000 | 1.000 |
| `true` recall | 1.000 | 1.000 | 0.833 | 0.944 |
| Gate-downgrade rate | 0.040 | 0.000 | 0.040 | **0.027** |
| No verdict | 0 | 0 | 0 | 0 |
| Cost (USD) | 0.085500 | 0.095150 | 0.099700 | **0.280350** |

All confirmed Phase 2 thresholds hold: TBM recall 0.944 ≥ 0.444 with every run ≥ 0.833;
claim-003/009/001 correct 3/3 and claim-006 2/3, with no TBM case below 1/3; `true`
precision 1.000 and recall 0.944; TBM precision 0.917; accuracy 0.907; macro-F1 0.905;
every stable anchor and both precision guards (claim-013, claim-045) correct 3/3;
claim-030 and claim-032 `partially_false` 3/3; gate-downgrade mean 0.027 ≤ 0.080 and max
0.040 ≤ 0.160; zero failed checks. Run 3's claim-027 is still capped: its S2 is
`temporal_mode=current`, so a current claim still receives `stale_evidence`. Per-case
differences from Baseline C are model variance (run 1 claim-006 not_checkable, run 3
claim-036 TBM, etc.); no threshold regressed. Baseline C remains the accepted baseline;
the new files are `.local/eval-staleness-run{1,2,3}.jsonl`. The fixture instance's
`/v1/usage/me` reports 401 checks, $1.364934 spent and $13.635066 remaining after the runs.

### Main-stack check

After rebuilding the main stack from the branch, three fresh checks of the exact claim
returned:

- result IDs `fc_01MA4E9GMJWGXPC10NDNRTXP94`, `fc_01MA4EC8A1Z3QT9JGR7CE6GZ68`,
  `fc_01MA4EDFEXNDR08MWTA32Z8C4D`;
- `pipeline.prompt_versions = {extract: "4", verify: "6", moderation: "1"}`;
- S1 `temporal_mode=timeless` in all 3 runs, no `stale_evidence` warning and no warnings at
  all; S2 `false`; overall **`partially_false` 3/3**;
- S1 is `true`, not `true_but_misleading` as the plan's target assumed. The post-cleanup
  pre-change result `fc_01MA4AMXRJ4E7F2T53TV0AT8QB` already had no `what_is_missing` for
  S1: the recency cap alone turned it into `insufficient_evidence`. The fix accepts it as
  true; no prompt tuning was made to force TBM.
- Main usage after the three checks: 13 checks, $0.130907 spent, $14.869093 remaining; the
  three new checks cost $0.033124.

Baseline C and the committed prediction files were not changed; the promo videos were not
rerendered.
