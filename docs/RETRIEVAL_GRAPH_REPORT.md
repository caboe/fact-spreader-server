# Retrieval graph visualization report

**Date:** 2026-12-14
**Plan:** `docs/PLAN_RETRIEVAL_GRAPH.md` (the approved task plan; it stays untracked in the
main checkout and is not part of this commit)
**Decision:** `DECISIONS.md` D156
**Status:** merged to `main` and first published in 0.10.1 as part of the 0.10.0 feature
set. All worktree-scope `[agent]` checks are recorded in §3. The operator accepted the
pending `[human]` visual/semantic gate on 2026-12-15 as part of the 0.10.0 release request;
the separate live built-stack retrieval run in §5 was not performed.

This slice is presentation only. It replaces the Retrieval page's graph-specific raw-JSON
disclosure with an interactive, read-only graph and an equivalent accessible list view over
the existing `RawRetrievalResponse`. No endpoint, request field, API schema, database
migration, permission, retrieval policy, Compose network or Caddy route changes, and no
model call is added.

## 1. What was built

| Area | Change |
| --- | --- |
| Graph adapter | `web/src/lib/retrieval-graph.ts` — a pure, DOM-free, network-free adapter from the generated raw-retrieval response to an explicit render model (`GraphNode`, `GraphEdge`, `SourceDocumentRef`, `RetrievalGraphModel`). Exact entity names are identities (no case folding or fuzzy merging); duplicate entity records for one exact name share a node with unique types/descriptions/keywords/sources merged in first-seen order and the first finite weight; parallel relationships stay distinct edges; a relationship endpoint without an entity record becomes a marked endpoint-only node with no invented metadata; malformed records are counted as not drawable and stay in raw JSON. `file_path` is parsed as `<SEP>`-joined `doc_<id>@v<version>` keys and resolved only against documents in the same response; only `safeHttpUrl` may produce a link. Inputs are never mutated. |
| Graph panel | `web/src/lib/KnowledgeGraph.svelte` — Cytoscape.js 3.35.1 (bundled locally, loaded on demand) and an equivalent list view. Built-in COSE layout with `animate: false`, deterministic starting positions and a copy of the position objects (Cytoscape mutates them in place); deterministic `randomize: false`; explicit Fit, Zoom in, Zoom out and Reset layout controls; selection by canvas tap or list row with one shared detail panel and Clear selection. Canvas pan/wheel-zoom/drag/box-selection are disabled, so every pointer action has a button/list equivalent. Canvas colours are resolved from the semantic CSS tokens with `getComputedStyle` and a 1×1 canvas pixel (Cytoscape cannot parse OKLCH); no literal component colours are introduced. |
| Retrieval page | `web/src/routes/retrieval/+page.svelte` — the panel sits immediately after the result metadata and before the passage list; the old `details.graph` JSON disclosure is removed while `details.json` (Response JSON) remains. Distinct empty states for `include_graph = false` and for a graph with no returned records; neither opens the renderer. A new submission clears the previous result, so the old graph, list, selection and positions cannot survive. |
| Copy | `web/src/lib/i18n.ts` — new `raw.graph.*` keys in en, de, fr and es (panel title and "not verified facts / not a verdict or cause" subtitle, counts, empty states, not-drawable note, view and control labels, zoom readout, list headings, entity/relationship/endpoint-only labels and detail field labels). |
| Dependencies and checks | `web/package.json`, `web/pnpm-lock.yaml` — `cytoscape` 3.35.1 (runtime, exact) and `vitest` ^5.1.2 (locked 5.1.2, development); `test:unit` runs Vitest; `Makefile` runs `pnpm test:unit` inside `web-check`. `web/vitest.config.ts` is a minimal node-environment config. |
| Unit suite | `web/src/lib/retrieval-graph.test.ts` — 25 sentence-named tests covering ordinary records, duplicate entity merging, endpoint-only nodes, disconnected nodes, self-loops, cycles, parallel edges, missing/wrong-typed fields, `<SEP>` source parsing and spoofing, unknown document versions, URL safety, long multi-script Unicode, HTML/injection-like strings, deep-frozen non-mutation, no network/timer/DOM access, and deterministic repeated calls. |
| Browser evidence | `web/tests/e2e/retrieval.spec.ts` — representative v1.5.8 `/query/data` fixture (typed entities, two connected pairs, disconnected node, descriptions, keywords, weights, `<SEP>` sources and two documents) and small disconnect/cycle/self-loop/parallel/endpoint-only/malformed fixtures; graph/list parity, selection, sources, controls, empty states, stale replacement, keyboard-only operation, reduced motion, axe, seven widths, long/adversarial strings, maximum API-sized graph and request/console hygiene. Captures are under `docs/screenshots/retrieval-graph/` and the three handbook images under `handbook/content/assets/raw-retrieval-*.png`. |
| Handbook | `handbook/content/raw-retrieval.md` (canonical page) with a sidebar entry in `site/astro.config.mjs` and a link from `handbook/content/index.md`; it explains raw retrieval versus a check, the query-scoped graph, graph/list controls, details and sources, endpoint-only and not-drawable records, server-side live/relevance filtering, why topology is not a verdict, and the limitations. |
| Decisions and release notes | `DECISIONS.md` D156 (renderer, presentation, plain-text, adapter and accessibility decisions and alternatives rejected); `CHANGELOG.md` `[Unreleased]` entry; `AGENTS.md` status notes the pending `[human]` acceptance. |
| Report | This report. The approved task plan is the main checkout's untracked `docs/PLAN_RETRIEVAL_GRAPH.md`; it is not part of this commit because the main checkout already carries that file untracked (see §6). |

