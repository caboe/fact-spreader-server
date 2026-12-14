# Plan — Narrative statements: fact vs framing separation

**Status:** decided 2026-12-14 (all §8 questions answered with the recommended option; see §8). No pipeline, contract, or UI code is changed by this plan itself.
**Date:** 2026-12-14.
**Plan owner:** operator.

## 1. Goal

A check input (text, file, URL, image) is split, as today, into span-anchored
statements. The change adds an explicit output separation between two statement
**layers**:

- `layer=fact` — a measurable assertion about the world. It gets retrieval,
  schema-validated verification, a per-statement verdict, and evidence citations.
  This is today's checkworthy path.
- `layer=narrative` — an evaluative, selective, or framing statement (opinion,
  normative judgement, rhetoric, or a conclusion drawn by the source rather than
  asserted). It gets **no verdict** and no `true/false` output. Instead it gets a
  structured framing analysis: which known pattern applies, what context was
  omitted, and what missing context would be needed to judge the framing.

The caller controls the shape of the rendered report with a request parameter:

- `include_narratives=False` (default) → pure fact analysis; narrative statements
  are stored but excluded from the substance, the template fallback, and the persona
  narrative.
- `include_narratives=True` → the report gains a separate *Framing / Narrative*
  section in addition to the fact analysis. Narrative statements never change the
  overall verdict, the gate, or any fact verdict.

The motivating example (from the human): a study reporting Germany's average
weekly working time of about 34 hours is factually correct, but the editorial
conclusion "Germany works the least" ignores that a high share of part-time
workers lowers the average. The fact analysis answers "is 34 hours correct?"; the
narrative analysis answers "what framing does the conclusion use, and what context
(part-time share) is missing?"

## 2. What already exists

| Piece | Where | State |
| --- | --- | --- |
| Statements are span-anchored, max 8, with `kind` and `checkworthy` capped in code to `fact` / `implied_conclusion` | `backend/app/contracts/enums.py` (`StatementKind`), `backend/app/pipeline/extraction.py` | works; `opinion` / `rhetoric` / `normative` are stored bare, skipped by rendering |
| One statement per extracted span; empirical premises inside opinions are extracted as separate checkworthy statements | `backend/app/pipeline/extraction.py`, `backend/app/pipeline/runner.py` | works — this is the mechanism a narrative layer reuses |
| Non-checkworthy statements are stored without retrieval or verification; if none is checkworthy the runner adds `audit_incomplete` | `backend/app/pipeline/runner.py` (non-checkworthy branch) | works; narrative layer extends this branch instead of replacing it |
| Overall verdict, gate, and contradiction detection are code-computed; no matching document yields `insufficient_evidence` and a `CorpusGap` for editors | `backend/app/pipeline/runner.py`, AGENTS.md hard invariant 2 | works; narrative statements must not enter this computation |
| Pattern registry incl. `composition_effect` with `related_confounders: ["part_time_share", ...]`; labor checklist `part_time_share` with a German retrieval hint | `methodology/patterns.json`, `methodology/checklists/labor_statistics.json` | works; labor example needs no new methodology content in phase 1 |
| Checkworthy-only substance and template rendering; persona narrative is generated in full, judged, and only then streamed | `backend/app/rendering/service.py` (`_substance`, `_template_text`) | works; the feature inserts a filter and a second section here |
| `CheckRequest`, `Statement`, `FactCheckResult` contracts; statements persisted as JSONB in `results.statements` (no schema migration per new field) | `backend/app/contracts/api.py`, `backend/app/db/models.py` (`Result.statements`) | works |
| Report UI renders one flat `result.statements` list with verdict marks; check form has persona, language, `output_format` | `web/src/lib/Report.svelte`, `web/src/routes/+page.svelte`, `web/src/lib/i18n.ts` | works; flat list is the UI surface this plan splits in two |
| Output control today is `output_format` (`substance` / `persona` / `compact`) — a *style* control, not a content-scope control | `backend/app/contracts/enums.py`, `backend/app/api/v1/checks.py` | works; `include_narratives` is intentionally orthogonal to it |
| `docs/OPENAPI`, `web/src/lib/openapi.d.ts` generated; `make openapi-check` and `make web-check` fail on drift | `backend/app/tools/export_openapi.py`, `Makefile` | works |

