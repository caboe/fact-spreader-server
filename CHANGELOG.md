# Changelog

## [0.15.0] - 2027-01-01

This minor release adds a **LightRAG-compatible query endpoint** (`POST /query`, plus
`/query/` and `/v1/query[/]`) so browser extensions and RAG clients configured for stock
LightRAG can query Fact Spreader directly and receive `{"response": "…"}`. It also
accepts `X-API-Key` alongside `Authorization: Bearer` for API keys.

The response is assembled deterministically from cited retrieved passages and **never**
uses LightRAG answer generation (invariant 7). Queries of 1–50,000 characters are accepted,
extra LightRAG `QueryRequest` fields are ignored, modes are `mix`, `local`, `global`,
`hybrid` and `naive`, and the response string is capped at 20,000 characters. The endpoint
requires the `search:use` permission (`401` anonymous, `403 permission_denied` without it).
Device tokens created through `/connect` include `search:use` when the owner holds it.

Compatibility and security scope:

- The `/v1` and HTTP changes are **additive**: new `/query` routes and an additional auth
  header. Bearer-token, session-cookie, CSRF and session-CORS rules are unchanged.
- `Access-Control-Allow-Origin: *` (non-credentialed, without cookies) applies **only** to
  `/query` paths so browser extensions can call it with an API key without per-origin
  allowlist changes. `/api`, `/v1` and session routes keep their strict origin list.
- **No database migration** and **no corpus model, publisher-list or methodology-list
  change**, so **no re-index is needed**.

### Operator step after upgrading (Caddyfile)

Production installations mount `/etc/fact-spreader/Caddyfile`, a copy outside the git
checkout. A tag checkout or `make update-latest` does **not** update that copy (the
updater only prints a warning). Without this step, `POST /query` on your public domain still hits
the SPA fallback and answers HTML with status `200`.

Add the following block to `/etc/fact-spreader/Caddyfile` inside your site block, directly
before `handle /api/*` (matching `deploy/caddy/Caddyfile` in 0.15.0), before or right after
updating:

```caddy
@rag_query path /query /query/
handle @rag_query {
	request_body {
		max_size 2MB
	}
	reverse_proxy backend:8000 {
		flush_interval -1
	}
	header Cache-Control "no-store"
}
```

After editing, restart or recreate the edge container
(`docker compose up -d --no-build --force-recreate caddy`) or run `caddy reload`. Point the
LightRAG-compatible extension at `https://<your-domain>/query` with the API key in
`X-API-Key`. `/query/` and `/v1/query` are served as well.

## [0.14.0] - 2027-01-01

This minor release adds an **evidence** / **interpretation** role on documents and an
instance-wide **interpretation policy** switch: by default interpretation documents are
context only and never carry a verdict, a gate, a contradiction or a missing-context
requirement. It also adds plain-text submission, reopen and permanent-purge flows for
withdrawn documents (locally owned only for purge), and per-request `include_interpretations`
filtering for federation exports and manual syncs. The `/v1` changes are additive new
fields with safe defaults, new endpoints and optional query parameters.

There is **one database migration** (`b3e7f1c9d2a4`), applied automatically by the
backend entrypoint on start. It adds the `document_role` and `interpretation_policy`
columns with defaults and removes the foreign key from `document_changes` to `documents`
so export tombstones survive a permanent purge. There is **no corpus model, publisher-list
or methodology-list change**, so **no re-index is needed**. Semantic-cache entries are
scoped by interpretation policy, so a cached result from before an upgrade cannot leak
across a policy switch.

**Upgrading from 0.13.0:** you can use `make update-check` and the interactive
`make update-latest` (or the manual `git checkout` / `docker compose pull` / `up -d
--no-build` path in the handbook). No manual database steps or Caddyfile changes are
required.



Documents gain a role, **evidence** or **interpretation**. The role is set at submission
(the submit page has a plain-text field again), confirmed or changed by an editor and
shown wherever evidence is labelled. An admin switch chooses whether interpretations are
context only (the default) or can count as evidence without the source-grade floor.
Federation exports exclude interpretations unless the request sets
`include_interpretations=true`. A withdrawn document can now be returned to review or
permanently deleted.

### Added

- `document_role` on documents, submission metadata, provenance, research/raw
  summaries, federation bundles and federation change rows. Existing rows default to
  `evidence`.
- The instance `interpretation_policy`: `context_only` by default, `evidence` after an
  audited admin switch. It is captured in `pipeline.interpretation_policy` and
  `gate.interpretation_policy`, included in the config hash and in the semantic-cache
  key, and the renderer marks interpretation sources and tells the chat answer not to
  present context-only interpretations as established fact.
- A plain-text document submission field on the **Submit documents** page (the JSON
  `POST /v1/documents` text input existed before).
- Per-request `include_interpretations` on the federation manifest, change feed and
  document bundle; it defaults to false.
- `POST /v1/documents/{id}/reopen` returns a withdrawn document to the review queue;
  `POST /v1/documents/{id}/purge` permanently deletes a locally owned withdrawn document
  and its stored content while keeping audit rows, stored report citations and export
  tombstones. Imported documents cannot be purged; they stay withdrawn.
- Optional `include_interpretations` query parameter on
  `POST /api/federation/peers/{id}/sync` for one manual sync run (never stored on the peer).
- Optional audit note field for the interpretation policy switch on Admin → Settings.

### Fixed

- Purging a document while its index job waited on LightRAG removes the inserted source
  and fails the job with `document_purged` instead of leaving chunks in the corpus.
- Federation syncs with `include_interpretations` fetch interpretation bundles and
  restore peer-withdrawn copies on role changes, including `interpretation` back to
  `evidence` on default peers.
- CSV sidecar `document_role` values are case-normalised; invalid sidecar rows add a
  `metadata_sidecar_invalid` file warning and prevent direct indexing of that file.
- Report evidence from withdrawn or purged documents is badged **Withdrawn** in the UI.
- Migration `b3e7f1c9d2a4` downgrades cleanly after a purge; failed reopen/purge/role
  actions refresh the editorial detail; Enter in the text-title field submits the text.

### Upgrade notes

- New migration `b3e7f1c9d2a4`. It also drops the document-change foreign key so
  tombstones survive a permanent purge.
- The default interpretation policy is context only; enabling the switch changes only
  new checks. Re-indexing is not required.

## [0.13.0] - 2026-12-25

This minor release adds server-side sorting to the editorial review queue, inclusive
UTC calendar-day filtering to the archive search, and a guided release updater for
Linux x86-64 servers. The public `/v1` changes are additive query parameters on existing
endpoints (`sort` and `direction` on the review queue; `from` and `to` on the claim
archive, returning `422 invalid_date_range` when `from` is after `to`). There is **no
database migration** and **no corpus model, publisher-list or methodology-list change**
(no re-index is needed). Two operator-facing changes need attention before upgrading:
the first upgrade **to** 0.13.0 from an older release is still manual, and the Redis,
LightRAG and PostgreSQL image references change as described below.

### Added

