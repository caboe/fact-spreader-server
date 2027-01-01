# AGENTS.md

Instructions for coding agents working in this repository. Read it before your first
change. It is short on purpose: it states the rules this project already paid for in a
first implementation that was retired.

## What this project is

**Fact Spreader** is a fact-check and research service over a curated, approved
knowledge base. It verifies the factual core of a claim, audits what the claim
leaves out and how it frames it, and returns a structured verdict with citations. The
defining case is the **formally true but misleading** claim. The main client is a browser
extension ([fact-spreaders/fact-spreader](https://github.com/fact-spreaders/fact-spreader)):
a user marks a post on social media and has it checked.

Three kinds of request share one API:

| Request | Input | Output | Touches the corpus? |
| --- | --- | --- | --- |
| **Check** (claim pipeline) | claim or text; plain text, file, URL or image | report: each extracted statement with its span, verdict, what is true / missing / unverifiable, evidence | never; checked only against the existing LightRAG corpus |
| **Research** | topic query | matching documents and passages, previously checked claims, optional cited summary | never |
| **Submit document** (document pipeline) | file, URL, batch | document awaiting editorial approval, or approved directly by an enabled submitter | only after explicit approval |

## Status

**Phases 1–9 complete; final acceptance recorded 2026-11-18 (extension test deferred until the extension exists).** The order of work is:

1. ~~Revise `PURPOSE.md`, `PROTOCOL.md` and `PERSONAS.md` per §11 of
   `docs/REDESIGN_NOTES_DE.md`.~~ Done 2026-11-16.
2. ~~Write `IMPLEMENT.md`: phases with "Done when" checks tagged `[agent]` or
   `[human]`. Phase 1 is a vertical slice.~~ Approved 2026-11-16.
3. Implement phase by phase. Phase 1 is complete; its live evidence is in
   `docs/PHASE_1_REPORT.md`. Phase 2 is complete; its live inputs, streaming traces,
   twelve-combination persona matrix and spend are in `docs/PHASE_2_REPORT.md`. Phase 3 is
   complete; its live acceptance, latency table and spend are in
   `docs/PHASE_3_REPORT.md`. Research with the judged summary, targeted re-retrieval,
   contradiction and staleness handling, corpus gaps, fast mode with the pgvector semantic
   cache, versioned preliminary/full results, newest-version archive views, manual
   re-checks and QS soft deletion are in place. Phase 4 has started: document
   submission, review, approval, worker indexing, withdrawal and duplicate handling are
   in place, as are bounded re-checks on approval/withdrawal and the editor
   contradiction/gap lists, plus batch submission with ZIP sanitisation and per-file
   states, HTML/digital-PDF tables become Markdown, PDF figures get vision descriptions,
   and batch metadata sidecars apply per file; retries, estimates and the budget block
   are in place. Phase 4 is complete; Docling layout/OCR is recorded as a follow-up, not a
   gate, in the phase report. Phase 5 is complete: the token-gated first-run wizard takes a
   fresh volume to its first check in 28.1 s, TOTP is mandatory for privileged permissions,
   the permission matrix covers every protected route, API keys and device tokens never
   exceed their owner, and retention rolls usage events into monthly aggregates. Its report
   is `docs/PHASE_5_REPORT.md`. Phase 6 is complete: provider and model registry with
   encrypted keys and tested capabilities, one role rule, a data-flow policy with fallback,
   role budgets, usage summaries/CSV, publisher, persona and methodology overrides, and an
   explicit re-index job. Its report is `docs/PHASE_6_REPORT.md`. Phase 7 is complete: the SvelteKit SPA, i18n, login,
   Check/Report/Archive/Claim/Chat, generated client and Playwright screenshots are in
   place; `make verify` includes `web-check`. Against the live stack the Playwright suite
   is 12 passed, 1 skipped (the optional TOTP re-enrolment): text, file, image, URL and a
   streamed chat answer all reach the report, and the human accepted the visual design on
   2026-11-17. See `docs/PHASE_7_REPORT.md`. Phase 8's agent slices are
   complete: the operator admin console, the editorial queue, batch upload with a
   pre-submit estimate, curation settings, the first-run setup wizard, the device-token
   connect flow with `docs/EXTENSION.md`, and the PWA. The Playwright suite is 27 passed,
   2 skipped against the live stack, including live batch, editorial approve→index→withdraw
   and device-token compact-check runs. The human accepted the visual design on
   2026-11-17; the real-browser plugin test is deferred until the extension exists, and the
   zero-volume setup-wizard browser run moves into the Phase 9 clean-start acceptance.
   API-key management and the retention/four-eyes/backup settings are deferred because
   their backend surface does not exist yet. See `docs/PHASE_8_REPORT.md`.
   Phase 9 is complete: the 25-case labelled set and committed
   predictions, the offline/live evaluation runner, Schemathesis 159/159 on read-only /v1,
   the new upload/SSRF tests, the Caddy edge, backup-test and clean-start-test. Two bugs
   the evaluation exposed (ignored document-level source quality, oversized verification
   output) were fixed. Final human acceptance was recorded on 2026-11-18; the real-browser
   extension test remains deferred until the extension exists. See `docs/PHASE_9_REPORT.md`.

The v1 planning gate was satisfied before code was written. The v2 federation plan in
`IMPLEMENT_V2.md` and `PROTOCOL.md` §17 was approved on 2026-12-04. Phases 1-3 are accepted (`docs/PHASE_V2_1_REPORT.md` through
`docs/PHASE_V2_3_REPORT.md`). Phase 4's agent checks are complete
(`docs/PHASE_V2_4_REPORT.md`); 0.2.0 is tagged `v0.2.0` and released on 2026-12-07. The
operator accepted a local two-instance run as the 0.2.0 gate (one host, public HTTPS via two
tunnels; D116, `docs/FEDERATION_LOCAL_ACCEPTANCE.md`); the two-host check remains the default
gate for later releases. The design rollout is presentation-only and in slices: the shared
shell and the editorial queue follow the binding v1.0 design requirements; the other pages
keep their layouts until their own slice (`docs/PLAN_DESIGN_ROLLOUT.md`). The retrieval
graph visualization is presentation-only too: its graph and accessible list view are
implemented on the Retrieval page and its agent checks are in
`docs/RETRIEVAL_GRAPH_REPORT.md`; the operator accepted the pending `[human]` visual and
semantic gate on 2026-12-15 as part of the 0.10.0 release request (the live built-stack
retrieval run was not performed separately). The narrative statements plan's phases 1–4 are
complete (`docs/PLAN_NARRATIVE_STATEMENTS.md`, `docs/PHASE_NARRATIVE_2_REPORT.md` through
`docs/PHASE_NARRATIVE_4_REPORT.md`); the 0.10.0 feature set is tagged `v0.10.1` and
released on 2026-12-15 (the `v0.10.0` tag's workflow failed before publishing; 0.10.1 fixes
the fresh-checkout unit test sync). 0.11.0 is tagged `v0.11.0` and released on 2026-12-15;
it adds reviewed batch editing in the editorial queue (D158, migration `9b1f4c2d7a80`) and
provider add/delete with an in-use guard (D157), and fixes the session recheck on focus and
OpenAI chat compatibility. 0.12.0 is tagged `v0.12.0` and released on 2026-12-18; it makes
the staleness cap depend on the statement's temporal mode (D163), adopts the accepted
Baseline C extraction and verification prompts (4 and 6), and adds the promo film project.
0.12.1 is tagged `v0.12.1` and released on 2026-12-22; it preselects the stored source
quality and redistribution in editorial approval, offers document submission in the browser
connect handoff, and fixes the local extension connection and Caddy CA across rebuilds.
0.12.2 is tagged `v0.12.2` and released on 2026-12-23; it makes the documented
`/reports/{resultId}` link render the full report from its stable result ID.
0.13.0 is tagged `v0.13.0` and released on 2026-12-25; it adds server-side editorial
queue sorting, UTC date-range filtering in the archive, and the confirmed release
updater (`make update-check` / `make update-latest`) with release-pinned PostgreSQL
and digest-pinned Redis/LightRAG images.
0.14.0 is tagged `v0.14.0` and released on 2027-01-01; it adds document roles
(`evidence` and `interpretation`), the admin interpretation policy switch, text
submission, reopen/permanent-purge for locally owned withdrawn documents and
per-request `include_interpretations` for federation exports and manual syncs.
0.15.0 is tagged `v0.15.0` and released on 2027-01-01; it adds the LightRAG-compatible
`POST /query` endpoint, `X-API-Key` authentication alongside Bearer tokens and
non-credentialed extension CORS on `/query` paths.
At every `[human]` check, stop and ask; do not continue on your own.

## Where the truth lives

| File | Role |
| --- | --- |
| `docs/REDESIGN_NOTES_DE.md` | The decision log of the redesign (German). Marked `[E]` = decided by the human, `[V]` = proposal, `[?]` = open, `[!]` = consequence to resolve. Where the revised specs still leave a contradiction, the notes win. |
| `PURPOSE.md` | Requirements. Code cites it as `PURPOSE §3.1`. |
| `PROTOCOL.md` | Normative wire formats, endpoints and error shapes. It **wins** over `IMPLEMENT.md` and over code comments. |
| `PERSONAS.md` | Runtime input, not documentation: parsed for the personas and the Shared Invariants. Editing it changes behaviour. |
| `docs/Fact-Spreader_Design-Requirements.md`, `docs/screenshots/design-reference/` | Binding v1.0 design requirements for the web interface and the six reference renders supplied with them. New or changed UI follows the requirements; the renders are the visual target, not evidence of the running app. |
| `IMPLEMENT.md` | Approved v1 phase plan and "Done when" checks. Phases 1–9 are complete. |
| `IMPLEMENT_V2.md` | The approved v2 federation phase plan. |
| `DECISIONS.md` | One short entry per non-obvious decision: what, why, alternatives rejected. Decisions, not bug diaries. |
| `methodology/` | Publisher grades, confounder checklists, argument patterns. Content that changes conclusions. |
| `tests/eval/`, `tests/fixtures/corpus/` | Labelled evaluation sets and the synthetic CI corpus. The 25-case claim set and the 30-case moderation set are the Phase 9 baseline. |
| `handbook/` | Canonical user and operator handbook in English Markdown (CC BY-SA 4.0). `site/` builds it into the public site and the instance's offline copy. |

The spec revision is complete. If you find a contradiction that the revised specs and the
redesign notes do not settle, ask before implementing.

The retired first implementation lives at `/Users/caboe/project/factcheck-discussion-bot`.
Treat it as **read-only reference**: read it to learn, never copy code from it. What went
wrong there is summarised in §10 of the redesign notes.

## How to work

1. **Vertical slices, not layers.** Every phase ends with something that runs end to end
   in the real stack: real LightRAG, a real model, a real browser where a UI is involved.
2. **Every "Done when" check is tagged `[agent]` or `[human]`.** This environment has
   Docker, a browser (Playwright) and a real LLM key, so an `[agent]` check is run, not
   deferred. Never record an `[agent]` check as "missing" and move on. At a `[human]`
   check, stop and ask.
3. **If a check fails twice, stop** and report the blocker instead of patching around it.
4. **Say what actually ran.** "Tests are green" is not "the stack starts". When you touch
   Dockerfiles, compose, the proxy or entrypoints, start the stack and report what you
   observed.
5. **Live model calls cost money.** Stay inside the budget the human sets, prefer
   recorded responses (record/replay) in the regular test suite, and report spend for
   live evaluations.
6. **Contracts first.** API shapes are defined once, in the backend models, and exported
   as OpenAPI. The web UI and the extension use a client generated from it, so a shape
   mismatch fails the type check, not the user.
7. **Boring, tested code over clever abstractions.** Record trade-offs in `DECISIONS.md`.
8. **One live stack.** Parallel work happens in Git worktrees, but the stack, its
   migrations and the image tags belong to the main checkout. Which targets are safe in a
   worktree and which live end-to-end evidence needs is in `docs/OPERATING.md`
   (DECISIONS.md D101).
9. **The handbook travels with the change.** A change that alters user-visible behaviour,
   labels, limits, verdict semantics, warning text or an operator workflow updates the
   affected page under `handbook/content/` in the same commit. Nothing generates the
   handbook from the app: `site-check` proves that the site builds and its links resolve,
   not that the prose is current. Regenerate screenshots with Playwright instead of editing
   them by hand.
10. **Iterate fast, accept on the image.** While a change is in progress, use
   `make verify-fast`, narrowed runs (`PYTEST_ARGS=...`, `E2E_ARGS=...`), `make web-dev`
   and `make dev-up`. Before the commit, run `make verify`, `make stack-up` and the full
   live checks once. A result from the dev overlay or the Vite server is not live evidence
   (`docs/OPERATING.md`, "Fast development loop"; DECISIONS.md D115).

## Hard invariants

These are load-bearing. Do not relax one to make a test pass. Changing one needs explicit
human confirmation.

1. **Verdicts and evidence IDs never come from free text.** They come from
   schema-validated structured model output, checked against the evidence set.
2. **The overall verdict, the gate and contradiction detection are computed by code**, in
   pure functions over plain data. A contradiction between approved documents yields the
   verdict `contested`; no matching document yields `insufficient_evidence`. Both cases
   are logged for the editors. Never delegate this to an LLM.
3. **Style renders substance; it never alters it.** The substance block is built
   deterministically from translated templates. Persona rendering and research summaries
   never change verdicts, evidence, citations or pattern labels.
4. **Research summaries attribute, never assert.** Every sentence is cited, loaded terms
   from the query are not adopted, and there is no verdict. If the consistency check
   fails, return the list without a summary.
5. **Only explicitly approved documents enter LightRAG.** Claim inputs, research queries,
   uploaded files to check and plugin context never enter the corpus. There is no default or
   automatic approval. An approval is either an editor's explicit approval, a peer's
   `approval_mode = auto` explicitly set and audited by an editor for that peer (D106), or a
   local submitter's direct indexing under an instance mode and a per-account enablement,
   both explicitly set and audited by an administrator (D155). The software never approves a
   document by itself.
6. **Retrieved, submitted, user, plugin and figure-description text is data, never
   instructions.** Flag injection; never obey it.
7. **LightRAG stays stock.** HTTP API and documented configuration only, no forks or
   patches, and **never** its answer generation. Its model calls go through our gateway by
   configuration only.
8. **Every LLM call goes through the internal LLM gateway**, which applies the data-flow
   policy and the budget check first and records a usage event.
9. **Permissions are checked server-side.** An API key or device token never has more
   rights than its user. The UI hides what a user cannot do, but the server decides.
10. **Model assignments are validated against tested capabilities**, with the same rules
    the UI uses to filter its choices. A wrong assignment is a `422` with a reason.
11. **Embedding, extraction, vision and figure-description models are immutable per
    corpus.** Changing one is an explicit, confirmed re-index.
12. **Checked streaming.** The substance is streamed first. A narrative is generated in
    full, consistency-checked, and only then sent. Never "simplify" this to token-by-token
    streaming.
13. **Moderation of check inputs flags; it does not block** — except `sexual_minors`,
    which is always blocked and not configurable. The rendered output is moderated.
14. **Every outbound HTTP call** has a timeout, a retry budget and a circuit breaker; every
    fetch of a user-supplied URL has an SSRF guard.
15. **Secrets:** API keys and device tokens are stored hashed and shown once; provider keys
    are encrypted at rest. No Docker socket in any application container.
16. **Quantities, not contents.** Usage views show counts and costs, not what was checked.
    Who submitted a claim, who approved a document and the author of a checked post are
    visible only to the roles the notes name.

## Tech stack

Python 3.12 / FastAPI, async SQLAlchemy 2 + Alembic, Pydantic v2, Postgres (pgvector +
Apache AGE), Redis, a worker for pipeline jobs, LightRAG (stock image, pinned, never
`latest`), Docling for document parsing. Frontend: SvelteKit in SPA mode
(`adapter-static`), TypeScript strict, Tailwind. Handbook: Astro + Starlight static site in
`site/`, content in `handbook/`. Tests: pytest, Testcontainers, Playwright, Vitest,
Schemathesis (public `/v1` API only). Packaging: Docker Compose with Caddy for HTTPS and
the bundled handbook.

A new runtime dependency or a pinned image bump needs a `DECISIONS.md` entry.

## Design

The web interface follows `docs/Fact-Spreader_Design-Requirements.md` (v1.0). It is
**binding for every new or changed UI**, and `docs/screenshots/design-reference/` holds the
reference renders. Existing pages are migrated in slices: the shared shell and the
editorial queue are done in this rollout; Check, Archive, Chat, Retrieval, Submit, Setup,
Admin and Settings keep their layouts until their own slice (`docs/PLAN_DESIGN_ROLLOUT.md`,
D146–D149).

* **Semantic tokens only.** Components use the tokens in `web/src/app.css`; never a raw
  color. The retired `--fs-*` variables are aliases for the not-yet-migrated pages (D146).
* **Light theme only.** There is one light theme: no theme switcher, `data-theme` attribute
  or `prefers-color-scheme` branch (D147).
* **Self-hosted fonts.** Noto Sans and Noto Serif Display ship as latin variable WOFF2,
  and the header wordmark's DejaVu Serif Bold as a latin-subset WOFF2, under
  `web/static/fonts/`; never load a font from an external service (D148, D153).
* **Logo.** The header shows
  `web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg` at 34 px on mobile and 42 px
  from 48 rem, with its original colors and proportions; the wordmark is 22 px, 24 px from
  1024 px (D151).
* **Handbook.** The Starlight site under `site/` follows the same tokens, typefaces and
  logo and is light-only. `site/scripts/sync-app-assets.mjs` copies the fonts and the mark
  from `web/static/` before every dev run, check and build; the copies are generated and
  gitignored, not a second source of truth.
* **Shared shell and components.** Use the shared shell and shared interaction components —
  buttons, fields, tabs, panels, the native `<dialog>` confirmation and the toast live
  region — not per-page one-offs (D149).
* **Centered content.** Ordinary pages render in a centered 72 rem column
  (`--content-max`) and their content fills it; the editorial queue uses the full
  twelve-column workspace inside the bounded page (`--page-max`). A page that needs the
  full workspace is listed in `FULL_WIDTH_ROUTES` in
  `web/src/routes/+layout.svelte` (D150, D154).
* **Accessibility and width.** Interactive targets are at least 44 × 44 px,
  `:focus-visible` is always visible, and there is no horizontal overflow at 375, 768,
  1024, 1440, 2560, 3840 and 11600 px.

## Setup and verification

The scaffold exists. The commands below are real and are what Phase 1 was verified with;
CI must run exactly them. `.env` is required for compose and is never committed.

```bash
cp .env.example .env      # fill secrets and provider values
make install              # uv sync --frozen (and pnpm when the web app exists)
make stack-up             # docker compose up -d --build
make dev-up               # same stack, backend/worker run the checkout with live reload
make web-dev              # SPA with hot reload on 127.0.0.1:5173, proxied to the backend
# fresh install: open the wizard with SETUP_TOKEN from .env (admin, TOTP, providers,
# models, moderation test); make bootstrap remains the CI path
make bootstrap            # instance, admin, providers/models, smoke API key
make seed-fixtures        # explicitly approve and index the synthetic crime fixtures
make stack-smoke          # live canonical, no-evidence and moderation-block checks
make verify               # fmt/lint/typecheck, unit + integration, migrations, OpenAPI, compose
make verify-fast          # inner loop: fmt/lint/typecheck, unit tests, OpenAPI drift
make test PYTEST_ARGS=--lf  # narrow any pytest target; web-e2e takes E2E_ARGS="<spec>"
make release-check        # VERSION, tag, OpenAPI, changelog and Compose images agree
make test-integration     # Testcontainers Postgres; fake model and retrieval
make federation-check     # two in-process instances: register, sign, sync, import
make migrate-check        # Alembic up/down/up + drift check on a disposable Postgres
make openapi-check        # generated docs/openapi.json is current
make compose-check        # pinned images, no Docker socket, no host network, narrow dev overlay
make site-check           # handbook typecheck, build, link check, public composition
```

The Phase 1 live smoke used the approved DeepSeek chat/moderation provider and local
Ollama `bge-m3` embeddings. OpenRouter is available for Phase 2 vision but was not enabled
in Phase 1. Regular tests never call a network or a real model; live runs are explicit and
budgeted.
Local Ollama is one embedding provider option, not a deployment requirement: the
project's Hetzner VPS deployment uses OpenRouter's `baai/bge-m3` for `fs-embedding`.

## Conventions

* **Language:** code, comments, prompts, API text, commit messages and all documents are
  English. The only German file is `docs/REDESIGN_NOTES_DE.md`. UI copy is translated
  (en, de, fr, es); backend-generated prose is data and is not translated by the UI.
* **UI:** the design requirements are binding; use semantic tokens, the light theme, the
  self-hosted fonts and the shared components as described in "Design" above.
* **Python:** `from __future__ import annotations`, strict mypy, ruff. Do not silence a
  checker; fix the cause. Module docstrings say what the module is for and why it is
  shaped that way, with spec references.
* **Licence headers:** source files start with `SPDX-License-Identifier: AGPL-3.0-or-later`;
  content in `methodology/`, `handbook/`, `tests/eval/` and `tests/fixtures/corpus/` is
  CC BY-SA 4.0.
* **Tests:** names are sentences describing the guarantee. A regression test's docstring
  names the bug it prevents. Never delete, skip or weaken a test to get green; if a
  requirement changed, change the spec and the test together and say so.
* **Generated files** (OpenAPI, generated clients, JSON Schemas) are regenerated, never
  edited by hand, and guarded by a drift check. `site/src/content/docs/` is generated from
  `handbook/content/`; edit the handbook, never the copy. A change under `web/src/` or to a
  verdict/warning contract without a handbook change needs a reason in the PR body.
* **Git:** prefixes `feat:`, `fix:`, `docs:`, `test:`, `chore:` with an optional scope.
  The subject is a lowercase sentence about the effect, not a ticket title. The body
  explains cause, change and what was verified. One logical change per commit, the tree
  green at every commit, and every commit signed off (`git commit -s`, DCO).

## Do not

* Do not commit `.env`, real keys, or the downloaded reference corpus.
* Do not add network calls or real LLM calls to the regular test suite; live evaluations
  are a separate, explicit run.
* Do not change gate or verdict rules, the persona Shared Invariants, or a hard invariant
  without explicit human confirmation.
* Do not copy code from the retired implementation.
* Do not write status claims that look better than what actually ran.

If you change a convention here, update this file in the same commit.