## 3. Non-goals

- **No automatic conversion of documents.** Uploading a document to the corpus
  creates no statements; corpus documents are evidence, never claim inputs
  (hard invariant 5). Extraction runs only on check inputs.
- **No new document taxonomy.** `domain_tags` stays a free-form `list[str]`.
  The layer is not encoded as a tag (see §9, rejected alternative A).
- **No verdict for narrative statements, ever.** Not "soft", not "indicative".
  A narrative analysis that needs a truth value is a fact statement with a
  verdict instead.
- **No change to gate, overall-verdict, or contradiction rules.** The narrative
  layer only adds an orthogonal section. If the design below turns out to need a
  gate change, work stops and the human decides (AGENTS.md).
- **No new corpus indexing of claims.** A stored narrative statement is searchable
  in the check archive / research ("previously checked claims") but never enters
  LightRAG.
- **No LightRAG retrieval for narratives in phase 1.** Narrative analysis is
  methodology-derived context, not retrieval. Evidence grounding for narratives is
  an explicit phase-2 decision (§6).

## 4. Design

### 4.1 Contract changes (contracts first, `backend/app/contracts/api.py`)

New enum, additive only:

```python
class StatementLayer(StrEnum):
    FACT = "fact"
    NARRATIVE = "narrative"
```

New model on `Statement`:

```python
layer: StatementLayer = StatementLayer.FACT
narrative: NarrativeAnalysis | None = None
```

with

```python
class NarrativeAnalysis(ApiModel):
    pattern: str | None = None            # registry id from methodology/patterns.json
    framing_summary: str                  # one or two sentences, source language
    missing_context: list[str] = []       # e.g. "part_time_share"
    evidence: list[str] = []              # evidence ids, context only
```

And on `CheckRequest`:

```python
include_narratives: bool = False
```

The flag is also persisted on `FactCheckResult` (`include_narratives: bool = False`)
so an archived report can be re-rendered consistently without re-running the
pipeline.

**Validation invariants (code, not LLM):**

1. `layer == FACT` → `narrative is None`.
2. `layer == NARRATIVE` → `narrative is not None` with non-empty `framing_summary`
   (O4: every narrative statement gets a summary, `pattern` may be null);
   `verdict is None`, `verdict_rationale is None`,
   `evidence_links` carry context only (empty until phase 2).
3. `checkworthy == True` only when `layer == FACT` **and**
   `kind in {FACT, IMPLIED_CONCLUSION}`. A narrative-layer statement is never
   checkworthy, even when its `kind` is `implied_conclusion`.
4. Overall verdict, gate, and contradiction detection iterate `layer == FACT`
   statements only. Narrative statements cannot turn `insufficient_evidence` into
   `true` or vice versa.
5. `narrative.pattern`, if present, must be an id from `methodology/patterns.json`;
   unknown ids are dropped by code, mirroring how `verification.py` already rejects
   unknown evidence ids. `narrative.evidence` must be a subset of the result's
   evidence ids.

**Backward compatibility:** statements stored before this change have no `layer` /
`narrative` keys. Pydantic defaults give them `layer="fact"`, `narrative=None`.
`ApiModel` uses `extra="ignore"`, so old payloads and old clients keep parsing.
No Alembic migration: `results.statements` is JSONB. `make migrate-check` and the
old-payload parse test must prove this (§7).

### 4.2 Classification rule

`kind` and `layer` are orthogonal. Extraction proposes both; code enforces §4.1.