- The editorial queue can be sorted server-side by submission date, publication date,
  source quality, title, publisher or language, in either direction. The list shows the
  relevant dates and keeps its default oldest-first order when no sort is selected.
- The archive search has optional From and To dates. Both bounds are inclusive UTC calendar
  days, work independently, and can narrow a text search or the unfiltered archive.
- Operators can use `make update-check` for a read-only readiness check and
  `make update-latest` for a confirmed release update: it drains traffic and workers,
  verifies a backup, switches the checkout and images, and checks the served version.
- PostgreSQL images are now tied to the application release, and the Redis and LightRAG
  images are digest-pinned so pulling an update cannot silently change them.

### Upgrade notes (operator steps)

- **Upgrading from 0.12.2 or older:** this release is the first to ship `scripts/update-latest.sh`
  and the `make update-check` / `make update-latest` targets. A checkout at `v0.12.2` does
  not have them yet, so run the first update manually from a clean checkout (back up first
  with `make backup` and copy the dump off the host):

  ```bash
  cd /opt/fact-spreader
  make backup
  git fetch --tags origin
  git checkout v0.13.0
  # set APP_VERSION=0.13.0 in .env
  docker compose pull
  docker compose up -d --no-build
  curl -k https://localhost:8443/healthz   # must report version 0.13.0
  ```

  Once on 0.13.0, subsequent stable releases can use `make update-check` and the
  interactive `make update-latest` (Linux x86-64, local Docker daemon, clean checkout,
  `APP_VERSION` in `.env` matching the current tag; the updater requires exact release
  images and digest-pinned Redis/LightRAG, so custom image overrides must be removed or
  updated manually first). Read `handbook/content/operating/install-linux.md` ("Update a
  release") for the preconditions and the no-automatic-database-restore rule.
- **Image references change on this upgrade:** Compose now pulls
  `postgres-age-pgvector:16-0.13.0` instead of `:16`, and pins `redis:7.4-alpine` and
  `ghcr.io/hkuds/lightrag:v1.5.8` by digest. Redis and LightRAG keep their software versions
  (`7.4-alpine` and `v1.5.8`), but their containers are recreated once so they run the
  pinned digests; PostgreSQL switches to the release-tagged build of the same PostgreSQL
  image definition. Expect a brief container restart during `up -d --no-build` (or the
  updater's maintenance window).

## [0.12.2] - 2026-12-23

This patch renders the documented report link. A URL with a result ID
(`/reports/{resultId}`, as emitted in `compact.report_url`) now opens the full report by
fetching `/v1/claims/{result_id}`; before, it reached a client-side 404. The check page's
`/report/{jobId}` route is unchanged. No API schema change or database migration; no
corpus model, publisher-list or methodology-list change.

### Fixed

- `/reports/{resultId}` renders the full report from the stable result ID, so the
  documented `compact.report_url` link opens the report instead of a client 404.

## [0.12.1] - 2026-12-22

This patch makes the editorial approval form start from the document's stored source
quality and redistribution, offers `documents:submit` on the browser connect page, and
keeps the local extension connection valid across rebuilds. The service worker now uses a
build-versioned cache, Caddy returns 404 for missing chunks, and the default Compose stack
persists Caddy's local CA. No API schema change or database migration; no corpus model,
publisher-list or methodology-list change.

### Fixed

- The editorial approval form preselects the document's stored source quality (the
  submitter's override, otherwise the publisher-resolved grade) and redistribution,
  including after a detail load, a reparse and a bulk refresh. Batch approval starts from
  shared values when all selected documents agree; a mixed grade stays empty. The licence
  confirmation remains an explicit editor step and the API still requires `source_quality`.
- The connect page offers **Allow document submissions (documents:submit)** when the
  signed-in account holds that permission. A new device token gets only the selected
  permissions from the user's own set, and the token hint names what it received; existing
  tokens are not widened.
- The PWA service worker uses a build-versioned cache, network-first asset fetches and
  clears old caches on activation. Caddy marks `/_app/immutable/*` immutable, returns 404
  for a missing `/_app/*` chunk instead of the SPA fallback, revalidates the shell and
  worker, and answers errors with no-store.
- The default Compose stack mounts the `caddy-data` and `caddy-config` named volumes on the
  edge service, so Caddy's local CA and state survive container replacement.

## [0.12.0] - 2026-12-18

This release raises claim-check accuracy on the labelled evaluation set and makes the
staleness rule respect what a statement claims about time. After two measured prompt
iterations, Baseline C (three runs, same 25-case fixture set) reaches mean accuracy 0.907,
macro-F1 0.886, true-but-misleading recall 0.944 and precision 0.952, with `true` and
`partially_false` at 1.000/1.000 and a gate-downgrade rate of 0.000. Extraction prompt 4
separates explicit conclusions from observations, lets one evidence source support and
refute different parts of a statement, and grounds missing context in cited evidence.
Verification prompt 6 adds the temporal rule: `Scope.temporal_mode` (`current` default,
`past`, `timeless`) exempts time-invariant and past claims from `stale_evidence`, while
current claims keep the topic's staleness window. URL submission now follows DOI redirect
chains and explains browser-upload fallback when a site cannot be fetched. No database
migration, corpus model, publisher-list or methodology-list change: no non-reversible
upgrade step.

### Added

- `Scope.temporal_mode` in statement scopes (`current`, `past`, `timeless`, default
  `current`), set by extraction prompt 4 and explained to verification prompt 6. The gate
  applies the staleness cap only to current statements, or when an explicit time scope
  reaches today/future (a past/timeless label cannot override that); `past` and `timeless`
  statements are not capped for age while all other gate rules still apply. Existing stored
  results and clients without the field read as `current`; no backfill.
- A multi-run evaluation path (`--live`, `--fresh`, Baseline C committed as
  `tests/eval/predictions.baseline-2026-12-17-run{1,2,3}.jsonl`, default `make
  eval-recorded`), two more fixture documents (raw suspect counts and the national crime
  trend; the fixture corpus is now 25 documents) and the evaluation plan/report documents.
- The Remotion promo film project under `promo/` with Cut A v3 and Cut B v2, narration
  clips, scripts and the production notes.

### Changed

- Extraction prompt 4 keeps explicit conclusions as separate checkworthy
  `implied_conclusion` statements, extracts instruction-like text as data and never lets a
  trailing fragment become rhetoric; verification prompt 5/6 requires every
  `what_is_missing` item to cite evidence, treats association-vs-causation overreach as
  `true_but_misleading`, keeps alternative explanations as context rather than refutation,
  and reserves `false` for sources that explicitly deny the assertion.
- One evidence id may carry one `supports` and one `refutes` link (dual-stance); the gate
  computes `partially_false` from a false part plus a supported part without changing the
  gate rule. The claim-001 and claim-030 fixtures, baseline B as the previous comparison
  base and Baseline C as the current baseline are recorded in `docs/EVALUATION.md`.
- Verification prompt 6 and the handbook (report reading and verdict pages) state that the
  recency cap is for current claims; established, time-invariant knowledge is not stale
  merely because its source is old.
- The submission page and batch page show the stored explanation for URL fetch failures
  instead of only an error code.

### Fixed

- DOI links that redirect through several hosts (up to eight redirects) are followed to the
  article; an HTTP 200 cookie-absent interstitial is rejected as a fetch error instead of
  being stored as a document. Blocked (403) and redirect-limit failures now tell the
  submitter to download the document in a browser and upload the file.
- Two concurrent claim checks that retrieve the same chunk no longer race on passage
  persistence and turn one job into an internal error; passage creation uses a short
  transaction with conflict handling, so both callers read the same row.

## [0.11.0] - 2026-12-15

The editorial queue's bulk controls become a reviewed batch-editing workspace: an editor
chooses the loaded page or all matching documents, sees a frozen server-side preview with
eligible and skipped counts, and only then starts the action. Up to 200 eligible documents
finish in the request; larger selections continue in the worker in committed chunks of 200
with durable per-item progress, retry and pause. A reason-required redistribution action is
added. A migration adds the `document_bulk_actions` and `document_bulk_action_items`
tables; it is additive and reversible (`make migrate-check` runs up/down/up), and no
existing table, document or result is altered. No corpus model, methodology or publisher
list changes, so no non-reversible upgrade step is needed.

The admin console can add a provider with an optional connection test and delete an unused
provider behind an in-use guard. The OpenAI-compatible chat endpoint accepts the sampling
parameters standard clients send and names the valid model identifiers in its model errors.

### Added

- A reviewed bulk-action lifecycle for the editorial queue. `POST /v1/documents/bulk/previews`
  freezes either explicit `document_ids` (at most 200) or the queue `filters` without
  changing anything and reports matched, eligible and skipped counts with skip reasons;
  `POST /v1/documents/bulk/actions/{id}/start` starts the frozen set once, and the action is
  read, retried and dismissed through `/v1/documents/bulk/actions`. Every route requires
  `documents:review` and lists only the caller's actions. A second start is
  `409 already_started`, an expired preview (15 minutes) is `410 preview_expired`, and a
  preview with no eligible document is `409 no_eligible_documents`.
- Up to 200 eligible documents apply synchronously. Larger selections run as a worker job in
  committed chunks of 200; each document is re-checked under a row lock at its turn, a retry
  resumes pending items only, and losing `documents:review` or an inactive account pauses the
  action with `permission_revoked` instead of completing it. Per-document audit rows are
  written in the same transaction as their change, with at most one summary audit row for a
  filtered selection. The existing synchronous quality and delete endpoints and their 5,000
  cap remain for existing callers.
- A bulk redistribution action that requires a reason and records the previous and new
  value. It affects future exports only and does not re-index, re-check or change the corpus
  version; a local document may widen or narrow, while an imported document may only narrow
  (`imported_narrowing` skips a wider request). The licence name is not changed, and the
  redistribution field in document details is read-only so changes use the previewed action.
- The collapsible **Batch editing** panel in the editorial queue (German: **Serienverarbeitung**),
  closed by default and reopened from its header. It offers **Loaded page** and **All matches**
  scopes, the **Change source quality**, **Change redistribution** and **Delete selected**
  dialogs with a preview before confirmation (the quality dialog takes an optional note), a
  progress strip for running, paused and failed actions that survives a reload, and
  retry/dismiss. **Approve selected documents** remains page-scoped, and the same previewed
  dialog changes redistribution for a single document. Copy is translated into en, de, fr
  and es.
- The admin **Providers and models** page can add a provider (name, base URL, optional API
  key, local flag and optional connection test) and delete an unused provider after
  confirmation. `DELETE /v1/config/providers/{provider_id}` answers `409 provider_in_use`
  with the referencing models, roles or setup state instead of cascading, records a
  `provider_deleted` audit row without the key when it succeeds, and keeps historical usage.

### Changed

- The editorial queue replaces its page-selection and all-matching bulk controls with the
  batch-editing panel. Selecting **Loaded page** or **All matches** sets the scope
  explicitly; changing a filter or search, or switching tabs, clears the selection, while
  reloading the same filters keeps it. A document that starts matching after the preview is
  never added, and one that stops being eligible before its turn is skipped with a reason.
- A filtered selection in the queue is no longer capped at 5,000 eligible documents: up to
  200 finish in the request and larger selections run in background chunks. The existing
  synchronous `POST /v1/documents/quality` and `POST /v1/documents/delete` endpoints keep
  their 5,000 cap for existing callers.
- Deleting a provider asks in the shared confirmation dialog; adding and deleting report
  through the toast live region, and adding shows the connection-test model count.
- Creating a provider with a name that already exists is now refused with `409
  provider_exists` instead of overwriting the existing provider; callers that relied on that
  upsert must use `PATCH /v1/config/providers/{provider_id}`.
- `POST /v1/chat/completions` names the valid model identifiers
  (`factcheck`, `factcheck:<persona>`, `factcheck:none`) in the error for an unknown or
  missing model. It also accepts the OpenAI sampling parameters `top_p`,
  `frequency_penalty` and `presence_penalty` for client compatibility, validates them
  against their OpenAI ranges and ignores them; every other unknown or semantics-changing
  top-level field is still `400 unsupported_parameter`.
- The editorial, federation, signing-in and install-linux handbook pages document the batch
  workflow, progress and redistribution rules, the session recheck on return, and the day-two
  add/delete-provider steps.

### Fixed

- The web application rechecks the session when a page regains focus, becomes visible again
  or is restored from the back-forward cache, instead of only after five minutes in the
  background. Concurrent checks are coalesced and a reply overtaken by a newer sign-in or
  sign-out is ignored. The sign-in overlay therefore appears when a session ended while the
  tab was out of view; pages that work without a session check only for visitors who were
  signed in on them.

## [0.10.1] - 2026-12-15

First published release of the 0.10.0 feature set. The `v0.10.0` tag's release workflow
failed in `make web-check` before building images or creating a GitHub release, so 0.10.1
carries the same changes plus the fix under **Fixed**.

Claim checks separate measurable fact statements from narrative framing statements. The
opt-in request field `include_narratives` (checkbox **Include narrative analysis**) adds a
separate **Framing / Narrative** section with a framing summary, an optional argument pattern
from `methodology/patterns.json` and missing context, but never a verdict. Narrative
statements never enter the gate or change the overall verdict; the default check remains
pure fact analysis and compact output stays fact-only. The change is additive: old stored
statements parse with `layer = "fact"` and `narrative = null` without a migration, and
federation bundles carry documents only, never statements.

The Retrieval page presents the entities and relationships of the current raw-retrieval
response as an interactive, read-only graph with an equivalent accessible list view. The
panel is presentation only: it draws the already filtered response and adds no endpoint,
request field, API schema, backend change, permission change or model call. The renderer is
Cytoscape.js 3.35.1, bundled locally as an exact dependency; Vitest 5.1.2 is added as a
development dependency for the adapter unit suite.

The editorial queue can filter documents by warning type. `GET /v1/review/queue` accepts a
`warning_code` parameter that matches documents whose warnings contain that code; the SPA
shows the **Warning type** dropdown only with `state=warning`, and the same predicate backs
filtered bulk actions. No migration is added in this release.

### Added

- A `Statement` layer (`fact` / `narrative`) with a structured `NarrativeAnalysis` (pattern,
  framing summary, missing context, evidence ids) and the opt-in `include_narratives` flag
  on checks and results. Narrative statements are stored without retrieval or verification
  and never carry a verdict; an unknown pattern id is dropped in code and the known pattern's
  related confounders are folded into missing context from the methodology registry.
- The check form's **Include narrative analysis** checkbox and the separate **Framing /
  Narrative** report section, with the neutral `▸` mark, pattern label and missing context;
  the citation data stays fact-only. The checker supports English, German, French and Spanish
  strings for the new labels.
- Narrative eval labels for the working-time and crime-statistics cases, with pattern hit
  rate, layer hit rate and token-subset missing-context coverage reported by the eval runner.
- The editorial queue's **Warning type** filter: `GET /v1/review/queue` accepts
  `warning_code`, matching warnings by their stable code through JSONB containment. The
  dropdown appears only with **With warnings** and clears when leaving that state; filtered
  bulk actions use the same predicate.
- A read-only graph panel on `/retrieval`: it draws only the entities and relationships from
  the current `POST /v1/retrieval` response and issues no request of its own. The **Graph**
  and **List** views contain the same records and details; the list is the keyboard-operable
  equivalent, and controls meet the 44 × 44 px target size.
- Graph controls for zoom in, zoom out, fit and reset layout, plus selection of any node or
  relationship, a detail panel and **Clear selection**. A new query replaces the previous
  graph, list and selection.
- Details for an entity (type, description, keywords, weight) and a relationship (endpoints,
  description, keywords, weight), with matching source documents by title, publisher and a
  safe `http(s)` link from the same response. Relationship endpoints without an entity
  record appear as **Endpoint only** nodes, counted and listed separately; malformed records
  are counted as **Not drawable** and remain in **Response JSON**.
- Distinct states when entities and relationships were not requested
  (`include_graph = false`) and when no graph record survived the relevance and live-document
  filters or could be drawn, with copy in en, de, fr and es.
- A handbook page, `handbook/content/raw-retrieval.md`, with a "Using Fact Spreader" sidebar
  entry and Playwright-generated captures of the graph, list and phone views.
- A Vitest unit suite for the deterministic graph adapter (`pnpm test:unit`, run by
  `web-check`), covering endpoint-only nodes, parallel relationships, malformed and
  wrong-typed records, `<SEP>` source keys, unknown document versions, long Unicode text and
  injection-like strings.

### Changed

- An archived check derives `include_narratives` from its stored statement layers, so a
  reloaded report keeps its framing section and echo without a new column or migration.
- The Retrieval page's graph-specific raw-JSON disclosure is replaced by the graph/list
  panel. **Response JSON**, the passage list, the relevance-cut summary and the filtered-out
  counts remain. The browser does not refetch records or add nodes from passages, the query
  or outside knowledge, and relevance and live-document filtering stay server-side.
- Dependencies: `cytoscape` 3.35.1 (runtime, exact version) and `vitest` (`^5.1.2`, locked
  at 5.1.2; development) (D156). No live model calls are added: the graph is drawn in the
  browser from the existing retrieval response, and drawing, selecting and switching views
  make no request.

### Fixed

- `pnpm test:unit` runs `svelte-kit sync` before Vitest, so the unit suite works on a fresh
  checkout without a pre-generated `.svelte-kit/tsconfig.json`. Both the `v0.10.0` CI and
  release workflows failed with `TSConfckParseError` before any unit test ran.

## [0.10.0] - 2026-12-15

Tagged but not published: the release workflow failed in `make web-check` before building
images or creating a GitHub release. The release notes are under 0.10.1.

## [0.9.0] - 2026-12-14

The web application follows the v1.0 design requirements: a light, editorial design system
with a shared application shell, self-hosted fonts and a redesigned editorial queue. The
design slice is presentation only; no endpoint, request body, permission, schema or
migration changes.

The gate minimum is configurable per instance: the minimum source grade a passage needs to
count toward the gate (`A`–`D`, default `B`) is an audited instance setting, chosen in
the first-run setup or later in the admin console. A migration adds the instance columns and
scopes the semantic cache; stored grades and existing results do not change. The new
endpoint is a minor release, so the version bump happens in the release commit
(`docs/RELEASING.md`).

Direct indexing lets an administrator enable an instance mode and then named accounts to
approve their own clean, licensed uploads without an editorial click. Both keys are off by
default, every change is audited, four-eyes suspends the mode, and the warning allowlist
stays fail-closed. A migration adds the instance and user columns; no existing document,
result or account is changed. The new endpoints make this a minor release.

### Added

- The design system tokens from `docs/Fact-Spreader_Design-Requirements.md`: primitive and
  semantic colors, the page grid and workspace width, type, radius, shadow and motion
  tokens, and global button, field, badge and panel styles. The retired `--fs-*` tokens
  remain as aliases for the pages that have not migrated yet.
- A shared application shell: sticky header with the logo mark and wordmark, desktop and
  mobile navigation, account menu, skip link and the page canvas.
- Noto Sans and Noto Serif Display as self-hosted latin variable WOFF2 fonts under
  `web/static/fonts/`, with the SIL Open Font Licence, plus DejaVu Serif Bold as a
  latin-subset WOFF2 for the header wordmark (D153).
- A shared confirmation dialog built on the native `<dialog>` element and a toast live
  region, used by the editorial queue.
- The gate minimum is an instance setting: `GET` and `PUT /v1/config/gate`
  (`config:manage`) read and update it, the setup wizard offers `B` or `D` in the
  organisation step, the admin settings page offers `A`–`D`, and
  `app.cli bootstrap --gate-min-quality` sets it on the CI path. Every change is audited as
  `gate_min_quality_changed` with the previous value, and every statement records the value
  it was checked with in `gate.min_quality`.
- Direct indexing: `GET` and `PUT /v1/config/direct-index` (`config:manage`) read and
  update the instance mode, the setup wizard offers it in the organisation step and
  `app.cli bootstrap --direct-index` sets it on the CI path. The per-account flag is
  `direct_index_allowed` on `PATCH /v1/users/{id}` (`users:manage` plus
  `config:manage` for a change), with `direct_index_allowed_by` and
  `direct_index_allowed_at`. Every mode change writes `direct_index_changed` and every
  approval writes `document_approved` with `approval_method = "direct"`.
- A clean, licensed submission is approved at upload when the mode is effective, the
  account flag and TOTP are on, the licence is confirmed, the content is not a duplicate,
  `force` is false, the state is `ready`/`warning`, no source-quality override is set
  and every warning is in the allowlist `low_source_grade` / `unsupported_language`.
  Otherwise the document stays in the editorial queue and the response names the first
  failed condition.
- Batch upload accepts the same `license_confirmed` confirmation, reports per-file
  `direct_indexed`, and counts `approved` and `direct_indexed`. The batch state is
  `done` when no file is pending and none failed, `partial` when one failed, and
  `ready` otherwise.
- The setup wizard, admin settings, admin users, submit page and editorial detail expose
  the mode, the account switch, the licence confirmation, the direct badge and the
  suspension. Copy is translated into en, de, fr and es.

### Changed

- The handbook site follows the application design: one light Starlight theme, the app's
  OKLCH palette and semantic tokens, Noto Sans and Noto Serif Display, the DejaVu Serif
  wordmark and the logo mark. The fonts and logo are synced from `web/static/` at build
  time instead of being committed twice; the theme switch is removed.
- Ordinary pages render their content in an always centered 72 rem column
  (`--content-max`) and fill it: the old page-level width caps on headings, forms and
  panels were removed (D150, D154). The editorial queue stays the full-width
  twelve-column workspace inside the bounded page.
- The editorial queue is rebuilt on the twelve-column page grid: statistics strip, indexing
  progress, view tabs, filter rail, document list and detail review workspace. Every
  existing behaviour is preserved: count-card filters, paging and `Showing X of Y`,
  all-matching selection with dry-run confirmation, batch approve, quality and delete,
  duplicate handling, reparse, reject, withdraw and restart indexing.
- The header shows the Check-RGB logo mark (Haken, RGB Tief; it replaced Concept 07 at the
  human's request on 2026-12-12, D152) next to the "Fact Spreader" wordmark set in
  DejaVu Serif Bold (D153), 34 px on
  mobile and 42 px from 48 rem (raised at the human's request, D151), with its original
  colors and proportions. The PWA and
  favicon icons and the manifest colors are regenerated from the mark (`pnpm gen:icons`).
- The account and editorial end-to-end specs and the screenshot helper follow the new
  shell; a design acceptance spec checks the logo, the navigation and filter toggles, the
  dialog, the toast live region and the required widths.
- The handbook editorial-queue page describes the new control placement and its screenshot
  is regenerated. The design documentation (`AGENTS.md`, `DECISIONS.md` D146–D149, this
  entry and `docs/DESIGN_REPORT.md`) is part of this change, not a follow-up.
- Federation adoption (`approval_mode = auto`) keeps its own floor of grade `B`, so a
  lower gate minimum does not auto-admit peer documents.
- The semantic cache is scoped by the gate minimum, so a result computed under one value is
  not served as a preliminary hit under another. Existing entries are backfilled with `B`.
- A direct approval records `approval.method = "direct"` locally and the submitter as
  `approved_by`; the publisher-resolved source grade is kept and no editorial
  `document_override` is written. Withdrawal and reparse remain `documents:review`
  actions in this version.
- Federation exports a local direct approval as `method = "editor"`, because the peer
  protocol has only `editor` and `peer_adoption`.
- Four-eyes review suspends the stored direct-index mode while it is on and records
  `suspended_direct_index` in the `four_eyes_changed` audit row; turning four-eyes off
  resumes the mode without a second mode audit row.
- An account flag is not a permission: the catalog, role templates and
  `all_permissions()` are unchanged, and the first administrator starts with the flag off.

### Removed

- The dark theme: the theme switcher, the `data-theme` attribute, the
  `prefers-color-scheme` branch and `web/src/lib/theme.ts` are removed. The application is
  light-only (`DECISIONS.md` D147).
- The editorial page's `window.confirm` prompts and inline success/error paragraphs; the
  shared confirmation dialog and toast live region replace them.

## [0.8.0] - 2026-12-10

The editorial queue can act on every document matching the current filter, not only the
loaded page. The queue reports a filter-scoped total, and quality changes and soft deletes
accept the queue filters as the selector, with a dry-run preview and a stale-count guard.
No schema change and no migration; the API change is additive.

### Added

- `GET /v1/review/queue` returns `total` (the count matching the active filters), `returned`
  and `has_more`; the free-form `summary` is gone. The list hints how many matching
  documents are not loaded.
- `POST /v1/documents/quality` accepts either explicit `document_ids` or the queue
  `filters`, and the new `POST /v1/documents/delete` is the filtered and bulk form of the
  single delete. Both accept `dry_run` and `expected_count`, return matched, eligible,
  changed-or-deleted and skipped counts, and write per-document audit rows plus one
  summary row for a filtered action. A filtered action is capped at 5000 eligible
  documents.
- The editorial queue offers an all-matching selection when more documents match than the
  page holds. Quality and delete preview the exact eligible and skipped counts, ask for
  confirmation and then apply to every eligible match. Approval deliberately stays
  page-scoped because it needs one licence confirmation, redistribution choice, grade and
  four-eyes check per document.
- A handbook page for the editorial queue, PROTOCOL §8.6/§8.8 and decision D144 document
  the two selection modes, the confirmation flow and the audit trail.

### Changed

- The page select-all checkbox is labelled "Select all on this page"; it still selects
  only the loaded page. The all-matching banner appears only when a filter matches more
  documents than the page shows.
- A stale filtered selection is refused with `409 selection_changed` before anything is
  written, so an action can only cover the counts the editor confirmed.

## [0.7.3] - 2026-12-10

The editorial queue shows that its document list scrolls. No schema change, no migration and no API contract change.

### Fixed

- The editorial document list scrolls inside its own container with no sign that more documents follow. A fade now marks each edge that still has content beyond it and disappears once that edge is reached, and the scrollbar has a visible thumb. The fades never block clicks on entries.

## [0.7.2] - 2026-12-09

Same content as never-published 0.7.1: sign-in failures now name the TOTP code as a possible cause, and the editorial queue can delete a selection in one go. No schema change, no migration and no API contract change.

### Added

- The editorial queue has a bulk delete next to approve: it removes every selected document whose state allows deletion, confirms with the count first, reports deleted versus skipped, and keeps approved or indexed documents selected because they must be withdrawn, not deleted.
- Bulk actions carry count badges: the selection size on approve and the number of deletable selected documents on delete.

### Fixed

- A failed sign-in no longer only blames the e-mail address or password; the message states that the TOTP code may be wrong as well. The status and error code are unchanged, so clients see the same shape.
- The editorial queue scrolls inside its own container under the select-all and bulk controls instead of growing with the page, and the filter controls, buttons and list rows share one alignment.

## [0.7.1] - 2026-12-09

Sign-in failures now name the TOTP code as a possible cause, and the editorial queue can delete a selection in one go. No schema change, no migration and no API contract change.

### Added

- The editorial queue has a bulk delete next to approve: it removes every selected document whose state allows deletion, confirms with the count first, reports deleted versus skipped, and keeps approved or indexed documents selected because they must be withdrawn, not deleted.
- Bulk actions carry count badges: the selection size on approve and the number of deletable selected documents on delete.

### Fixed

- A failed sign-in no longer only blames the e-mail address or password; the message states that the TOTP code may be wrong as well. The status and error code are unchanged, so clients see the same shape.
- The editorial queue scrolls inside its own container under the select-all and bulk controls instead of growing with the page, and the filter controls, buttons and list rows share one alignment.

## [0.7.0] - 2026-12-09

Per-user permission editing in the admin console. An operator with `users:manage` can add or
remove a single right on an account without changing its role and without calling the API by
hand. The permission catalog and the tri-state editor come from the server, and saving no
longer collapses a multi-role account to one role. No schema change, no migration; the new
endpoint is a minor release.

### Added

- `GET /v1/permissions` returns the 13 permissions in catalog order, with the role templates
  that grant each one and whether it needs TOTP. It is guarded by `users:manage`.
- The admin users page has one row per permission with Inherited / Allow / Deny, role badges,
  a live effective-permissions preview, a TOTP hint and a compact `+n / −n` marker for
  explicit grants and denials in the user table.
- The API refuses a right that is both granted and denied with `422 conflicting_permission`,
  and the `user_updated` audit detail records `denied_permissions`.

### Fixed

- Saving a user no longer rewrites a multi-role account to its first role. The editor shows
  every role as a checkbox and sends the complete state.
- A delegated manager sees rights they do not hold as disabled, and an account with more
  rights than their own as read-only, instead of a generic error after saving.

## [0.6.1] - 2026-12-08

Setup-flow fixes from the first run on a fresh instance. After two-factor setup, the
administrator was sent to the application instead of the wizard, and the application stayed
usable while setup was still open. Documents could be submitted and approved before the
embedding model was assigned. No schema change, no migration and no API contract change.

### Fixed

- Signing in on an unfinished instance continues in the setup wizard.
- The web application sends an administrator to the wizard from any page until setup is
  complete. Sign-in, two-factor setup and the handbook stay reachable.
- The document and editorial API routes return `503 setup_required` until setup is complete
  (`DECISIONS.md` D140), as checks, research and chat already did.
- The install page states which API routes are refused until setup is complete.

## [0.6.0] - 2026-12-08

Setup-wizard embedding fix. The embedding dropdown offered chat models, could not offer the
embedding models that OpenRouter lists separately, and accepted any embedding model id without
a check. A model with the wrong dimension, or one that cannot embed, could complete setup and
fail only when the corpus was indexed. The wizard now proves the embedding model before it saves
it, and the install page describes the new flow with an OpenRouter example. The
setup status and a new endpoint add fields, so this is a minor release. No schema change and no
migration.

### Added

- `POST /api/setup/embedding-test` sends two synthetic sentences to the embedding endpoint with
  the chosen model id and reports the dimension. The verdict passes only for a vector of exactly
  `EMBEDDING_DIM` dimensions and, for a multilingual corpus, a cross-lingual match.
- The setup status returns `embedding_test`, and the models step shows the verdict after a reload.
- The embedding dropdown lists the endpoint's embedding models, from `/embeddings/models` where
  the endpoint offers it (OpenRouter).

### Changed

- The models step refuses to save an embedding model until the test passed for that exact id,
  provider and multilingual setting (`409 embedding_not_tested`). The save button stays disabled
  until then.
- A chat model is never offered as an embedding candidate, and the suggestion list is no longer
  cut to 200 entries.
- A new embedding endpoint clears the earlier embedding test.
- `scripts/clean-start-test.sh` runs the embedding test before the models step.

### Fixed

- The earlier wizard notes (0.4.3 and D137) said the admin capability probe would reject a wrong
  dimension. That probe is refused for wizard-created alias records, so the check never ran.
  `DECISIONS.md` D139 records the correction.

## [0.5.0] - 2026-12-08

Setup-wizard correction flow. A finished step could not be reopened, so a mistaken
embedding model or provider could only be corrected with a hand-written API call. The
configuration steps are now revisitable until setup completes, and a change to an upstream
step reopens what depends on it. The setup status adds the saved organization values and
model names for prefilling, which is why this is a minor release. No schema change and no
migration.

### Added

- Finished organization, provider, models and moderation steps reopen from the progress
  pills; the provider, models and moderation panels also carry a back link.
- `GET /api/setup/status` returns `organization_setup` and `assigned_models` so a reopened
  form shows the saved values instead of blanks.

### Changed

- Testing a provider clears the saved model assignment and the moderation result, and
  saving a model assignment clears the moderation result. The wizard therefore never keeps
  a step marked done while it points at a replaced endpoint or chat model.
- The handbook install page describes the correction flow. `DECISIONS.md` D138 records the
  invalidation rules.

## [0.4.3] - 2026-12-08

Setup-wizard fix for a first run that could not be finished correctly. The wizard marked
the provider step done after the chat probe, so the embedding provider became unreachable,
and the model assignment silently pointed the corpus embedding at the chat endpoint. A
chat provider without embeddings (DeepSeek, for example) therefore completed setup and
failed on the first document or check. The models step also discarded the model ids the
provider had listed, leaving two blank text fields. No schema change and no migration.

### Fixed

- The provider step stays open until both the chat and the embedding endpoint have passed
  the probe, shows which of the two is configured, and keeps the model ids each provider
  listed so the models step can offer them after a reload.
- The models form offers the discovered ids as choices, and shows the embedding dimension
  from `EMBEDDING_DIM` prefilled and read-only instead of an empty editable field.
- `POST /api/setup/models` refuses with `409 setup_step_missing` when no embedding provider
  was tested, instead of falling back to the chat provider.
- Changing a provider reopens the model assignment, so the aliases cannot keep pointing at
  a replaced endpoint.
- The handbook install page and `DECISIONS.md` D137 describe the two provider tests and the
  fixed corpus dimension.
- `/setup` and `GET /api/setup/status` become administrator-only once the first admin can
  sign in: a signed-in user without `config:manage` sees no wizard content and a signed-out
  visitor is sent to `/login` (D136). This guard was committed after the 0.4.2 tag and
  first ships here.

## [0.4.2] - 2026-12-08

Fix for an install and upgrade defect that 0.4.0 and 0.4.1 shipped: LightRAG 1.5.8 reads
Apache AGE's own catalog while it ensures the graph exists, and the `lightrag` role had no
table privilege on it. The container exited with `permission denied for table ag_graph` and
restarted until the healthcheck gave up, so `docker compose up` failed on `lightrag` and a
fresh install never became healthy (`DECISIONS.md` D135).

Upgrading an existing instance needs the two grants once, before the restart:

```bash
docker compose exec -T postgres psql -U factspreader -d lightrag \
  -c "GRANT SELECT ON ag_catalog.ag_graph TO lightrag;" \
  -c "GRANT SELECT ON ag_catalog.ag_label TO lightrag;"
docker compose restart lightrag
```

A new volume gets them from the init script. No schema change and no migration.

### Fixed

- `deploy/postgres/init/01-databases.sh` grants `SELECT` on `ag_catalog.ag_graph` and
  `ag_catalog.ag_label` to the LightRAG role, next to the schema and function grants it
  already had.
- `docs/OPERATING.md` and the handbook install page document the one-time grant for
  volumes created before this release.

## [0.4.1] - 2026-12-08

Publishing fix. `v0.4.0` was tagged but its release workflow stopped in `make verify`: that
step lacked values for three variables `docker-compose.yml` marks as required, so
`docker compose config` failed and nothing was built or published. The shipped code is
`0.4.0` plus the workflow fix; behaviour and schema are unchanged, and the deployment steps
from `0.4.0` still apply.

`v0.4.0` stays as a tag because a published tag is never moved (`docs/RELEASING.md`); treat
`0.4.1` as the first release of the 0.4 line.

### Fixed

- CI and the release workflow provide `APP_SECRET_KEY`, `LIGHTRAG_AUTH_ACCOUNTS` and
  `LIGHTRAG_TOKEN_SECRET` to the verify step, so `compose-check` can interpolate the stack
  without a `.env` file and a tag can reach the publish job.
- The live-smoke job generates LightRAG credentials instead of inheriting the placeholders
  from `.env.example`.

## [0.4.0] - 2026-12-08

Security release: the second and third rounds of the 2026-12-07 audit fixes. It closes the
regressions that the 0.3.0 fix round introduced, the remaining high and medium findings, and
the low findings that were cheap to close (`DECISIONS.md` D131–D134).

Deployment steps for an existing instance:

- Pull the `0.4.0` images and recreate the stack. No new migration: the schema is the one
  `0.3.0` introduced.
- **Check `APP_ENV` and `APP_SECRET_KEY` before you restart.** A configured placeholder
  secret is now refused at startup, so an instance still carrying
  `APP_SECRET_KEY=replace-with-a-long-random-secret` will not start until the value is
  replaced (that is the intent: one public key would decrypt every deployment's provider
  keys, TOTP seeds and federation key). The session cookie is `Secure` whenever
  `PUBLIC_BASE_URL` is https, independently of `APP_ENV`.
- Compose now attaches the worker to the `edge` network and moves Redis and LightRAG onto
  separate internal networks; recreating the stack is required for federation sync to keep
  working.
- LightRAG stays on v1.5.8 with the mandatory accounts and token secret from `0.3.0`.

### Security

- Retest 2: `/v1/search` now verifies every retrieved chunk with the shared chunk-integrity
  rule (exact source reference, current version and content hash, verbatim text), like
  checks and `/v1/retrieval`. Before, any chunk whose document was approved was returned
  with that document's title, publisher and grade.
- Retest 2: `POST /v1/documents/batches/estimate` shares the 220 MB batch cap (it received
  2 MB, so no batch above 2 MB could be priced); a trailing-slash spelling of an upload
  route no longer falls back to the small cap.
- Retest 2: `.env.example` ships `APP_ENV=production`, a configured `APP_SECRET_KEY`
  placeholder is refused in every mode except `test`, and the session cookie is `Secure`
  whenever `PUBLIC_BASE_URL` is https — an operator who forgets `APP_ENV` cannot send it
  over plain http. Template placeholder admin passwords are refused.
- Regression: the worker was attached only to the `internal` network, so federation sync
  had no outbound path and peer tombstones never arrived. It now shares the `edge` network;
  a compose check keeps that invariant. Redis and LightRAG were split onto separate
  internal networks so LightRAG cannot reach the cache.
- Regression: the login rate limit counted successful logins and could lock an account
  out; only failed attempts consume the per-email budget, successful logins never do, and a
  correct password is not refused because junk requests filled the budget. The password
  oracle (403 `totp_required` only for a correct password) is gone: missing/wrong codes
  return the same 401 as a wrong password.
- Regression: an open circuit breaker escaped as a 500 and was keyed by the pinned IP (one
  shared CDN address could block every site); it now maps to a 503 and is keyed by the
  public host.
- H5: the 220 MB body cap applies only to the exact document-batch upload route (32 MB for
  a single document/fact-check upload, 2 MB elsewhere); stacked `Content-Encoding` is
  refused and one gzip/deflate layer is decoded under a hard decoded-byte cap; OCR renders
  are pixel-capped; DOCX/ZIP expansion is measured from the actual decompressed bytes
  (declared sizes are not trusted); batch estimates stop at the page cap.
- H2: `/v1/search` and `/v1/retrieval` use the same chunk-integrity rule as checks (exact
  source, current version/content hash, meaningful verbatim text).
- H6: rejecting an approved document writes a peer tombstone, so peers stop serving it.
- H1: NAT64/6to4 and other IPv4-embedding IPv6 ranges are refused.
- M7: the semantic-cache guard now keys on the moderation injection category (the warning
  code was never produced); delimiter escaping is case/whitespace/full-width-insensitive;
  the moderation prompt, candidate passages/titles and judge evidence are neutralised.
- M1: the free-form archive context (which can embed author names) is withheld from callers
  without `quality:read`; blocked results are excluded from archive queries and search;
  the fast cache no longer serves foreign statements/spans/flags; old job payloads are
  redacted by retention.
- M3: PATCH checks the target hierarchy as well.
- M4: device tokens cannot mint another device token; a device minted by a key carries that
  key so its limits/budget apply; `devices:manage` is TOTP-gated.
- M5: placeholder and low-entropy `APP_SECRET_KEY` values are refused in production,
  `APP_ENV` defaults to production for built stacks, and the CLI enforces its password
  policy.
- M6: model, role, data-flow, role-budget and capability-probe changes are audited.
- M12: all `.local` secrets are 0600 and `make bootstrap` writes the API-key file 0600.
- Low: logout requires CSRF and sends `Clear-Site-Data`; CSRF compare is constant-time;
  CORS wildcards are refused; LightRAG response bodies are no longer copied into errors;
  CSV sidecar errors are handled; the last-admin guard considers denied permissions; one
  invalid sidecar row no longer drops the rows after it; auth login/logout are audited and
  an open breaker is client-visible.
- Federation retest: retired keys are never revived, a key-refresh failure commits the peer
  block instead of rolling it back, sync stops at a block and retries a 503 bundle instead
  of losing it, `auto` adoption skips locally rejected/withdrawn documents and
  injection-flagged imports, malformed peer summaries and oversized origin ids cannot wedge
  the queue, the export redacts the approver id/note, and the peer address guard refuses
  CGNAT and over-broad allowlists.
- Web: the editorial detail shows the submitted source URL as a safe http(s) link.

## [0.3.0] - 2026-12-07

Security release fixing the high and immediate findings of the 2026-12-07 audit
(`DECISIONS.md` D117–D130). Deployment steps: set `LIGHTRAG_AUTH_ACCOUNTS` and
`LIGHTRAG_TOKEN_SECRET` in `.env`, pull the LightRAG v1.5.8 image, run the migration and
rebuild; Caddy now caps request bodies.

### Security

- URL checks resolve the host once and connect to the checked address, refuse
  internationalised hostnames and re-pin every redirect, closing DNS-rebinding and IDNA
  SSRF bypasses.
- LightRAG v1.5.8 with mandatory authentication, a `/health`-only whitelist and no
  published port; retrieved chunks are accepted only when their exact source reference
  resolves to the current approved version and their text is part of it.
- TOTP setup/confirm/disable require a browser session and password re-authentication; a
  new secret is staged until confirmed; login codes are single-use and recovery codes are
  128-bit. `POST /v1/users/{id}/totp/reset` recovers a lost factor.
- `devices:manage` is operator-only again; users see only their own devices, and a device
  token minted by a key is bound to it.
- Login, TOTP and setup are rate-limited; unknown accounts no longer answer faster.
- Index jobs re-verify approval and version, and reject/withdraw/upgrade/tombstone cancel
  queued index jobs.
- Federation refuses a peer claiming the local instance id and binds imported documents to
  the peer row; `documents` has a unique origin constraint.
- Request bodies are capped by Caddy and by the ASGI app; URL fetches stream with a
  decoded-byte cap; PDF pages and DOCX/ZIP expansion are bounded.
- Pillow 13 with an explicit PNG/JPEG/WEBP/GIF allowlist and a pixel cap.
- The archive redacts URL, file name and author without `quality:read` and publishes
  nothing of a blocked input; retention also clears those fields.
- A provider key never follows a `base_url` change, external providers need https, and
  provider changes are audited; `is_local` changes propagate to the provider's models.
- Stored document URLs must be absolute http(s), and the SPA only links such URLs.
- Delimiter tags and `[E#]` tokens are neutralised in prompt copies; injection-flagged
  results stay out of the shared semantic cache.

### Changed

- Compose uses separate edge and internal networks, a non-published LightRAG port and
  container memory/capability hardening.
- The connect-plugin page and nav are available to every signed-in user; the device list is
  scoped by ownership.
- The TOTP setup page asks for the account password (and the current code when replacing an
  active factor).

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html). The release workflow publishes
the section whose version matches the tagged `VERSION` (`docs/RELEASING.md`).

## [0.2.1] - 2026-12-07

Patch release: the federation admin page shipped without its panel and form styles, and
the Linux install page now explains how a deployment checkout and its image tag relate.

### Fixed

- `/admin/federation` defined only its peer cards in the route style block, so the
  register form, the signing-key panel and the hint and error text were transparent,
  borderless and unspaced. The page now defines the panel, hint, label, input, select,
  checkbox, button, details and separator rules like the other admin pages, stacks the
  form below 720 px and wraps long key fingerprints. An e2e test checks the computed
  panel and input styles.

### Changed

- The "Install on a Linux server" handbook page says that the checkout, `APP_VERSION`
  and image tag must name the same release, that fetching tags does not switch the
  checkout and that a released instance upgrades with `pull` and `up --no-build`. The
  named volumes survive an upgrade; migrations are forward-only, and a change to an
  immutable corpus model still needs an explicit re-index.

## [0.2.0] - 2026-12-07

Federation (v2): two independently operated instances exchange editorially approved
documents by pull, with signed requests and a local approval decision for every import.
This release adds the instance Ed25519 identity and key publication, peer registration and
verification, the signed export surface (manifest, change feed, document bundle), an
append-only change log with HMAC cursors, the `federation_sync` worker job, the three
content modes (metadata only, excerpt, full text) with hash verification, generated
summaries through the optional `fs-summary` role, withdrawal tombstones, per-peer
`approval_mode` (`review`/`auto`), the trust cap, duplicate handling, key rotation with a
24-hour overlap, per-peer rate limiting and a circuit breaker, the private-address guard
with an exact CIDR allowlist, the `/admin/federation` page, the editorial origin badge and
peer description, and the federation handbook page.

`make federation-check` runs two in-process instances against each other. The live
two-host check is the release gate described in `docs/FEDERATION_LIVE_CHECK.md`.

### Fixed

- `GET /v1/config/audit/export` documents `text/csv` in addition to JSON, so a contract
  checker no longer reports the CSV response as undocumented.
- A `federation_sync` job now receives the worker's LightRAG client. Withdrawing an import
  that was already indexed removes its corpus entry instead of retrying
  `index_removal_unavailable` forever; the live gate found the missing argument.

## [0.1.1] - 2026-12-04

Documentation-only patch: no API, contract or schema change.

### Added

- Operator handbook page "Install on a Linux server": a released instance with Docker
  Compose, the production Caddyfile for a hostname or an IP address (Let's Encrypt
  shortlived or Caddy's internal CA), the Compose override that publishes 80/443 and keeps
  the Caddy state volumes, the setup wizard, a first check, backup/retention and a release
  update.

### Changed

- `docs/OPERATING.md` and `handbook/README.md` state that the handbook and the shipped
  Caddyfile are baked into the edge image. A changed page reaches a running instance only
  after the edge is rebuilt and its container recreated; the per-deployment Caddyfile is
  mounted from `/etc/fact-spreader/Caddyfile`, and `docker-compose.override.yml` stays out
  of Git.

[0.2.1]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.2.1
[0.2.0]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.2.0
[0.1.1]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.1.1

## [0.1.0] - 2026-12-01

First accepted release, covering phases 1–9. The public API is `fcp/1` and additive;
breaking changes need `/v2` or a new media type (`PROTOCOL.md` §16).

### Added

- Claim checks over the approved corpus: extraction with spans, retrieval, verification,
  audit of omissions and framing, a deterministic gate and overall verdict, citations and
  a rendered report. The verdict and the evidence set come from validated structured
  output, never from free text.
- Research with a cited, consistency-checked summary, targeted re-retrieval,
  contradiction and staleness handling, corpus gaps, and fast mode over a pgvector cache.
  Checked streaming sends the substance first and a checked narrative second.
- Document submission by file, URL and batch, editorial review, approval, worker indexing,
  withdrawal and duplicate linking; only explicitly approved documents reach LightRAG.
- Operator console: first-run wizard with mandatory TOTP for privileged permissions, user,
  key and role budgets, provider/model registry with encrypted keys, persona, publisher and
  methodology overrides, usage views and CSV audit export, retention aggregates.
- SvelteKit SPA in four languages, accessible check/report/archive/claim/chat flows, a PWA,
  the device-token connect flow for the browser extension, and the Caddy edge that serves
  the SPA and the handbook build.
- Offline and live evaluation runners with a labelled 25-case claim set and committed
  predictions, the Schemathesis read-only contract run, SSRF and upload tests, backup and
  clean-start acceptance, and the operating, security and extension handbook.

### Known limitations

- The real-browser extension test is deferred until the extension exists; the device-token
  connect flow is tested against the API and Playwright.
- Docling layout and OCR for scanned PDFs are a recorded follow-up, not part of this
  release.
- API-key, retention, four-eyes and backup settings UI is deferred where the backend
  surface does not exist yet; the API and CLI cover those operations.
- Images are published for `linux/amd64` only.

[0.1.0]: https://github.com/caboe/fact-spreader-server/releases/tag/v0.1.0
