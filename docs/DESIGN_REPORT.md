# Design rollout report — shared shell and editorial queue

**Date:** 2026-12-11/12
**Plan:** `docs/PLAN_DESIGN_ROLLOUT.md`
**Authority:** `docs/Fact-Spreader_Design-Requirements.md` (v1.0) and the reference renders in
`docs/screenshots/design-reference/`.

This slice is presentation and interaction shell only. It changes no endpoint, request
body, permission, verdict or stored value. The shared application shell and the editorial
queue are rebuilt against the design requirements; the other pages keep their layouts and
pick up the new tokens and shell until their own migration slice.

## 1. What was built

| Area | Change |
| --- | --- |
| Design tokens | Three-tier OKLCH palette (primitive → semantic → component) in `web/src/app.css`, the page/workspace width, radii, shadows, motion and semantic z-layers. The retired `--fs-*` tokens remain as aliases for not-yet-migrated pages. |
| Type | Noto Sans (UI) and Noto Serif Display (editorial) as self-hosted latin variable WOFF2 under `web/static/fonts/` with both OFL texts; the header wordmark's DejaVu Serif Bold as a 19 KB latin-subset WOFF2 with the DejaVu/Bitstream Vera licence (D153). |
| Theme | Light only. The theme switcher, `data-theme`, `prefers-color-scheme` and `web/src/lib/theme.ts` are removed (D147). |
| Shell | Sticky, blurred header with the Check-RGB mark (replaced 2026-12-12, D152) and wordmark in DejaVu Serif Bold (34 px mobile, 42 px from 48 rem, wordmark 22/24 px, 10 px gap; D151/D153), desktop navigation with 2 px active underline, mobile navigation toggle, account menu, skip link, page canvas, bounded workspace (`--page-max` 1920 px, 2240 px from 100 rem) and an always centered 72 rem content column (`--content-max`) that ordinary pages fill with their content (D150, D154). The editorial queue is the documented full-width exception. |
| Shared components | Buttons, fields, selects, tabs, status badges, panels, the native `<dialog>` confirmation and the toast live region. |
| Brand assets | Logo at `web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg` (replaced 2026-12-12, D152); PWA/favicon icons and the manifest colors regenerated from the mark with `pnpm gen:icons`, so the browser chrome matches the header. |
| Editorial queue | Twelve-column page grid and all breakpoints of the requirements; statistics strip, indexing progress, tabs, filter panel/left rail, document list, detail panel and review actions. All existing queue behaviour is preserved. |
| Tests | New `web/tests/e2e/design-acceptance.spec.ts`; the account and editorial specs follow the new shell; the screenshot helper no longer produces dark captures. |
| Documentation | `AGENTS.md` design section (binding), `docs/Fact-Spreader_Design-Requirements.md` and the reference renders in the repository, `DECISIONS.md` D146–D149, `CHANGELOG.md` Unreleased entry, the editorial handbook page and its screenshot. |

## 2. Fidelity against the reference renders

The reference renders and the acceptance captures are both full-page Chromium captures. The
geometry agrees:

| Measurement | Reference | This build |
| --- | --- | --- |
| Header bottom border at 1440 px | row 72 | row 72 |
| Statistics top/bottom rules at 1440 px | rows 113 / 229 | rows 113 / 228 |
| Statistics block left edge (column 4) | x = 385 | x = 386 |
| Workspace left edge at 2560 px | x = 160 | x = 160 |
| Workspace width at 2560 / 3840 / 11600 px | 2240 | 2240 (measured 160–2399, 800–3039, 4680–6919) |
| Page title left bearing at 1440 px | x = 45 | x = 42 (same font size and width axis; the reference used a different font build) |

The captures are in `docs/screenshots/design/`:

| File | Viewport | Shows |
| --- | --- | --- |
| `editorial-375.png` | 375 px | Single column, two-column statistics with the fifth value spanning the row, collapsed filters, stacked list/detail |
| `editorial-768.png` | 768 px | Five-column statistics, three-column filters, `0.86fr / 1.14fr` review grid |
| `editorial-1024.png` | 1024 px | Twelve-column page grid, filter rail, review area stacked |
| `editorial-1440.png` | 1440 px | Filter rail, list and detail side by side |
| `editorial-2560.png` | 2560 px | Centered 2240 px workspace on the canvas |
| `editorial-3840.png` | 3840 px | Same reading dimensions as 2560 px |
| `editorial-11600.png` | 11600 px | Centered 2240 px workspace, no horizontal overflow |
| `editorial-375-menus.png` | 375 px | Mobile navigation open and filter panel open |
| `editorial-375-dialog.png` | 375 px | Native confirmation dialog |
| `editorial-1440-toast.png` | 1440 px | Toast live region |
| `check-2560.png` | 2560 px | An ordinary page in the centered 72 rem content column (comparison to the full-width queue) |