| Input reading | `kind` | `layer` | Output |
| --- | --- | --- | --- |
| Measurable assertion ("34.2 h average") | `fact` | `fact` | verdict + citations |
| Editorial conclusion with a factual core ("Deutschland arbeitet am wenigsten") | `implied_conclusion` | `narrative` | framing analysis, no verdict |
| Pure judgement ("Deutschland ist fleißig") | `opinion` / `normative` | `narrative` | framing analysis or "no pattern", no verdict |
| Empirical premise inside any of the above | `fact` | `fact` | own verdict (premise extraction, as today) |

The split rule is: a statement whose reading depends on selection, comparison,
or omission of context is `narrative`; every measurable assertion inside it is
extracted as its own `fact` statement. This is the existing premise-extraction
rule, made explicit in the extraction prompt.

### 4.3 Extraction (`backend/app/pipeline/extraction.py`)

- Prompt additions: define `layer`, give the working-time example as a negative/positive
  pair, require premise splitting, forbid `checkworthy=true` for `layer=narrative`,
  and require `pattern` to come from the supplied registry ids (the registry is
  injected into the prompt exactly as methodology checklists already are).
- `ExtractedStatementOut` gains `layer: Literal["fact", "narrative"] = "fact"`.
  Default `fact` keeps existing recorded/cached extractions valid.
- Code cap (rule 3) applies after location. A `layer` disagreement between prompt
  and code (e.g. narrative + checkworthy) resolves to `checkworthy=False` with a
  warning, never to a verdict.
- Narrative statement budget: they count against the existing max-8 cap, so a
  long input cannot flood the narrative section. No separate cap in phase 1.

### 4.4 Runner and verification (`backend/app/pipeline/runner.py`)

