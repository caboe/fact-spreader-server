# Operating Fact Spreader

## Requirements

Docker with Compose v2, a browser, and an approved provider key. The default stack is
Postgres + pgvector/AGE, Redis, the FastAPI backend, one or more workers, stock LightRAG
v1.5.0 and a Caddy edge that serves the static SPA. The local stack binds only to loopback.

## First start

```bash
cp .env.example .env       # fill secrets; never commit this file
make install               # uv sync --frozen and pnpm install --frozen-lockfile
make stack-up              # build and start everything
```

Open <https://localhost:8443> (Caddy internal CA: accept the certificate warning in
development). With a fresh volume, complete the wizard: setup token from `.env`, admin
account, TOTP, organization and budget, provider test, chat/embedding models, moderation
test. The wizard is the supported path; `make bootstrap` remains the CI/automation path and
creates the instance, admin, providers/models and a smoke API key without the wizard. Once
the admin has confirmed TOTP, `/setup` is administrator-only; sign in as the admin to
continue.

The embedding provider is an operator choice; the stack bundles no model. The setup
wizard accepts a hosted OpenAI-compatible endpoint or a local Ollama service. The
project's Hetzner VPS deployment uses OpenRouter's `baai/bge-m3`; local Ollama is only
an option. After the first index, changing the embedding model or its dimension is an
explicit re-index ([PROTOCOL §12.4](../PROTOCOL.md#124-embedding-and-figure-model-lock)).

Then submit a first document (`/submit`), approve it in `/editorial`, wait for indexing and
run a check on `/`. The check must cite only approved documents. A duplicate the queue
detects links to the document that already holds the content; while it has not entered the
corpus it can be deleted from the batch table or the editorial detail pane. An approved
document must be withdrawn instead, so LightRAG and the provenance of past results stay
consistent.

Users create their own API keys from the account menu under **API keys**. The page shows the
full `fc_live_…` token once, lists only the user's keys, and supports immediate revocation.
A key may carry an optional **monthly LLM budget**; it can only tighten the user and instance
ceilings. The gateway attributes calls to the key and returns `429 budget_exceeded` when the
key's attributed spend reaches it. The key list shows month-to-date spend, remaining
headroom and a red exhausted state, so the budget is visible without opening usage. Corpus indexing runs under the service's LightRAG
identity and is not charged to a key. `make cli` / `app.cli create-api-key` remains the
bootstrap and automation path; it prints the same token once. Key management requires a
browser session and completed TOTP where the account needs it, so an API key cannot create a
successor after revocation.

The admin **Users** page edits each user's monthly LLM budget and shows the current value.
The user budget is the middle ceiling between the instance and the key/role limits; the
gateway enforces it before every paid call, and changes are audited as
`user_budget_changed`.

The curation page's **Persona preview** renders a fixed housing sample through the real
renderer. It does not run retrieval or verification and creates no archive entry, but it
charges one render and one judge call, so the gateway budget still applies.

## Health and logs

```bash
make stack-logs
curl -k https://localhost:8443/healthz
curl -k https://localhost:8443/readyz
docker compose ps
```

Caddy does not write access logs by default. Backend logs are structured JSON with request
ids and contain no claim text, prompts or provider secrets. `/metrics` is not exposed; the
edge returns `404`, and `/internal/*` is never proxied.

## Updating a released installation

On a Linux x86-64 checkout with a local Docker daemon, first run `make update-check` to
select the newest stable release and check the candidate without changing anything. The
interactive `make update-latest` then takes the maintenance window, waits for the current
worker job, verifies a database backup, switches checkout and `APP_VERSION` together, and
checks the reported version and readiness. It never uses `make stack-up` or restores a
database after a new backend was started. The handbook's installation page describes the
preconditions, the backup copy and the manual rollback decision; `docs/RELEASING.md`
describes how the image tags are pinned per release.

`make stack-smoke` is the Phase 1 acceptance, and its canonical claim is calibrated against
`tests/fixtures/corpus`. Run it against a disposable stack seeded with `make seed-fixtures`,
not against a production stack holding a different corpus: retrieval legitimately returns
other passages there, so a different verdict is not a regression. The tool refuses a stack
with more than 40 approved documents before any model call; `--allow-other-corpus` overrides
the guard for an explicit experiment. Use the evaluation set and `docs/EVALUATION.md` to
measure a production corpus.

## Handbook

Every instance serves the user handbook at <https://localhost:8443/handbook/>. It is built
from the same commit as the application and bundled into the Caddy image, so help works
without internet access. A change under `handbook/content/` does not reach a running
instance by itself: rebuild the edge and recreate its container (`make stack-up`, or
`docker compose build caddy` followed by `docker compose up -d --no-build caddy`).
Restarting the existing container is not enough, because the handbook is copied into the
image at build time. The pages carry `X-Robots-Tag: noindex`, and unknown handbook paths
return the handbook's own 404 page. The source is `handbook/`, the build is in `site/`, and
`make site-check` verifies it. The public site is the same handbook plus a landing page;
`.github/workflows/site.yml` deploys it when GitHub Pages is enabled.

## Indexing concurrency

The default Compose deployment runs two worker replicas (`deploy.replicas: 2`), and LightRAG
processes up to two inserts in parallel (`MAX_PARALLEL_INSERT=2`, `MAX_ASYNC=4`). Each worker
claims one job at a time. A 20-document run measured about 1.5x the one-worker throughput
with no failures (DECISIONS.md D74); per-job latency rises, so this is a throughput setting,
not a latency one.

`docker compose up -d --scale worker=N` overrides the replica count for that run;
`docker compose stop worker` stops all replicas. The editorial indexing panel counts active
documents, not workers.

A restarted index job first removes any old LightRAG source for the same document version.
LightRAG serialises deletes against inserts and can answer a delete with `status: busy`; the
client waits for the pipeline to go idle and retries, and it waits out the short window in
which the deleted source is gone but the background delete still owns the slot. It retries
only the transient 409 responses; a same-name conflict is reported instead of retried. The
old source must be gone before the reinsert, so a restart can take longer than a first
index (DECISIONS.md D83).

A document whose latest index job failed is listed in the editorial "Aborted indexing"
panel and can be restarted there with **Restart indexing**, the same path used for an
abandoned `indexing` job. A failed parse has no index job and remains under the batch retry
path.

## HTTPS

The bundled Caddyfile uses `tls internal` for developer machines. For a real deployment,
change the site address in the Caddyfile you deploy (the shipped file is
`deploy/caddy/Caddyfile`; the handbook copies it to `/etc/fact-spreader/Caddyfile`) to the
public hostname and remove the `tls internal` line; Caddy obtains a Let's Encrypt
certificate automatically. An IP-only instance is possible: a public IP needs Let's
Encrypt's short-lived profile (the only profile that issues IP certificates), while a
private IP uses Caddy's internal CA and browsers warn. Keep the `/internal` and `/metrics`
blocks. The SPA, `/api`, `/v1` and server-sent events are all served by the same edge; do
not expose the backend port publicly. Keep a `localhost:443` site block that answers
`/healthz`, or the shipped container healthcheck marks the edge unhealthy, and mount
Caddy's `/data` and `/config` directories so certificates survive container replacement.
The handbook's [Install on a Linux server](../handbook/content/operating/install-linux.md)
page has the complete production procedure.

## Extraction quality flags

Three extraction improvements are available:

- `HTML_MAIN_CONTENT_ENABLED` (default false): use Trafilatura for the HTML article,
  recover dropped article prose, and fall back to the legacy parser when the result is
  empty or much shorter. Tables are kept. The 2026-11-28 ten-page review supports enabling
  it; the reviewed instance sets it to true.
- `URL_PDF_TABLES_ENABLED` (default false): append table Markdown from a fetched URL PDF.
  This is the table-only pipeline; figure vision remains disabled for URLs. The
  real-document benchmark found noisy tables and no coverage gain, so it remains false
  here.
- `PDF_OCR_ENABLED` (default true): transcribe scan-only PDFs with the configured vision
  model. A document counts as scan-only when at least 80% of its pages have fewer than
  `PDF_OCR_MIN_CHARS` (default 200) characters of selectable text; up to
  `PDF_OCR_MAX_PAGES` (default 10) pages are transcribed. Requires `VISION_ENABLED=true`;
  without a vision model the fallback is skipped. OCR adds the `ocr_transcription` warning
  and records `pypdf+vision-ocr` plus the page count in the version provenance. In the
  editorial queue, an `ocr_transcription` warning means the editor must compare the text
  with the original before approval; it is not a reason to skip review.

Set a variable to `true` or `false` in `.env` and restart `backend` (and `worker` when the
worker also parses documents). The fixtures and measured trade-offs are in
`docs/EXTRACTION_BENCHMARK.md`; the defaults are those listed above and in `.env.example`.

`FOUR_EYES_ENABLED` is the deployment default for the four-eyes approval rule. The admin
**Four-eyes approval** checkbox stores an instance value; once saved, it wins over the
environment and every change is audited. An instance that never saved the setting keeps
following the environment.

The gate minimum is also an instance value, not an environment variable: the minimum source
grade a passage needs to count toward the gate (`A`–`D`, default `B`) is stored in the
database and set in the setup wizard's organisation step or later under
**Admin → Settings → Evidence gate**. Every change is audited as
`gate_min_quality_changed` with the previous value and an optional note, and the API and the
worker read the stored value without a restart. On the automation path, `make bootstrap`
passes an optional `BOOTSTRAP_GATE_MIN_QUALITY` to `app.cli bootstrap --gate-min-quality`;
without it the instance keeps `B`. A change re-gates nothing by itself: stored results keep
the `gate.min_quality` they were computed with until they are re-checked, and the semantic
cache is scoped by the value.

Direct indexing is an instance mode plus a per-account flag, also stored in the database
and never an environment variable. An administrator sets the mode through
`GET`/`PUT /v1/config/direct-index`, the setup wizard's organisation step or
`app.cli bootstrap --direct-index`; the account flag is set through
`PATCH /v1/users/{id}` with `direct_index_allowed` and requires `config:manage` in
addition to `users:manage`. The mode is off by default and no account starts enabled.
Four-eyes suspends the effective mode without clearing the stored value, and the account
needs TOTP and `documents:submit` before it can direct-index. Turning the mode or the flag
off, or resetting TOTP, stops new direct approvals immediately; approved or queued documents
keep their index jobs. A local direct approval is exported to peers as `editor` until the
federation protocol adds a `direct` value. See PROTOCOL §8.5 and D155.

## Operations overview

The admin overview shows the number of documents currently indexing, the number whose
latest index job was aborted, and the remaining instance budget. The two indexing cards
link to the editorial queue; the budget card links to the settings page. The budget card
turns red when the remaining amount is at most 10% of the ceiling or USD 1, whichever is
larger. These are read-only signals; there is no webhook or email channel.

## Audit log

The admin **Audit log** page lists who changed what and when: approvals, rejections,
re-indexes, retention runs, four-eyes, gate-minimum (`gate_min_quality_changed`),
direct-index (`direct_index_changed`, `user_updated` with `direct_index_allowed` and
`document_approved` with `approval_method = "direct"`) and budget changes, API-key events
and setup. Filter
by action, actor or object type; the table pages through the newest entries first. Detail
keys that look like secrets (`password`, `secret`, `token`, `hash`, bare `key`) are removed
before the response; document content is never part of an audit row. Rows follow the audit
retention period (one year) from PROTOCOL §15. Date filters narrow the table; **Export CSV**
and **Export JSON** download the same filtered rows (at most 10,000), with a
`X-FS-Export-Truncated` header if the result was capped. CSV cells that would start with
`=`, `+`, `-` or `@` are prefixed with a quote to prevent spreadsheet formula injection.

## Backup and restore

Uploaded originals, fetched URL bodies and approved text live in the application database
(`document_versions.raw_bytes` and `content_md`); LightRAG is derived and can be rebuilt
from approved documents. Documents submitted before 24 November 2026 predate raw-byte
retention and have only their parsed text; their originals cannot be restored from a
backup.

```bash
make backup                    # backups/<timestamp>/app.dump + summary + SHA256SUMS
make backup-test [BACKUP]      # restores into a disposable project, reindexes, runs a check
```

The backup summary records `documents`, `users`, `raw_versions` and `raw_bytes`.
`backup-test` compares the restored raw-version count with the summary and reports it
before running the check, so a dump that silently lost originals fails the test.

After a successful dump, `backup.sh` records the timestamp, counts, commit and dump
checksum in the settings table. The admin **Backups** panel shows that metadata; it never
reads the backup files. A failed status write only prints a warning, because the dump is
already complete.

`backup-test` uses a separate Compose project (`fs-backup-test-*`), alternate ports and
throwaway volumes, restores the dump, starts the stack, rebuilds the corpus from approved
documents and runs one real check. It never touches the running project. The app does not
record restore-test results; keep the terminal output with the backup. Keep `backups/` off
the repository (it is git-ignored) and copy it to durable storage.

## Re-index

Changing an embedding, extraction, vision or figure-description model is an explicit,
confirmed re-index (`/admin/reindex` or `POST /v1/config/reindex`). The worker rebuilds
LightRAG from approved documents. Re-index after a restore if the LightRAG volume was not
backed up. During a re-index, checks keep reading the current corpus.

## Retrieval

`/retrieval` shows what stock LightRAG returns after the same relevance cut a check applies
(PROTOCOL §5.4, DECISIONS.md D68): every passage carries its similarity score, and the page
reports the floor, the margin, the best score and how much the cut removed. Three settings
decide what a check can see.

`hnsw.ef_search = 200` is set on the `lightrag` database at init. pgvector's default of 40
let the HNSW scan reach only part of the index (measured: 17 of 28 chunks), so a relevant
passage could be missing from checks. A volume created before this setting needs it once,
followed by a LightRAG restart so the connection pool opens fresh sessions:

```bash
docker compose exec -T postgres psql -U factspreader -d lightrag \
  -c "LOAD 'vector';" -c "ALTER DATABASE lightrag SET hnsw.ef_search = 200;"
docker compose restart lightrag
```

Use `POSTGRES_USER` and `LIGHTRAG_DB_NAME` from `.env` if you changed them. `LOAD 'vector'`
is required in that session: without the extension loaded, PostgreSQL does not know the
parameter and rejects the `ALTER`.

LightRAG 1.5.8 also reads Apache AGE's own catalog (`ag_graph`, `ag_label`) while it
ensures the graph exists. The init script grants `SELECT` on both; a `lightrag` database
created before that grant makes the LightRAG container exit with `permission denied for
table ag_graph` and restart in a loop. Apply it once and restart LightRAG:

```bash
docker compose exec -T postgres psql -U factspreader -d lightrag \
  -c "GRANT SELECT ON ag_catalog.ag_graph TO lightrag;" \
  -c "GRANT SELECT ON ag_catalog.ag_label TO lightrag;"
docker compose restart lightrag
```

The relevance cut keeps a passage whose cosine similarity to the statement (or query) is at
least `RETRIEVAL_RELEVANCE_FLOOR` (default 0.40) and within `RETRIEVAL_RELEVANCE_MARGIN`
(default 0.15) of the best candidate. The values were calibrated for `bge-m3`; with another
embedding model the similarity scale is different, so recalibrate them on a stack seeded with
`make seed-fixtures` (docs/EVALUATION.md) before changing the model. Passage vectors are
cached in the `chunk_embeddings` table; deleting its rows is safe and only costs re-embedding.
If the embedding provider is down, checks, research and `/retrieval` fail with
`retrieval_unavailable` instead of returning uncut passages.

LightRAG's own `COSINE_THRESHOLD` stays at its stock 0.2. It applies to chunks, entities and
relations alike, and their score distributions differ (D66), so it cannot do this job.

The page and `POST /v1/retrieval` default to `LIGHTRAG_RAW_TOP_K=10` and
`LIGHTRAG_RAW_CHUNK_TOP_K=20`, separate from the check pipeline's `LIGHTRAG_TOP_K=40`.
Keep the diagnostic graph breadth lower: entities and relations are charged against the
same context budget as the passages, so a wider graph removes passages from the response
(measured: 16 passages at 40, 20 at 10).

## Retention and budgets

```bash
make retention            # redact old contexts, roll usage into monthly aggregates
docker compose exec -T backend python -m app.cli retention --dry-run
make spend                # month-to-date spend and remaining instance budget
```

Retention is a scheduled operator job; it does not delete results, only old contexts,
job events, terminal jobs and audit entries beyond their periods. Usage detail is rolled up
first. The audit log follows PROTOCOL §15 (one year, `AUDIT_RETENTION_DAYS=365`). The admin
**Policies, retention and budgets** page also shows the due counts and last run, and can
start a dry run or a real run; a run started there is audited under the operator's user id.
The same page edits the **instance monthly budget** and the role ceilings; role and user
limits can only tighten the instance ceiling. Budgets are enforced before every model call;
an exhausted budget fails closed.

## Upgrade

1. Back up first (`make backup`).
2. Pull the new tree and images (pinned in `docker-compose.yml` and `backend/uv.lock`).
3. `make verify` on the new tree.
4. `make stack-up`; migrations run in the backend entrypoint.
5. Run `make backup-test` against the backup, then a check and the eval set.

The database schema is migrated forward by Alembic; there is no automatic downgrade. To go
back, restore the backup into a fresh volume.

## Clean start

```bash
make stack-down
docker compose down -v        # deletes volumes; asks nothing, be sure
make stack-up
```

Then use the wizard. A clean start is the acceptance path in `docs/PHASE_9_REPORT.md`.

## Releases and upgrades

A release is a `vX.Y.Z` tag; the images are published to GHCR as
`ghcr.io/<owner>/<repo>/{backend,edge}` and `postgres-age-pgvector`. Compose uses those
coordinates and `APP_VERSION` selects the release (PostgreSQL uses tag `16-<version>`;
Redis and LightRAG are digest-pinned), so a deployment can run the tagged build instead of
a local one. On Linux x86-64 with a local Docker daemon, use the updater:

```bash
make update-check    # read-only readiness and target check
make update-latest   # confirmed maintenance window, backup, switch, verification
```

Upgrading from a release that predates the updater (before 0.13.0) is manual once; the
manual procedure behind the updater is:

```bash
make backup                            # the dump is the rollback
git fetch --tags origin
git checkout v0.13.0                   # check out the target release
# set APP_VERSION=0.13.0 in .env
docker compose pull                    # released images from GHCR
docker compose up -d --no-build        # recreates from pulled images; never builds
curl -k https://localhost:8443/healthz # must report the new version
```

`make stack-up` builds from the checkout and is the development path; it would tag local
code with the release number. The backend entrypoint applies `alembic upgrade head`, so the
backup is taken before the upgrade, never after. `docs/RELEASING.md` has the release
checklist, the changelog rule and the two changes that need an explicit step (a corpus
model change needs a re-index; publisher and methodology list changes are versioned with
the release).

## Fast development loop

The built images are the acceptance path; they are not the editing path. While a change is
in progress, use the loop that matches it and rebuild the images once at the end
(DECISIONS.md D115).

| Change | Inner loop | Typical turnaround |
| --- | --- | --- |
| Backend logic | `make verify-fast`, or `make test PYTEST_ARGS="tests/unit/test_gate.py"` / `PYTEST_ARGS=--lf` | seconds |
| Backend against the live stack | `make dev-up` once, then edit; uvicorn and the workers reload | about 1 s per save |
| Web UI | `make web-dev`, open <http://127.0.0.1:5173> | instant (hot reload) |
| One browser flow | `make web-e2e E2E_ARGS="tests/e2e/<spec>.spec.ts"` | one spec instead of the suite |
| Integration tests | `make test-integration PYTEST_ARGS="tests/integration/test_api.py"` | a subset instead of 40 s |

`make verify-fast` runs format check, lint, mypy, the unit tests and the OpenAPI drift check,
without containers. `make verify` remains the gate before a commit, and the full `make
web-e2e` plus `make stack-up` remain the live evidence.

**Backend dev overlay.** `make dev-up` starts the same stack with `compose.dev.yml` on top.
Backend and workers keep their images, ports, users and secrets, but run the checkout's
`backend/app`, `backend/alembic`, `methodology/`, `PERSONAS.md` and the fixture corpus from
read-only bind mounts. uvicorn reloads on a change under `backend/app`; the workers restart
through `watchfiles`, which sends SIGINT and waits up to 30 s for the current job before it
kills the worker (an index job killed that way appears under "Aborted indexing" and is
restarted there). Three changes still need a step:

- a new migration: `make migrate`;
- a dependency change (`backend/uv.lock`): `make dev-up` again, which rebuilds the image;
- a change to `methodology/` or `PERSONAS.md`: `docker compose restart backend worker`,
  because they are read at start.

`make stack-up` returns to the built images: Compose sees the different command and mounts
and recreates backend and workers. Do that before recording live evidence; a result from
the overlay is not evidence for the image. The overlay mounts the checkout it is started
from, so `make dev-up` belongs to the main checkout like `make stack-up`.
`make compose-check` keeps the overlay narrow: only `backend` and `worker`, only `command`
and read-only bind mounts from inside the repository.

**Web dev server.** `make web-dev` serves the SPA from `web/src` with hot reload and proxies
`/v1`, `/api` and `/healthz` to the backend on `127.0.0.1:8000`, so it works against the
image stack and the overlay alike. The handbook (`/handbook/`) and the Caddy headers exist
only behind the edge on <https://localhost:8443>; a web change reaches the edge only through
`make stack-up`. Playwright uses the same port with `reuseExistingServer`, so a running
`make web-dev` is the server the end-to-end tests run against.

`.env.example` ships `APP_ENV=production` because the stack is a deployment: it marks the
session cookie `Secure` and refuses a placeholder `APP_SECRET_KEY`. For the plain-http
browser loop above, put `APP_ENV=development` in your own `.env`; that switches the `Secure`
flag off, and it is also the only case in which the bundled default `APP_SECRET_KEY` is
accepted. A key that contains a template placeholder is refused in every mode.

**Image rebuilds.** A change to `backend/app` rebuilds the backend image in about two
seconds. The dependency layer is keyed on the third-party requirements exported from
`uv.lock`, not on `pyproject.toml`, so a release bump of the project version no longer
reinstalls every wheel. Two builds at the same time wait for each other on the shared uv
cache mount (`sharing=locked`); start one build at a time.

## Parallel work in Git worktrees

Use a worktree for an isolated checkout, but keep **one** live stack: the one started from
the main checkout. `docker-compose.yml` fixes the project name (`fact-spreader`), the host
ports, the named volumes and the image tags, so a stack started from a worktree is not a
second stack — it is the same project with a different build. Its backend entrypoint runs
`alembic upgrade head` against the shared volume, `make stack-down` stops the instance you
are using, and a rebuild retags `ghcr.io/caboe/fact-spreader-server/backend:$APP_VERSION`,
so the next start of the main stack silently runs the worktree's code.

Set up the worktree with the untracked secret file and its own dependencies:

```bash
cp <main-checkout>/.env .env    # Compose needs it; never commit it
make install                    # backend/.venv, web and site node_modules
```

`make verify` then runs entirely inside the worktree. The unit and integration suites start
their own disposable Postgres through Testcontainers, the model and retrieval boundaries are
the deterministic fakes, and `migrate-check` uses a second throwaway container. No stack is
involved, so several worktrees can run it at the same time.

Run these targets only from the main checkout, because they act on the shared project or
its fixed loopback ports: `make stack-up`, `dev-up`, `stack-down`, `bootstrap`, `seed-fixtures`,
`stack-smoke`, `spend`, `retention`, `backup`, `schemathesis` and `eval-live`.
`make backup-test` and `make clean-start-test` are safe from a worktree: both create their
own Compose project with their own ports and volumes.

Live end-to-end evidence follows the same rule as the stack. Apply or merge the change into
the main checkout, rebuild with `make stack-up`, then run `make web-e2e` and
`make stack-smoke` there. Playwright proxies through a Vite dev server on a fixed port with
`reuseExistingServer`, so never start two end-to-end runs at once, not even from one
checkout: the second run silently tests the first one's code.

A second live instance is only justified for a throwaway experiment. Start it as its own
Compose project with an override for every published port, the way
`scripts/clean-start-test.sh` does, and give it empty volumes. Both stacks still share the
image tags, so build first and start the second stack with `--no-build`; otherwise the next
`make stack-up` in the main checkout replaces its code.

A worktree needs its own `backend/.venv`, `web/node_modules`, `site/node_modules` and
`.local` caches, roughly 1.5–2 GB. Remove it once the change is delivered instead of keeping
several around. If the worktree tool creates the delivery commit itself, amend it with
`git commit -s --amend --no-edit`: every commit in this repository carries a
`Signed-off-by` trailer.