The full-page captures freeze the sticky header in flow and hide the fixed skip link for the
screenshot only: Chromium otherwise paints both at the last scroll offset and they appear as
artefacts in a stitched capture. The dialog and toast captures are viewport captures.

## 3. Deviations from the reference render

The renders are a static prototype; the real page carries behaviour they do not show. These
deviations are deliberate and are part of this report:

- **Redistribution is a select in the metadata.** The prototype prints it as static text, but
  approval requires the setting (`redistribution` in `POST /v1/documents/{id}/approve`).
  The select uses the required 44 px target.
- **Warnings, figures, peer description, document text and origin/extraction metadata
  remain.** They are real data the queue must show; the prototype omits them, so the real
  detail panel is taller.
- **Bulk selection and the open document are separate.** The prototype draws the open
  document as a checked card; in the application the row checkbox drives batch actions and
  the open document drives the detail panel, as before.
- **A required "Source quality for the selection" select exists** next to "Approve selected".
  Batch approval needs one grade; the prototype shows only the quality override.
- **Reject, withdraw, reparse, figure descriptions and the document text** stay in the review
  actions because they are part of the review workflow the requirements do not cover.
- **Evidence captures use fixture data**: the acceptance spec renders the queue against
  contract-shaped API mocks so the required widths can be checked without a live credential
  or model budget. The handbook screenshot is a live capture (see §4).

## 4. Verification — what actually ran

All commands below ran in this worktree, on 2026-12-11/12.

| Command | Result |
| --- | --- |
| `cd web && pnpm check` (svelte-check) | 0 errors, 0 warnings |
| `cd web && pnpm build` | static SPA build completed |
| `make web-check` | passed: type check, build, regenerated API client, no drift in `web/src/lib/openapi.d.ts` |
| `make site-check` | passed: site check, build, link check (255 internal links), public composition and link check (289 links) |
| `cd web && pnpm test:e2e tests/e2e/design-acceptance.spec.ts` | 8 passed: required widths, logo, skip link, navigation toggle, filter toggle, reset, dialog (Escape + confirm), keyboard toggles, axe at 375 and 1440, the centered ordinary-page column, captures |
| After the centering refinement (D150): `pnpm test:e2e tests/e2e/design-acceptance.spec.ts tests/e2e/editorial.spec.ts` | 19 passed, 1 skipped; the new test measures the 72 rem column centered at 2560 px and the editorial page without it |
| After filling the column (D154): the same design acceptance spec also measures the Chat composer and the Check form against the content column at 2560 px | passed in the final run (see §4) |
| `cd web && pnpm test:e2e tests/e2e/editorial.spec.ts` | 11 passed, 1 skipped (live approve/withdraw needs `FS_E2E_EDITOR_DOC`) |
| `cd web && pnpm test:e2e tests/e2e/account.spec.ts tests/e2e/session.spec.ts tests/e2e/check.spec.ts tests/e2e/chat.spec.ts tests/e2e/archive.spec.ts` | 14 passed, 7 skipped (live flows need `FS_E2E_EMAIL`); the account spec now asserts there is no theme switch |
| `cd web && . ../.local/editor-e2e.env && pnpm test:e2e tests/e2e/handbook.spec.ts` | passed; live editor sign-in (TOTP) and capture of the real editorial queue |
| Final combined run after the last edits: `pnpm test:e2e tests/e2e/design-acceptance.spec.ts tests/e2e/editorial.spec.ts tests/e2e/account.spec.ts tests/e2e/check.spec.ts tests/e2e/session.spec.ts` | 26 passed, 5 skipped (live flows need `FS_E2E_EMAIL` / a queued document); the same shell also ran `make web-check` |
| Backend fast checks, run with the main checkout's locked environment against this worktree's code (`uv sync` for a fresh worktree environment was still downloading when the work finished) | `ruff format --check`: 202 files already formatted; `ruff check`: all checks passed; `mypy app`: no issues in 120 source files; `export_openapi --check`: current; `pytest -m "not integration and not live"`: 343 passed, 192 deselected |

