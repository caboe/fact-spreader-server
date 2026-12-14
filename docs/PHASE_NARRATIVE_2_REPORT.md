# Phase 2 Report — Narrative Statements: Methodology Grounding and Evaluation

Covers `docs/PLAN_NARRATIVE_STATEMENTS.md` Phase 2: wiring
`topics`/`domain_tags` routing to the methodology registry, eval gold labels,
the live evaluation, and the retrieval decision gate (D-I).

## What changed

- **Runner grounding** (`backend/app/pipeline/runner.py`): a narrative
  statement's `missing_context` is filled deterministically from
  `_ground_narrative` — for each id in the matched pattern's
  `related_confounders`, the checklist label (or `retrieval_hint_de` when the
  response language is German) is appended unless already covered. Unknown
  pattern ids are dropped to `None` (registry rule 5), and the narrative
  `evidence` list is intersected with the result's evidence pool. No corpus
  retrieval, no additional LLM call.
- **Eval runner** (`backend/app/tools/eval.py`): gold labels via an optional
  `expected_narrative` object on a case (`layer`, `pattern`,
  `missing_context`); `_one_case` sends `include_narratives=True` and records
  narrative-layer statements; scoring adds pattern hit rate, layer hit rate,
  and token-subset missing-context coverage over the gold cases.
- **Gold labels** (`tests/eval/claims.jsonl`): claim-001
  (`false_causality`) and claim-009 (`composition_effect`), confirmed by the
  human as written.
- **Docs**: `tests/eval/GUIDE.md` (label shape and matching rule),
  `docs/EVALUATION.md` (new metrics), `DECISIONS.md` D-I (no corpus retrieval
  for narratives in Phase 2).

## Verification (agent checks)

- `make verify-fast`: 387 passed, 217 deselected; `docs/openapi.json` current.
- New unit tests (11 total, no network): 7 grounding tests in
  `backend/tests/unit/test_narrative_grounding.py`, 4 scoring tests in
  `backend/tests/unit/test_eval_narrative_scoring.py`.
- `make eval-recorded` against the committed baseline: accuracy 0.640,
  macro F1 0.625, misleadingness recall 0.333 — and
  `narrative gold cases: 2 (not recorded)`, since the pre-narrative
  predictions carry no `narratives` key. No fabricated metrics.
- **Live evaluation** (`--live --fresh --out .local/eval-live-narratives.jsonl`,
  25 cases, full pipeline, rebuilt official stack `0.9.0` image):
  - Cost: **$0.213575** ($0.008543/check) against the human-set $2.00 budget.
  - Latency p50 65.4 s, p95 105.0 s; gate downgrade rate 0.040, min quality B.
  - Verdict accuracy 0.480, macro F1 0.396, misleadingness recall 0.167.
    The recorded baseline from Phase 9 scored 0.640 / 0.625 / 0.333; the
    verdict distribution this run is identical (true 6, true_but_misleading
    6, partially_false 2, false 2, contested 1, insufficient_evidence 4,
    not_checkable 4), and `include_narratives` changes narrative statements
    only, not the fact pipeline — the difference is LLM run variance on
    n=25, recorded here rather than smoothed over.
  - Narrative metrics (n=2 gold cases): **layer 1.000, pattern 0.000,
    missing-context coverage 0.000**.
    - Both gold cases produced narrative-layer statements.
    - claim-001: predicted `base_rate_neglect` vs gold `false_causality`;
      the predicted missing context covers the "suspects are not convicted
      offenders" substance but no single predicted entry carries the full
      gold token set, so the strict token-subset rule scores it 0.
    - claim-009: predicted `omitted_confounders` vs gold
      `composition_effect`; the predicted missing context is in German
      ("Anteil Teilzeit- und geringfügig Beschäftigter") — semantically the
      right confounder, but the English gold tokens cannot match it. This is
      a known cross-lingual limitation of the scorer, noted for Phase 3's
      manual read rather than fixed by weakening the matcher.

## [human] gate items (approved)

- Rebuild the stack and run the live eval: approved ("run it").
- Gold labels as written: approved ("Yes, as written").
- Live-eval budget up to $2.00: approved; actual spend $0.213575.
- Retrieval decision: **narratives keep no corpus retrieval in Phase 2**
  (D-I). `missing_context` comes from the methodology registry and the same
  check's fact statements — deterministic, reviewable, and outside the
  verdict path.

## Follow-ups noted

- `make eval-live` silently reused the committed baseline predictions (no
  `--fresh`), so a first run reported `narrative gold cases: 2 (not
  recorded)` without making a single live call; only `--fresh --out
  .local/...` forced a real run. The target should pass `--fresh` or warn.
- The live predictions file `.local/eval-live-narratives.jsonl` is evidence,
  not committed baseline; the committed `predictions.baseline.jsonl` is
  untouched.

Phase 3 (web UI) is next.
