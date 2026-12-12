# Design rollout plan — editorial queue and shared application elements

**Status:** approved for implementation 2026-12-11 (this session). Phases are executed in
order; the report at the end records what actually ran.
**Goal:** put the new Fact Spreader design system into the web application, redesign the
editorial queue with it, and make the design binding for all future UI work by recording it
in `AGENTS.md`.
**Design authority:** `docs/Fact-Spreader_Design-Requirements.md` (v1.0, 2026-12-12) plus
the reference renders in `docs/screenshots/design-reference/`. If a later design decision
conflicts with the specification, the decision is recorded here and applied consistently
before the components change.

## 1. Scope

In scope:

- the shared application shell: header (logo, wordmark, navigation, account menu, mobile
  navigation), page canvas/workspace, typography, focus, skip link, reduced motion;
- the shared interaction elements the queue needs: buttons, fields, selects, checkboxes,
  tabs, status badges, progress, panels, the confirmation dialog, the toast live region;
- the editorial queue page (`web/src/routes/editorial/+page.svelte`), including its
  responsive layout at every required width;
- the design tokens in `web/src/app.css` and the logo asset;
- tests, handbook text and screenshots for the changed screens;
- `AGENTS.md`, `DECISIONS.md`, `CHANGELOG.md` and a design report.

Out of scope (documented follow-ups):

- a page-by-page redesign of Check, Archive, Chat, Retrieval, Submit, Setup, Admin and
  Settings. They keep their present structure and pick up the new tokens and the new shell;
  their own layouts are migrated in later slices under the same design requirements.
- backend, API, verdict or permission changes. This slice is presentation and interaction
  shell only (`PURPOSE.md`, `PROTOCOL.md` are untouched).

## 2. Inputs

| Input | Where it lives now |
| --- | --- |
| Design requirements, v1.0 | `docs/Fact-Spreader_Design-Requirements.md` |
| Responsive reference renders (375, 768, 1440, 2560, 3840, 11600 px) | `docs/screenshots/design-reference/` |
| Selected logo mark, Check RGB deep (Haken, RGB Tief; replaced 2026-12-12, D152) | `web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg` |

## 3. Decisions locked for this slice

These were open when the materials arrived; each is recorded in `DECISIONS.md`.

1. **The requirements document is binding** for the web application. New UI work follows it.
   Existing pages that still use the retired palette are migrated slice by slice; the
   shared shell and the editorial queue go first because that is the document's scope.
2. **Light is the only theme.** The specification defines a light, editorial design and no
   dark palette; inventing one would mean undocumented colors that the acceptance criteria
   cannot verify. The theme switcher and the `prefers-color-scheme` branch are removed,
   `theme.ts` is deleted, and the account test and the screenshot helper stop producing
   dark captures. Existing phase-report screenshots stay as historical evidence.
3. **Fonts are self-hosted.** `Noto Sans` (UI) and `Noto Serif Display` (editorial) are
   shipped as latin-subset variable WOFF2 files under `web/static/fonts/` with their OFL
   licence; the header wordmark's DejaVu Serif Bold is self-hosted there too (added
   2026-12-12 at the human's request, D153). The design must work without external font
   services and must render the same on
   a developer Mac and in CI; relying on a system install of either family does not.
4. **The logo mark is an image asset, not inline SVG.** `<img>` keeps the authoritative
   colors (`#626D74`, `#A91F35`, `#087443`, `#173F8A`) and proportions, gets `alt=""` because the
   wordmark next to it already names the product, and is sized 34×34 px on mobile and
   42×42 px from 48 rem with a 10 px gap to the wordmark (raised from 28/32 at the human's
   request on 2026-12-12, D151).
5. **Three-tier color tokens, with a compatibility layer.** `web/src/app.css` gains the
   primitive palette, the semantic tokens and the component defaults from the specification
   (OKLCH is authoritative). The legacy `--fs-*` variables remain as aliases of semantic
   tokens so the not-yet-migrated pages keep rendering; the report marks them deprecated for
   new code.