The design acceptance assertions are the measurable acceptance criteria: no horizontal page
overflow and a workspace of at most 2240 px at 375, 768, 1024, 1440, 2560, 3840 and
11600 px; the logo is the authoritative SVG at 34/42 px; the skip link is the first Tab
stop; navigation and filter toggles are keyboard operable with `aria-expanded`; the
confirmation dialog cancels with Escape and confirms; the toast region announces the result;
no serious or critical axe violation at phone or desktop width.

Other pages were spot-checked at 375 px and 1440 px with contract-shaped sessions (login,
check, archive, chat, raw retrieval, submit, admin, API keys): they render on the new tokens
and shell, keep their own layouts and controls, and the existing check-page test (localized,
no horizontal overflow at a narrow viewport, axe) passes.

The handbook screenshot set was regenerated live from the running application:
`handbook/content/assets/editorial-overview.png` (1504×1790 px at 2×, 752 CSS px wide),
`sign-in.png`, `check-form.png` and `api-key-create.png`. The report screenshots
(`report-verdict`, `report-statement`, `report-narrative`, `report-evidence`) were not
regenerated because that needs `FS_E2E_REPORT_JOB` and a budgeted live report; their
pages are not part of this slice and the files are unchanged.

The backend is untouched. `make verify-fast` runs the backend format/lint/type/test/OpenAPI
checks for completeness; it has no coverage that this change can affect.

## 5. Decisions

Recorded in `DECISIONS.md`:

- **D146** — the design requirements are binding; the rollout is in slices; `--fs-*` stays
  as a compatibility alias until a page migrates.
- **D147** — light is the only theme.
- **D148** — the two typefaces are self-hosted variable WOFF2 with the OFL.
- **D149** — the editorial queue uses the twelve-column grid and the shared dialog/toast,
  with every queue behaviour preserved.
- **D150** — ordinary pages render in an always centered 72 rem column; the editorial queue
  keeps the full twelve-column workspace as the explicit route exception.
- **D151** — at the human's request the header brand is larger than the requirements
  recommend: logo 34/42 px, wordmark 22/24 px. The requirements' recommendation and the
  changelog state the raised values.
- **D152** — the logo mark was replaced with the human's "Check, RGB deep" SVG on
  2026-12-12: gray check with red, green and blue dots; header size and placement unchanged,
  PWA icons regenerated, requirements and references updated, Concept 07 asset removed.
- **D153** — the header wordmark uses DejaVu Serif Bold, self-hosted as a 19 KB latin
  subset with the DejaVu licence; UI and editorial text stay on Noto Sans / Noto Serif
  Display.
- **D154** — ordinary pages fill the centered 72 rem content column: the old page-level
  width caps were removed; auth cards and long-form prose keep their narrower measure.

## 6. Known limitations and the remaining gate

- **Live image-stack evidence belongs to the main checkout** (`docs/OPERATING.md`,
  "Parallel work in Git worktrees"). This worktree ran source checks, the fixture-based
  Playwright suite and a live handbook capture through the Vite server against the running
  backend; rebuilding the images (`make stack-up`) and running the full live suite from the
  main checkout remains the acceptance gate for the human.
- **The real-browser captures for the old phase reports were left alone.** Dark captures in
  `docs/screenshots/phase-7` and `phase-8` are historical evidence of the retired
  implementation; they are not regenerated because the dark theme no longer exists.
- **The other pages are not re-laid-out** (D146). They use the new tokens, header, fonts and
  toast/dialog infrastructure; their page layouts migrate in later slices under the same
  requirements.
- **Removing the dark theme is user-visible** (D147) and should be accepted explicitly.
- **The report handbook screenshots are not regenerated** (see §4); a live report job would
  refresh them without changing the pages' layout.

## 7. Incident during verification

