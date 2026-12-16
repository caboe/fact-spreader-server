# Evaluation improvement report

**Status:** Phase 0 complete (error analysis from stored baseline results). The Phase 1
fixture is proposed below and awaits operator approval. No fixture, label, prompt,
verification, gate or test change has been made yet.

**Plan:** `docs/PLAN_EVAL_IMPROVEMENT.md`
**Date:** 2026-12-16
**Branch:** `feat/eval-improvement` (based on `main` at `309ca02`, 0.11.0)

## Method and limits

- Read the seven stored baseline results from the running Postgres by `result_id` from
  `tests/eval/predictions.baseline.jsonl`. No model calls and no network calls.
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

TBM = \`true_but_misleading\`.

| Case | Expected → predicted | Statement path (stored) | Gate | Cause class | Proposed experiment |
| --- | --- | --- | --- | --- | --- |
| claim-001 | TBM → partially_false | S1 fact `false`; S2 implied conclusion `TBM` | no downgrade | verification: rate evidence treated as refuting a count/unspecified claim | measure-matching rule; or label decision |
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

**Recommended experiment.** Add a measure-matching rule to verification: evidence about a
per-capita rate does not refute a claim about counts or totals (and vice versa); where the
measures differ and the corpus lacks the claimed measure, mark the statement unsettled
(`insufficient_evidence`) and keep the rate evidence as context/unverifiable. Expected
result: S1 `insufficient_evidence`, S2 `true_but_misleading` → overall
`true_but_misleading` (`overall_verdict` maps TBM + insufficient to TBM). Controls:
claim-016/017 (`false`) and claim-045 (unit precision). **Operator decision:** if
claim-001 is intended as a rate claim, do not run this experiment; the label would then
conflict with the fixture and needs either a relabel or a raw-count fixture.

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
remaining in the candidate set after the 24-document corpus change; no retrieval change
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
   support+refute for `partially_false` and does not call it contested. Fix belongs with
   the claim-032 experiment and may be done before or after baseline B (operator decision).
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
5. **Label questions for the operator.**
   - claim-001: count reading (current rubric experiment) vs rate reading (label/fixture
     conflict).
   - claim-009: S1 says weekly/Germany; the corpus supports annual/generic. Overall TBM is
     reachable without changing it.
   - claim-045: "Wohnungseinbruchdiebstahl" → "burglaries" treated as true; confirm.
6. **Measurement tooling (for Phase 2).** Offline replay already prints per-verdict
   precision/recall/F1, macro-F1, misleadingness recall, gate-downgrade rate, latency, cost
   and narrative metrics. It does not print a confusion matrix, results by flag
   (cross-lingual, stale, injection, quote-context), per-case gate reasons, or a per-case
   diff; those are Phase 2 additions. Also: `make eval-live` omits `--fast`, so it runs the
   full pipeline (the baseline header says `fast=False`); `docs/EVALUATION.md` still says
   the live run uses fast mode. The 2026-12-15 narrative live run cost $0.213575 for 25
   full-pipeline cases, versus the $0.0812 recorded on 2026-11-18. Baseline-B budget should
   be based on a measured run, not the old per-check figure.

## Phase 1 proposal for operator approval

### New fixture document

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
would add 708,000. The draft avoids non-citizen rates, municipalities, burglaries, age
curves and migration causation, so it does not collide with the other cases.

### claim-030 label note

`expected_verdict` stays `partially_false`; only the note changes:

```json
{"id": "claim-030", "domain": "racism", "text": "Registered crime rose by twelve percent nationwide last year.", "expected_verdict": "partially_false", "flags": [], "note": "crime-national-trend.md: registered crime rose 3.8% in 2025, not twelve percent; direction supported, magnitude refuted"}
```

### Integration changes after approval

- Add `"crime-national-trend"` to `DEFAULT_FIXTURES` in `backend/app/cli.py`;
  `seed-fixtures` iterates only that tuple and would otherwise ignore the file silently.
- Update `FIXTURE_CORPUS_DOCUMENTS` from 23 to 24 in `backend/app/tools/smoke.py` (used
  in a refusal message; the hard limit is 40 and unchanged).
- Optional hardening: a unit test that `DEFAULT_FIXTURES` equals the set of markdown files
  in `tests/fixtures/corpus/`, so the silent-ignore failure cannot recur.
- Leave `tests/eval/predictions.baseline.jsonl` and the baseline section of
  `docs/EVALUATION.md` untouched until baseline B is accepted; then Phase 5 replaces them.
- No publisher-list change: "Federal Criminal Police Office (BKA)" already resolves to
  grade A. `dataset_id` shared with the other PKS fixtures marks them as one dataset;
  omit it if the operator wants this document counted as a separately independent source.

### Operator decisions requested

1. **Wording and numbers:** 5,900,000 → 6,124,200 (+3.8%), and should "not twelve percent"
   stay in the body? (Recommended: keep it; it mirrors the contradiction-pair style and
   reduces reliance on verifier arithmetic.)
2. **Publisher and seed:** BKA with the URL above (existing grade-A entry), and shared
   `dataset_id` or none?
3. **Baseline B ordering:** record baseline B on current code with the 24-document corpus
   first, then run the dual-stance/verification experiments against it (plan order), or land
   the dual-stance link change before baseline B so claim-030 can pass immediately?
4. **Stack and spend:** baseline B will use a disposable fixture project (own ports,
   volumes, image tag; main stack and its live corpus untouched), three fresh live runs
   saved per case in `.local/`, and not overwrite the committed baseline until the
   operator accepts it. Expect roughly $0.2–$0.6 total if the current full-pipeline cost
   holds, within the $20 budget; measure and report actual spend.
5. **claim-001 interpretation** (counts vs rate), before the Phase 4 rubric experiment.

### Risks

- "Last year" is pinned to 2025 by the fixture; baseline B runs in 2026. A 2027 rerun
  would need a fixture-date or claim-text review.
- Adding a 24th document changes retrieval rankings; baseline B must be recorded for all 25
  cases and all comparisons go against baseline B, never the 23-document baseline.
- The new document adds an English sentence on suspects not being convictions; watch
  claim-036/claim-010 drift (claim-036's note calls the German methodology document
  decisive).
- Stored results are from older code; current extraction may change statement splits
  before any experiment. Refresh the diagnosis from baseline B before editing rubrics.
