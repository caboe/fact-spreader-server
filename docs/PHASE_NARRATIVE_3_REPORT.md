# Phase 3 Report — Narrative Statements: Web UI

Covers `docs/PLAN_NARRATIVE_STATEMENTS.md` Phase 3: surfacing narrative-layer
statements in the browser UI — opt-in checkbox, the Framing / Narrative
section, fact-only citation behaviour, and the handbook.

## What changed

- **Opt-in checkbox** (`web/src/routes/+page.svelte`): "Include narrative
  analysis" (`check.narratives` / `check.narratives_help`), sent as
  `include_narratives` on the check request. Opt-in, off by default; the
  help text states that framing statements carry no verdict.
- **Framing section** (`web/src/lib/Report.svelte`): the report splits
  statements by `layer` — facts keep the existing substance rendering
  unchanged; narrative-layer statements render after it in a separate
  section headed **Framing / Narrative** (`report.framing`), each card with
  the neutral `▸` mark in `var(--fs-muted)` (no verdict glyph), the framing
  summary, the pattern id in monospace (`report.pattern`), and the
  missing-context list (`report.missing_context`).
- **Citation drawer stays fact-only** (`web/src/lib/drawer.ts`):
  narrative-layer statements are never cited evidence (invariant 2).
- **i18n** (`web/src/lib/i18n.ts`): five new keys in all four locales
  (en/de/fr/es) — `check.narratives`, `check.narratives_help`,
  `report.framing`, `report.pattern`, `report.missing_context`. No
  type-level coverage exists (`Record<string, ...>` catalogs), so the
  translation audit is the guard.
- **Handbook** (`handbook/content/checking-a-claim.md`,
  `handbook/content/reading-a-report.md`): the opt-in checkbox and the
  Framing / Narrative section are documented with their rendered labels;
  narrative statements carry no verdict and do not affect the overall
  verdict.

## Verification (agent checks)

- Web: `pnpm run check` 0 errors / 0 warnings; `pnpm test:unit` 25 passed;
  `pnpm build` succeeded (deps reinstalled with
  `CI=true pnpm install --frozen-lockfile` after the partial
  `web/node_modules` broke the type check).
- Backend: `make verify-fast` — 387 passed, 217 deselected; OpenAPI drift
  check clean.
- **Live browser run** (official stack rebuilt via `make stack-up`,
  Playwright against `https://localhost:8443`, throwaway non-TOTP user
  `verify-narrative-…@fact-spreader.local`, one factual check, claim-001
  text, checkbox ticked):
  - Exactly one "Framing / Narrative" section on the report.
  - Framing summary present; `Pattern` label with `base_rate_neglect`;
    `Missing context` list with substantive entries (population
    denominator, definitional gap, reporting effects, composition effect).
  - The fact verdict is computed independently (`Insufficient evidence`);
    the persona narrative was rejected by the consistency check
    ("The persona narrative was replaced by the deterministic report") and
    the deterministic narrative list carries no verdict.
  - Screenshot: `.local/pw-verify/report-framing.png`.

## Notes

- The Framing section heading renders as `FRAMING / NARRATIVE` (CSS
  uppercase over the `Framing / Narrative` string) — matches the other
  section labels.
- The live run used the same claim-001 text as the Phase 2 eval; the
  predicted pattern (`base_rate_neglect`) again differs from the gold
  `false_causality`, consistent with the Phase 2 report — not a Phase 3
  concern.

Phase 4 (Check Federation, docs final, release checks) is **not started**;
per instruction, asking before starting it.