- Fact branch unchanged.
- Narrative branch (replacing today's bare non-checkworthy branch): run one
  schema-validated LLM call per narrative statement, on the existing gateway, to
  produce `NarrativeAnalysis` from the statement text, its `topics` / `domain_tags`
  (methodology routing), and the fact statements of the same check (so the
  framing summary can name the omitted confounder, e.g. `part_time_share`).
  Output is validated against the registry (rule 5) and usage is recorded like every
  other gateway call.
- Corpus-gap behaviour is unchanged: a narrative statement with no evidence in the
  corpus is still stored, with `framing_summary` noting the missing context rather
  than asserting it. It creates no `CorpusGap` entry by itself (a gap is about the
  fact layer's retrieval).
- `audit_incomplete` semantics: only a check that produced **no** fact statements
  at all keeps today's warning. A fact+narrative mix does not warn about the
  narrative part.

### 4.5 Rendering (`backend/app/rendering/service.py`)

- `_substance` and `_template_text` keep iterating checkworthy fact statements
  only, as today. When `include_narratives` is true, append a separate
  `NARRATIVES:` section after the fact blocks, listing for each narrative statement:
  text, pattern label, framing summary, missing context.
- The persona judge receives the substance **including** the narrative section when
  enabled, so the LLM cannot contradict the stored framing analysis, and gets an
  explicit rule: narratives are reported as framing observations, never as verdicts.
  When disabled, the judge sees no narrative content at all.
- `factcheck:none` / deterministic fallback renders the same sections from
  templates; substance is never mutated by style (hard invariant 3).
- Compact report (`output_format=compact`, extension path): narratives are always
  excluded from compact output in phase 1, even when requested. The compact
  contract is one of the extension's surfaces; the plan keeps it fact-only to avoid
  an unannounced shape change for the extension. See open question O3.

### 4.6 API surface (`backend/app/api/v1/checks.py`, `checks.py` service)

- `CheckRequest.include_narratives` defaults to `False`. `POST /v1/checks`,
  preliminary/full result flow, and the SSE stream all take the same flag.
- Fast mode (`backend/app/services/fast.py`): falls back to a single `fact`
  statement today; with the flag set it may add a narrative statement only if the
  fast extractor can classify `layer` — otherwise it stays fact-only. Documented in
  PROTOCOL; evaluated, not assumed.
- The OpenAI-compatible endpoint and the extension compact endpoint document the
  flag as ignored in phase 1 (compact) or supported (OpenAI-compat passthrough if it
  already forwards `CheckRequest` fields). The plan does not guess; phase 1 lists
  the exact forwarding behaviour per endpoint in PROTOCOL.

### 4.7 Web UI (`web/src/lib/Report.svelte`, `web/src/routes/+page.svelte`, `web/src/lib/i18n.ts`)

- Check form: one labelled checkbox "Include narrative analysis", default off,
  next to `output_format`. Plain language, English `en`/German `de` first, then
  `fr`/`es` via the existing translation flow.
- Report: two sections. *Fact analysis* keeps today's statement list verbatim.
  *Narrative analysis* renders pattern label, framing summary, and missing context,
  with a distinct neutral mark (not a verdict colour). No verdict glyph is shown
  for narratives.
- Archive / claim detail reuses `Report.svelte`, so the saved
  `include_narratives` value controls the saved rendering without a new run.
- Design constraints from AGENTS.md apply: semantic tokens only, light theme,
  shared components, 44px targets, visible `:focus-visible`, no horizontal overflow
  at the listed widths. The new section must not change the existing pages' layouts
  beyond adding the section.

### 4.8 Federation (v2 sync)

Statements are part of the synced check payload. Two additive fields on a JSONB
blob need no migration, but the federation checks must prove: a peer on the old
version parses new payloads (extra fields ignored) and vice versa. If any
federation payload is strictly validated, the plan adds field-level tolerance
there. PROTOCOL §17 wording updated in phase 1.

## 5. Worked example (target behaviour, working-time case)

Input: *"Die Studie berichtet 34,2 Stunden. Deutschland arbeitet damit am wenigsten
in Europa. Dass viele Beschäftigte nur Teilzeit arbeiten, wird nicht berücksichtigt."*

| id | text | `kind` | `layer` | result |
| --- | --- | --- | --- | --- |
| S1 | "34,2 Stunden [average]" | `fact` | `fact` | verdict `true`, citations from the study passage |
| S2 | "Deutschland arbeitet am wenigsten" | `implied_conclusion` | `narrative` | `pattern: composition_effect`, `missing_context: ["part_time_share"]`, no verdict |
| S3 | "Viele Beschäftigte arbeiten in Teilzeit" | `fact` | `fact` | verdict from labor statistics passage |
| S4 | "wird nicht berücksichtigt" | `implied_conclusion` | `narrative` | `pattern: omitted_confounders`, naming `S3`'s fact as the omitted context |

Pure fact analysis (`include_narratives=false`): S1 + S3 with verdicts; no
narrative section; overall verdict unchanged by S2/S4.
With narratives: the additional section names composition effect and the part-time
confounder, citing S3's leg of the corpus where available.

## 6. Phases

### Phase 0 — Spec and contracts

1. Update `PURPOSE.md` §3.1 (check pipeline: two layers, output control), `PROTOCOL.md`
   (Statement, NarrativeAnalysis, CheckRequest, §5.1-style wording for the flag,
   §17 federation tolerance), `DECISIONS.md` (one entry: why a layer, not a tag).
2. Add `StatementLayer`, `NarrativeAnalysis`, `Statement.layer`, `Statement.narrative`,
   `CheckRequest.include_narratives`, `FactCheckResult.include_narratives` to
   `backend/app/contracts/api.py`; implement validation rules 1–5.
3. Regenerate `docs/openapi.json` (`make openapi`) and the web client
   (`pnpm gen:api`). Update `handbook/content/checking-a-claim.md` and
   `handbook/content/reading-a-report.md` in the same commit (AGENTS.md rule 9).
   Recorded/cached extraction fixtures stay valid via the `fact` default.

**Done when `[agent]`:** `make verify-fast`, `make openapi-check`, `make web-check`,
`make site-check` pass; old-payload parse test (pre-change statement JSON without
`layer`/`narrative`) passes.
**Done when `[human]`:** the human confirms the contract shape, the default flag
value, and the compact-exclusion scope (§8, O1–O3). Stop here if any open question
changes the shape.

### Phase 1 — Backend pipeline slice (no UI)

1. Extraction prompt + `ExtractedStatementOut.layer` + code cap (rule 3).
2. Runner narrative branch producing `NarrativeAnalysis` with registry validation
   (rules 4–5); `audit_incomplete` retained for fact-free checks only.
3. Rendering: substance/template filter + `NARRATIVES:` section + judge rule for
   both flag values; compact stays fact-only.
4. End-to-end on the real stack with the seeded corpus fixture (labor statistics
   passage already shipped as a fixture source) — live model, real LightRAG, real
   Postgres, reporting spend against the human-set budget.

**Done when `[agent]`:** `make verify` passes; an integration test proves
`include_narratives=false` output is byte-identical in structure to today's report
(narratives only absent from the rendered sections, still stored); a live run of
the §5 example returns S1/S3 verdicts and S2/S4 framing analyses.
**Done when `[human]`:** the human reviews the live §5 report and the judged
persona narrative for a leak (journalistic tone asserting a verdict about the
framing). If the judge cannot be kept from that leak with the substance rule, stop
and ask rather than widening judge discretion.

### Phase 2 — Methodology grounding and evaluation

1. Wire `topics`/`domain_tags` routing for narrative statements to
   `methodology/checklists/*` confounders (labor first; crime as a second case).
2. Add eval cases under `tests/eval/` (working-time + one crime-statistics framing
   case) with gold `layer`, `pattern`, and `missing_context` labels; run the
   recorded eval (`make eval-recorded`) and, separately and budgeted, `make eval-live`.
3. **Decision gate:** only now decide whether narrative statements get light
   corpus retrieval to ground `missing_context` evidence (phase 1 fills it from
   the same check's fact statements where possible). Retrieval for narratives needs
   its own false-positive analysis — a "missing context" match is weaker than a
   verdict citation — and stays excluded from the gate/verdict path regardless.

**Done when `[agent]`:** recorded eval passes; live eval reported with spend.
**Done when `[human]`:** the human approves the eval labels (they are judgements,
not ground truth about framing) and the phase-2 retrieval decision.

### Phase 3 — Web UI

1. Check-form toggle + report section + archive/claim reuse of `Report.svelte`.
2. Four-language strings, semantic tokens, a11y and width matrix.
3. Playwright end-to-end (check with and without the flag) against the live stack.

**Done when `[agent]`:** `make verify` passes; Playwright suite green on the live
stack; screenshots at the AGENTS.md widths.
**Done when `[human]`:** visual and semantic acceptance of the new section (existing
pages keep their layouts until their own design slice).

### Phase 4 — Federation, docs, release hygiene

1. Federation tolerance test both directions; PROTOCOL §17 note.
2. Handbook final pass (checking a claim, reading a report, verdicts page: narrative
   statements never carry a verdict).
3. `make release-check`, changelog entry, full `make verify` + live smoke.

**Done when `[agent]`:** `make federation-check` and `make release-check` pass.
**Done when `[human]`:** final acceptance review.

## 7. Tests (no network, no real model in the regular suite)

| Test | Guarantee it protects |
| --- | --- |
| Unit: old statement JSON parses with `layer=fact`, `narrative=None` | backward compatibility without migration |
| Unit: `layer=narrative` + `verdict != None` is rejected; `checkworthy=true` on a narrative is forced `false` with warning | rules 2–3 can never leak a narrative verdict |
| Unit: overall verdict over fact+narrative equals overall verdict over facts only | rule 4; narratives cannot move a gate |
| Unit: unknown `pattern` / non-candidate evidence ids are dropped | rule 5 mirrors the existing verification rejection |
| Integration (fake LLM + fake LightRAG): extraction splits a study+conclusion input into `fact` + `narrative` statements | §4.2 split rule |
| Integration: rendered substance with the flag off contains no narrative text; with the flag on it contains the framing section and the judge prompt's substance contains it too | silent-narrative guarantee in both directions |
| Integration: `compact` output contains no narrative content | §4.5 surface boundary |
| Eval (recorded): gold labels for the working-time case and one crime case | the pattern wiring is a judgement with a baseline, not a vibe |
| Playwright (live stack): toggle on/off produces the two report shapes | the UI control the human asked for actually controls output |

## 8. Open questions — decided 2026-12-14 (human confirmed recommended option)

- **O1 — Name. Decided: `layer`.** (`fact` / `narrative`). Handbook and API docs must
  disambiguate from `Rendering.narrative` (LLM persona output text).
- **O2 — Default. Decided: `include_narratives=False`.** Pure fact analysis by
  default; old reports unchanged.
- **O3 — Compact/extension. Decided: fact-only in phase 1.** Compact never includes
  narratives; a later inclusion is a separate contract change with its own version
  consideration.
- **O4 — Scope of "narrative". Decided: `framing_summary` always.** A purely evaluative
  statement with no pattern match (e.g. "Deutschland ist fleißig") still gets a
  framing summary (`pattern` may be null). It is never stored with `narrative` null
  for narrative-layer statements.
- **O5 — Evidence for narratives. Decided: phase 1 without retrieval.** Framing comes
  from methodology + same-check fact statements; the light-retrieval decision stays in
  phase 2 after the live evaluation.

## 9. Rejected alternatives

- **A. `domain_tags: ["Narrative"]`.** Overloads the tag used by research filters
  and methodology routing; pollutes topic search; cannot carry pattern or missing
  context. Rejected.
- **B. New `StatementKind.NARRATIVE`.** Collides with the fixed 5-value `kind`
  semantics and bursts the extraction taxonomy; layer with an orthogonal `kind`
  keeps existing eval labels valid. Rejected.
- **C. Separate top-level `narratives` list.** Cleaner read model, but splits one
  extracted input across two arrays, breaks span ordering and statement ids, and
  complicates federation and the archive. Revisit only if O1/O4 answers demand it.
- **D. Tag the rendering layer.** Filtering on the LLM's rendered persona text
  cannot be trusted: it is generated prose. Filtering happens on stored
  statements before rendering (§4.5). Rejected.
- **E. Reuse `output_format` for scope.** `substance` / `persona` / `compact`
  select style and length; reusing them for content scope would conflate two
  axes and break the extension contract. Rejected.

## 10. File inventory

| Area | Files touched |
| --- | --- |
| Contracts | `backend/app/contracts/api.py`, `backend/app/contracts/enums.py`, `docs/openapi.json` (generated), `web/src/lib/openapi.d.ts` (generated) |
| Extraction / runner | `backend/app/pipeline/extraction.py`, `backend/app/pipeline/runner.py`, `backend/app/rendering/service.py` |
| API / fast path | `backend/app/api/v1/checks.py`, `backend/app/services/checks.py`, `backend/app/services/fast.py`, OpenAI-compat endpoint |
| Web | `web/src/lib/Report.svelte`, `web/src/routes/+page.svelte`, archive/claim detail pages, `web/src/lib/i18n.ts` |
| Spec & docs | `PURPOSE.md`, `PROTOCOL.md`, `DECISIONS.md`, `handbook/content/checking-a-claim.md`, `handbook/content/reading-a-report.md`, `handbook/content/verdicts.md` |
| Tests / eval | new unit + integration tests under `backend/tests/`, new `tests/eval/` cases |

## 11. Risks

- **Judge leak.** A persona narrative may assert a verdict about framing even when
  the substance says otherwise. Mitigated by judge rule + deterministic fallback,
  and by the phase-1 human gate before any UI work.
- **Classification drift.** `layer` mistakes (a fact labelled narrative) silently
  remove a verdict. Mitigated by premise splitting (every measurable assertion still
  becomes a fact statement) and by the eval baseline.
- **Contract churn.** Storage is JSONB, but the generated client and federation
  payloads need the tolerance tests in phase 4 — they are planned, not optional.
- **Cost.** One extra schema-validated LLM call per narrative statement per check.
  Bounded by the max-8 extraction cap; reported in every phase report.