6. **Presentation-only.** No endpoint, request body, permission, verdict or stored value
   changes. The queue keeps every existing behaviour: count-card filters, queue paging and
   `Showing X of Y`, all-matching selection and its dry-run confirmations, batch approve,
   quality and delete, duplicate open/delete, reparse, reject, withdraw, restart indexing,
   figures, peer summary, warnings, contradictions and gaps tabs.
7. **Shared interaction components instead of per-page one-offs.** A native `<dialog>`
   confirmation component replaces `window.confirm` on the editorial page, and a single
   toast live region replaces the inline `ok`/`error` paragraphs there. Future pages use
   the same components.
8. **Deviations from the mock are allowed where real behaviour needs a control the mock does
   not show**, and are listed in the report. Known examples: the mock prints
   **Redistribution** as metadata; approval needs the setting, so it becomes a select in the
   review actions (44 px target). The mock shows the batch controls inside the detail panel;
   they stay there but also render in the empty state so a selection can always be acted on.

## 4. Token contract

The full set is authoritative in the requirements document (§4, §5, §8). The implementation
adds these names to `web/src/app.css`:

- primitives: `--p-blue-900`, `--p-blue-700`, `--p-blue-600`, `--p-blue-gray-500`,
  `--p-blue-gray-300`, `--p-blue-gray-150`, `--p-blue-gray-075`, `--p-blue-gray-050`,
  `--p-ink`, `--p-burgundy`, `--p-rose`;
- semantics: `--canvas`, `--surface`, `--surface-raised`, `--surface-selected`,
  `--text`, `--text-secondary`, `--accent`, `--accent-hover`, `--border`, `--danger`,
  `--danger-soft`, `--focus`;
- layout: `--page-max` (1920 px, 2240 px from 100 rem), `--radius-small` (5 px),
  `--radius-panel` (10 px), `--shadow-panel`, `--shadow-dialog-backdrop`;
- type: `--font-ui`, `--font-display`, `--font-brand`;
- motion: `--motion-quick` (150–160 ms, ease-out), `--motion-toast` (180 ms).

Legacy aliases: `--fs-bg` → `--surface`, `--fs-surface` → `--surface-raised`,
`--fs-text` → `--text`, `--fs-muted` → `--text-secondary`, `--fs-border` → `--border`,
`--fs-accent` → `--accent`, `--fs-accent-contrast` → `--surface-raised`,
`--fs-accent-soft` → `--surface-selected`, `--fs-shadow`/`--fs-shadow-soft` → panel
shadow, `--fs-radius` → `--radius-panel`. Verdict colors
(`--fs-true`/`--fs-misleading`/`--fs-false`/`--fs-contested`/`--fs-insufficient`) stay;
they encode verdict semantics, not brand color.

Shipped type: `--font-ui: "Noto Sans", "Segoe UI", sans-serif`;
`--font-display: "Noto Serif Display", Georgia, serif`;
`--font-brand: "DejaVu Serif", Georgia, serif` for the header wordmark. The display face uses
`font-variation-settings: "wdth" 75` on page/document titles, per §5.2.

## 5. Phases

Each "Done when" is tagged `[agent]` (this environment runs it) or `[human]` (stop and ask).
Live image-stack evidence follows `docs/OPERATING.md` ("Parallel work in Git worktrees"):
it belongs to the main checkout, so this worktree reports `[agent]` evidence from source
checks, the mocked Playwright suite, the dev server and Playwright captures; rebuilding the
image stack and the live screenshot run is the `[human]` gate.

### Phase 0 — materials in the repository

Move the inputs into their canonical places (requirements doc under `docs/`, reference
renders under `docs/screenshots/design-reference/`, logo under `web/static/brand/`) and
write this plan.
**Done when:** the files are tracked at those paths and the plan is committed `[agent]`.