No file under `backend/app/`, `deploy/`, `docker-compose.yml`, `PROTOCOL.md`,
`docs/openapi.json` or `web/src/lib/openapi.d.ts` was changed; `make openapi-check` reports
the OpenAPI document current.

## 2. Behaviour and limits

- **Same data path.** The graph draws only the entities and relationships already in the
  response to `POST /v1/retrieval`; it issues no request of its own. Relevance and
  live-document filtering remain authoritative on the server; the browser never refetches
  records and never adds nodes from passages, the query or parametric knowledge.
- **No verdict encoding.** Edges have no arrowheads; `src_id` and `tgt_id` are endpoint
  identifiers. Entity types are text, not a colour scale; no node or edge is coloured by
  verdict, truth, source grade or confidence. The page keeps the existing "not a fact check"
  warning and the panel carries a persistent subtitle saying the records are not verified
  facts and a connection is not a verdict or a cause.
- **Plain text only.** Names, descriptions, keywords and source labels are rendered as Svelte
  text nodes, never as HTML, CSS, URLs or executable expressions. Document URLs pass through
  `safeHttpUrl`; a `file_path` never becomes a link.
- **Endpoint-only counting.** Entity counts exclude endpoint-only nodes; the header appends
  `Endpoint-only nodes: K` only when `K > 0`, and the list has a separate
  `Endpoint-only nodes (K)` section. The detail panel for an endpoint-only node shows only
  the `Endpoint only` badge and the note that no entity record was returned.
- **Duplicate entity records.** Records with the same exact entity name share one node; the
  raw records remain in Response JSON, and parallel relationships remain separate edges and
  rows. No valid record is sampled or silently hidden.
- **Layout.** COSE uses `animate: false` and `randomize: false`; animation is disabled
  unconditionally so reduced motion and tests never see motion. Node positions are
  deterministic from a circle ordered like the input. Reset layout restores the deterministic
  starting positions and re-runs the same layout path as the initial render, so repeated
  resets return to the same fitted view.
- **Bounded and responsive.** The panel fills the centered 72 rem content column, stacks
  details below the graph below 64 rem, has a bounded canvas/list height, and adds no route
  to `FULL_WIDTH_ROUTES`. No horizontal overflow was measured at 375, 768, 1024, 1440, 2560,
  3840 or 11600 px.