While the full Playwright suite was run once with the editor credentials exported, two
live batch tests started model-spending work that the human had not authorised a budget
for. The run was stopped immediately. The two documents it had already indexed were
withdrawn from the corpus through the application's own withdrawal side effects (state,
audit row, corpus version) and removed from LightRAG; the batch records stay as audit
trail. The additional spend recorded for the run is **$0.0215** (14 pipeline calls, 15
LightRAG calls, 2 moderation calls); the instance budget is $30 with $29.92 remaining.
The full suite was **not** completed; the per-spec runs listed in §4 are the evidence for
this change.

The incident exposed a pre-existing out-of-scope defect: withdrawing an indexed document on
the current image stack fails with `502 index_unavailable` because the LightRAG client
lists documents with `GET /documents`, which the pinned LightRAG v1.5.8 no longer serves
(the endpoint is `POST /documents/paginated`, and `GET /documents` answers 405). This is
in `backend/app/retrieval/lightrag.py` (`document_status`) and is unrelated to the design
slice; it is deliberately not fixed here (presentation-only slice, one logical change per
commit) and needs its own change. The cleanup of the two documents used the paginated
endpoint and the same database side effects as the withdrawal service.

## 8. Files

New: `docs/PLAN_DESIGN_ROLLOUT.md`, `docs/DESIGN_REPORT.md`,
`docs/Fact-Spreader_Design-Requirements.md`, `docs/screenshots/design-reference/`,
`docs/screenshots/design/`, `web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg`,
`web/static/fonts/`, `web/src/lib/ui.ts`, `web/src/lib/ToastRegion.svelte`,
`web/src/lib/ConfirmDialog.svelte`, `web/tests/e2e/design-acceptance.spec.ts`,
`web/scripts/gen-icons.mjs`.

Changed: `AGENTS.md`, `DECISIONS.md`, `CHANGELOG.md`, `web/src/app.css`,
`web/src/app.html`, `web/src/lib/i18n.ts`, `web/src/routes/+layout.svelte`,
`web/src/routes/editorial/+page.svelte`, `web/static/manifest.webmanifest`,
`web/static/icons/`, `web/tests/e2e/account.spec.ts`, `web/tests/e2e/editorial.spec.ts`,
`web/tests/e2e/helpers.ts`, `web/tests/e2e/handbook.spec.ts`,
`handbook/content/operating/editorial.md`, `handbook/content/assets/` (four captures).

Removed: `web/src/lib/theme.ts`.

## 9. Follow-up — 2026-12-12: handbook report screenshots

After this report, `web/tests/e2e/handbook.spec.ts` ran again against the running app with
the live editor account and `FS_E2E_REPORT_JOB=job_01M9G2Q3VYZCFSASDZR31S7STW`. It refreshed
`report-verdict`, `report-statement`, `report-narrative`, `report-evidence` and
`editorial-overview`; `sign-in`, `check-form` and `api-key-create` came out unchanged.
`make site-check` passed again (0 errors, 0 warnings; 259 links in 11 pages and 293 links in
13 pages). The note in §4 that the report captures were not regenerated and the matching
limitation in §6 are therefore superseded.

## 10. Follow-up — 2026-12-12: handbook site theme

The Starlight handbook now follows the application design instead of Starlight's default
palette and type. `site/src/styles/custom.css` maps Starlight's colour and type variables
onto the app's OKLCH tokens, Noto Sans, Noto Serif Display and DejaVu Serif, and styles the
header, sidebar, content, code blocks, screenshots and pagination. The header uses the same
logo mark and wordmark as the app. There is one light theme: `ThemeProvider.astro` sets it
before paint and an empty `ThemeSelect.astro` override removes the switch from the header
and mobile menu.

The fonts and logo are still maintained once under `web/static/`.
`site/scripts/sync-app-assets.mjs` copies them into gitignored build paths before every dev
run, check and build; the Caddy handbook stage copies `web/static/` into the build context
for the same reason. `CHANGELOG.md` and `handbook/README.md` describe the arrangement.

Verification:

| Check | Result |
| --- | --- |
| `make site-check` | 0 errors, 0 warnings, 0 hints; 270 links in 11 pages and 305 links in 13 pages resolve |
| Playwright measurements at 375/768/1440 px | light theme, logo 34/42 px, wordmark 22/24 px, header 68/72 px, no horizontal overflow |
| Mobile navigation | opens with the 44×44 menu target; no theme control remains |
| Stored `starlight-theme=dark` and `prefers-color-scheme: dark` | still renders the light theme |
| axe at 375 and 1440 px | 0 violations, 0 serious/critical |