### Phase 1 — design foundation and shared shell

Design tokens and base styles; self-hosted fonts; light-only theme removal; header with
logo, desktop navigation and mobile navigation toggle; account menu; skip link; toast live
region; confirmation dialog; global button/field/badge/panel classes; workspace width and
canvas.
**Done when:** `pnpm check` and `pnpm build` pass; the header renders with the logo at
375/768/1024/1440 px; only one theme exists (grep finds no `prefers-color-scheme` /
`data-theme` branch); the account menu opens by keyboard and Escape returns focus; the
skip link appears on first Tab; no horizontal overflow at 375 px `[agent]`.

### Phase 2 — editorial queue redesign

Rebuild the queue on the twelve-column page grid, the statistics strip, the indexing
progress, the tabs, the filter panel/left rail and the review workspace, with the document
list and detail panel; move the batch controls into the review workspace; add the mobile
filters toggle and the filter reset; wire the confirmation dialog and toasts. Every existing
queue behaviour is preserved.
**Done when:** the page matches the reference renders in structure at 375, 768, 1440, 2560,
3840 and 11600 px; there is no horizontal page overflow or clipped URL at any required
width; filters and navigation are keyboard-operable with `aria-expanded`; search, reset,
document switching, duplicate deletion and licence validation work against the mocked API;
no serious/critical axe violation `[agent]`.

### Phase 3 — not-yet-migrated pages sanity

Visit login, check, archive, chat, retrieval, submit, admin and settings with the new tokens
and shell at 375 and 1440 px; fix only what the token change breaks (contrast, invisible
controls, overflow).
**Done when:** each page renders, keeps its own behaviour, and passes a serious/critical axe
scan `[agent]`.

### Phase 4 — tests

Update the account and editorial end-to-end specs to the new shell (no theme switch,
dialog instead of `window.confirm`, new selectors) and add a design acceptance spec: logo
presence, mobile navigation and filter toggles, dialog Escape/close/confirm, toast live
region, no horizontal overflow at the seven required widths. Update the screenshot helper so
it no longer produces dark captures.
**Done when:** the mocked Playwright suite is green for the touched specs, including the new
design acceptance spec `[agent]`.

### Phase 5 — documentation

`AGENTS.md` gets a design section that makes the requirements document binding for all new
UI work and names the token, logo, font, light-theme and shared-component rules; the
editorial handbook page is updated to the new control placement and its screenshot
regenerated; `DECISIONS.md` records the decisions of §3; `CHANGELOG.md` gets an entry; a
design report records what ran and the evidence.
**Done when:** `make site-check` passes, the handbook screenshot is regenerated from the
running app, and no page describes a control that no longer exists `[agent]`.

### Phase 6 — verification and report

Run `make verify-fast`, `make web-check` and `make site-check`; run the touched Playwright
specs; capture the queue at the seven required widths; write `docs/DESIGN_REPORT.md` with
commands, results, screenshots and known limitations.
**Done when:** every command above ran in this worktree and is reported truthfully; the
image-stack rebuild and the live end-to-end run in the main checkout are recorded as the
remaining `[human]` gate `[agent]` / `[human]`.

## 6. Risks and mitigations

- **Scope creep into every page.** The token compatibility layer keeps other pages usable;
  their re-layout is explicitly a follow-up. Only broken states are fixed in this slice.
- **Lost queue behaviour during the markup rewrite.** The existing mocked editorial spec is
  the regression net; it is updated rather than weakened, and every assertion about state,
  requests and confirmations is kept.
- **Font rendering differences between macOS and CI.** Self-hosted WOFF2 removes the system
  font dependency; CJK/Cyrillic subsets are out of scope because the supported UI languages
  are en/de/fr/es.
- **Removing dark mode is user-visible.** It is an explicit decision recorded in
  `DECISIONS.md` and in `AGENTS.md`, reviewable in the delivery bar.