- **Known limits (deliberate).** The graph is query-scoped, not a whole-corpus explorer; it
  is read-only and has no neighbour expansion, editing or LightRAG dashboard proxy. Canvas
  node labels are ellipsized visually at 150 px while the list and detail panel hold the full
  text; the list rows and all controls are the 44 × 44 px keyboard-operable targets. Only
  `file_path` is split on `<SEP>`; stock LightRAG may also join description/keyword fields
  with `<SEP>`, which is displayed literally as returned. Source document title/publisher
  and an absolute http(s) URL are shown when present; a missing title falls back to the
  resolved source key, and no link is made for a non-http(s) URL.

## 3. Verification evidence

All commands below were run in this worktree on 2026-12-14 unless marked pending. Regular
tests use fakes and mocks; no live model call was made and the recorded spend is **USD 0.00**.

| Command | Result |
| --- | --- |
| `cd web && pnpm test:unit` | **25 passed** (1 file, Vitest 5.1.2) |
| `make web-check` | **passed** — unit suite, `svelte-check` (0 errors, 0 warnings), production build, `gen:api` drift check |
| `make test-integration PYTEST_ARGS="tests/integration/test_api.py -k raw_retrieval"` | **5 passed**, 68 deselected (Testcontainers Postgres; live-document and relevance filtering unchanged) |
| `make verify-fast` | **passed** — format, lint, mypy, 368 unit tests, OpenAPI current |
| `make openapi-check` | **passed** — `docs/openapi.json` is current |
| `make release-check` | **passed** — 0.9.0 (v0.9.0) with the `[Unreleased]` changelog entry |
| `make compose-check` | **passed** — pinned images, no Docker socket, no host network, narrow dev overlay |
| `make verify` | **passed** — format, lint, mypy, 368 unit, 167 integration, 49 federation, migration up/down/up, OpenAPI drift, Compose, `web-check`, `site-check` |
| `FS_WEB_URL=http://127.0.0.1:5175 make web-e2e E2E_ARGS="tests/e2e/retrieval.spec.ts"` | **12 passed** in 15.0 s |
| `FS_WEB_URL=http://127.0.0.1:5175 make web-e2e` | 77 passed, 13 skipped, 1 failed — the single failure is the pre-existing `federation.spec.ts:338` editorial-queue test, which also fails against the base checkout's Vite server (§4) |
| `make site-check` | **passed** — 12 pages, 312 internal links; public build 14 pages, 348 links |
| `make stack-up` + live built-stack acceptance | **not run from this worktree** — see §5 |
| `make stack-up` + live built-stack acceptance | **not run from this worktree** — see §5 |

The worktree runs its own Vite dev server on 127.0.0.1:5175 because the main checkout's Vite
server owns 127.0.0.1:5173 (`docs/OPERATING.md`); Playwright was pointed at the worktree
server with `FS_WEB_URL`, and the main checkout's server was not touched.

### Browser coverage proved by the new spec

The new `web/tests/e2e/retrieval.spec.ts` has 12 tests, all passing in 15.0 s against the
worktree's Vite server on 5175. They cover:

- one representative v1.5.8 `/query/data` fixture (six typed entities, two connected pairs, a
  disconnected entity, descriptions, keyword strings and arrays, weights, `<SEP>` file_path
  values and two returned documents) with the unchanged request body, passage list,
  relevance-cut summary, filtered-out counts, visible canvas, list parity, entity and
  relationship selection, source links (including a `<SEP>`-joined two-document edge), Clear
  selection and complete Response JSON;
- every tab, graph control, Clear selection button and list row at least 44 × 44 px, plus
  Zoom in/out, Fit and deterministic Reset layout;
- distinct empty states for `include_graph = false` and for an empty graph, neither opening
  the renderer;
- disconnected nodes, self-loops, cycles and two parallel relationships with distinct rows
  and details; endpoint-only nodes with no invented type/description/keywords/weight/source;
  malformed records counted as not drawable, kept in Response JSON, and malformed-only
  responses with no renderer;
- a new submission removing the old graph, list and selection;
- keyboard-only view switching, row selection, detail reading and clearing, and operation of
  every graph control with Tab/Enter, with a visible `:focus-visible` outline;
- reduced motion (`data-motion="reduced"`, no running animations, near-zero transition
  durations, no errors, controls still work);
- axe scans in graph, list, selected-entity and selected-relationship states at 375 and
  1440 px with no serious or critical violations;
- seven widths (375, 768, 1024, 1440, 2560, 3840, 11600): `documentElement.scrollWidth` within
  the viewport, the panel and detail inside the viewport and the centered 72 rem column, no
  horizontal overflow;
- long multi-script Unicode and HTML/injection-like strings rendered literally, with no
  injected markup, no dialogs, `window.__injected` undefined, only the safe http(s) URL as a
  link, a `javascript:` URL left as text, no clipped text or elements outside the panel;
- a maximum-sized 100-entity / 100-relationship graph rendered and laid out in about one
  second, 200 list rows, a bounded panel and no overflow at 1440 and 375 px;
- request and console hygiene on every test: only `POST /v1/retrieval` per submission, no
  external origin, no LightRAG port or `/query`, no failed requests and no console or page
  errors.

The full mocked suite (`FS_WEB_URL=http://127.0.0.1:5175 make web-e2e`) ran 91 tests: 77
passed, 13 skipped and 1 failed. The failure is `tests/e2e/federation.spec.ts:338` ("the
editorial queue labels an imported document and its description"), an editorial-queue test
outside this change; it fails identically when run unchanged against the main checkout's Vite
server at the base commit, so it is pre-existing and not caused by this slice. The 13 skipped
tests are the live-credential flows; regular tests stay mocked and spend no model budget.

### Captures

All captures are written by the new spec from mocked, contract-shaped API responses against
the worktree's app — not from a live built stack. Full-page captures freeze the sticky header
in flow and hide the fixed skip link (the same artefact treatment as
`design-acceptance.spec.ts`), wait for fonts and use `animations: 'disabled'`.

`docs/screenshots/retrieval-graph/` (report evidence):

| File | Viewport | Shows |
| --- | --- | --- |
| `retrieval-375.png` | 375 px | Phone: form, graph, stacked detail, passages and Response JSON |
| `retrieval-768.png` | 768 px | Tablet: stacked graph and detail |
| `retrieval-1024.png` | 1024 px | Two-column graph and detail at the 64 rem breakpoint |
| `retrieval-1440.png` | 1440 px | Desktop: graph with selected relationship, detail and both sources |
| `retrieval-2560.png` | 2560 px | Centered 72 rem column on a wide canvas |
| `retrieval-3840.png` | 3840 px | Same reading width, no overflow |
| `retrieval-11600.png` | 11600 px | Ultra-wide, centered column, no overflow |
| `retrieval-list-1440.png` | 1440 px | List view with a selected relationship and its details |
| `retrieval-detail-1440.png` | 1440 px | Graph view with the entity Rent selected |
| `retrieval-empty-off-1440.png` | 1440 px | Distinct `include_graph = false` empty state |
| `retrieval-empty-1440.png` | 1440 px | Distinct empty-graph state |

The captures for the seven widths select the `Housing costs ↔ Inflation` relationship so the
detail panel, its description and both source documents are visible at every width.

Handbook assets (generated by the same spec, referenced by
`handbook/content/raw-retrieval.md`):

| File | Size | Shows |
| --- | --- | --- |
| `handbook/content/assets/raw-retrieval-graph.png` | 1152 × 642 | Panel in Graph view with the entity Rent selected (type, description, keywords, weight, source) |
| `handbook/content/assets/raw-retrieval-list.png` | 1152 × 642 | Panel in List view with the relationship section scrolled into view and `Rent ↔ Housing costs` selected |
| `handbook/content/assets/raw-retrieval-phone.png` | 375 × 2584 | Phone page: form, graph, stacked detail, passages and Response JSON |

Sizes are 63–265 KB per capture. They show the fixture graph (6 entities / 4 relationships /
2 documents) and are evidence of the UI and its states, not of the live corpus.

## 4. Regression net

The existing raw-retrieval integration tests were run unchanged and pass (5 selected tests
above; the full 167-test integration suite also passed as part of `make verify`). The
Retrieval page's existing passage, relevance-cut, filtered-count, empty-passage and Response
JSON assertions were kept and expanded in the updated spec; the two intended changes are the
two-document fixture and the replacement of the graph-specific raw-JSON disclosure by the
graph/list panel. No test outside `web/tests/e2e/retrieval.spec.ts` was modified. The Vitest
suite is new and runs inside `web-check`.

**Pre-existing suite failure.** `tests/e2e/federation.spec.ts:338` ("the editorial queue labels
an imported document and its description") fails both from this worktree and when run
unchanged against the main checkout's Vite server at the base commit `5ee19aa`. It asserts
the editorial queue's `.imported` badge, which this slice does not touch, so it is recorded
rather than fixed here (it belongs to the concurrent editorial work). All 12 retrieval graph
tests and all other mocked tests pass.

## 5. Live built-stack acceptance — accepted with the release, live run not performed

**Operator decision, 2026-12-15:** the operator accepted the open visual/semantic gate and
requested release 0.10.0 without a separate live built-stack retrieval run. The steps below
record what was not run; the mocked-contract Playwright evidence and captures above remain
the evidence of record.

Plan step 5 requires the main checkout, a rebuilt built image stack and a small live-retrieval
budget, and ends with a `[human]` visual/semantic acceptance. This delivery comes from an
isolated worktree and did not run those steps:

- `docs/OPERATING.md` reserves `make stack-up` and the shared Compose project, ports, volumes
  and image tags for the main checkout. Building from a worktree would retag the shared
  backend/edge images and could replace the main stack's code; no stack was started or
  rebuilt from this worktree.
- The plan's live budget was not approved for this run, and the live stack currently in the
  main checkout is on an older image (`0.8.0`) without this change. No live retrieval was
  sent; spend is USD 0.00.
- No live query was run against LightRAG, and no document was uploaded, approved, edited or
  withdrawn.

To finish the plan's step 5 on the main checkout:

1. Apply/merge this worktree's change into the main checkout and run `make verify` there.
2. Run `make stack-up` to rebuild and start the built images (the edge serves the SPA at
   `https://localhost:8443/`); ensure the synthetic fixtures are approved and indexed.
3. With a `search:use` account and the approved small budget, open
   `https://localhost:8443/retrieval`, run one known query with graph included, and verify
   canvas/list parity, node and relationship details, source links, zoom/fit/reset, a second
   query replacing the first graph, and responsive captures at the seven widths.
4. Record in this report the exact query, returned/dropped counts, commands, image versions,
   screenshots and actual usage/spend, without credentials or private corpus content.
5. Stop for the `[human]` review of phone, tablet, desktop and large-screen captures plus the
   live interaction, and record acceptance of the visual design, graph semantics and
   accessible list alternative.

This worktree's Playwright captures in `docs/screenshots/retrieval-graph/` and the handbook
assets are rendered from mocked, contract-shaped API responses against the worktree's app
(the same practice as `web/tests/e2e/design-acceptance.spec.ts`); they are evidence of the
UI and its states, not live-corpus evidence.

## 6. Deviations and follow-ups

- The plan expected `docs/openapi.json` and `web/src/lib/openapi.d.ts` to stay unchanged;
  they do (`make openapi-check` and the `web-check` drift check pass).
- The plan's expected change set did not list `AGENTS.md` or `handbook/content/index.md`;
  the status line and index link keep the repository's own guidance current. The approved
  task plan `docs/PLAN_RETRIEVAL_GRAPH.md` is not part of this commit: the main checkout
  already carries the identical file untracked, which blocked the first delivery apply
  (conflict recovered by leaving the plan out of the commit; the main checkout's untracked
  copy is unchanged).
- The plan's step 3 asks for "maximum API-sized graph"; the browser fixture uses 100 entities
  and 100 relationships (the maximum `top_k = 100` request size). A future whole-corpus
  explorer would need its own contract, bounded traversal and filtering design; none was
  added here.
- The duplicate-entity merge and the `<SEP>` display limitation are recorded in the handbook
  and D156 so the adapter's identity and loss behaviour are explicit.
