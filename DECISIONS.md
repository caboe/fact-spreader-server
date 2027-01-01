# Decisions

One short entry per non-obvious decision: what, why, alternatives rejected. Decisions, not
bug diaries. A new runtime dependency or a pinned image bump gets an entry here.

---

## D1 — Postgres-backed job queue, no second broker

**What:** pipeline jobs live in the `jobs` table and are claimed with
`SELECT … FOR UPDATE SKIP LOCKED`; SSE in Phase 2 reads durable state from Postgres.

**Why:** the job must survive backend and worker restarts, partial results must be durable,
and reconnecting clients must be able to rebuild the view. Postgres is already the source
of truth, so the queue adds no new failure mode.

**Rejected:** Redis Streams/arq (another durable store and a second thing to back up),
Celery (heavy, sync-first), a separate queue service (not justified at this scale).

## D2 — Stock LightRAG v1.5.0 pinned, Postgres all-in-one storage

**What:** `ghcr.io/hkuds/lightrag:v1.5.0`, configured only through documented environment
variables; `POST /query/data` for retrieval, never `/query` or `/query/stream`.

**Why:** hard invariant 7. The version is tested with the compose stack; `latest` is
forbidden. Postgres is already deployed for the app, so pgvector + AGE avoids a second
storage engine.

**Rejected:** a forked LightRAG (maintenance and drift), LightRAG's answer generation (it
would bypass our gate and citation rules), a separate vector database (not needed).

## D3 — Internal LLM gateway inside the backend

**What:** `/internal/llm/v1` is an OpenAI-compatible chat/embeddings/vision proxy with a
stable alias per role, one internal key per consumer, budget checks and usage events.
LightRAG points at it with `fs-extract` and `fs-embedding`.

**Why:** hard invariant 8; data-flow policy, budgets and usage must cover LightRAG's calls
too. A separate gateway service would add a deployment unit without adding a control we do
not already own.

**Rejected:** LiteLLM (a second budget/permission system, contrary to the redesign), direct
provider calls (bypasses usage and policy), a sidecar (same reason as separate service).

## D4 — Local multilingual embeddings via Ollama in this environment

**What:** the gateway resolves `fs-embedding` to `bge-m3` via Ollama's OpenAI-compatible
`/v1/embeddings`, dimension 1024. Production may point the same alias at any compatible
embedding provider.

**Why:** the embedding model must be multilingual and free of per-call cost for ingestion;
the agent environment has the model locally. The corpus locks the model and dimension.

**Rejected:** OpenAI embeddings (cost per ingestion, unnecessary), English-only embeddings
(violates cross-lingual retrieval), hashing vectors (not semantic, useless for LightRAG).

## D5 — Server-side sessions and hashed credentials

**What:** opaque session tokens stored hashed in Postgres, Argon2id passwords, API keys and
device tokens SHA-256 hashed and shown once. No JWTs. Internal gateway key from deployment
configuration.

**Why:** revocation is immediate; no signing-key rotation footgun; hard invariant 15.

**Rejected:** JWT access tokens (revocation needs a denylist anyway), bcrypt (Argon2id is
the current default), plaintext provider keys in `.env` at runtime (the bootstrap key is
encrypted in the database and the `.env` value is only used once).

## D6 — Fixture approval CLI in Phase 1

**What:** `python -m app.cli seed-fixtures --approve` creates a real approval record for the
synthetic fixtures and indexes them. It is the only Phase 1 corpus path and is replaced by
the editorial API/UI in Phase 4.

**Why:** Phase 1 needs real LightRAG content to prove the slice, but automatic approval is
forbidden. An explicit CLI flag with a recorded approver is a human decision, not an
automatic one.

**Rejected:** seeding on startup (automatic approval), bypassing the approval record
(loses provenance and would violate invariant 5), an in-memory fake corpus (not a real
slice).

## D7 — JSONB for the nested result payload in Phase 1

**What:** `results.statements`, `evidence`, `warnings` etc. are Postgres JSONB, validated by
Pydantic at write and read; document/passage/usage/audit rows are relational.

**Why:** the result is an immutable, versioned document; normalising every citation and
section before the UI exists adds migrations without a query need. Archive search and
semantic cache are added in Phase 3 with the queries that need them.

**Rejected:** a table per section (premature), a document store (another system), storing
only rendered text (violates substance/style separation).

## D8 — Deterministic fakes in the regular suite, live smoke separately

**What:** unit and integration tests inject a fake LLM client and a fake LightRAG client.
The real stack is exercised by `make stack-smoke` and `make eval-live` only.

**Why:** no network calls or live spend in the regular suite (AGENTS.md); the fake boundary
is the same interface the gateway uses, so the wiring is still tested.

**Rejected:** recorded provider responses in Phase 1 (not captured yet; Phase 9 adds the
record/replay fixtures), monkeypatching HTTP internals (brittle, tests less than the
contract).

## D9 — Pinned Postgres image built from source extensions

**What:** `deploy/postgres/Dockerfile` builds Postgres 16.6 with pgvector 0.8.0 and Apache
AGE 1.5.0-rc0 for PG16, and initialises the `app` and `lightrag` databases.

**Why:** LightRAG's Postgres storage needs both extensions; a maintained prebuilt image was
not available with the required pins. The image is rebuilt deliberately, not pulled from
`latest`.

**Rejected:** runtime extension installation (slow, non-reproducible), a separate graph
database (LightRAG's Postgres backend is the documented all-in-one path).

## D10 — No Caddy in Phase 1

**What:** Phase 1 exposes the backend on `127.0.0.1:8000` and LightRAG on
`127.0.0.1:9621`; Caddy and HTTPS arrive in Phase 9 with the web app.

**Why:** the slice is an API proof; adding TLS before there is a browser client adds a
certificate failure mode to the first vertical slice. No non-loopback exposure.

## D11 — Deterministic sexual-minors floor in front of the classifier

**What:** a narrow regex guard blocks explicit sexual content involving a minor before the
configured LLM classifier runs. It is not configurable and is recorded as
`hard_floor:sexual_minors`.

**Why:** hard invariant 13 makes this category an absolute block. A provider-side refusal or
a cautious classifier returned `allow` for a clearly explicit test string during Phase 1;
relying on the model alone would make the absolute rule probabilistic. The guard is narrow
so that legitimate discussion of child abuse and prevention remains checkable.

**Rejected:** relying only on the LLM classifier (observed false negative), keyword-blocking
every mention of minors plus abuse (over-blocks legitimate claims), making the floor an
operator setting (violates the invariant).

## D12 — Synthetic fixture documents get a document-level quality override

**What:** during `seed-fixtures --approve`, a document whose publisher starts with
`Example ` (the synthetic corpus deliberately avoids impersonating real institutions) gets
grade `A` with `source_quality_basis.source = document_override` and entry
`fixture-corpus`.

**Why:** the shipped publisher list correctly refuses to grade non-existent publishers.
Without an override, the fixture corpus could not exercise the gate or the canonical
misleading case at the minimum quality `B`. The override is recorded on the document, is
visible in every provenance, and does not touch the shipped list.

**Rejected:** adding fake publishers to `methodology/publishers.json` (pollutes production
data), lowering the gate for the whole instance (weakens the invariant), changing the
fixture publishers to real institutions (implies a false attribution even with the FIXTURE
banner).

## D13 — Verification output budget and invalid-output retry policy

**What:** the verification/audit call gets an 8,000-token output budget. A model output
that twice fails schema/evidence-id validation fails the job after the client's one repair
attempt; the worker does not retry that class of failure.

**Why:** the first live run used 3,500 tokens, all consumed by the model's reasoning, and
returned an empty content string. Retrying it three times produced no new information and
cost tokens. The budget leaves room for the structured JSON; the client already makes one
repair attempt, so a further worker retry is noise for a non-transient failure.

**Rejected:** silently treating empty output as `insufficient_evidence` (hides a provider
failure), disabling reasoning (not a documented provider switch), using a larger premium
model for every check (cost).

## D14 — Phase 1 rejects unavailable features explicitly

**What:** file, URL and image input, fast/sync mode, persona rendering and conversation
context return `422` with a specific code in Phase 1 instead of being accepted and silently
ignored.

**Why:** a client that sends context or a fast flag must not receive a result that looks as
if the feature was used. The Phase 2 work is visible in the API contract and in the plan.

**Rejected:** accepting and ignoring unsupported fields (silent behaviour change), returning
`501` for the whole endpoint (blocks the working slice), implementing a half-parser for
files without the shared ingestion path.

## D15 — Persona renderings are released only after two independent checks

**What:** every narrative passes deterministic checks (citation IDs, second-person rules
for impersonal personas, question limits, bottom-line and verdict-label rules, unbacked
pattern names) and a judge call. The free-text judge `issues` list is used only when the
judge reports `passed = false`; the explicit violation lists still fail a narrative that the
judge marked passed. A failed first attempt is re-rendered once; a second failure uses the
deterministic template and records `consistency_fallback`. The output is then moderated;
a hit replaces it with the template and records `output_moderation_replaced`.

**Why:** hard invariant 3 and 12. The first live judge run returned advisory issues with
`passed = true`; treating those as failures made every persona fall back. The explicit
violation fields are the contract; free-text advice is not a failure. The final rendering
is stored with the result, keyed by persona, so a GET can return exactly what was checked.

**Rejected:** streaming token-by-token before the judge (violates checked streaming),
trusting the judge's `passed` alone (misses deterministic address-mode and citation errors),
showing the failed narrative with a warning (violates style-never-substance and safety).

## D16 — Rendering and judge output budgets are 8k/6k tokens

**What:** the narrative call gets 8,000 output tokens and the judge 6,000; the OpenAI
adapter forwards `max_tokens`/`max_completion_tokens` only as a lower rendering limit.

**Why:** the provider's reasoning tokens count against the output budget. A 1,600-token
render budget produced an empty content string twice in the live OpenAI test. The
verification call already needed 8,000 for the same reason.

**Rejected:** a premium model for rendering (cost without a quality need), disabling
reasoning (not a documented switch), treating empty content as a successful template
(hides a provider failure).

## D17 — The OpenAI adapter waits on the same durable job

**What:** `/v1/chat/completions` creates the same check job as the native endpoint, polls
its durable state, and only then emits the response or the first SSE chunk. The persona
narrative is fully rendered and checked by the worker before the first content delta.
The adapter accepts exactly one user message in Phase 2; further history returns a clear
`context_not_supported` error.

**Why:** one pipeline, one gate and one result; no second code path with different verdicts.
The checked-streaming invariant requires the substance first and the narrative only after
the check. Accepting history and silently ignoring it would change the meaning of a check.

**Rejected:** a synchronous in-request pipeline (duplicates the worker path and loses
durable partial results), token streaming straight from the provider (unchecked text), a
separate OpenAI pipeline (contract drift).


## D18 — URL checks use a guarded reader and pypdf for PDFs

**What:** a URL submitted for checking is resolved, every resolved address must be public,
redirects are re-validated, the body is capped, HTML is converted to text with the standard
library and PDF text is extracted with `pypdf`. The extracted text becomes the check input;
the URL is provenance in the result and is never ingested.

**Why:** hard invariant 14 (SSRF), the check/corpus separation, and a dependency-free HTML
path. `pypdf` is a small, pure-Python reader that covers the Phase 2 URL case without
pulling Docling's full parsing pipeline into the API process; Docling takes over document
ingestion in Phase 4.

**Rejected:** fetching without resolution checks (SSRF), trusting redirects (redirect
SSRF), a headless browser (execution risk and weight), implementing PDF extraction by hand
(error-prone), adding Docling to the check path before Phase 4 (startup and image cost).


## D19 — Statement events are durable rows, written outside the pipeline transaction

**What:** the pipeline calls an optional `on_statement` callback after each statement; the
worker writes a `job_events` row in a short separate transaction. SSE polls those rows,
replays from `Last-Event-ID`, then emits the result and done events. Cancelling is allowed
only while a job is queued.

**Why:** partial results must survive a reconnect and must not disappear if the final
transaction rolls back. A separate short transaction keeps the pipeline's own transaction
intact and makes the event log the durable source for replay. A running job is not killed
mid-statement; the API refuses to pretend otherwise.

**Rejected:** Redis pub/sub (lost on disconnect), holding the request open with no replay
(no reconnect), writing events inside the pipeline transaction (invisible until commit),
killing a running job without a checkpoint (partial state and half-written files).


## D20 — File checks use the multipart form on the same path, with pinned readers

**What:** `POST /v1/factcheck` accepts `multipart/form-data` with a JSON `payload` part and
one `file` part. PDF uses `pypdf`, DOCX uses `python-docx`, HTML uses the standard-library
extractor, and text/Markdown decode directly. The extracted text is the check input; the
filename, media type and size are provenance. Image files are rejected until the vision
path is wired.

**Why:** the protocol names this endpoint for files, and the check/corpus separation means
the bytes are never ingested. The two pinned readers cover the Phase 2 formats without
pulling Docling into the API process; Docling takes over document ingestion in Phase 4.

**Rejected:** a separate upload path (contract drift), base64 in JSON (memory and size
handling), accepting images without a capable tested vision model (silent failure), adding
Docling to the check request path (startup and image cost).


## D21 — Image input is sanitized with Pillow and read by the vision alias

**What:** image uploads are decoded, EXIF-transposed, stripped of metadata by re-encoding to
PNG, pixel-capped and sent as a data URL to the configured `fs-vision` alias through the
gateway. The vision result is text + description + labels; the normal extraction and gate
then run. The result carries `input.type=image` and the warning
`image_authenticity_not_checked`. Image files are rejected when the model call fails.

**Why:** the vision model is mandatory from the start (PURPOSE §3.10); the image is subject
matter, never evidence; metadata can carry personal data; a silent fallback to text-only
would claim a check that did not happen. Pillow is the smallest pinned library for the
sanitization and dimension cap.

**Rejected:** passing original bytes with EXIF to the provider, checking authenticity
(explicitly out of v1), using the chat model for images (no tested vision capability),
storing the image bytes in the job payload or corpus.


## D22 — Device tokens and feedback are first-class rows, not API-key aliases

**What:** the extension receives a `fc_dev_` token with an explicit permission subset
(default `claims:submit`), stored hashed and revocable; the effective permissions are the
intersection with its owner's. Feedback is one row per user and result, upserted, with
counts and the caller's own value in the claim detail.

**Why:** a device token must not be a long-lived full API key, and revocation must be
immediate. Feedback is content-adjacent and belongs to its author; a unique row prevents
double counting while allowing a user to change their assessment.

**Rejected:** reusing API keys for the extension (too broad), storing device tokens in
plaintext (hard invariant 15), a feedback table per kind (three columns and no single
upsert), anonymous feedback (no author to scope or delete).


## D23 — Conversation context is data; translations are labelled and never evidence

**What:** the last user message is the check input; earlier messages are stored as context
and included in a delimited block for extraction. A deterministic turn heuristic marks a
repeated or follow-up claim; there is no second pipeline. Non-response-language evidence is
translated once in a single structured call; `passage` remains authoritative and the
translation is marked machine-generated. A failed translation leaves the original and adds
`translation_unavailable`.

**Why:** context can resolve scope, but it must not become an instruction or a second claim.
Translations are display/judge context only (PURPOSE §3.9); the evidence hash and citations
still refer to the original. A translation failure must not fail a check that can be decided
from originals.

**Rejected:** asking the model to decide which prior message to check (turn routing as an
LLM verdict source), treating a translation as a citable passage, failing the whole check
when translation is unavailable.

## D24 — The judge sees a longer excerpt and judges support by meaning

**What:** the consistency judge receives up to 1,800 characters per evidence item (not 500)
and is instructed that a faithful paraphrase with a valid citation is supported. The
rendering is still rejected if the judge reports a concrete unsupported citation, an
uncited factual sentence, a verdict contradiction, an unbacked pattern or an unlabeled
translation.

**Why:** the live persona matrix exposed false `unsupported_citations` on a correct
Analyst narrative; the judge was answering from a truncated excerpt. The first live
canonical run after the change passed on attempt 1 with no fallback. The explicit violation
fields remain authoritative; this does not relax the substance rules.

**Rejected:** accepting every citation the model emits (violates invariant 3), removing the
judge, truncating the evidence further to save tokens (caused the false negative).


## D25 — A research summary is withheld unless an independent judge supports it

**What:** the summary model writes cited sentences; code then checks that every sentence
has at least one citation from the response, enforces a short quotation limit on
`metadata_only` sources, and sends the sentences with their cited passages to `fs-verify`
as a consistency judge. The judge checks meaning-level support, verdict/crime/motive
invention, loaded-term adoption and quotation marking. Any failure, judge outage or timeout
returns the lists with `summary=null` and a warning (`summary_consistency_failed` or
`summary_timeout`); there is no retry that strips citations.

**Why:** citation syntax alone does not prove support. Invariant 4 requires attribution and
no assertion, and PROTOCOL §5.2 names the judge explicitly. Failing closed keeps an
unchecked synthesis out of the research surface.

**Rejected:** releasing a syntactically valid summary without the judge, deleting citations
until the judge passes, returning a partial summary, treating a judge outage as a pass.

## D26 — Output moderation distinguishes quoting a claim from asserting it

**What:** the output-moderation call adds a purpose-specific instruction: a fact-check
narrative may quote or describe a discriminatory claim in order to explain why it is
misleading; `discriminatory_generalization` is flagged only when the narrative itself
endorses or asserts the generalization. On any hit the narrative is still replaced by the
deterministic template; the `sexual_minors` hard floor is unchanged.

**Why:** the live German Analyst rendering passed the deterministic checks and the
consistency judge, but output moderation replaced it as `discriminatory_generalization`.
The English rendering passed, so the classifier was reacting to the topic rather than to
an assertion. A fact checker must be able to attribute the claim it refutes. The safety
consequence stays: a flagged narrative is still removed, never released.

**Rejected:** disabling output moderation, exempting a category from replacement, letting
the model keep a narrative that asserts the generalization, changing the hard floor.

## D27 — The LightRAG keyword role is bound to the gateway explicitly

**What:** `deploy/lightrag/lightrag.env` now sets `KEYWORD_LLM_BINDING=openai` with the
gateway host and `fs-extract`, and compose injects `KEYWORD_LLM_BINDING_API_KEY`. The
startup log lists extract, keyword and query roles as `openai/fs-extract`; the VLM role
remains unused.

**Why:** stock LightRAG v1.5.0 has a separate `keyword` role. Without an explicit binding
it inherited the global default, Ollama, and `/query/data` failed with
`Failed to connect to Ollama` even though the extract and query roles were configured.
Invariant 8 requires every model call to go through the gateway.

**Rejected:** setting a global `LLM_BINDING` only (it also affects roles we do not want),
pointing the keyword role at a host Ollama (bypasses the gateway and the data-flow policy),
patching LightRAG.

## D28 — One targeted retrieval round closes an open confounder

**What:** after verification reports `audit_complete = false` and the statement has
checklist confounders, the pipeline builds a second query from the statement plus the
confounder labels and retrieval hints, retrieves once more, and re-verifies only if new
evidence appeared. A retrieval failure leaves the audit open rather than failing the whole
check; the gate still downgrades `true` and records `audit_incomplete`.

**Why:** Phase 3 requires a missing-context claim to trigger a second retrieval and either
fill the gap or return `insufficient_evidence` with an open audit. Re-verifying without new
evidence would add cost without changing the decision; the gate is already the guard that
prevents a clean `true`.

**Rejected:** re-verifying unconditionally after every audit gap, looping until the model
claims completeness (unbounded cost), letting the model itself decide whether to retrieve,
dropping the audit gate for speed.

## D29 — pgvector stores the semantic-cache embeddings; tests use the pinned pgvector image

**What:** `claim_cache.embedding` is a `vector(1024)` column, queried with `<=>` through raw
SQL and cast from a text literal; the `pgvector` Python package supplies the SQLAlchemy
type and the migration. Integration and migration checks now use
`pgvector/pgvector@sha256:484e…` instead of `postgres:16-alpine`, and the app fixture
creates the extension before `create_all`.

**Why:** IMPLEMENT Phase 3 names pgvector in the app DB, and cosine distance belongs in
the database that already holds the corpus. The plain test image has no extension files,
so the schema could not be created there. Raw SQL avoids an asyncpg vector codec for a
column the application only writes and ranks, never reads back.

**Rejected:** storing JSONB embeddings and scanning in Python, a Redis vector store
(second source of truth), registering a custom asyncpg codec just to read the column,
weakening the integration fixture to skip the cache table.

## D30 — Fast mode is an honest preliminary, never a cached verdict presented as final

**What:** a fast request creates the full job and its preliminary result in one
transaction. On a same-corpus/same-response-language cache hit, the preliminary is a copy
of a gated full result marked `preliminary=true` with `preliminary_result` and
`full_result_follows`, and `X-Full-Result-Job` points at the running check. On a miss the
preliminary runs extraction (bounded at 10 s) and returns the statements with a null
verdict; a failed extraction falls back to the raw text as one statement. The worker links
the full result as version 2 with `previous_version_id` set to the preliminary. Fast OpenAI
calls return the preliminary plus `full_result_pending=true`; streaming sends the
preliminary in the first chunk and never a persona narrative.

**Why:** the 15 s target cannot include the remote verification/audit calls. A null-verdict
preliminary cannot contradict the gate, and a cached gated result is labelled as reused
rather than presented as the current check. Creating and storing the preliminary in the
same transaction keeps the job invisible until it can be versioned, so the full result is
always version 2.

**Rejected:** waiting for the full pipeline and calling it fast, fabricating a verdict from
retrieval similarity, releasing a cache hit as final, letting the worker race the
preliminary and produce two version-1 results.

## D31 — The archive lists the newest version and the detail lists the whole chain

**What:** `GET /v1/claims` hides a result that another result supersedes
(`previous_result_id` points at it); `GET /v1/claims/{id}` follows previous-result links
in both directions, returns the newest row as `result`, and lists every version with
`current` set on exactly one row. Feedback remains attached to the version that received
it.

**Why:** a fast preliminary and its full result are two versions of one claim, not two
claims. PROTOCOL §4.4 requires the archive to point at the newest version and to list all
versions. Returning the preliminary as current after the full result exists would show a
stale verdict.

**Rejected:** deleting the preliminary when the full result arrives (it is the durability
record the client already saw), one row overwritten in place (loses the version history),
matching versions by claim text (collides on different claims).

## D32 — Re-checks reuse the stored input; deletion hides the whole chain

**What:** `POST /v1/claims/{id}/recheck` reads the newest version's stored `input.text` and
source metadata, creates a new job with `previous_result_id = current.id`, and records
`recheck=true` plus the reason in the payload. A daily budget
(`recheck_daily_budget`, default 200) counts those jobs and returns `429` over it.
`DELETE /v1/claims/{id}` requires `quality:read`, soft-deletes every version in the chain
and writes an `audit_log` entry; the rows remain for the opaque references held by gaps and
contradictions.

**Why:** PROTOCOL §7.3/§7.4 require re-checks from stored input, not client text, and a
new version link. A client-supplied text would let a caller rewrite an archived claim. Soft
deletion keeps corpus-gap and contradiction references resolvable while the archive hides
the claim.

**Rejected:** re-checking from a request body, hard-deleting rows (breaks gap references),
counting re-checks without a daily cap, a separate deletion permission that the spec does
not define.

## D33 — Document parsing is synchronous; only indexing is asynchronous

**What:** `POST /v1/documents` parses text, URL, PDF, DOCX, HTML and Markdown with the
existing readers and stores the Markdown version plus warnings before returning. It records
a completed `document_parse` job for the audit trail; the 202 response carries that job.
Approval queues `document_index`, which is the only path that writes to LightRAG. Duplicate
content gets state `duplicate` and a `duplicate_of` link unless `force` is set.

**Why:** parsing needs the uploaded bytes or fetched page, and the storage model has no
raw-byte staging yet. Doing it in the request keeps the slice vertical and avoids putting
document bytes in a job payload. Indexing is the slow, externally visible step and stays in
the worker. This is the Phase 4 slice; Docling, figures, scans and batches still follow.

**Rejected:** parsing in the worker without a content store, automatic approval on upload,
serving uploaded HTML, treating a hash duplicate as a new version.

## D34 — Approval and withdrawal trigger bounded re-checks; skipped claims are visible

**What:** after a document is indexed, the worker queues re-checks for current claims whose
statement domain tags overlap the document; withdrawal instead matches results whose stored
evidence references the document. Candidates are de-duplicated by normalized claim text,
capped by the daily re-check budget, and linked to the previous result. If the budget is
exhausted, the document gets a `budget_low` warning with the skipped count; the claim is not
silently dropped. Approval of one's own document is refused with `403 four_eyes_required`
when the four-eyes setting is on.

**Why:** IMPLEMENT Phase 4 requires approval and withdrawal to trigger affected claims
within budget, and the Phase 3 report listed the automatic trigger as open. Bounded,
de-duplicated jobs avoid a corpus update re-checking the same claim many times. A visible
`budget_low` warning is the editor's record that the trigger ran and stopped at the cap.

**Rejected:** re-checking every archived claim on every approval, unbounded queue growth,
dropping over-budget claims without a record, hard-coding four-eyes off.

## D35 — Batches are a bracket of independent document submissions

**What:** `POST /v1/documents/batches` accepts multiple uploaded files, an optional ZIP and
a list of URLs, maps common and per-file metadata, and stores one Document per file with
the shared `batch_id`. ZIP entries with absolute paths, parent traversal or symlink mode
are skipped while safe entries continue; the batch carries `zip_sanitized` warnings.
Counts are `ready`, `warning`, `duplicate`, `failed`; duplicates use the same content-hash
path as single submissions. Batch approval/rejection validates each document and records
per-file results without rolling back successful items.

**Why:** IMPLEMENT Phase 4 requires a batch to survive one bad file and to report per-file
state. Creating ordinary Documents keeps one lifecycle, one warning model and one approval
path; the batch is only a grouping and count record. Skipping unsafe ZIP entries is safer
than rejecting the whole archive and is visible in the response.

**Rejected:** a separate batch-document model (two sources of truth), aborting the batch on
the first failure, trusting ZIP member names, approving a batch as one document.

## D36 — PDF figures go through pypdf and the vision alias; tables wait for Docling

**What:** when a submitted PDF contains embedded images, the route extracts up to five with
pypdf, sanitises each with Pillow, asks `fs-vision` for text and a description, stores a
figure with page, number, description, `description_source = vision` and
`description_model_id`, and appends the description to the Markdown content. A scanned PDF
whose text layer is empty therefore becomes a vision-derived document. Markdown tables are
kept as Markdown; PDF-table reconstruction and OCR layout are not attempted yet.

**Why:** this closes the figure and scanned-page part of Phase 4 without adding Docling's
multi-gigabyte runtime to the build in the same slice. Vision output is data, marked and
editable through the existing figure endpoint. The estimate now includes one vision call
per figure.

**Rejected:** rendering PDF pages (no Poppler in the runtime image), adding an OCR library
whose model lifecycle is another unpinned download, silently accepting an empty PDF,
treating a figure description as evidence without an editor check.

## D37 — Gap re-checks reuse the sampled result inputs and the same daily cap

**What:** `POST /v1/editor/gaps/{id}/recheck` walks the gap's stored sample result ids, reuses
their stored input and source metadata, and creates normal check jobs linked to the
previous result. It shares the daily re-check counter with document-triggered re-checks and
reports `skipped_budget` instead of dropping over-budget claims.

**Why:** PROTOCOL §9.2 requires a gap action that re-checks its samples under budget. Using
the stored input keeps the trigger independent of client text, and one counter prevents two
editor actions from each spending a full daily budget.

**Rejected:** accepting new claim text from the editor, a separate gap budget, silently
skipping the rest.

## D38 — Tables become Markdown through lxml and pdfplumber; Docling stays the layout target

**What:** the shared HTML reader removes each `<table>`, renders its header/body rows as a
GitHub-style Markdown table and appends the blocks to the extracted text. Submitted PDFs
run pdfplumber over up to 20 pages and append up to 10 tables in the same Markdown form.
Both parsers are pinned runtime dependencies; no model download is involved.

**Why:** IMPLEMENT Phase 4 requires tables as Markdown. Docling brings a multi-gigabyte
runtime and a separate model lifecycle; the table requirement is satisfied for digital
HTML/PDF with two small libraries while figures and scans already use the vision path.
Docling remains the plan for layout reconstruction, OCR layout and hard scans.

**Rejected:** flattening tables into running text (loses rows), adding Docling in this slice
without a tested model download, parsing tables with an LLM.

## D39 — Batch metadata sidecars are per-file overrides, not document text

**What:** a `metadata_file` part on `POST /v1/documents/batches` is parsed as JSON (object
keyed by filename) or CSV (`filename,title,publisher,...`); it merges into the existing
per-file overrides, which take precedence over common metadata and are applied to the
document, never to its content. Malformed sidecars are ignored with a warning.

**Why:** PROTOCOL §8.7 allows a CSV/JSON sidecar instead of repeating per-file metadata in
the payload. Keeping overrides out of the parsed text avoids making metadata look like
document evidence. The parser is deliberately small because the v1 columns are fixed.

**Rejected:** putting sidecar values into the Markdown, failing the whole batch on a bad
row, requiring a strict CSV schema.

## D40 — Failed batch entries keep raw bytes only for an explicit retry

**What:** a failed batch parse stores the original bytes and media type on the document
version. `POST /v1/documents/batches/{id}/retry` reparses only those failed entries from
the stored bytes, recomputes metadata warnings and moves the document to `ready` or
`warning`; a second parse failure leaves it failed with the parser message.

**Why:** PROTOCOL §8.7 requires retrying failed files individually. Without the raw bytes
the parser cannot be run again, and re-uploading the whole batch would duplicate the
successful entries. Raw bytes are retained only for failures, not for accepted documents.

**Superseded in part by D77:** accepted documents now keep their originals as well. The
failure-retry path and the rule that a failed parse keeps its bytes are unchanged.

**Rejected at the time:** keeping raw bytes for every document (unnecessary storage and
retention), retrying from the parsed Markdown (loses the original), re-running the whole
batch. D77 revisits the storage trade-off because PROTOCOL §15 requires the originals for
backup and restore.

## D41 — Batch estimates are computed before any model call and checked against the budget

**What:** before a batch creates documents, it counts PDF pages and embedded images,
estimates `pages * 0.0001 + figures * 0.00036` USD, compares it with the remaining monthly
budget, and refuses with `429 budget_exceeded` unless the caller sends
`accept_estimate=true`. Vision calls in a batch carry the batch id as their request id, so
the response can report `actual_usd` from usage events beside the estimate.

**Why:** PROTOCOL §8.7 requires the estimate before processing and a hard budget boundary.
Counting cheaply with pypdf avoids parsing or calling vision first. The request id is the
existing usage correlation, so no new accounting table is needed. The estimate is a
conservative planning number; actual cost is reported separately instead of pretending the
estimate is billing truth.

**Rejected:** starting the batch and stopping midway on budget, estimating from file size
alone, a separate batch-usage table, hiding the estimate/actual difference.

## D42 — Batch PDFs parse figures before deciding the file is empty

**What:** in a batch, a PDF's tables and figures are extracted before the empty-text check;
an image-only or scanned PDF therefore becomes a document with a vision-derived body
instead of `failed empty_input`. The batch vision estimate was tuned to the measured
fixture cost (`0.00023` per figure plus `0.0001` per page).

**Why:** the first live batch with an image-only PDF failed because the text layer was
empty, even though the vision path could read it. Moving the check after asset extraction
keeps the same rule for genuinely empty files. The estimate coefficient now matches the
provider's actual per-figure cost closely enough for the 30% planning target.

**Rejected:** accepting empty PDFs as ready without a body, calling vision before the
budget check, leaving the estimate at a value that overstates cost by more than 70%.

## D43 — Document language is metadata, not a requested response language

**What:** document submission detects the content language and uses the metadata
`language` for the warning and stored provenance; it no longer passes that value as the
response-language override. An unsupported document language becomes
`unsupported_language` on the document instead of a `422`. Past results whose evidence
points at a withdrawn document render that evidence with `provenance.withdrawn = true`
at read time; the stored result row is not mutated.

**Why:** a submitted document may legitimately be in a language the instance does not
answer in; rejecting it made the warning class unreachable and blocked mixed-language
batches. Marking withdrawn evidence in the response keeps stored results immutable while
the UI can show that a cited source is no longer in the corpus.

**Rejected:** rejecting unsupported document languages, mutating historical evidence rows,
hiding withdrawn evidence from past reports.

## D44 — TOTP is enrolled through the web session and recovery codes are one-time

**What:** `/api/auth/totp/setup` stores an encrypted pending secret; `/confirm` verifies a
code, enables TOTP and returns eight recovery codes once while storing only their hashes;
login requires a TOTP or unused recovery code once enabled. Recovery codes are consumed on
use. Privileged accounts without TOTP log in with `totp_setup_required=true` so they can
enrol, rather than being locked out of the setup page.

**Why:** a server-rendered recovery path is safer than requiring a second channel, and the
session already has CSRF protection for the enrolment POST. Storing recovery codes hashed
matches the secret-storage rule. The flag makes the mandatory policy visible; a harder
enforcement pass belongs with the role/setup work rather than blocking the only admin.

**Rejected:** storing recovery codes in plaintext, disabling TOTP with a password alone,
an email reset flow (no email in v1), locking privileged users out before they can enrol.

## D45 — Retention redacts context in place and deletes only unreferenced terminal jobs

**What:** `python -m app.cli retention` redacts `input.context` on results older than
`context_retention_days` (default 90), replacing it with `null` and
`context_redacted = true` while keeping the claim text and result row. It deletes job
events older than 30 days and terminal jobs older than 90 days that no result references.
Every run, including `--dry-run`, writes a `retention_run` audit row with counts. Usage
events are left untouched for the later rollup.

**Why:** old context can contain personal data, but the verdict and citations must remain
for the archive. Deleting a job that a result still references would break provenance, so
the query excludes referenced jobs. The audit row makes the cleanup visible.

**Rejected:** deleting old results, deleting referenced jobs, silently skipping the audit,
redacting claim text itself.

## D46 — Roles are templates; per-user limits sit before the model boundary

**What:** `User.roles` references fixed templates (`admin`, `editor`, `researcher`,
`user`); explicit `permissions` grant more and `denied_permissions` remove; the effective
set is the union of role permissions and grants minus denials, intersected with the known
permission catalog. API keys and device tokens are intersected with that effective set.
`/v1/users` (users:manage) creates/updates users and limits; a manager cannot grant a
permission or role they do not hold. Per-user `requests_per_day`, `text_chars`,
`max_file_bytes` and `max_batch_files` override deployment defaults and are checked before
any model call or job creation.

**Why:** IMPLEMENT Phase 5 requires role templates, multiple roles and limits enforced
before work. Templates keep the policy in code; explicit grants still allow exceptions.
Checking the daily counter before creating a job means a blocked request spends nothing.

**Rejected:** hard-coding permissions per user only, letting a manager escalate beyond
their own set, a separate quota table, enforcing limits after moderation/model calls.

## D47 — The setup wizard is token-gated and completes before any check

**What:** a fresh instance exposes `GET /api/setup/status` and a wizard under `/api/setup`.
Until the first admin exists, `POST /api/setup/admin` and `/admin/totp` require
`SETUP_TOKEN`; after that every wizard step requires a session with `config:manage`.
The admin is created together with a pending TOTP secret and confirms a code before the
wizard proceeds. Provider configuration tests `GET /models` with the stored key and stores
the key encrypted; the moderation step runs one benign sample through the gateway. Only a
complete wizard sets `instance.setup_complete`; checks, research and the OpenAI chat layer
return `503 setup_required` until then. `make bootstrap` remains for CI and reproduces the
same end state.

**Why:** an unauthenticated "create the first admin" endpoint on a reachable host is a
takeover. A deployment token is the smallest control that keeps setup human-only without
adding email. The setup ordering is enforced server-side, not by the future UI.

**Rejected:** trusting the first visitor, relying on a private network, creating an admin
from environment variables again (that path cannot prove provider and moderation work),
finishing setup after a check has already run.

## D48 — Session TOTP is enforced where the privileged permission is used

**What:** `require_permission` rejects a session that lacks an enrolled TOTP when the
route needs `config:manage`, `methodology:manage`, `users:manage`, `documents:review` or
`quality:read`, with `403 totp_setup_required`. The login response advertises the reduced
permission set and `totp_setup_required=true`. API keys and device tokens are machine
credentials and are not asked for a code on every request; their permissions are still
intersected with the owner's effective set.

**Why:** the policy is about the human account, not each transport. Restricting the
session instead of refusing login keeps the enrolment page reachable and makes the block
explicit at the permission boundary. API keys cannot be used to bypass a missing second
factor because creating one through the browser needs the restricted session anyway.

**Rejected:** blocking privileged logins entirely, requiring TOTP per API call (no shared
secret), treating API keys as a second factor.

## D49 — Retention rolls usage events into monthly aggregates before purging details

**What:** `usage_event_retention_days` (default 90) controls the detail window. Retention
groups older events by month, user, consumer, provider and model into `usage_rollups`
(counts, tokens, cost), then deletes the detail rows; the audit row reports both the
rolled-up and the deleted event count. Current-month budget checks keep reading the
unpurged detail rows (the window is longer than a month).

**Why:** cost and quantity history must outlive the request-level events, and hard
invariant 16 says usage shows quantities, not contents. A rollup gives that without
keeping per-request detail beyond the stated period. The unique key makes repeated
retention runs additive instead of duplicating.

**Rejected:** deleting old usage entirely, keeping detail forever, deriving spend only
from the rollup (the current month needs request-level attribution for budgets).

## D50 — Capability probes call the provider directly with synthetic content

**What:** `POST /v1/config/models/{id}/probe` sends a tiny chat, a JSON-Schema request, a
generated test image, an embedding pair and a known moderation hit to the provider's
OpenAI-compatible endpoints. It runs outside the gateway because no alias exists yet for a
model being tested. Prompts contain only fixed synthetic strings; no user input or corpus
content ever leaves the process. Results are stored per model and capability with status
`tested`/`failed`/`assumed`, latency and time.

**Why:** a capability must be proven before a mandatory role may use it, and the gateway
only knows aliases that already exist. Treating this operator action like the setup
provider test keeps the exception narrow and auditable. Rerank has no OpenAI-compatible
probe, so it stays `assumed` and no role requires it yet.

**Rejected:** trusting declared capabilities, probing through a temporary alias (more
moving parts in the gateway), probing with real claims or fixture passages, a probe that
silently downgrades a failure to "assumed".

Probes are charged to the instance: each one records a `consumer = probe` usage event with
the provider's token counts (marked estimated) and the model's price, and the probe is
refused with `429 budget_exceeded` when the monthly ceiling is already reached.

## D51 — Role assignments use one pure rule and need tested capabilities

**What:** `services/capabilities.py` maps each gateway alias to required capabilities,
minimum context, multilingual and embedding dimension. `assignment_reasons` is the single
source used by the assignment endpoint and the role listing (the UI filter will use it
too). A declared but untested capability does not satisfy a role; a binding copies the
model fields and keeps `source_model_id` so probes are not duplicated.

**Why:** hard invariant 10 requires the UI and the backend to agree, and a copied second
rule is how they drift. Copying fields into the alias row keeps the gateway unchanged while
the registry keeps the evidence.

**Rejected:** validating in the route only, accepting declared capabilities, a separate
binding table the gateway would have to join.

## D52 — Publisher overrides re-grade at retrieval and are rebuilt per worker job

**What:** overrides replace a shipped entry's grade/disputed flag by key and never add an
entry. The effective registry is merged at backend startup and again per worker job, so a
re-check grades retrieved documents with the current list instead of trusting the grade
stored at approval. Resolution records `basis.source = local_list` and a version with a
digest of the override set. The impact endpoint lists cached results whose evidence came
from a changed publisher.

**Why:** a grade change must affect new retirements without re-indexing, and a long-running
worker must not keep a stale list. The stored `Document.source_quality` remains the
approval-time value for provenance, while retrieval resolves the effective value.

**Rejected:** editing `publishers.json`, storing grades only at approval, adding unknown
publishers through an override (a silent upgrade path), mutating cached results in place.

## D53 — Persona and methodology overrides live in the database, never in code

**What:** `personas.overrides` and `methodology.overrides` are JSON settings merged over
the shipped files at backend startup and per worker job. Persona overrides can tune the
catalog fields, checks and rules or add a local persona; they cannot touch the Shared
Invariants because the write schema has no such field and the effective registry always
takes the invariants from `PERSONAS.md`. A persona write runs its canonical example
through the deterministic checks and needs `override_test=true` to store a failure.
Methodology overrides may reword an existing pattern or adjust a checklist's staleness and
known confounders; they may not add patterns, topics or confounders, and every write bumps
a local version.

**Why:** the files stay reviewable defaults, while an operator can correct tone or a
stale window without a redeploy. One merge path for backend and worker avoids the stale
config that a per-process cache would create. Rejecting new taxonomy entries keeps a
reviewed change in the repository.

**Rejected:** rewriting `PERSONAS.md`/JSON at runtime, per-process caching, allowing new
patterns through the API, letting a persona write drop the invariants.

## D54 — Re-index addresses LightRAG ids and waits for asynchronous deletion

**What:** the re-index endpoint requires `confirm=true`, moves the embedding lock to the
currently assigned `fs-embedding` model, and creates a `reindex` job. The job resolves our
`doc@v` sources to LightRAG's internal document ids, deletes those ids, polls until the
sources are absent, sets the documents back to `approved` and enqueues one
`document_index` job each. The job is marked done when the dispatch is complete; the
index jobs carry the actual indexing progress. Withdrawal uses the same id resolution.
Document index and re-index jobs now finish as `done` instead of staying `running`.

**Why:** live testing showed that passing a file source to
`DELETE /documents/delete_document` answers `200` but deletes nothing, which made
withdrawal a silent no-op and made re-insert fail with `409 already contains`. The delete
endpoint also returns before the clearing pipeline finishes, so an immediate insert hits
`409 pipeline is clearing`. Resolving ids and polling closes both races. The lock move
happens only here, which is the explicit confirmation the embedding immutability rule
requires.

**Rejected:** patching LightRAG, sleeping a fixed interval, deleting from Postgres and
hoping the index follows, marking the re-index job done before the dispatch (hidden
partial state).

## D55 — Zero-cost calls bypass the paid budget; role budgets are checked in the gateway

**What:** a model whose input and output price are both zero is not blocked by the
monthly budget, so the local `fs-embedding` semantic-cache lookup keeps working when the
paid budget is exhausted. A `budgets.roles` setting adds a monthly USD ceiling per gateway
alias; the gateway sums the role's usage events for the month and returns the documented
`429 budget_exceeded` with `Retry-After`. Per-key daily, text, file and batch limits remain
the key-level ceiling; a per-key monthly USD ledger is a later hardening item.

**Why:** blocking a free local embedding at the paid ceiling would disable the cache and
turn a budget stop into a service stop. A role ceiling lets an operator cap expensive
render/audit calls without touching the user budget. The check sits in the gateway where
every call already passes, not in each pipeline step.

**Rejected:** pre-blocking the fast path, a per-role table instead of a setting, silently
dropping the role check when no limit is configured.

## D56 — The SPA is a static SvelteKit app with generated types and runtime i18n

**What:** `web/` is a SvelteKit SPA (`ssr = false`, adapter-static with an `index.html`
fallback, served later by Caddy). Types come from `docs/openapi.json` through
`openapi-typescript`; `make web-check` regenerates and drift-checks the client. The
dev/E2E server proxies `/v1` and `/api` to the backend. UI copy lives in a TypeScript
catalog for en/de/fr/es and the chosen language is a client preference; verdict labels,
job states and errors are translated, backend prose is not. Mutations send the CSRF token
from `GET /api/auth/session`, which also restores the signed-in user after a reload.

**Why:** the contract is generated, so a backend shape change fails the client build rather
than the browser. A runtime catalog keeps the static build small and lets the language
switch without a reload. The session endpoint exists because an HttpOnly cookie cannot be
read by the SPA to recover the CSRF token.

**Rejected:** server-side rendering (the API is the source of truth and the UI is a
separate static artifact), a hand-written client, per-language builds, storing the CSRF
token in localStorage.

## D57 — The admin console is a guarded UI over the existing config API

**What:** `/admin` pages call the Phase 6 `/v1/config`, `/v1/users` and `/v1/usage`
endpoints directly. The navigation link is shown only for sessions with `config:manage` or
`users:manage`, and the page shows a notice otherwise; the server remains the authority.
Provider keys are write-only in the UI as they are in the API. The Playwright suite uses
route-fulfilled contract fixtures, so it exercises layout, navigation, role assignment and
the re-index confirmation without a TOTP credential or model spend.

**Why:** the console is an operator convenience over tested endpoints; duplicating policy
in the UI would create a second rule. Mocked fixtures are the only way to test the console
without solving the TOTP factor in automation, and the endpoints already have integration
coverage.

**Rejected:** an admin API of its own, exposing provider keys for editing, a live TOTP
secret in test configuration, embedding policy decisions in the pages.

## D58 — The recorded evaluation is a committed prediction file

**What:** `make eval-live` submits the labelled cases through the real API, writes one
prediction per case incrementally to `tests/eval/predictions.baseline.jsonl`, and can resume
an interrupted run. `make eval-recorded` scores that file without a network or a model.

**Why:** a full re-run of 25 cases takes minutes and costs money, so CI and reviewers need a
deterministic replay. Storing predictions instead of full reports keeps generated prose out
of the repository and the baseline reviewable as a diff.

**Rejected:** re-running the live suite in `make verify` (cost, latency, provider flakiness),
committing full reports, scoring a partial run silently (missing predictions and failed
checks are reported as errors or `no verdict`).

## D59 — A document-level source-quality override also applies at retrieval

**What:** when `documents.source_quality_basis.source == "document_override"`, the retrieval
runner uses the stored grade instead of resolving the publisher again.

**Why:** the explicit approval CLI sets a document-level grade for the synthetic corpus;
recomputing it at retrieval silently downgraded all fixture evidence to D and turned every
supported claim into `insufficient_evidence`. The override is the more specific decision.

**Rejected:** special-casing fixture publishers in the publisher list, letting the retrieval
path recompute and ignore an explicit operator decision.

## D60 — Verification caps candidates and output

**What:** at most six candidate passages are sent to the verification model, and the prompt
asks for at most six evidence links, three points per list and a 120-word rationale.

**Why:** with the full fixture corpus, verification produced an 8k-token output that was cut
mid-JSON and retried into the same failure. A bounded prompt keeps the answer inside the
provider's output limit without dropping the audit fields.

**Rejected:** raising `max_tokens` beyond the provider limit, silently accepting a truncated
JSON answer, dropping verification for large evidence sets.

## D61 — Caddy builds and serves the SPA; backups cover the application database

**What:** the edge image builds `web/` and copies the static output into Caddy, which serves
the SPA, `/api`, `/v1` (SSE flushed), health endpoints and blocks `/internal` and `/metrics`.
`make backup` dumps the application database; LightRAG is treated as derived and rebuilt
from approved documents rather than backed up.

**Why:** one origin avoids CORS and keeps the session cookie and CSRF handling simple; the
SSE flush is a proxy setting, not application code. The database holds the authored state
and uploaded originals, while the vector store is reproducible.

**Rejected:** a separate nginx/web container (another origin to configure), backing up the
LightRAG volume (large, derived, inconsistent with the approved corpus after a restore),
enabling the proxy access log (content and query leakage).

## D62 — Source quality is an explicit editorial decision; changes do not re-check

**Amended by D167:** the editorial approval form now starts from the document's stored
grade instead of an empty choice. Approval still needs the editor's explicit confirmation
and the API still requires `source_quality`.

**What:** approval requires an explicit `A`/`B`/`C`/`D` source grade, starting empty in the
editorial UI. An `approved`/`indexing`/`indexed` document can later change its grade through
`PATCH /v1/documents/{id}` or a bulk selection; the change is audited, updates the stored
basis, and does not enqueue re-checks.

**Why:** dpa-factchecking.com has no entry in the shipped publisher list, so all 18 imported
documents graded `D` and could not satisfy the `B` gate even when their text matched. A
silent default would repeat that failure. The human explicitly chose no automatic re-checks:
the stored results keep their original basis and a new check uses the new grade.

**Rejected:** accepting the computed grade by default, approving without a grade, automatic
re-checks of every affected claim after a bulk change (surprise spend and new result
versions), re-indexing for a metadata-only change.

## D63 — Raw retrieval is a separate, filtered LightRAG surface

**What:** `POST /v1/retrieval` and the web page `/retrieval` call stock LightRAG's
`/query/data` (never `/query`) and return matching chunks, entities and relationships
without a verdict, gate, summary or archive hits. Every record is resolved through its
`<document_id>@v<version>` source and returned only for a non-deleted `approved` or
`indexed` document; stale records are counted but not exposed.

**Why:** editors and users need to see what the retrieval layer actually returns when a
check or research query looks empty. This is a diagnostic RAG surface, not a second
fact-check path: LightRAG's answer generation is disabled by invariant 7, and an unfiltered
raw dump would let a withdrawn document reappear during LightRAG's asynchronous deletion.
The human chose raw retrieval and access for all authenticated users.

**Rejected:** calling LightRAG's `/query` answer generation (would change invariant 7),
returning the unfiltered LightRAG payload (withdrawn content), extending `/v1/search` with
a raw flag (would mix the research and diagnostic contracts), recording corpus gaps from
diagnostic queries.

## D64 — The retrieval index is searched with hnsw.ef_search=200, not pgvector's default 40

**What:** the `lightrag` database is initialised with `hnsw.ef_search = 200`; an existing
volume gets the same two statements once by hand (`docs/OPERATING.md`, Retrieval). Nothing
in the application code changes.

**Why:** `/retrieval` returned 12 of 18 documents for `Köln Familien`, and the breakdown
showed two separate causes. This decision fixes the one that can silently lose evidence:
at pgvector's default the HNSW scan reached only 17 of the 28 indexed chunks, independent
of the query (random query vectors with an open threshold: 10–26 of 28). A chunk outside
the beam can never become a candidate, so an approved document was invisible to checks as
well as to the diagnostic page. At 200 the scan returns all 28 with an unchanged top-10
order; 100 was already enough here, 200 keeps headroom while the corpus grows.

**Not changed:** the relevance floor stays at LightRAG's default `COSINE_THRESHOLD=0.2`, so
`/retrieval` still returns almost the whole corpus — all 28 chunks score 0.24–0.55 for
`Köln Familien`, and an unrelated query still matched 16 chunks. Raising the floor changes
check and research evidence and needs a calibration run against the evaluation set.

**Rejected:** dropping the HNSW index (exact, but a sequential scan as the corpus grows);
`hnsw.iterative_scan` (no measured difference once `ef_search` is high, and relaxed ordering
can reorder neighbours); rebuilding the index with a higher `m`/`ef_construction` (an index
rebuild for no measured gain); raising `top_k`/`chunk_top_k` instead (a top-k is a cut, not
a recall setting — at k=40 the same 17 chunks came back).

## D65 — The diagnostic /retrieval surface has its own, smaller graph breadth

**What:** `POST /v1/retrieval` and the page `/retrieval` default to `LIGHTRAG_RAW_TOP_K=10`
and `LIGHTRAG_RAW_CHUNK_TOP_K=20`; checks and research keep `LIGHTRAG_TOP_K=40`. The form
defaults on the page follow the same values.

**Why:** in `mix` mode LightRAG merges graph context and passages into one 30k-token context,
so every entity and relation retrieved is charged against the passages. Measured on the
fixture corpus with `Köln Familien`: at `top_k=40` the response carried 81 entities and 175
relations but only 16 passages from 12 documents; at `top_k=10`, 24 entities and 36 relations
and the full 20 passages from 16 documents; at `top_k=5`, 20 passages from 15 documents. A
wider graph therefore made the diagnostic page show *fewer* documents, which is the opposite
of what a surface for inspecting retrieval should do.

**Not changed:** the check pipeline keeps `top_k=40`. Whether it loses the same passages to
the budget has to be measured on the evaluation set, not assumed from the diagnostic surface.

**Rejected:** lowering the shared `LIGHTRAG_TOP_K` (it moves verdicts and needs the
evaluation set), a second retrieval endpoint (the contract stays one raw surface), keeping
40 and only documenting the effect (the default is what people run).

## D66 — The relevance floor stays at 0.2; the corpus is the problem, not the threshold

**What:** `COSINE_THRESHOLD` stays at LightRAG's stock 0.2. The 0.35 experiment was measured
and reverted; the tree carries no threshold change.

**Why:** 0.35 looked convincing on eight hand-written queries — all eight targets scored
0.547–0.695, the flat tail disappeared, `Köln Familien` dropped from 16 to 6 documents and
`naive` returned nothing for an off-corpus topic. The live evaluation then collapsed from
accuracy 0.640 to 0.280 with 21 of 25 claims becoming `insufficient_evidence`.

**That run does not measure the threshold.** The 25-case set is labelled against
`tests/fixtures/corpus`, and this instance holds the 18 imported dpa documents and no
fixture document at all. The target documents do not exist, so no floor can produce the
labelled verdicts. The 0.640 baseline was recorded on 2026-11-18 08:57; the dpa corpus was
approved that day at 22:28.

**What the run did expose:** 19 of the 28 indexed chunks (68 %) are the publisher footer
(«Über dpa-Faktenchecks … powered by dpa-newslab»). They are near-identical across
documents and sit in the 0.30–0.40 band for almost any query. The one evidence passage the
0.35 run produced for claim-001 was such a footer from an unrelated document. A global
cosine floor therefore keeps the generic tails and drops the specific passages, which score
lower against a paraphrase. Raising the floor cannot fix that.

**Rejected:** 0.35 as a default (keeps boilerplate, drops substance, unvalidated); 0.5
(empties the graph — 0–2 of 543 entities survive); reading the 0.280 run as a regression
(it is a corpus mismatch).

**Follow-up:** remove the publisher footer before indexing and re-index, then re-run the
evaluation on a stack seeded with the fixture corpus. The committed baseline no longer
describes this corpus; `docs/EVALUATION.md` now says so.

## D67 — The publisher footer leaves the index, and it did not change the ranking

**What:** both indexing paths hand LightRAG `strip_publisher_footer(version.content_md)`; the
stored text keeps the footer. Applying it was a re-index of the 18 approved documents.

**Why:** 19 of 28 indexed chunks (68 %) carried the block «Über dpa-Faktenchecks … powered
by dpa-newslab». It is the publisher's programme disclaimer and contact address, identical
across documents, and it does not belong in evidence or in a citation.

**What it did not do:** the similarity landscape barely moved. `Köln Familien` scores 0.540
against the Cologne document (was 0.547) and 0.370 against the best unrelated chunk (was
0.364); an off-corpus query still peaks at 0.333. The flat 0.30–0.40 band is what unrelated
German fact checks score against a short query, not the shared footer — the footer sat in
chunks that are mostly substance. `/retrieval` still returns 15 of 18 documents at the
default floor of 0.2.

**Consequence:** the threshold is the only lever for that band, and it cannot be calibrated
on this instance (D66). The footer rule stays because indexed text should not carry the
publisher's contact block, not because it improves retrieval.

**Operational note:** the first re-index ran against a worker that `docker compose restart`
had not recreated, so it indexed the old text; one document then stalled in `processing`
after a LightRAG deletion error (`'set' object is not subscriptable`) and was repaired by
deleting and re-inserting its source. Two passes were paid for; the second took effect.

## D68 — A relevance cut in our layer decides which LightRAG candidates count

**What:** checks, research and `/retrieval` call one `RelevantRetriever`
(`backend/app/retrieval/relevance.py`). It asks stock LightRAG's `/query/data` for
candidates as before, embeds the scoring text and every candidate passage with the corpus
embedding model through the gateway, and keeps a passage when its cosine similarity is at
least `RETRIEVAL_RELEVANCE_FLOOR` (0.40) and at least the best candidate's score minus
`RETRIEVAL_RELEVANCE_MARGIN` (0.15). The scoring text is the statement for a check (not the
LightRAG query with its appended keywords), the statement plus confounder hints for the
targeted re-retrieval, and the query for research and `/retrieval`. Kept passages are
ordered by score; the score becomes the evidence `relevance` and the passage `score`.
Graph records are kept only if one of their source documents kept a passage. Passage
vectors are cached in `chunk_embeddings` by content hash and locked embedding model. An
embedding failure is `retrieval_unavailable`, never an uncut list (PROTOCOL §5.4).

**Why:** LightRAG's floor (0.2) lies below every passage of a small corpus and its graph
leg brings chunks along whatever their similarity, so `/retrieval` returned 13 of 18
documents for an off-corpus claim and 15 of 18 for `Köln Familien`, and a check's
`no_matching_document` path never fired (docs/RETRIEVAL_FINDINGS.md). Whole-text cosine
separates well where LightRAG does not: on the dpa corpus, 4 off-corpus queries peaked at
0.326–0.338 while 12 on-corpus ones, 8 of them cross-lingual, put their target first at
0.540–0.718. On the fixture corpus the 21 checkable eval claims had a best passage of
0.468–0.885, short cross-lingual topic queries 0.438–0.454, and an off-corpus budget claim
0.404. The floor sits below the weakest genuine match; the margin removes the flat tail
behind a clear match (`Köln Familien`: 0.540 vs at most 0.370) but keeps a contradiction
pair (0.885/0.813) together.

**Measured after the change** (`/retrieval`, defaults): dpa corpus — `Köln Familien` 1
document (Cologne), four off-corpus queries 0 documents, all 12 on-corpus queries keep
their target first with 1–5 documents; fixture corpus — the budget claim 1 document,
German/French/Dutch topic queries 3, 8 and 4 documents, the German burglary claim and its
Dutch translation 1 document each (the German-only target). Latency of a repeated
`/retrieval` query 186–241 ms (214 ms before).

**Evaluation** on a separate Compose project seeded with `make seed-fixtures`, the same
LightRAG index for all runs, full pipeline, three runs each: before 0.560 / 0.640 / 0.720
(mean 0.640), after 0.600 / 0.600 / 0.680 (mean 0.627). No checkable statement in the
after runs lost all its passages (no result carries `no_matching_document`), and cited
evidence per result went from 3.40–3.64 to 3.80–4.24. The
one systematic change is `claim-044` (`contested`): 3/3 before, 1/3 after. In both failed
runs the verifier linked the 5,200 source as `supports` and the 3,900 source as `refutes`
but proposed `insufficient_evidence`, and `gate_statement` returns an
`insufficient_evidence` proposal before it runs contradiction detection. With the
relevance-ordered top six the verifier now sees more context passages and hedges more
often. The gate behaviour was pre-existing; D69 changes it with human confirmation. The
committed baseline file is unchanged.

**Rejected:** raising `COSINE_THRESHOLD` (one floor for chunks, entities and relations,
D66); `naive` mode for checks (drops the graph leg's candidates instead of judging them);
a rerank model (new capability, still a top-k, needs a cut anyway); reading similarity
from LightRAG's tables (not its documented API, invariant 7); failing open when the
embedding is unavailable (silently restores the whole corpus as evidence); scoring
against the LightRAG query with its LLM keywords (the keywords widen the candidate set
but would move the cut with every extraction).

## D69 — Contradiction detection also runs on an insufficient_evidence proposal

**What:** `gate_statement` no longer returns an `insufficient_evidence` proposal before the
contradiction rule. If the proposal links a qualifying `supports` and a qualifying
`refutes` source from different documents over overlapping or unknown time scopes, the
statement is `contested`; otherwise the proposal stands unchanged. The rule never upgrades
to any other verdict, and `not_checkable` stays exempt (PROTOCOL §2.5 rules 7 and 9). The
human confirmed this gate-rule change on 2026-11-20.

**Why:** invariant 2 says a contradiction between approved documents is decided by code.
The gate let the model decide it away: in two of three evaluation runs after D68 the
verifier linked the 5,200 source of `claim-044` as `supports` and the 3,900 source as
`refutes`, wrote "an unresolved conflict over the core number", and proposed
`insufficient_evidence`, which the gate returned as is.

**Measured** on the same fixture-seeded project and index as D68, three full runs with
D68 and D69: 0.600 / 0.800 / 0.640 (mean 0.680; before D68 0.640, D68 alone 0.627).
`claim-044` is `contested` in 3/3 runs again. The off-corpus insufficient-evidence cases
(`claim-020`, `-021`, `-039`) stay 3/3. One run turned the normative `claim-023` into
`insufficient_evidence` via `no_matching_document`: the extractor had marked it
checkworthy, and with no passage above the floor the verifier no longer gets the chance
to call it `not_checkable` — consistent with "no matching document yields
`insufficient_evidence`", but it moves the burden of spotting a value judgement onto
extraction.

**Rejected:** telling the verifier to prefer a stance over `insufficient_evidence` (a
prompt cannot guarantee an invariant); treating any `supports` plus `refutes` pair as
contested regardless of time scope (rule 7 keeps developments over time apart); letting the
rule upgrade an `insufficient_evidence` proposal to `true` or `false` (only the
contradiction is computed by code, nothing else).

## D70 — Verification explanations follow the response language

**What:** `verify_statement` receives the resolved response language and is instructed to
write its rationale, what-is-true/missing/unverifiable points and argument explanations in
that language. The deterministic fallback warnings from rendering, the no-match
rationale and the gate fallback point are localized too.

**Why:** a German claim produced German headings and statement text with English analysis
because the verification prompt had no language instruction, while the response language
already defaulted to the detected input language. The report mixed languages even though
the spec promises a response in the claim's language.

**Rejected:** translating verification output after the fact (another model call and another
chance to alter evidence), keeping the internal pipeline's English in user-visible fields,
and letting the UI translate backend prose (it has no reliable per-field language signal).


## D71 — Editorial counters are filters and indexing progress is derived from states

**What:** the five editorial counters are buttons that set the `state` filter; `state=ready`
includes `parsed` so the counter and the filtered list describe the same set. A progress
bar and a five-second poll show `indexed / (approved + indexing + indexed)`, the current
indexing documents, and failed jobs.

**Why:** the counters looked actionable but were not, and the gap between approved and
indexed was visible without saying whether work was running. The document states already
carry that information; no new statistics endpoint is needed.

**Rejected:** a separate counts/progress endpoint, per-job percentage (the indexing job has
no granular progress), and treating the approved counter as the total cohort (it is the
waiting subset).


## D72 — Abandoned index jobs are visible and manually restarted

**What:** `GET /v1/review/indexing` splits indexing documents into active and abandoned
jobs. The editorial page lists abandoned jobs with their error and a restart button.
`POST /v1/documents/{id}/restart-index` queues a new job and sets the document back to
`approved`; the worker removes the old LightRAG source before reinserting.

**Why:** a failed or crashed indexing job left the document in `indexing` with no UI to
recover it. The human asked to see and restart those documents. A 20-minute stale threshold
sits beyond the worker's 15-minute LightRAG wait, so an apparently running job is only
treated as abandoned when it cannot still be making progress.

**Rejected:** restarting an active job (duplicate inserts), treating every indexing document
as failed, and automatically reclaiming running jobs without a lease and a safe idempotent
delete.


## D73 — Index jobs wait on their own LightRAG track, not the global queue

**What:** `POST /documents/text` returns a `track_id`; the indexing job polls
`GET /documents/track_status/{track_id}` until that track contains at least one document and
every document in it is `processed`. An empty track is not idle, a `failed` track raises,
and the global `wait_until_idle` path is gone. Re-index only waits for its deleted sources
to disappear; seed-fixtures waits on each inserted track.

**Why:** the first short concurrency run exposed two jobs finishing in 0.0 s while LightRAG
processed their documents later: the global list was still empty when the wait started.
Conversely, one stale document made every worker wait for the whole queue. Both are
correctness and throughput bugs, not tuning issues. After the fix, 20 documents with two
workers and `MAX_PARALLEL_INSERT=2` took 19.85 min (1.01 documents/min versus 0.63 in the
preceding one-worker window, about 1.5x); mean job duration rose from 1.38 to 1.91 min, so
the gain is below the 2x the short run implied. No job finished in 0.0 s and none failed.

**Rejected:** polling the global document list with an initial delay (still blocks on an
unrelated document and still has a window where a silently failed background enqueue looks
idle), waiting for a fixed time (slow and unreliable), and treating `failed` documents as
finished.


## D74 — The default stack runs two workers and two parallel LightRAG inserts

**What:** the Compose `worker` service declares `deploy.replicas: 2`, and LightRAG's
`MAX_PARALLEL_INSERT` is `2` (with `MAX_ASYNC=4` unchanged). Each worker still claims one job
at a time; the replicas are the process-level parallelism.

**Why:** after D73 removed the per-document wait bugs, 20 documents indexed by two workers
took 19.85 minutes (1.01 documents/min) against 0.63 documents/min in the preceding
one-worker window, about 1.5x. No job finished in 0.0 s, none failed, no provider returned
429, and both workers stayed busy. The human chose to keep this configuration permanently
rather than only for the backlog. Mean job latency rose from 1.38 to 1.91 minutes, so the
gain is a throughput trade-off, not a doubling.

**Rejected:** keeping one worker (the backlog takes several hours longer), going above two
workers or raising `MAX_ASYNC` without measuring the provider and Postgres limits, and
leaving the change only in a local override instead of the tracked Compose config.

## D75 — Handbook content lives in Markdown; Astro Starlight builds the site

**What:** `handbook/content/` is the single source for the user and operator handbook.
`site/` is a separate Astro 7 + Starlight 0.43 workspace that copies the content into its
collection before every build. One build with a configurable base (default `/handbook/`,
a GitHub project page adds the repository prefix) feeds both outputs: the public site (a
hand-written landing page plus the handbook under `/handbook/`) and the instance Caddy
image, which serves the same tree at `/handbook/`. Handbook text and
screenshots are CC BY-SA 4.0; the site build code is AGPL-3.0-or-later.

**Why:** the SPA is an authenticated client-side application with `fallback: index.html`,
no prerendering and no search; it is the wrong host for public documentation. A separate
static build keeps the public site and the instance decoupled, gives every instance an
offline handbook that matches its commit, and keeps `/handbook/...` stable across both.
Starlight supplies the sidebar, search (Pagefind) and static output, while the landing page
stays hand-written so product copy is not generated from manual pages. Markdown keeps the
content reviewable in normal pull requests and independent of the generator.

**Rejected:** serving the handbook from inside the SvelteKit SPA (auth, bundle size, no
prerender/search), VitePress or MkDocs (viable, but Starlight already fits Astro's static
output and the landing page in one project), maintaining a second content tree for the
website, and linking only to an external docs host (instances must work offline).

## D76 — The handbook alone gets `wasm-unsafe-eval` for Pagefind

**What:** the Caddy edge applies an extra CSP, `script-src 'self' 'unsafe-inline'
'wasm-unsafe-eval'`, to `/handbook/*` and to the handbook's 404 response. The SPA, `/api`,
`/v1` and every other path keep the strict policy without it.

**Why:** Pagefind compiles a WebAssembly module in the browser to search the offline
handbook. The first live search test failed with a CSP `CompileError`, and the exception is
needed for that feature only. `'wasm-unsafe-eval'` allows WebAssembly compilation but not
string eval. Scoping it to the handbook keeps the application's policy unchanged, which a
global relaxation would not.

**Rejected:** removing search from the instance copy, serving the handbook from a second
origin with its own policy, and weakening the global CSP for every response.

## D77 — Every uploaded or fetched document keeps its original bytes

**What:** a successful file upload and a successful URL fetch store the original bytes and
media type in `document_versions.raw_bytes` / `raw_media_type`. This applies to single
submissions and to successful batch entries; plain-text submissions have no separate
original. Failed batch entries keep the same fields for their explicit retry. Raw bytes are
not exposed by the v1 API.

**Why:** PROTOCOL §15 and PURPOSE §3.15 promise that document originals are kept for
backup and restore, and `docs/OPERATING.md` describes a database backup that contains
them. Before this change only failed batch entries had raw bytes, so a backup held parsed
text but not the source and a parser change could not reparse accepted documents. The
existing upload and URL limits bound each stored object, and Postgres TOAST keeps large
values out of the main heap. Documents created before this change cannot be backfilled;
their originals are gone unless the source is fetched or uploaded again.

**Rejected:** keeping only parsed text (breaks backup/restore and the documented promise),
a separate object store (a new runtime dependency and deployment surface for v1), and
storing originals only at approval time (the bytes would have to be held elsewhere until
then).

## D78 — Content signatures override declared URL media types

**What:** the URL reader sniffs PDF and image magic bytes and obvious HTML prefixes before
falling back to the `Content-Type` header. The effective type is what the extractor and
`FetchedDocument.content_type` use; a URL that returns an image is rejected with a clear
`url_fetch_failed` instead of being decoded as text. The same signature check applies to
uploaded files, where filename suffixes remain the final fallback.

**Why:** publishers routinely serve PDFs as `application/octet-stream` and HTML as
`text/plain`. Trusting the header sent binary PDFs through the text decoder and stored
unreadable bytes as document content; a mislabelled PDF also missed the PDF extractor
entirely. Magic bytes are cheap, already understood by the upload path, and cannot be
spoofed by a wrong header. The declared type still handles formats without a distinctive
signature and preserves the existing parser selection.

**Rejected:** rejecting every response whose declared type conflicts with its signature
(too strict for real servers), trusting the header alone (the status quo bug), and
attempting to decode unknown binary data as text after signature checks fail.

## D79 — Trafilatura extracts HTML main content behind a flag

**What:** `HTML_MAIN_CONTENT_ENABLED` switches HTML extraction from the legacy
DOM-to-text walker to Trafilatura's Markdown output. The legacy text remains the fallback
when Trafilatura fails, returns nothing, or returns less than 20% of the legacy text. After
a candidate is accepted, prose blocks from `<article>`/`<main>` that Trafilatura dropped are
appended; navigation, footer, related/share blocks and link-list items are excluded. Tables
removed by Trafilatura are appended from the existing table extractor. The returned title
stays the document's `<title>`.

**Why:** on the synthetic benchmark Trafilatura removed all six boilerplate markers,
retained all article and table tokens, and restored headings, lists, author and date at
sub-millisecond cost. The real ten-page review then found dropped article paragraphs and
figure captions on several pages, so the recovery pass was added before enabling the flag.
The setting default remains false; after the 2026-11-28 review the instance enables it. The
length guard and recovery keep a bad extraction from silently dropping an article.
Trafilatura is Apache-2.0 and runs locally with no network call.

**Rejected:** replacing the legacy parser unconditionally before real-page evidence,
importing Trafilatura's download helpers (they pull optional SOCKS support this application
does not use), letting a short candidate replace a longer page without a fallback, and
recovering every missing `<li>` (related-link lists were the main false positive).

## D80 — URL PDF table extraction is opt-in and does not call vision

**What:** `URL_PDF_TABLES_ENABLED` appends `pdfplumber` table Markdown to fetched URL PDFs.
The extraction runs in a thread, keeps the original PDF as `raw_media_type`/`raw_bytes`,
and switches the parsed content type to `text/markdown` only when tables were added. It
never invokes vision or the figure pipeline.

**Why:** the benchmark preserved table structure that the URL path's pypdf text extraction
flattens, at a few milliseconds for the fixture. Splitting tables from figures lets the
cheap, deterministic part ship independently of the still-unmeasured vision cost and
latency. The flag keeps URL submissions unchanged until the real evaluation.

**Rejected:** enabling the full `parse_pdf_assets` pipeline for URLs (unbudgeted vision
calls and request latency), parsing tables without a bounded thread (blocking the event
loop), and pretending pypdf cell text preserves table structure when it does not.

## D81 — Parser provenance is stored on every document version

**What:** `document_versions.extraction` is a bounded JSONB object recording the parser
engine and version, whether the HTML candidate fell back to the legacy parser, the
main-content flag, recovered article blocks, extracted/appended tables, figure count and a
short fallback reason. It is returned as `DocumentInfo.extraction` to the submitter and to
`documents:review`, never in public corpus responses. Existing versions have `NULL`; no
content is backfilled.

**Why:** the live HTML flag makes the same source text depend on Trafilatura, the legacy
extractor, the recovery pass and the current flag state. Without per-version provenance an
editor cannot tell why two versions differ or whether a reparse actually changed the
parser. The object contains counts and identifiers only, not document text or model prose.

**Rejected:** a global parser setting (cannot explain historical versions), free-text parse
logs (unbounded and hard to display), and exposing the object publicly (it is operational
metadata, not part of the citation contract).

## D82 — Reparse appends a version and never changes approved content in place

**What:** `POST /v1/documents/{id}/reparse` reparses the stored original bytes into a new
`DocumentVersion`, updates the document projection, clears approval, and returns the
document to `ready`/`warning`. It requires `documents:review`; `approved`, `indexing` and
`indexed` documents must be withdrawn first; `ready`, `warning`, `parsed` and `withdrawn`
documents are allowed. No raw bytes means `409 reparse_unavailable`. The old version and its
raw bytes remain immutable, and no indexing job is created.

**Why:** now that accepted URL and file submissions keep originals, parser fixes should be
repeatable without a new upload. A separate version preserves the audit trail and forces
the editor to review the new text before approval; changing an approved version in place
would invalidate citations and the LightRAG source.

**Rejected:** overwriting the current version (destroys history), auto-approving the new
version (silently changes the corpus), re-fetching the URL (the page may have changed), and
allowing approved documents without withdrawal (citation and index inconsistency).

## D83 — Index retries wait out LightRAG's busy and destructive slots

**What:** `LightRAGClient.delete_by_file_source` retries a delete that LightRAG answers
with `status: busy`, polling `GET /health` until the pipeline is idle. `insert_text` treats
the two transient 409 details — a scan classifying files or a clear/delete in flight — as
retryable and waits for `pipeline_destructive_busy` to clear; both paths use a bounded
300-second deadline. The same-name 409 (`Document storage already contains ...`) is raised
immediately. The clean-before-insert path now also fails when the old source does not
disappear.

**Why:** the clean-before-insert path polled the document list until the source disappeared.
LightRAG v1.5.0 removes the source from that list before its background delete releases
`destructive_busy`, so the insert landed inside the delete and was rejected with HTTP 409.
A delete requested while another insert was processing returned HTTP 200 with
`status: busy`; the old client treated that as success and left the source behind. Seven
stale documents failed exactly this way. Polling the list alone cannot close either window,
and retrying a genuine duplicate would loop instead of reporting it.

**Rejected:** treating a 409 or a `busy` delete as success (leaves the old source in place),
treating every 409 as retryable without reading its detail (hides duplicate sources),
sleeping a fixed interval after delete (still races on a slow graph clear), and adding a
fork or including a LightRAG patch (AGENTS.md invariant 7).

## D84 — Failed index jobs restart from the editorial aborted panel

**What:** `GET /v1/review/indexing` also returns `failed` documents whose latest
`document_index` job failed, and `POST /v1/documents/{id}/restart-index` accepts them. The
existing **Restart indexing** button in the editorial "Aborted indexing" panel performs the
restart. A `failed` document without a failed index job — a parse failure — is excluded and
still returns `409 invalid_state`.

**Why:** seven documents that had been manually marked `failed` after the LightRAG busy
conflicts were invisible to the restart action and could only be recovered with direct
database changes. A terminal index failure is operationally the same state as an abandoned
indexing job: the stored version is intact and a clean reinsert is safe. Parse failures have
no such job and belong to the batch retry path, so treating every `failed` document as
index-restartable would mislead the editor.

**Rejected:** allowing every `failed` document to restart (no version/index job guarantee),
adding a second endpoint and UI button (the aborted panel already means "index needs a
retry"), and silently retrying failed jobs in the worker (hides a repeated failure and
bypasses the operator's decision).

## D85 — API keys are managed only from a browser session

**What:** `/api/api-keys` (list, create, revoke) accepts only a session principal with no
pending TOTP. A bearer API key or device token gets `403 session_required`. Created keys are
scoped to the signed-in user, can only request a subset of that user's permissions, and the
plaintext token is returned once. The account menu links to `/settings/api-keys`; the
handbook page is `handbook/content/api-keys.md`.

**Why:** a key that could create another key would survive its own revocation and defeat the
purpose of revoking a leaked credential. The browser session is the only credential the
user can re-authenticate; making key management session-only keeps the revocation boundary
intact. The UI was deferred in Phase 8 because the backend surface did not exist; the model,
hashing, permission intersection and quota enforcement already existed.

**Rejected:** allowing API-key principals to mint successors (revocation bypass), exposing
key management on the public `/v1` surface (PROTOCOL §11.3 says it is not public), and
returning the key hash in list responses (the hash is a credential-equivalent verifier).

## D86 — Scanned PDF pages are transcribed by the vision model, not a local OCR engine

**What:** `pdf_ocr.py` renders PDF pages whose selectable text is below
`PDF_OCR_MIN_CHARS` (default 200) with pypdfium2 and sends them to the configured vision
model with a column-aware transcription prompt. The fallback runs only when at least 80%
of pages are textless, is capped at `PDF_OCR_MAX_PAGES` (default 10), and is skipped
entirely without a vision model. OCR text is labelled per page, stored with
`engine: pypdf+vision-ocr`, `ocr_pages`, `ocr_model` and `ocr_truncated`, and always adds
the `ocr_transcription` document warning. It is wired into URL fetching, file and batch
submission, and reparse.

**Why:** the extraction benchmark showed that RapidOCR recovered every scan but lost
multi-column reading order (mean CER 43%, up to 78%). A column-aware prompt on the same
cached IPCC pages read the left column before the right and footnotes last; the two
single-column pages reached 0.2% CER and the two-column pages stayed in order. Reusing the
already configured vision path avoids a layout parser and a second model stack. A scan has
no selectable text, so the choice is between a reviewed OCR transcription and rejecting the
document; the warning and provenance keep the editor from trusting it silently.

**Rejected:** running RapidOCR unconditionally (the measured column-order failure), adding
Docling or Tesseract (a heavy runtime dependency and image rebuild for a fallback that the
vision path already covers), OCR-ing every page regardless of its text layer (cost without
benefit and duplicate text), and silently treating OCR text as normal extraction (hides
reading-order risk from the editor).

## D87 — Retention status and a manual run live in admin settings

**What:** `GET /v1/config/retention` reports the configured periods, the rows the next run
would touch and the last audit entry. `POST /v1/config/retention/run` starts a dry run or a
real run and is limited to `config:manage`. Both the CLI and the API use the same
`retention_status`/`run_retention` service; an API run records the caller's user id in the
audit row, a CLI run remains a system actor.

**Why:** retention was a CLI-only job, so an operator could not see whether old contexts
or job events were waiting, and the Phase 8 settings surface was deferred for exactly this
missing backend. The counts use the same predicates as the job, so the screen cannot drift
from what the run does. A dry run is the default way to inspect the effect; the real run is
still an explicit action with a confirmation.

**Rejected:** adding a scheduler to the backend (the deployment already runs the job on a
schedule, and a second scheduler would race), exposing the endpoints on the public `/v1`
surface (retention is an operator action), and computing counts in the UI from raw tables
(the UI would need content-level database access and could drift from the job).

## D88 — Four-eyes is an instance policy with an environment default

**What:** `instance.four_eyes_enabled` is nullable. `GET/PUT /v1/config/four-eyes` exposes
the effective value and its source; a saved value is audited as `four_eyes_changed`, and
both single and batch approval use the same helper. An unset value keeps
`FOUR_EYES_ENABLED` from the deployment.

**Why:** Phase 8 needed a toggle, but the rule was an environment flag. A non-null default
of `false` would silently disable four-eyes on an existing deployment that had set the flag
to true during a migration. Nullable plus an explicit source keeps the old behaviour until
an operator changes it, and the audit names who changed a safety rule.

**Rejected:** keeping the flag environment-only (no UI toggle), defaulting the column to
`false` (changes existing deployments during migration), and a per-document override
(the policy is instance-wide and belongs to the approval check, not to individual editors).

## D89 — The app shows backup metadata, never backup files

**What:** `scripts/backup.sh` records the dump timestamp, document/user/original counts,
commit and dump checksum in `settings["backup.last_run"]` after the dump and its
`SHA256SUMS` are written. `GET /v1/config/backup` returns that row to `config:manage`; the
admin settings page renders it. A failed status write is a warning, not a backup failure.

**Why:** a backup status screen must not require mounting the backup directory into the
application container: the dump contains every authored document and is more sensitive
than the running app's normal data flow. Metadata recorded by the script gives the
operator the useful facts without that access. Restore tests run against a disposable
project, so their outcome stays in the operator's terminal rather than being inferred.

**Rejected:** mounting `backups/` read-only into the backend (exposes full dumps),
running `pg_dump` from the app (the app would need credentials and produce untested
backups), and showing a green "backup healthy" claim from this row alone (it proves a dump
was written, not that it restores).

## D90 — A persona preview renders a fixed sample, not a full check

**What:** `POST /v1/config/personas/{id}/preview` renders `rendering/sample.py`, a fixed
`true_but_misleading` housing report, through the real `RenderingService` for the selected
persona and language. The admin curation page shows the narrative, the sample claim and the
consistency result. It costs one render and one judge call; retrieval and verification do
not run.

**Why:** the deferred persona test console was waiting for a paid sample check per persona.
The thing an editor needs to judge is the narrative, while verdicts, evidence and citations
are invariant by design. A fixed sample demonstrates that difference without creating an
archive entry, running retrieval, or depending on the current corpus. Budget enforcement and
usage accounting still apply through the gateway.

**Rejected:** a full check per persona (retrieval and verification cost, an archive entry and
a result that changes with the corpus), a deterministic preview without the render model
(would not show the persona's actual output), and editing the sample in the UI (turns a
preview into a second content store).

## D91 — The instance budget is editable in admin settings

**What:** `GET/PUT /v1/config/instance-budget` reads and updates
`instance.monthly_budget_usd`, returning month-to-date spend and remaining headroom. A
change is audited as `instance_budget_changed` with the previous and new value. The admin
settings page puts the field above the role ceilings and labels the save action with its
full scope.

**Why:** the instance ceiling could only be set during the setup wizard. An operator who
needs to raise or lower it after launch had no supported path, and the role fields looked
like the whole budget when they are only inner ceilings. Editing it next to the role
ceilings makes the hierarchy visible, and the audit names who changed a spend control.

**Rejected:** sending operators through the setup wizard again (it is a first-run flow),
folding the instance value into the role-budget endpoint (different scope, different audit
event and different validation), and auto-saving on blur (a budget change is a deliberate
policy change and needs the explicit save).

## D92 — The audit log is a read-only admin view with secret-key redaction

**What:** `GET /v1/config/audit` returns newest-first audit rows with filters for action
substring, actor, object type and time, plus limit/offset pagination. It requires
`config:manage`. Detail dictionaries drop keys containing `password`, `secret`, `token` or
`hash` and the bare `key`/`api_key`; `key_prefix` and identifiers survive. The admin page
renders the rows and a collapsible detail JSON.

**Why:** the audit log already recorded the new settings changes, but an operator could only
read it in the database. The viewer makes those decisions inspectable without exposing the
dump or adding a second audit store. Redaction is defense in depth: audit writers must not
store secrets, but a future mistake should not turn the viewer into a leak.

**Rejected:** exposing the raw `audit_log` table through an ORM dump (no redaction), adding
a separate compliance database (duplicates the source of truth), and letting every
`usage:read` or `quality:read` holder see actor identities (the admin scope already owns
these mutations and the audit trail).

## D93 — PDF table Markdown drops empty rows and columns before rendering

**What:** `documents._table_markdown` removes rows with no non-empty cell, removes columns
that are empty in every row, and skips a fragment that is left with fewer than two rows or
two columns. `extract_pdf_tables` uses it for file uploads, batches and reparse.

**Why:** pdfplumber returns merged headers, empty cells and cover-page fragments as tables.
On the five real evaluation PDFs the filter lowered the empty-cell ratio from 0.40 to 0.22
and removed one fragment while keeping 0.65 mean expected-token coverage unchanged. A
cleaner Markdown block is cheaper for the index and less misleading to the editor, without
adding Docling or changing which text is recovered.

**Rejected:** dropping every table below a non-empty-cell ratio of 0.4 (it removed expected
tokens on two PDFs), enabling URL table extraction by default (merged headers remain and
the coverage gain is still absent), and adopting Docling only for this cleanup (a heavy
layout parser is not justified by an empty-column fix).

## D94 — Operational signals are cards, not a notification system

**What:** `GET /v1/config/ops` returns the counts of active and aborted index jobs plus the
remaining instance budget and a `budget_low` flag. The admin overview renders three cards:
aborted indexing, active indexing and remaining budget; the budget card uses the false
colour when remaining is at most 10% of the ceiling or USD 1.

**Why:** aborted indexing was only visible after opening the editorial queue, and a nearly
exhausted budget only after reading the spend output. Two counts and the existing budget
service give an operator the signal on the first admin screen without a notification
channel, a scheduler or another table. The threshold is deliberately simple and visible in
the decision, not a hidden policy setting.

**Rejected:** adding email or webhook delivery (no channel exists and delivery needs its
own retry/secret story), persisting an alert table (the counts are derived and must not
drift), and letting the UI compute the counts from raw tables (admin pages would need
content-level queries).

## D95 — Retention deletes audit rows older than one year

**What:** `AUDIT_RETENTION_DAYS` defaults to 365. The dry run and the real run count and
delete `audit_log` rows before that cutoff, just like the other retention classes, and the
run's own summary row is written afterwards. The admin page shows the audit period and the
number of due rows.

**Why:** PROTOCOL §15 says the audit log is kept for one year, but the retention job only
handled contexts, job events, jobs and usage detail. Without this pass the table grows
without a bound and the written policy is false. The deletion is itself covered by the new
`retention_run` audit row, which records the count.

**Rejected:** deleting audit rows silently outside the retention job (no count and no dry
run), keeping audit rows forever (contradicts the published retention table), and deleting
the audit row that records the deletion (it would erase the evidence of the action).

## D96 — The per-user LLM budget is editable in user administration

**What:** `UserInfo` exposes `llm_budget_usd`; `PATCH /v1/users/{id}` accepts it, quantizes
to six decimals and writes a `user_budget_changed` audit row when the value changes. The
admin Users table shows the budget and the create/edit forms accept it.

**Why:** the model and the gateway already enforced `User.llm_budget_usd`, but no operator
surface existed, so every user silently kept the seeded 15 USD. The user budget is the
middle ceiling between the instance and key/role limits; an operator needs to set it without
a database write, and a budget change is a policy change that belongs in the audit trail.

**Rejected:** a separate budget table (the user row already owns the field and the gateway
reads it), a setup-wizard-only control (it is a first-run flow), and one combined
`user_updated` row for both role and budget changes (the audit viewer should show the spend
control separately).

## D97 — An API key carries an optional monthly LLM budget

**What:** `api_keys.llm_budget_usd` is nullable (None inherits the user/instance ceilings),
created from the web key form and returned in `ApiKeyInfo`. `LLMClient` forwards
`X-FS-Api-Key-Id`, the gateway attributes each `UsageEvent` to that key and returns
`429 budget_exceeded` when the key's month-to-date spend reaches its own ceiling. The
migration is additive; existing keys keep `None`.

**Why:** PURPOSE requires budgets per user, key, instance and role, but the key had no
budget field and usage events were never attributed to a key. The key ceiling is the inner
control for a script or integration; it can only tighten the existing user and instance
ceilings. Attribution also makes the usage screen able to answer which key spent what.

**Rejected:** enforcing a key budget at the API request layer only (worker checks run after
the request and would bypass it), estimating key spend from user spend (cannot separate two
keys of the same user), and adding a second usage table (the existing event already has an
`api_key_id` column). Corpus indexing stays under the LightRAG service identity and is not
charged to a submitting key; it is instance work, not a call made for that key.

## D98 — The API-key list shows attributed spend and remaining headroom

**What:** `ApiKeyInfo` gains `spent_usd` and `remaining_usd`. `GET /api/api-keys` sums
`UsageEvent.cost_usd` for the signed-in user's keys in the current UTC month in one grouped
query. The key page shows spend/budget/remaining and marks an exhausted key red.

**Why:** the key budget was configurable but invisible after creation. The gateway already
attributes every call to `api_key_id`, so the list can show the number that matters without
a new table or a per-key request. Keeping the sum grouped avoids N+1 queries for a user with
several keys.

**Rejected:** storing a spend counter on the key row (it would need a write per call and
drift from the usage events), and showing only the configured budget (an operator cannot
tell whether a key is close to stopping).

## D99 — Audit export is filtered, bounded and CSV-safe

**What:** `GET /v1/config/audit/export` reuses the audit filters and the redaction helper,
returns CSV or JSON with at most 10,000 rows, sets `Content-Disposition` and
`X-FS-Export-Truncated`, and prefixes CSV cells that start with `=`, `+`, `-` or `@` with a
single quote. The admin page adds date filters and the two download buttons.

**Why:** operators need the audit trail outside the page, but an unbounded export could take
the database down and an unescaped cell could execute as a spreadsheet formula. Redaction is
shared with the list endpoint, so the export cannot become a leak. JSON is included for
machine processing; CSV for review.

**Rejected:** reusing the JSON list response as the only export (no spreadsheet path),
streaming an unbounded cursor (a forgotten export can exhaust the connection), and
writing a separate export query (it would drift from the list filters).

## D100 — A duplicate links to its original and a pre-corpus submission can be deleted

**What:** `BatchFile` carries `duplicate_of`, the editorial detail pane shows the suspected
duplicate (title, publisher, state) at the top with "open" and — while the duplicate has not
entered the corpus — "delete this duplicate" actions, and the batch table links a
duplicate row to `/editorial?document=<id>`. `DELETE /v1/documents/{id}` (`documents:review`)
soft-deletes a document that never entered the corpus: allowed in `received`, `parsing`,
`parsed`, `warning`, `ready`, `duplicate`, `failed` and `rejected`; `approved`, `indexing`,
`indexed` and `withdrawn` return `409 invalid_state` and must be withdrawn. The endpoint
writes a `document_deleted` audit row with the previous state, `duplicate_of` and `batch_id`.

**Why:** a detected duplicate was a dead end: the queue showed the opaque warning "A
near-duplicate of doc_… exists", the batch screen showed only a state badge, and the row
could not be rejected (reject only accepts ready/warning/parsed/approved), so duplicates
accumulated forever. Deleting before approval is safe because nothing was indexed; after
approval the document may already be citable, so the existing withdraw path — which removes
the LightRAG source and triggers re-checks — is the only correct removal. A soft delete
keeps the stored original bytes and the audit trail and frees the content hash, because
duplicate detection already filters `deleted = false`.

**Rejected:** allowing delete in every state (would hide rows that LightRAG still serves
and break the provenance of past results), a hard row delete (loses the audit trail and the
stored bytes an operator may still need), reusing reject for duplicates (reject is an
editorial decision and does not remove the row from the batch or the queue), and requiring
a reason for delete (the action has no editorial meaning; the audit row records the
fingerprint of what was removed).

## D101 — A Git worktree gets its own checkout, not its own stack

**What:** Parallel work happens in Git worktrees, but there is one live Compose project,
started from the main checkout. `make verify` runs inside a worktree; everything that
addresses the shared project or its fixed loopback ports — `stack-up`, `stack-down`,
`bootstrap`, `seed-fixtures`, `stack-smoke`, `spend`, `retention`, `backup`,
`schemathesis`, `eval-live` and the end-to-end run — runs only from the main checkout, after
the change is applied there and the images are rebuilt. The split is in
`docs/OPERATING.md` and referenced from `AGENTS.md`.

**Why:** `docker-compose.yml` fixes the project name `fact-spreader`, every host port, the
named volumes and the two image tags. A stack started from a worktree is therefore not a
second instance: it recreates the same containers against the same volume, lets the backend
entrypoint run `alembic upgrade head` on the shared database, and retags
`ghcr.io/caboe/fact-spreader-server/backend:$APP_VERSION` so the next start of the main
stack runs worktree code with no visible change. A genuine second instance needs the project name, every published port and
both image tags parameterized, and then carries its own empty corpus with its own
bootstrap, which makes "what ran" and "what ships" two different things.

**Rejected:** a stack per worktree as the default (needs the parameterization above, a
duplicated corpus and first-run cost, and two answers to which code produced a report);
serializing all work on one checkout (the unit, integration and migration suites already
isolate themselves through Testcontainers, so worktrees are safe for everything except live
evidence); and deriving the Compose project name from the directory (every worktree would
become an instance with an empty database, silently hiding the main corpus).

## D102 — `VERSION` and a checked tag are the release identity

**What:** the repository-root `VERSION` file holds the release number; the backend reads it
at runtime and records it as `software_version`, the FastAPI document version and the
`/healthz` version. `backend/pyproject.toml`, both `package.json` files, the committed
OpenAPI document, the Compose `APP_VERSION` defaults and the changelog mirror it, and
`make release-check` fails when any mirror disagrees. A release is an annotated `vX.Y.Z` tag
on `main`; `.github/workflows/release.yml` re-runs `make verify`, publishes the backend and
edge images to GHCR as `VERSION` and `VERSION-<shortsha>` plus the Postgres base as `16` and
`16-VERSION`, and creates the GitHub release from the matching `CHANGELOG.md` section.
`docs/RELEASING.md` holds the checklist and the upgrade notes.

**Why:** `software_version` was a literal in three places, so any release would have kept
claiming `0.1.0` in every result and in `/healthz` — a provenance lie in a system whose
§16 promises the software version per result. A tag alone is also not deployable: the stack
built local `factspreader/*` names that nobody could pull. Compose now names the GHCR
coordinates the workflow publishes, so a pinned `APP_VERSION` runs exactly the tagged
build.

**Rejected:** `setuptools_scm` (a build-time dependency and Git inside the image, while the
project is deliberately not installed into the image); Docker Hub (a second account and
namespace, where GHCR is tied to the repository and its token); a moving `latest` tag
(contradicts the pinned-image rule, D2); and bumping only `pyproject.toml` (the frontend
manifests and the generated contract would silently drift).

## D103 — v2 is the federation only

**What:** v2 delivers peer registration, Ed25519 request signing, snapshot + change-cursor
sync, imports into the local approval queue, a per-peer approval mode (`review` by default,
`auto` only as an explicit editorial policy), licence-aware export and a per-peer trust
cap. The other deferred items — share
links, public mode, webhooks, tier-3 web search, the Safari extension, image authenticity,
statement selection and e-mail notifications — stay deferred and get their own release and
their own policy decisions. The wire format, cursor, tombstones, limits and error codes
are specified in `PROTOCOL.md` before any code.

**Why:** the deferred list is not one coherent release; each item carries an unresolved
policy question (share-link visibility and context privacy, tier-3 evidence rules,
extension platform support). Federation is the only item v1 prepared end to end in the
data model (`instance_id`, origin fields, versions, licence, approval information), so it
pays that preparation back with one additive migration — its own tables and a few nullable
origin fields, no content rewrite — and can ship as one vertical slice.

**Rejected:** bundling all deferred items (unreviewable, mixes legal and product questions
that need separate answers); dropping federation (the prepared columns would rot and a
later addition would need the migration v1 paid to avoid).

## D104 — Peer export shares metadata by default, never a quotation disguised as a summary

**What:** `redistribution` defaults to `metadata_only`, including for a missing or unknown
licence. The operator may override it per document; the override is explicit, reasoned and
audited, and the legal responsibility stays with the operator. Metadata always travels.
Text travels in exactly two shapes: a generated summary of at most 150 words and never
longer than 25 % of the document's words, marked as a generated description, carrying no
quotation marks, never used as evidence, and regenerated when it shares a verbatim span of
more than 25 characters with the source; and a verbatim excerpt of at most 1,500 characters
and at most 10 % of the document's characters, one contiguous passage, only under
`excerpts_only` or `full_text`. A receiving instance stores the received state and may only
narrow it, never widen it. Third-party content is not re-exported; the provenance chain
enforces that. Withdrawals travel as deletions.

**Why:** the two shapes answer different legal questions. A summary is our description, so
it must not become a substitute quotation — hence the word limit, the generated marker and
the overlap check. An excerpt is a quotation, so it needs an absolute and a relative cap:
1,500 characters alone would be most of a short document, and 10 % alone would be hundreds
of pages of a long one. `metadata_only` as the default means a forgotten decision fails
closed, and the audited override keeps the operator, not the software, responsible.

**Rejected:** 150-character summaries (the first number was a slip; that is a headline, not
a summary, and truncating at 150 characters cuts mid-sentence); treating a summary as an
excerpt (it would need the quotation rules and would still read as a quote); an absolute
excerpt cap without a relative one (unbounded share of a large work); a relative cap
without an absolute one (a 400,000-character report would still export 40,000 characters);
letting the receiver apply its own state upward (it would defeat the sender's licence).

## D105 — Peers authenticate with Ed25519 HTTP Message Signatures

**What:** every instance owns an Ed25519 key pair created at first start; the private key is
encrypted at rest with the provider-key key. `GET /v1/instance` publishes the public keys
with key id and validity. A peer is entered by base URL, fetched over TLS, and recorded as
(`instance_id`, fingerprint), with optional out-of-band fingerprint confirmation on first
contact. Every sync request signs method, path, query, body digest, creation time and a
nonce (RFC 9421), with a Redis replay window. An unexpected `instance_id` or key-set change
blocks the peer with an audit entry. Rotation adds a new key id and retires the old one
after an overlap period.

**Why:** the signature authenticates each request independently of TLS termination, so a
reverse proxy, load balancer or terminated TLS connection cannot silently impersonate a
peer, and the audit can attribute every imported document to a verified key. Ed25519 keys
are small, rotation is additive, and nothing symmetric has to be stored on both sides.

**Rejected:** a shared secret (symmetric, no non-repudiation, rotation needs coordinated
downtime); mTLS (every operator must obtain and renew a client certificate, and Caddy
terminates TLS before the backend); TLS alone (any host that can reach the port is trusted,
and the proxy hides the client identity); a JWT signed by a shared issuer (that is a
central authority the federation deliberately does not have).


## D106 — A per-peer approval mode is the explicit approval for imported documents

**What:** every peer carries `approval_mode`, `review` (default) or `auto`. In `review`, an
imported document goes through the normal editorial queue. In `auto`, an imported document
with content is approved at import, indexed, and recorded with `approval.method =
"peer_adoption"`, the acting editor and the peer's approval; `auto` is refused while the
effective four-eyes setting is on, never applies to a `metadata_only` bundle, and never
applies below the instance's gate minimum. Only `documents:review` or `federation:manage`
can set it, every change is audited, and the peer's approval is shown in the queue and the
report provenance. The human confirmed on 2026-12-04 that this per-peer mode is the explicit
approval required by invariant 5.

**Why:** a peer whose approvals an editor trusts should not force duplicate review work, but
the invariant forbids an automatic default. The distinction is authorship of the decision: a
named editor turned `auto` on for a named peer, the policy is visible and reversible, and
every adopted document records which policy approved it. Nothing is approved because the
software guessed; something is approved because an editor said "for this peer, this is how
we approve".

**Rejected:** a global "auto-approve imports" setting (no per-peer trust, and the closest
thing to the automatic approval the invariant forbids); always requiring individual review
(makes the mode pointless and duplicates work for a trusted peer); allowing `auto` while
four-eyes is on (a standing policy cannot provide the second pair of eyes per document);
applying `auto` to metadata-only bundles (nothing to approve and nothing to index).

## D107 — The export change log is append-only with commit-ordered sequences and HMAC cursors

**What:** every state change that affects export writes one row to `document_changes` in the
same transaction as the document update, after taking a transaction-scoped advisory lock.
`seq` is a `BIGSERIAL`; the lock is released at commit, so the insert order equals the commit
order. The cursor is an opaque `{"instance_id", "seq"}` signed with a key derived from
`APP_SECRET_KEY`; the receiver stores it and the server rejects a forged or foreign cursor as
`400 invalid_cursor`. Rows are never pruned or updated. The migration seeds one row per
existing exportable document.

**Why:** a plain sequence assigned inside a transaction can commit out of order: a reader can
observe seq 7 while seq 6 is still uncommitted, advance its cursor past 6, and never see that
document. Serialising only the change-log insert keeps the hot path small while making "seq
order equals commit order" true, which the ordering test asserts. An append-only log means a
new peer can walk from the beginning and no cursor expires. Binding the cursor to the caller
prevents one peer from reading another peer's position, and deriving the key from the
deployment secret means a secret rotation starts a fresh, converging walk instead of leaking
a permanent position.

**Rejected:** `MAX(seq)` polling without a lock (commits out of order, silently skipped
changes); pruning after N days with expiry (new peers miss documents; withdrawn documents have
no tombstone); exposing the raw sequence as the cursor (enumerable and reusable across peers);
storing a server-side sync position per peer instead of a cursor (the log is the contract, and
a second receiver of the same peer must be able to catch up independently).

## D108 — v2 is one additive migration, and a metadata-only import is provenance, not content

**What:** the federation release adds five nullable document columns (`origin_version`,
`via_instance_id`, `approval_method`, `peer_approved_at`, `peer_summary`) and four tables in
one migration, backfills `origin_version = version`, and rewrites no document content. A
`metadata_only` import creates a document row in state `received` with no `DocumentVersion`,
a `federation_no_content` warning, and `409 no_content` on approval. The local
`content_hash` for such an import is derived from the peer and origin identifiers, so it can
never collide with a submitted document.

**Why:** the v1 plan was honest that federation would need a schema change; hiding it would
have made an upgrade surprise. Nullable columns mean an old row is still valid and a rolling
backfill is unnecessary. A metadata-only document has nothing to index, so inventing an empty
version would let the queue and the approval path pretend it had text; `received` plus the
warning keeps the state machine truthful, and the distinct hash keeps duplicate detection from
matching identifiers against real content.

**Rejected:** claiming "no migration needed" (false; the change log and the origin fields are
new); a separate `imported_documents` table (a second read path for every document query);
storing metadata-only as an empty `DocumentVersion` (approval would index nothing and claim a
hash that does not exist); hashing the title or empty string for the duplicate key (a real
submission could match it).

## D109 — Federation summaries use an optional `fs-summary` role and a versioned cache

**What:** a peer bundle carries a generated summary only when the operator assigned the
optional `fs-summary` role. The summary is generated on export through the gateway with
consumer `federation_summary`, in the document's language (English outside the supported
set), capped at 150 words and 25 % of the document's words, and rejected when it contains a
quotation mark or shares a verbatim span longer than 25 characters. A failed check is
regenerated once; a second failure omits the summary with `summary_consistency_failed`, and
a missing role or model error yields `summary_unavailable`. Neither blocks the document.
Results are cached in `federation_summaries` per document version, language and model id,
so a new version or a model change is a cache miss by construction.

**Why:** the summary is our description, not a quotation (D104); the role is optional
because an operator may not want to pay for descriptions, and the protocol already defines
what a missing summary means. Generating on export keeps the cost at the moment the
document actually travels. The cache key is the invalidation rule: a new version, a
different language or a different summary model cannot reuse the old text.

**Rejected:** generating at approval (pays for summaries nobody requests, and a withdrawn
document keeps the cost); using `fs-chat` for summaries (an instance cannot express "no
summaries" without disabling rendering); caching on the document id alone (a new version
would silently reuse the old description); treating a failed check as an export failure
(the document is still shareable under its content mode).

## D110 — The change row carries the content hash so metadata does not force a bundle fetch

**What:** every `document_changes` row records the document's current `content_hash` (null
for a metadata-only document). A receiver that already holds the same origin version and
sees the same hash applies the licence and a narrower redistribution from the row without
fetching the bundle. A different hash triggers the fetch and the
`federation_version_conflict` comparison.

**Why:** most change-feed traffic is metadata (a licence change, a narrowed redistribution),
and fetching every bundle to discover that nothing changed wastes the peer's rate limit and
bandwidth. The hash is already computed for the document; carrying it makes the
"changed no content" branch provable from the row alone while keeping the full comparison
for a real content change. It is an additive optional field under the `fcp-fed/1` rules.

**Rejected:** fetching every bundle unconditionally (simple, but the dominant cost of a
sync with many metadata changes); trusting `version` alone (a same-version content change
is exactly the integrity error the protocol requires detecting); a separate metadata
endpoint (another round trip for the same bytes).

## D111 — An adopted import records the editor who enabled adoption, not a system actor

**What:** `federation_peers.approval_mode_by` and `approval_mode_at` record the editor who
last set the policy. An import approved by `approval_mode = auto` stores that editor in
`approved_by`, sets `approval_method = peer_adoption`, and writes an audit row with the peer,
the document, the origin version and the effective grade. A local approval through the
queue sets `approval_method = editor` on the same field.

**Why:** the invariant requires an explicit approval by a named person; "the software
approved it" is exactly what the invariant forbids. Persisting the policy author makes the
adoption attributable even when the importing worker had no session, and it answers the
editorial question "who decided this peer is trusted?". The field is the local approval
method, so a manual approval of a formerly auto-approved document cannot keep claiming
`peer_adoption`.

**Rejected:** recording a system user (unattributable and visible in reports); reading the
latest audit entry at import time (fragile and racy); a boolean `adopt_approvals` (cannot
name the acting editor, D106).

## D112 — A duplicate import stays visible as `duplicate` and is never adopted

**What:** an imported document whose verified content hash matches a local, non-deleted
document is stored in state `duplicate` with `duplicate_of` set, its origin kept and a
`duplicate_suspected` warning. It can be linked or dismissed like any duplicate submission,
and it never enters the corpus on its own. The `auto` policy refuses it.

**Why:** the same report can arrive through a submission and through a peer, or through two
peers. Approving both would index the same content twice, double its weight in retrieval and
create two citation paths for one source. Keeping the row visible tells the editor what
happened and lets them choose the canonical copy; silently dropping it would hide a peer's
delivery and make withdrawal propagation unpredictable.

**Rejected:** rejecting the duplicate outright (the editor cannot see which peer delivered
it); merging into the existing document (the origin and approval records of two instances
would collide); using the title as the key (two different reports can share a title, and the
same report can have two).

## D113 — Key rotation is operator-triggered with a 24-hour overlap and peer self-healing

**What:** `POST /api/federation/keys/rotate` creates a new active Ed25519 key and gives the
previous key a `retired_at` 24 hours in the future; both are published in
`GET /v1/instance`. Peers keep verifying the old key during the overlap. When a peer
receives a request with an unknown `kid` for a registered instance, it re-reads that
instance's document once and accepts the key set only if the previous active keys are still
published or carry a `retired_at`; it then stores the new keys and verifies the request. An
invalid set blocks the peer with `peer_identity_changed` and an audit row; nothing unblocks
automatically.

**Why:** an operator needs a way to replace a key without coordinating a downtime, and the
protocol already defines the overlap. Fetching the document on the first unknown key makes
rotation work without asking every peer to press a button, while pinning the instance id
and requiring the old keys to remain published prevents a hostile key-set replacement.
Refusing a retired key after the overlap closes the window.

**Rejected:** rotating on a schedule without an operator (an instance could rotate while
nobody watches, and a lost key would be silent); a shared secret rotation (D105 rejected
symmetric credentials); trusting the first fetch after an unknown `kid` without checking
the previous keys (a compromised peer document could swap the identity); unblocking
automatically on a later valid document (the operator must see the identity change).

## D114 — Outbound federation calls retry narrowly, break per peer and connect to a checked address

**What:** the sync client retries three times with exponential backoff and jitter on `5xx`,
timeout and connection errors, and on `429` after its `Retry-After`; other `4xx` are final.
Five consecutive failures open a per-peer circuit breaker for five minutes, then allow one
half-open attempt. The export surface limits each peer to 300 requests per minute and
returns `429 rate_limited` with `Retry-After`. A peer URL must be HTTPS; its host is
resolved once, private/loopback/link-local/metadata addresses are refused unless an exact
CIDR is in `FEDERATION_ALLOWED_PRIVATE_CIDRS`, and the request is sent to the checked address
with the public `Host` and TLS SNI. Redirects are never followed.

**Why:** a peer outage must not turn into a retry storm against that peer or a stuck sync
loop, and a rate-limited peer must be respected rather than counted as broken. Returning to
a specific IP after checking it is the only way to make the SSRF guard meaningful against a
second DNS answer; the allowlist keeps a deliberate LAN pair possible without opening every
private range. The `Retry-After` header is what makes the receiver's limit actionable.

**Rejected:** retrying every error (a 404 or a signature failure never succeeds by
repeating); an in-memory breaker (a restart would forget the failures; the peer row keeps
them); a global rate limit (one noisy peer must not starve the others); resolving and then
letting the HTTP client resolve again (DNS rebinding); following redirects (a redirect
would bypass the checked address).

## D115 — A dev overlay and a version-independent dependency layer shorten the edit loop

**What:** `backend/Dockerfile` installs the dependencies from a requirements file that an
extra stage exports from `uv.lock` (`uv export --no-emit-project --no-header`, with
hashes, installed by `uv pip sync --require-hashes`), instead of `uv sync` after copying
`pyproject.toml` and `uv.lock`. `compose.dev.yml` is an explicit overlay (`make dev-up`)
that runs the checkout's backend code in the existing backend and worker containers through
read-only bind mounts, with `uvicorn --reload` and `watchfiles` for the workers.
`make verify-fast`, `PYTEST_ARGS`, `E2E_ARGS` and `make web-dev` are the inner loop;
`make verify`, `make stack-up` and the full live checks remain the gate and the evidence.

**Why:** both lock files carry the project's own version, so the release bump to 0.2.0
invalidated the whole dependency layer and the rebuild took 20 minutes while a second build
held the uv cache lock. The exported list is identical across version bumps (checked by
building with a bumped version: the install step is `CACHED`) and installs the same 60
packages as before. A Python change otherwise means a rebuild and a container recreate per
edit; with the overlay it is live in under a second. The overlay changes only `command` and
read-only mounts, so the stack it runs is otherwise the production one, and
`make compose-check` enforces that.

**Rejected:** `docker compose watch` (needs a running foreground watcher per session and
syncs into the container layer, which a recreate silently discards); an auto-loaded
`docker-compose.override.yml` (every `docker compose up` would run unbaked code, including
the acceptance path); running the backend on the host (LightRAG reaches the gateway at
`http://backend:8000`, so the host process would not be the one it talks to); removing the
version from `pyproject.toml` (release-check mirrors it, and the stage fixes the cause
without changing the release rule).

## D116 — The 0.2.0 gate is a local two-instance run, not two hosts

**What:** On 2026-12-07 the 0.2.0 release gate ran as two independent Compose projects on
the development host, each with its own Postgres, Redis, LightRAG, backend, two workers and
signing key, exposed over two public HTTPS Cloudflare quick tunnels. The operator accepted
that this replaces the two-host prerequisite for 0.2.0. The results and the exact instance,
peer and document ids are in `docs/FEDERATION_LOCAL_ACCEPTANCE.md`; the acceptance table in
`docs/FEDERATION_LIVE_CHECK.md` records the run.

**Why:** the VPS is reserved for production and must not receive the candidate image, test
documents, peers or instance keys. The local pair still exercised real HTTP, public TLS and
DNS, separate databases, the real worker, both content modes, review and `auto` approval,
withdrawal and rotation. It cannot exercise two physical hosts or independent clocks/NTP,
so the deviation is recorded rather than presented as a two-host check.

**Rejected:** installing the candidate on the production VPS (would put test data and test
keys on the production host); calling the in-process two-app harness a release gate (no
real HTTP, TLS or worker); treating two containers on one host as equivalent to two hosts
(it does not cover the clock or host boundary). The default gate for later releases stays
the two-host check.

## D117 — LightRAG is pinned to v1.5.8 and authentication is mandatory

**What:** The stock LightRAG image moves to `v1.5.8`, and Compose now requires
`AUTH_ACCOUNTS`, a random `TOKEN_SECRET`, `WHITELIST_PATHS=/health` and a restrictive
`CORS_ORIGINS`; the 9621 port is no longer published. The backend also rejects a retrieved
chunk unless its `<document_id>@v<version>` reference matches exactly and its text is a
verbatim part of that approved version.

**Why:** v1.5.0 with an empty `AUTH_ACCOUNTS` reported `auth_mode=disabled`, issued guest
JWTs and left `/api/*` whitelisted; anyone who reached the port could read or write the
corpus and spend the instance budget. The source check closes the backend half: a chunk
injected through the open API would otherwise appear with an approved document's title,
publisher and grade. See the 2026-12-07 audit (H2).

**Rejected:** keeping a published port "for debugging" (the dev overlay and `exec` cover
it); trusting LightRAG's file path alone (an unanchored match accepted `xdoc_…`); masking
the issue in the backend by refusing all external addresses (LightRAG is an internal
service).

## D118 — The SSRF guard resolves once and connects to the checked address

**What:** `fetch_readable` resolves the hostname once, validates every answer, and sends
the request to the validated IP with the public `Host` header and TLS SNI, re-doing that
for every redirect. Non-ASCII hostnames and ASCII hosts that IDNA would rewrite are
refused. `httpx` runs with `trust_env=False`, and the circuit breaker is shared per origin
across short-lived clients.

**Why:** the previous guard resolved with `socket.getaddrinfo` (IDNA 2003) and then let
`httpx` resolve again (IDNA 2008), so a check-then-use race or an IDN mismatch could pass a
public name and connect to loopback or a metadata service. The audit proved both
deterministically (H1).

**Rejected:** blocking only private literals (does not stop rebinding); a second resolve
with a short TTL cache (still two sources of truth); proxying through an egress service
(adds a component and still needs the same pinning).

## D119 — Credential changes need a session plus re-authentication, and TOTP is staged

**What:** TOTP setup/confirm/disable require a browser session, the account password, and
the current TOTP/recovery code when a factor is already active. A new secret is stored in
`users.totp_pending_enc`; the active secret and `totp_enabled` stay untouched until the new
code is confirmed. Login refuses a TOTP code whose time step was already accepted, recovery
codes are 128-bit and single-use, and every TOTP change writes an audit row.

**Why:** `current_principal` accepted API keys and device tokens and `setup` immediately
set `totp_enabled=false`, so any credential could take over the second factor and lock the
owner out. Staging fixes the denial-of-service half and re-authentication fixes the
takeover half (H3, M2).

**Rejected:** password-only TOTP reset for self-service (a stolen cookie is enough);
overwriting the active secret on `setup` (locks the owner out before confirmation); strict
one-time codes on the re-authentication path (the code that opened the session could not be
used for the change; `single_use=False` there is deliberate).

## D120 — Device tokens are owner-scoped and bound to the credential that minted them

**What:** `devices:manage` leaves the user/researcher/editor role templates and becomes an
operator permission again; a signed-in user lists and revokes only their own devices.
Device creation needs a session or a bearer credential holding `devices:manage`, and a
token minted by a key stores `device_tokens.api_key_id`, is cut when that key is revoked or
expires, and never holds more than the key.

**Why:** every role template carried `devices:manage`, and the route treated it as "see
all", so any user could list and revoke every extension token in the instance; any
credential could mint a non-expiring successor that survived its own revocation (H4, M4).
PROTOCOL §1.1/§11 say "own devices; operator all".

**Rejected:** adding a second permission for "own devices" (a signed-in user needs no
permission to see their own rows); keeping operator visibility on the user template
(contradicts the protocol).

## D121 — The auth surface has rate limits and a constant-time unknown-account check

**What:** an in-process fixed-window limiter on the application instance caps login per
email and per IP and TOTP/setup per user and per IP, returning `429 rate_limited` with
`Retry-After`. An unknown email still spends one Argon2 verification against a fixed dummy
hash, and the setup token comparison encodes before comparing.

**Why:** 40 failed logins and 30 wrong TOTP codes had no lockout, the undefined
`rate_limit_per_minute` was unused, and an unknown email answered in 2–4 ms versus ~25 ms
for a known one (M2). The limiter lives on the app instance so tests and restarts start
clean; a replicated deployment would move it to Redis.

**Rejected:** a module-global limiter (leaks state between tests and apps); a global
`/v1` limiter in the same change (needs the authenticated principal and the protocol's
header contract, tracked separately).

## D122 — Index jobs re-verify approval and version, and lifecycle changes cancel them

**What:** `run_document_index_job` locks the document row and refuses to insert unless the
document is not deleted, its state is `approved`, the job's payload version equals the
document version, and the version's content hash equals the document's. It re-checks after
the LightRAG wait and deletes a source written after a concurrent reject/withdraw. Reject,
withdraw, tombstone, reparse, soft delete and a federation upgrade cancel queued index
jobs; a re-index only re-approves documents that are still `approved` or `indexed`.

**Why:** the job indexed whatever version was current when it ran, so a rejection after
approval, a peer v2 upgrade after v1 approval, or a tombstone could put unapproved content
into LightRAG — a direct break of invariant 5 (H6).

**Rejected:** trusting the job payload as the version source (the approve path has to
carry it, and old queued jobs do not); relying only on LightRAG's async delete (the window
is the bug).

## D123 — Federation refuses the local instance id and binds imports to the peer

**What:** a peer may not claim this instance's own `instance_id` (`409
peer_identity_conflict`), ids must match the `inst_<ULID>` format, and registration is
refused while imported documents still reference the id of a deleted peer. Imported-document
lookups match `origin_instance_id`, `via_instance_id` and `origin_document_id`, and
`documents` gets a unique constraint on `(origin_instance_id, origin_document_id)`.

**Why:** `_local_document` matched only `origin_instance_id`, so a peer claiming our id
could withdraw, overwrite or re-queue locally authored documents; reusing a deleted peer's
id had the same effect on its imports (H7).

**Rejected:** a per-peer id prefix (does not help already-imported rows); trusting the
`by_instance` lookup after a hard peer delete (the row is gone).

## D124 — Request bodies are capped at the edge and in the ASGI app

**What:** Caddy rejects oversized bodies per route group (`/api` 2 MB, a fact-check upload
32 MB, a document batch 220 MB) and `BodyLimitMiddleware` repeats the cap in the backend so
the Vite dev proxy cannot bypass it. URL fetches stream with a decoded-byte cap and an
overall deadline; PDFs get a page cap and DOCX/ZIP a declared-expansion and ratio cap.
Images are opened with an explicit format allowlist and Pillow's pixel cap.

**Why:** FastAPI read a declared 512 MiB JSON body before authentication, a gzip bomb
expanded to hundreds of MB before the size check, and a large PDF or DOCX blocked the
event loop (H5). Parser isolation in a worker/subprocess is still outstanding; these caps
bound the damage in the meantime.

**Rejected:** relying on the reverse proxy alone (the dev path bypasses it); buffering the
body to count it (the memory is the problem); a single global cap (the batch contract
allows 200 MB).

## D125 — Pillow is pinned to 13.x and only decodes the accepted formats

**What:** `pillow>=13,<14` (lockfile moved 11.3.0 → 13.0.0) and `Image.open` gets
`formats=("PNG", "JPEG", "WEBP", "GIF")` plus `Image.MAX_IMAGE_PIXELS` from the settings.

**Why:** 11.3.0 carried memory-corruption advisories in PSD, JPEG2000 and TIFF decoders,
and every registered format was reachable through the image path (H8).

**Rejected:** keeping 11.x and disabling individual formats (the advisories cover formats
the product accepts); a second image library (no benefit for the accepted formats).

## D126 — The archive redacts context metadata and retention clears it

**What:** `GET /v1/claims/{id}` nulls `input.url`, `input.file_name` and
`input.context.author` for callers without `quality:read`, and publishes nothing of a
blocked input. Retention now also clears `url` and `file_name` at the context period.

**Why:** the archive returned post URLs, author names, a file name and full file text to
every credential; blocked sexual-minor inputs stayed readable, and retention never deleted
`input.url` (M1). PROTOCOL §3 and §15 define the redaction.

**Rejected:** redacting the claim text itself (the protocol keeps it public); role-gating
the whole archive (the archive is a product feature for all signed-in users).

## D127 — A provider key never follows a `base_url` change, and registry changes are audited

**What:** changing a provider's base URL without supplying a new key clears the stored key;
external providers must use `https`; provider create/update/test write audit rows. A
provider's `is_local` flag now propagates to all of its model rows.

**Why:** `PATCH provider {base_url: attacker}` kept the key and `/test` sent it there, and
the gateway's data-flow decision read the per-model `is_local` copy, which a provider flip
never updated (M6, M9).

**Rejected:** a host allowlist (breaks operator-configured gateways); read-time join from
model to provider (the model row is the assignment identity; updating it is simpler).

## D128 — Untrusted text is delimiter-neutralised and injection results stay out of the cache

**What:** a prompt copy escapes `<input>`, `<context>`, `<statement>`, `<substance>` and
`<narrative>` tags and neutralises `[E#]` tokens in untrusted text. A result carrying the
`prompt_injection` warning is not written to the shared semantic cache.

**Why:** a value could close its delimiter and have the remainder read as instructions, and
an injection-flagged result served from the cache became another user's preliminary answer
(M7). This is defence in depth; flags are still detected and the model is still told the
text is data.

**Rejected:** stripping angle brackets from stored text (changes the checked content);
per-request random delimiters (breaks deterministic prompt versions and caching).

## D129 — Stored and rendered URLs must be absolute http(s)

**What:** `DocumentMetadata.url` is validated where it enters the system, peer imports drop
a non-http(s) URL, and the SPA only renders a source link when `safeHttpUrl` accepts it.

**Why:** a `javascript:` document URL reached an `href`; Chrome's `target=_blank` saved the
current page, but the next component without it would execute in the app origin (M13).

**Rejected:** sanitising at render time only (other clients consume the API); stripping the
scheme (turns a source into a relative path).

## D130 — The 2026-12-07 audit is fixed in priority order; remaining findings are recorded

**What:** The high findings (H1–H8) and the immediate medium findings (M1–M7, M9, M12,
M13) are fixed with tests, docs and `docs/SECURITY.md` updated. The following remain open
and are listed in the audit rather than silently closed: a global `/v1` token bucket with
the protocol's rate headers (M2 remainder); per-secret key derivation instead of one
Fernet key for provider keys, TOTP seeds and the federation key (M5 remainder);
delimiter neutralisation is defence in depth, not a replacement for a robust injection
detector, and research-query `[R#]` forgery is not separately hardened (M7 remainder);
limits/moderation before every paid vision call, research budgets, batch daily limits and
a budget reservation (M8); the remaining federation hardening sweep (M10: signed bundle
responses, pre-auth fetch ordering, sync size/time/page caps, trust-cap on evidence);
database role separation and OS/image currency (M11); CI action SHA-pinning and image
signing/digests (M14); parsing in a bounded worker/subprocess; and a first-class TOTP
re-enrolment notification.

**Why:** the remaining items change deployment, schema or provider contracts and need a
live stack and a budgeted run; claiming them fixed without that evidence would be worse
than the honest list. AGENTS.md reserves hard-invariant changes and dependency/image bumps
for explicit entries and (where named) human confirmation.

**Rejected:** one large unreviewable change; marking the audit complete because the high
findings are closed.

## D131 — The 0.3.0 fix round regressed worker egress, login lockout and breaker handling

**What:** The retest of `a50cbff` (0.3.0) found three regressions introduced by D117–D129,
fixed in this round:
1. the worker was attached only to the `internal` network, so federation sync and peer
   fetches had no egress. The worker now shares the non-internal `edge` network with the
   backend; Redis and LightRAG got separate internal networks (`cache`, `internal`) so the
   data plane is not flat. `make compose-check` asserts the network sets.
2. the login limiter counted every attempt before authentication and keyed the budget by
   email, so junk requests could lock a known account out. Only failed attempts are
   counted, a correct password never consults the per-email budget, and the IP budget was
   raised to a shared-NAT-safe value. The TOTP password oracle (distinct 403 only for a
   correct password) is gone: missing and wrong codes return the same 401 as a wrong
   password.
3. the circuit breaker (now actually opening after D118) escaped `CircuitOpenError` as a
   500 in the LLM/LightRAG clients and URL fetch, and it was keyed by the pinned SSRF IP,
   so five failures against one shared CDN address could block every site behind it. The
   breaker maps to a 503 and URL fetches key it by the public host. `FORWARDED_ALLOW_IPS`
   is narrowed from `*` to Docker/loopback ranges.

**Why:** these were operational/security regressions of the previous round, not new audit
findings; leaving them would have meant a security release that broke federation and could
be used to deny logins. The retest has the PoCs; the new tests in `test_auth.py`,
`test_ssrf.py`, `test_security_hardening.py` and `test_check_compose.py` cover the fixed
behaviour.

**Rejected:** reverting the breaker/pinning work (the SSRF fix stays); removing the per-IP
limit entirely (a shared NAT needs a high cap, not none); keeping the old 403 TOTP code for
UX (the login form already shows the code field, so a generic 401 is acceptable).

## D132 — Retest round: H5 scope/encoding, H2 retrieval integrity, M1/M7 and federation

**What:** Additional fixes from the retest, beyond D131:
- H5: the 220 MB Caddy/ASGI body cap applies only to the exact `POST /v1/documents/batches`
  route (32 MB for a single document or fact-check upload, 2 MB elsewhere); stacked
  `Content-Encoding` is refused and one gzip/deflate layer is decoded by us with
  `decompressobj(max_length)`; OCR page renders are pixel-capped; DOCX and batch ZIP
  expansion is measured from the actually decompressed bytes instead of the header's
  declared sizes; batch estimates stop at the page cap.
- H2: `/v1/search` and `/v1/retrieval` now use the shared `chunk_integrity` rule (exact
  source, current version/content hash, at least a two-word verbatim fragment) like the
  check pipeline; rejecting an approved document writes a peer tombstone (H6); NAT64/6to4
  embedded IPv4 addresses are refused (H1 residual).
- M1/M7: archive `context` is withheld entirely without `quality:read`; blocked results are
  excluded from archive queries and search; the fast cache clears foreign
  statements/spans/flags; old job payloads are redacted by retention; the semantic-cache
  guard uses the moderation injection category; delimiter escaping is
  case/whitespace/full-width-insensitive and also applies to moderation, candidate and
  judge prompts.
- M3/M4/M5/M6/M12 and cheap lows: PATCH hierarchy, no device-to-device minting, key-bound
  device limits, TOTP-gated `devices:manage`, placeholder/entropy secret guard, production
  `APP_ENV` default, registry audit rows, local file modes, logout CSRF +
  `Clear-Site-Data`, constant-time CSRF, CORS wildcard refusal, LightRAG error bodies kept
  out of job errors, CSV sidecar errors, last-admin denied permissions, auth audit rows.
- Federation retest: FED-5/7/9/11/12/14/15 fixed; FED-16/17 address guard; signature uses
  the raw request target. See PROTOCOL §17 and the tests in
  `tests/unit/test_federation_*` / `tests/integration/test_federation_harness.py`.

**Why:** the retest's priority list (section 5) and the unprotected surfaces it identified.
The previous decision D130 kept the covered items deferred; this round closes them except
the explicit list in D133.

**Rejected:** lowering the batch size contract (PROTOCOL §2 says 200 MB); accepting only
`identity` content encoding (breaks normal gzip sites); blocking all auto-adoption (review
remains the default, adoption is an audited editor policy).

## D133 — What the retest still leaves open, and why

**What:** The following retest findings are **not** fixed in this round and are not hidden:
- IAM/identity: the global `/v1` token bucket with the protocol's `RateLimit-*` headers
  (M2), per-secret key derivation instead of one Fernet key (M5), a migration that
  invalidates pre-fix 40-bit recovery codes and pre-fix device tokens (the retest's info
  item; silently revoking credentials would lock users out — it needs a release note and a
  decision), device-token expiry, and legacy URL rows are neutralised on output but not
  rewritten.
- Delivery: moderation before *every* paid vision call, research/batch budgets, a budget
  reservation, and OpenAI `max_tokens` capping (M8); CSP without `unsafe-inline` and the
  remaining CSP/HSTS rollout details; database role separation, current Postgres/pgvector/
  Python images (M11); CI action SHA-pinning, image signing/digests (M14); Caddy/Starlette/
  cryptography/SvelteKit version bumps.
- Federation: FED-3/4/6/8 remain deferred from D130 (response signing, pre-auth fetch
  amplification — the retest re-confirmed it reproduces, sync size/time/page caps,
  trust-cap on evidence), and FED-10 (serving bundles spends instance budget on summaries)
  needs a budget-policy decision.
- Parsing still runs in the request/worker process, bounded by the new caps; moving it to a
  resource-limited subprocess remains the follow-up. The HTML article recovery can still be
  quadratic on adversarial input.
- The retest's "host ports stop working on an internal network" note did not reproduce on
  this Docker (a published loopback port on an `internal` network answered); no compose
  change was made for it. `backup-test.sh` still waits on the published loopback health
  port of its disposable project.

**Why:** each item changes deployment, a credential contract or provider behaviour and
needs its own tested slice; the retest itself marks several of them ⏸. Listing them here
keeps the security document honest (AGENTS.md "say what actually ran").

**Rejected:** closing the audit by claiming all findings fixed; a big unverifiable change;
silently invalidating user credentials in a migration.

## D134 — The second retest round closes three follow-ups before the release

**What:** the retest of the round-1 fixes (`.local/SECURITY_RETEST2_2026-12-07.md`) found
three items that could not wait for the next slice:
1. `/v1/search` did not call the shared chunk-integrity rule. `ResearchService` resolved a
   chunk to an approved document without checking that the referenced version was current,
   that its content hash matched or that the chunk text occurred in it, so a forged or
   superseded chunk was returned with the approved title, publisher and grade. All three
   retrieval paths now use `chunk_matches_version`.
2. `POST /v1/documents/batches/estimate` fell under the 2 MB default cap while the
   submission it prices allows 200 MB, so the SPA could not price any batch above 2 MB. The
   estimate shares the batch cap, and the route match normalises a trailing slash in both
   Caddy and the ASGI middleware so the cap cannot be downgraded by a redirect.
3. `APP_ENV` came from `.env.example` as `development`, which switched the production
   secret guard and the `Secure` cookie off for an operator who copied the template. The
   template now ships `production`; a *configured* placeholder `APP_SECRET_KEY` is refused
   in every mode except `test` (the bundled source-code default stays usable for a bare
   `Settings()` in tests and in the local editing loop); the session cookie is `Secure`
   whenever `PUBLIC_BASE_URL` is https, independently of `APP_ENV`; and template
   placeholder admin passwords are refused.

**Why:** the three are small, testable and each one contradicted a claim already made in
`CHANGELOG.md`, `PROTOCOL.md` and `docs/SECURITY.md`; shipping the release with them would
have made the security documentation untrue. The estimate cap is also a functional
regression of the fix round that would have appeared as "batch upload is broken".

**Alternatives rejected:** dropping `/v1/search` from the chunk-integrity claim instead of
implementing it (the claim is right, the code was not); lowering the published 200 MB batch
limit to 2 MB (PROTOCOL §2 defines it); making the placeholder guard depend on `APP_ENV`
alone (that was the hole); refusing the bundled default in every mode (it would break the
unit suite and the plain-http editing loop, which never leaves the process).

## D135 — LightRAG 1.5.8 gets SELECT on the AGE catalog, and the grant ships in the init script

**What:** the `lightrag` database owner grants the LightRAG role `SELECT` on
`ag_catalog.ag_graph` and `ag_catalog.ag_label` in `deploy/postgres/init/01-databases.sh`.
An existing volume gets the same two statements once (`docs/OPERATING.md`, handbook install
page).

**Why:** LightRAG 1.5.8 reads Apache AGE's own catalog while it ensures the graph exists.
The init script already granted `USAGE` on the schema and `EXECUTE` on its functions —
enough for 1.5.0 — but a table read needs a table privilege, and the extension is owned by
the Postgres superuser, so nothing is implied. The container then exits with
`permission denied for table ag_graph` (exit 3) and restarts until the healthcheck gives up,
so `docker compose up` fails on `lightrag` and a fresh install of 0.4.x never becomes
healthy. The live upgrade from 0.2.0 to 0.4.1 hit exactly this and was repaired by hand
before the stack came up.

**Alternatives rejected:** running LightRAG as the database owner or superuser (breaks the
role separation the schema relies on); letting the image create the extension as `lightrag`
(it would then own `ag_catalog`, which needs superuser rights it must not have); granting
`ALL` on `ag_catalog` (a table read is all that is required for the catalog).

**Verified:** the two grants applied to the live `lightrag` database, `docker compose
restart lightrag` and the container reached `healthy`; `/v1/retrieval` then returned three
documents with four chunks and zero dropped chunks, and a corpus-relevant check produced
`true_but_misleading` with five evidence items.

## D136 — The setup wizard becomes administrator-only once an admin can sign in

**What:** `GET /api/setup/status` stays public while the volume has no account that can
sign in: no admin, or an admin who has not confirmed TOTP yet. Once the first admin has
confirmed TOTP - or `make bootstrap` completed the instance - the status requires
`config:manage`, and the `/setup` page renders no content to a signed-in user without it.
A signed-out visitor is sent to `/login`. The token-gated `POST /api/setup/admin` and
`/api/setup/admin/totp` are unchanged, so a fresh volume can still be claimed with
`SETUP_TOKEN`.

**Why:** a configured instance exposed the wizard state to every visitor, and the SPA drew
its steps for non-admins, which read as an authorisation hole in the app. The pre-TOTP
window has to stay readable without a session: the operator has no account and no session
yet, and the setup token still gates the only mutations.

**Alternatives rejected:** requiring `config:manage` for the whole wizard (locks out the
first run, because the admin cannot sign in before confirming TOTP); hiding only the client
content and leaving the status public (the UI would be the only control); a separate
admin-only route after setup (two URLs for one flow, while the handbook and every link
point at `/setup`).

**Verified:** the integration test covers public status before TOTP, `401` for anonymous
callers after confirmation and after completion, and the permission matrix proves a
credential without `config:manage` gets `403`. Playwright covers the empty content for a
signed-in non-admin, the login redirect for a signed-out visitor and the still-reachable
pre-TOTP step.

## D137 — The setup wizard closes the provider step only after both uses answer

**What:** `steps.provider` is true only when a chat provider and an embedding provider have
both passed the probe. The step shows the configured provider and the model ids each one
listed, and the models step offers those ids as choices. `POST /api/setup/models` refuses
with `409 setup_step_missing` when no embedding provider was tested, instead of falling back
to the chat provider. The embedding dimension shown in the wizard comes from
`EMBEDDING_DIM` and is read-only there.

**Why:** the wizard marked the provider step done after the chat test and then left the
embedding provider unreachable, while `assign_models` silently pointed `fs-embedding` at
the chat provider. A DeepSeek chat endpoint has no embeddings, so a fresh instance could
complete setup and only fail when the first document or check needed an embedding. The
model ids were also discarded after the step, so the models form was a blank free-text
field and the operator had to retype ids from memory.

**Alternatives rejected:** keeping the fallback and warning in the UI (the corpus would
still be pointed at an endpoint that cannot embed); a separate "add embedding provider"
form on the models step (two places to register a provider, while the provider step's
`use` selector and the integration test already distinguish the two probes); letting the
wizard write `EMBEDDING_DIM` (the dimension is deployment configuration and fixed per
corpus, hard invariant 11).

**Verified:** the integration test asserts the step stays open after the chat test, the
chat provider's ids are in the status, a model assignment without an embedding provider is
refused, and the step closes after the embedding test. Playwright covers both tests,
the offered ids and the prefilled, read-only dimension.

## D138 — Finished setup steps can be reopened before completion

**What:** before `instance.setup_complete`, the wizard's progress pills reopen the
organization, provider, models and moderation steps, and the provider, models and
moderation panels carry a back link. `GET /api/setup/status` exposes the saved organization
values and model names so a reopened form is prefilled. Testing a provider clears the saved
model assignment and the moderation result; saving a model assignment clears the moderation
result. The admin and TOTP steps stay one-shot, and once setup is complete the wizard is
closed as before.

**Why:** the step endpoints were already idempotent, but the SPA derived the visible panel
from the stored completion flags alone. A mistaken embedding model therefore had no path
back through the UI, and the only repair was a hand-written API call. The invalidation rules
keep the derived state honest: the moderation test classified with the old chat model, and a
model assignment points at the old provider.

**Alternatives rejected:** deleting the step settings to "rewind" (loses the values the
operator wants to correct, and the TOTP/admin steps must never be replayed); allowing edits
after completion (the corpus embedding model is immutable per corpus, hard invariant 11, and
this wizard is a first-run flow); a separate admin repair page (a second surface for the same
settings while setup is still open).

**Verified:** the setup integration test completes both provider tests and the model
assignment, then proves that re-saving models reopens moderation and re-testing a provider
reopens models and clears the assignment. Playwright reopens the organization and models
steps from the moderation step, checks the prefilled values, navigates back to the provider
and completes the wizard.

## D139 — Embedding models are offered from the embedding listing and proven before assignment

**What:** the embedding dropdown of the setup wizard is filled only from an embedding listing
(`GET {base}/embeddings/models`, the OpenRouter form). Endpoints without such a listing offer
no suggestions and the operator types the id. A chat model is never offered as an embedding
candidate, and there is no fallback to `/models`. The provider test keeps `GET /models` as the
credential and reachability check. The suggestion list is no longer capped at 200 entries.

A new `POST /api/setup/embedding-test` sends two synthetic sentences to the embedding endpoint
with the chosen model id. It records `passed` only when the provider returns a vector of exactly
`EMBEDDING_DIM` dimensions and, for a multilingual corpus, the English and German sentences are
similar (`capability_probes`). The models step accepts an embedding model only while a passing
test for that exact id, provider and multilingual setting is stored; otherwise the server answers
`409 embedding_not_tested`. Testing or changing the embedding provider clears the stored test.

**Why:** the wizard offered a chat model as an embedding model and assigned any id without a
check, so an operator could complete setup with an embedding alias that could not embed, and
the failure would have surfaced only at indexing. The `/models` list does not contain embedding
models on OpenRouter at all, so a dropdown built from it could only mislead. Hard invariant 10
("model assignments are validated against tested capabilities") was not enforced by the wizard;
this closes that gap for the first run.

**Correction:** D137 and the 0.4.3 notes said the admin capability probe would show a wrong
dimension and abort the assignment. That was wrong: the probe is refused for wizard-created
alias records (`probe_requires_base_model`), and the assignment compared only the request value
with `EMBEDDING_DIM`. The wizard test replaces that check.

**Alternatives rejected:** a fallback to `/models` for suggestions (offers chat models again);
validating the model with the admin probe (refused for alias records, and it needs a second
setup step); a warning only (the setup would still complete with an unproven model).

**Verified:** unit tests cover the pure verdict, the embedding listing without a fallback, a
rejected key, the reported dimension, the cross-lingual switch and a malformed response. The setup
integration test refuses an untested model and a model of the wrong dimension and accepts the
tested one. The mocked Playwright spec tests the models step: chat models are absent from the
embedding list, Save is disabled until the test passed, and the verdict shows.

## D140 — Document and editorial routes wait for the first-run setup

**What:** the document router (`/v1/documents`, including batches, approval, reindex and
withdrawal) and the editorial router (`/v1/editor`) carry the setup gate as a router
dependency. Until `instance.setup_complete`, they answer `503 setup_required`, the same as
checks, research, retrieval and the chat layer (D47). The gate runs before the route, so a
missing document still answers 503, not 404.

**Why:** D47 listed checks, research and chat only. But approving a document starts
indexing, which needs the embedding alias the wizard has not yet assigned. Before this
change an anonymous or administrator call could submit and approve documents during setup,
and the index jobs would fail or wait without a clear reason. The gate makes the rule the
same for every write path that uses a model. The administrator interface also redirects to
the wizard from any page until setup is complete (web layout), so the operator does not
meet an unfinished application.

**Alternatives rejected:** a per-route dependency (easy to forget on the next route, and the
document router has about twenty routes); gating only submission (approval would still index
before the embedding alias exists); gating in the worker (the request would already be
accepted and stored).

**Verified:** the setup integration test asserts `503 setup_required` for document submission
and for approval of an unknown document, before setup is complete. The full integration suite
runs against Testcontainers Postgres.

## D141 — The setup wizard keeps the stored provider key, for the same origin only

**What:** the provider step fills its form from the saved provider of the selected use (name,
base URL, local flag) and shows that a key is stored, without ever returning the key. A provider
test without a new key reuses the stored key, but only when the provider name and the base URL
match the stored ones. A different URL, or a provider without a stored key, still needs a key.
The progress pills reach every finished configuration step and the next open one.

**Why:** going back to the provider step after both tests asked for the URL and the key again,
because the form was reset and the key was cleared after each test. The stored key was already
the operator's, so the form has to offer it again without showing it.

**Alternatives rejected:** returning the key to the browser for prefilling (the key stays on the
server, as in D138 and the registry); reusing the key for any URL (a key would leave for an
origin the operator never verified, finding M6); keeping the pills limited to finished steps
(the operator could not move forward to the step they had just left).

**Verified:** the setup integration test shows that a test without a key reuses the stored key
for the same origin, is refused for another origin, and reports `has_key` without the key. The
Playwright spec goes back from the models step, sees the saved provider and the stored-key hint,
tests without a key, and moves through the pills.

## D142 — A sign-in overlay covers pages that need a session instead of bouncing to `/login`

**What:** the web application keeps the list of routes without a usable signed-out state in
`web/src/lib/auth.ts`. When such a route is opened without a session, or any request answers
`401 authentication_required` while the tab believed it was signed in, a native modal
`<dialog>` shows the sign-in form over a greyed-out page. Signing in there keeps the address
and reloads the page with the new session. Closing it on such a route goes to the check page;
on a page that works signed out it just closes. A session re-check runs when a tab returns
from the background after five minutes, so the expiry is visible before the first click
fails. A 401 is confirmed against `/api/auth/session` before the overlay is raised, so an
optional endpoint that answers 401 cannot cover a page whose session is still valid.

**Why:** a tab left open overnight loses its session (12 h, `SESSION_HOURS`). The pages then
showed raw 401 text or empty tables, and nothing said that signing in was the missing step;
the admin layout and the raw-retrieval page redirected to `/login` and lost the deep link.
The overlay makes the required action unmissable and keeps the place. The route list and the
session confirmation keep it away from the check page, which an anonymous visitor may read.

**Alternatives rejected:** redirecting every protected route to `/login` (loses the route and
the state); a banner in the header (easy to miss, which was the reported problem); raising
the overlay on every 401 (an anonymous visitor's optional `/v1/models` call on the check page
would cover a page that works signed out); a native `confirm()` or an inline hint (both are
what the bug looked like).

**Verified:** `web/tests/e2e/session.spec.ts` covers the overlay at load, signing in from it,
Escape and the close action, the check page action, and expiry on the next request; the full
Playwright suite passes with the live tests skipped, `make web-check` and `make site-check`
pass, and the overlay was checked in light, dark and 360 px captures.

## D143 — The permission catalog comes from the server, and grants and denials are one state

**What:** `GET /v1/permissions` (`users:manage`) returns the catalog in `PERMISSIONS` order
with the role templates that grant each entry and a `totp_required` marker. The admin users
page loads it once and derives the role checkboxes, the tri-state control (inherited,
allow, deny) and the live effective preview from it. Saving sends the complete state: the
role list, the explicit grants, the explicit denials and the non-empty limits. The API now
refuses a permission that is both explicitly granted and denied (`422
conflicting_permission`), and the `user_updated` audit detail records `denied_permissions`
next to `roles` and `permissions`.

**Why:** the console could only edit one role and had no way to add or remove a single
right, so an operator had to call `PATCH /v1/users/{id}` by hand. It also collapsed a
multi-role account to `roles[0]` on every save, which silently removed roles. Hardcoding
the 13 permissions and four templates in TypeScript would have created a second source of
truth that could disagree with the server. The three-state control makes role-granted
rights visible instead of pretending every right is a checkbox. Recording denials closes
the audit gap: before, the audit row showed a role and grant state that did not explain why
the account had lost a right.

**Alternatives rejected:** a two-list UI of granted and denied checkboxes (hides the
inherited baseline and invites contradiction); deriving `totp_required` in the client from
a hardcoded list (the same drift the catalog avoids); a `GET` per user for the catalog
embedding it in `GET /v1/users` (mixes a list with metadata and keeps OpenAPI vague);
accepting a contradictory grant and denial and letting the denial win silently (the server
would store a state no UI can show or clear predictably).

**Verified:** `backend/tests/integration/test_users.py` covers the catalog order and role
templates, the `403` for a plain user, grant/deny round-trips including clearing, explicit
grant plus denial for one permission (`422`), the escalation and target guards, the last-admin
guard on a denial, the audit detail, and a denial reaching an open session on its next
request. An unchanged denial for a right the manager does not hold does not block an
unrelated limit edit, while removing or adding that denial does. The Playwright admin spec
mocks the catalog and asserts the multi-role checkboxes, the initial tri-state values, the
live summary and the exact `PATCH` body.

## D144 — The queue reports a filtered total, and one selector drives the bulk editorial actions

**What:** `GET /v1/review/queue` returns `total`, `returned` and `has_more` instead of a
free-form `summary`; `total` is the count matching the active filters, independent of
`limit`. The queue still has no `offset` or cursor. Instead,
`POST /v1/documents/quality` and the new `POST /v1/documents/delete` take exactly one
selector — `document_ids` (at most 200, the loaded page) or `filters` (the §8.6 queue
filters) —
plus optional `dry_run` and `expected_count`, and evaluate a filtered selection on the
server with the same filter builder as the queue. Responses report `matched`,
`eligible`, `changed`/`deleted`, `skipped`, `skipped_reasons` and `results`;
filtered runs return aggregate counts only and add one summary audit row
(`document_quality_bulk_changed` / `document_bulk_deleted`,
`object_type = document_selection`) on top of the per-document rows. A filtered action is
capped at 5000 eligible documents (`413 selection_too_large`), runs synchronously in one
transaction, and refuses a stale `expected_count` with `409 selection_changed`. The
editorial page shows "Showing X of Y matching documents", its page checkbox selects the
loaded page only, and a banner's all-matching mode confirms quality and delete with the
dry run's exact counts. Approval stays page-scoped.

**Why:** a page holds at most 200 documents and the queue has no cursor, so before this an
editor could not act on the rest of a filtered set at all; the missing bulk action was the
only reason to page through it. The old `summary` counted the whole queue, so the header
could not say how many documents the current filter matched, and a page select-all read as
"all documents". Evaluating the filter on the server is what makes the action cover rows
the page never loaded, and `expected_count` is the guard for an action the reviewer does
not see row by row: a document entering or leaving the filter between preview and
confirmation would otherwise change unseen. The 5000 cap bounds one synchronous request,
its audit batch and its response; a background job would add a state the editor has to
poll.

**Alternatives rejected:** adding `offset`/cursor pagination and keeping bulk actions
page-scoped (the editor still clicks through pages and nothing pins the selection across
them); one `POST /v1/documents/bulk` with an action field (two audit vocabularies and two
eligibility rules behind one opaque body, and the OpenAPI shape would be looser); a
background job for filtered actions (new job state and a UI that polls for a result);
applying a filtered quality change to the loaded ids only (silently partial); sending
per-document `results` for filtered mode (the confirmation is the aggregate, and the SPA
does not render thousands of rows); letting `approve selected` follow the all-matching
mode (approval needs one explicit licence confirmation, redistribution choice and source
grade plus the four-eyes check per document, so it stays an explicit page action).

**Verified:** `make site-check` type-checks the site, builds the handbook and resolves its
links. The contract is covered by `backend/tests/integration/test_api.py`
(`test_the_review_queue_reports_the_filtered_total_and_whether_more_pages_exist`,
`test_a_filtered_quality_change_covers_matches_beyond_the_loaded_page`,
`test_a_filtered_delete_removes_only_submissions_outside_the_corpus`,
`test_a_filtered_bulk_action_is_capped`,
`test_a_bulk_selection_needs_exactly_one_selector`); the all-matching preview and
confirmation are covered by `web/tests/e2e/editorial.spec.ts`.

## D145 — The gate minimum grade is an instance setting; adoption keeps a floor of B

**What:** the minimum source grade a passage needs to count toward the gate
(`gate.min_quality`, PROTOCOL §2.5) becomes an instance setting, `A`–`D`, default `B`,
read and written through `GET`/`PUT /v1/config/gate` (`config:manage`) and the admin
settings page. The first-run setup offers it in the organisation step as two choices, `B`
(preselected) or `D` ("I trust every document I approve"), and stores it through the same
service; `bootstrap --gate-min-quality` does the same on the CI path. Every change is
audited (`gate_min_quality_changed`). The value is read once
per check job, recorded in every statement's `gate.min_quality` and in
`pipeline.config_hash`, and scopes the semantic cache. It changes no stored grade, document
or result and enqueues nothing. Federation adoption (`approval_mode = auto`) keeps its own
floor: grade `B` or the gate minimum, whichever is stricter. The required number of
sources, the verdict rules and the contradiction rule stay fixed. Plan:
`docs/PLAN_CONFIGURABLE_GATE_MINIMUM.md`.

**Why:** PURPOSE §3.1 already called the minimum "the configured quality grade" and
`docs/SOURCE_GRADING.md` said the operator sets it, but the code had one constant. A
private instance whose operator trusts every document they approved needs all approved
documents to count alike at query time, without rewriting the editorial grades: the grade
stays information about the publisher, the gate minimum becomes the instance's evidence
policy. The human confirmed the gate change on 2026-12-11 (AGENTS.md, hard invariant 2:
the gate stays pure code over plain data; only its parameter moves). Adoption keeps a
floor because lowering the gate expresses trust in documents an editor approved, while an
adopted document was approved by nobody on this instance; coupling the two would turn a
query-time preference into automatic corpus admission (invariant 5, D106).

**Alternatives rejected:** setting every document to `A` through the bulk quality action
(destroys the publisher information and has to be repeated for every new document); a
per-request option such as `ignore_source_quality` (every entry point — check, stream,
compact, chat, re-checks — needs it, and cached results under two policies would mix); a
separate "trusted check" endpoint (duplicates the check API for one parameter); an
environment variable only (needs a restart, is not audited and is invisible in the console);
letting adoption follow the configured minimum (a `D` gate would auto-admit every peer
document); preselecting `D` in the wizard or offering all four grades there (the weaker
policy must be a deliberate choice, and `A`/`C` are fine-tuning for the console); wording
the wizard choice as "every document is assumed true" (approved documents already count as
true; what `D` changes is that the publisher grade no longer excludes one); also making
`gate.required` configurable (not requested; PROTOCOL §2.5 keeps it
open for a later change).

## D146 — The design requirements are binding, and the design rollout is in slices

**What:** The 2026-12-11 design rollout (`docs/PLAN_DESIGN_ROLLOUT.md`) makes
`docs/Fact-Spreader_Design-Requirements.md` (v1.0) binding for every new or changed web UI.
The shared application shell and the editorial queue form the first slice and are rebuilt
against the requirements; `docs/screenshots/design-reference/` holds the reference renders
they are checked against. Check, Archive, Chat, Retrieval, Submit, Setup, Admin and Settings
keep their present layouts and pick up the new tokens; they migrate in later slices under
the same requirements. The retired `--fs-*` tokens remain as aliases of the semantic tokens
so those pages keep rendering. The slice is presentation only: no endpoint, request body,
permission, verdict or stored value changes.

**Why:** The repository had no binding visual specification, so pages were styled
individually and the retired tokens accumulated per-page overrides. A specification plus one
reference render set gives later UI work a fixed target that review can measure against.
Migrating every page at once would mix a visual rewrite with unrelated page behaviour in
one change and lose the existing end-to-end regression net; a slice keeps the current
Playwright specs meaningful and leaves every not-yet-migrated page working on the
compatibility aliases. Recording the scope here stops a later agent from either treating
the requirements as advice or re-laying-out a page the rollout has not reached.

**Alternatives rejected:** treating the requirements as advisory (each page keeps its own
look and there is no review baseline); redesigning every page in one sweep (a large
untestable change that rewrites behaviour-bearing pages before their slice); removing the
`--fs-*` tokens immediately (every not-yet-migrated page loses its colors and borders);
calling the rollout complete after the first slice (the other pages would look migrated
while ignoring the requirements).

## D147 — Light is the only theme

**What:** The 2026-12-11 design rollout (`docs/PLAN_DESIGN_ROLLOUT.md` §3) removes the
dark theme. The theme switcher, the `data-theme` attribute, the `prefers-color-scheme`
branch and `web/src/lib/theme.ts` are removed; the application always renders the light
palette of `docs/Fact-Spreader_Design-Requirements.md` §4. The account end-to-end test and
the screenshot helper no longer produce dark captures; the earlier phase-report screenshots
stay as historical evidence of the retired implementation.

**Why:** The requirements define one light, editorial palette and no dark values. A dark
theme would therefore be undocumented colors that the acceptance criteria cannot verify,
and it would double every visual check for a mode no requirement asks for. A switch whose
two states map to the same palette is a control with no effect, which is worse than no
switch at all.

**Alternatives rejected:** inventing a dark palette from the light tokens (unverifiable
contrast and outside the specification); keeping the switch and the `data-theme` plumbing
(a control that changes nothing, and dead code every new component has to ignore);
automatic dark mode only through `prefers-color-scheme` (still undocumented colors, the
visitor cannot opt out, and the reference renders cannot show the result).

## D148 — Noto Sans and Noto Serif Display are self-hosted as variable WOFF2

**What:** The 2026-12-11 design rollout (`docs/PLAN_DESIGN_ROLLOUT.md` §3) ships Noto Sans
(UI) and Noto Serif Display (editorial) as latin-subset variable WOFF2 files under
`web/static/fonts/`, together with the SIL Open Font Licence and its copyright notice.
`web/src/app.css` declares them as `--font-ui` and `--font-display`; the page loads no font
from an external service.

**Why:** The design must work offline and render the same on a developer Mac and in CI.
Relying on a system install of either family makes the rendering depend on the machine, and
the requirements say the base layout needs no external font or image dependency. Variable
WOFF2 is one file per family and covers the weights the specification uses. The OFL allows
redistribution and requires the licence text to travel with the files, so it is committed
next to them.

**Alternatives rejected:** Google Fonts CDN (a network dependency on every page load, and a
third party that sees visitors; the UI must work without it); a system-font-only stack (the
rendering differs per OS and Noto Serif Display is installed by default nowhere); npm font
packages such as `@fontsource` (a build-time dependency and lockfile churn for two static
files that never change).

## D149 — The editorial queue uses the twelve-column page grid and the shared dialog and toast

**What:** The 2026-12-11 design rollout (`docs/PLAN_DESIGN_ROLLOUT.md` §3) rebuilds
`web/src/routes/editorial/+page.svelte` on the twelve-column page grid of the design
requirements (§2.4): statistics strip, indexing progress, view tabs, filter rail and the
review workspace with document list and detail panel. The shared native `<dialog>`
confirmation replaces `window.confirm`, and one toast live region replaces the inline
`ok`/`error` paragraphs. Every existing queue behaviour is preserved: count-card filters,
paging and `Showing X of Y`, all-matching selection with its dry-run confirmations, batch
approve, quality and delete, duplicate open/delete, reparse, reject, withdraw, restart
indexing, figures, peer summary, and the warnings, contradictions and gaps tabs.
Deviations from the reference render that real behaviour needs are recorded in
`docs/DESIGN_REPORT.md`.

**Why:** The queue is the specification's worked example: §2 defines the page width and the
twelve-column grid, §7.4–§7.5 the document list, detail panel and metadata, and §7.7 the
dialog and toast rules. A page-local layout would re-decide those rules at every breakpoint
and drift from the shell the other pages are migrating to; using the shared components
gives the next slice a tested dialog and live region instead of a third one-off. The
redesign changes markup and interaction surfaces only, so the queue's behaviour contract
and its integration tests stay untouched.

**Alternatives rejected:** keeping the old card layout under the new palette (the structure
the requirements exist to replace, and it keeps the responsive defects); restyling page by
page without shared components (a confirmation dialog and a toast region per page, each
with its own focus and live-region bugs); keeping `window.confirm` and the inline status
paragraphs (no visible focus styling, no live region, no burgundy destructive styling);
redesigning the queue and its API-backed behaviour together (out of scope; behaviour is
preserved and this slice is presentation only).

## D150 — Ordinary pages render their content in a centered 72 rem column

**What:** The shared shell wraps every route except the editorial queue in a
`.content-column` that is `max-width: var(--content-max)` (72 rem) and horizontally
centered. The editorial queue keeps the full twelve-column workspace of the design
requirements inside the bounded page. The exception is a short `FULL_WIDTH_ROUTES` list in
`web/src/routes/+layout.svelte`; a page that needs the full workspace is added there and in
`AGENTS.md` (D150).

**Why:** The retired shell centered the main column at 72 rem. The redesign shell replaced
it with the full bounded workspace, which made the not-yet-migrated pages hug the left edge
on wide screens and stretch their forms on very wide ones. That contradicts the design
requirements' contained-workspace principle (§1, §2.2) and looked wrong in the running
application at 2560 px. The editorial queue is the one page that owns the twelve-column
grid; it must not be squeezed into a reading column, so the shell makes the exception
explicit in the route rather than in each page.

**Alternatives rejected:** constraining every page to the reading column (it breaks the
required twelve-column queue layout and the reference renders); leaving each page to
center itself (every page re-decides the shell width and the next one drifts again);
detecting the queue with a CSS `:has()` rule (hides the exception in style code instead of
the route the layout already owns); centering each top-level child separately (the page
loses one shared column and blocks no longer align).

## D151 — The header brand is larger than the design requirements recommend

**What:** At the human's request on 2026-12-12 the header brand was raised again: the
then-current Concept 07 mark renders at 34 × 34 px on mobile and 42 × 42 px from 48 rem (was 28/32;
D152 later replaced the mark and kept these sizes). The "Fact Spreader" wordmark is 22 px
and 24 px from 1024 px (was 20 px). The 10 px gap, the mark's proportions, minimum clear
space and original colors are unchanged. The sizes in
`docs/Fact-Spreader_Design-Requirements.md` §5.2/§6, `AGENTS.md` and the changelog now
state the raised values and reference this entry.

**Why:** The requirements mark the header size as a *recommendation*. In the running dev
preview the brand read too quiet next to the new mark, especially on the wide layouts the
human was judging; the header brand is the primary orientation element of the shell. The
human asked for a larger mark and title, so the implementation and the specification note
move together (requirements §12: a later design decision is documented there first).

**Alternatives rejected:** enlarging only the mark (the wordmark would look detached and
small next to it); enlarging both but leaving the requirement text at 28/32 (the
documentation and the values actually used would disagree); growing the header padding or
minimum height (unnecessary: 34 px and 42 px fit the 68 px/72 px minimum heights, and the
mobile header only grows when its content needs it).

## D152 — The logo mark is replaced with "Check, RGB deep"

**What:** On 2026-12-12 the human replaced the supplied logo source
(`new_design/logo.svg`) with **Haken, RGB Tief**: a subdued gray check mark
(`#626D74`) with three colored dots — red `#A91F35` at the left end, green `#087443`
at the bend and blue `#173F8A` at the right end. The application asset is now
`web/static/brand/Fact-Spreader_Logo_RGB-Haken.svg`; the old Concept 07 file is removed.
Header size (34/42 px, D151), 10 px gap, proportions and the wordmark are unchanged. The
PWA and favicon icons are regenerated from the new mark (`pnpm gen:icons`), and the
requirements (§6, §12) and the design-reference README name the new source and colors.

**Why:** The human chose a different mark and replaced the authoritative vector source.
Keeping the old file name (which says "Beleg-Netzwerk" and "Concept 07") or the old asset
would make the documentation disagree with what the application shows, and the
requirements name the source file explicitly. The logo is brand artwork: its colors are
preserved verbatim, like the previous mark, rather than routed through the UI palette.

**Alternatives rejected:** keeping the old filename and replacing only its contents (every
reference would keep describing the retired Evidence Network concept); recoloring the dots
to the deep-blue palette (violates the preserve-the-original-colors rule in §6); keeping
both SVGs and choosing one at build time (two "authoritative" sources and no single truth).

## D153 — The header wordmark uses DejaVu Serif Bold

**What:** At the human's request on 2026-12-12 the "Fact Spreader" wordmark in the header
is set in DejaVu Serif Bold at 22 px (24 px from 1024 px), replacing Noto Sans 750. The
font ships as a latin-subset WOFF2 under `web/static/fonts/dejavu-serif-bold-latin.woff2`
(19 KB; subset from the DejaVu fonts 2.37 release, `DejaVuSerif-Bold.ttf`) with the
DejaVu/Bitstream Vera licence next to it; `--font-brand` in
`web/src/app.css` names it and the design acceptance spec proves with
`document.fonts.check` that it loads. Requirements §5.1/§5.2 state the font and weight.

**Why:** The human asked for the wordmark in DejaVu Serif Bold. Self-hosting keeps the
offline and reproducible-rendering rule of D148 — DejaVu Serif is not installed by default
on macOS or in CI — and the latin subset keeps the extra download at 19 KB. Only the
wordmark changes; UI and editorial text keep Noto Sans / Noto Serif Display.

**Alternatives rejected:** referencing a system install only (rendering depends on the
machine and CI would silently fall back to Georgia); shipping the full 356 KB TTF for one
fixed wordmark (the subset is 19 KB); substituting a Noto serif lookalike (the human named
the typeface); routing the wordmark through `--font-display` (it would change page and
document titles too).

## D154 — Ordinary pages fill the centered content column

**What:** On 2026-12-12, at the human's request, the ordinary pages' page-level width caps
were removed so that their content fills the centered 72 rem content column of D150. This
affects the heading, intro, form/panel and list containers of Check, Chat, Raw retrieval,
Submit documents, Settings/API keys, Connect plugin, Setup and the admin console
page-level containers. Auth cards (login, TOTP) and pages with an explicit reading measure
(report/claim prose, helper text, narrow field groups) keep their narrower widths. Only
`max-width` values changed; markup and behaviour are untouched.

**Why:** The centered column is wider than most pages' old content caps (48–64 rem), so a
page appeared centered while its content hugged the left side of the column and left a large
empty right area — visible in the review of the Chat page. The shell introduced the
mismatch, so the shell's pages must resolve it: headings, forms and panels align to the same
column instead of several page-local widths.

**Alternatives rejected:** shrinking the shared column to the narrowest page cap (the pages
use many different caps, one width cannot fit them, and wide admin tables and the editorial
queue need the space); fixing one page per slice (the mismatch is visible now and comes from
the shell, not from the pages); centering each capped page block individually (headings and
content would disagree and the page would look ragged).

## D155 — Direct indexing is an instance mode plus a per-account flag

**What:** an administrator can enable an instance-wide direct indexing mode
(`instance.direct_index_enabled`, default off) and then enable named accounts
(`user.direct_index_allowed`, default off). A clean, licensed document uploaded by an
enabled account is approved at upload with `approval.method = "direct"`, the submitter as
`approved_by`, and the normal `document_index` job; no editor approves it. The mode is set
through `GET`/`PUT /v1/config/direct-index` (`config:manage`), the setup organisation
step or `bootstrap --direct-index`; the account flag is set through
`PATCH /v1/users/{id}` (`users:manage` plus `config:manage`) and recorded with
`direct_index_allowed_by` / `_at`. Every change is audited. The flag is not a permission,
is in no role template, and the first administrator does not have it by default.

Direct indexing applies only when the mode is effective, the account flag and TOTP are on,
`license_confirmed = true`, `force` is false, the document is not a duplicate, the state
is `ready` or `warning` with every warning in the allowlist `low_source_grade` /
`unsupported_language`, and the source-quality basis is not `document_override`. Every
other warning, including a future one, blocks and leaves the document in the editorial
queue. The exact `content_hash` duplicate check runs before creation; `force` never
direct-indexes. Figures are allowed and keep `editor_checked = false`; figure-dependent
evidence keeps the existing `figure_unchecked` warning. Four-eyes suspends the mode
(`effective = enabled and not four_eyes`) and never direct-indexes. Batch upload supports
the same per-file decision; a forced batch queues every file. The API key/device token path
checks the account's TOTP, not a per-request code (option A). A local direct approval is
exported to peers as `method = "editor"` until the federation protocol gains a `direct`
value. Plan: `docs/PLAN_DIRECT_INDEX.md`.

**Why:** a private or trusted workspace should not need an editor click for every clean,
licensed document, but the corpus must not admit documents by default. The two keys make the
policy explicit and reversible; the per-account flag is the smallest way to give the admin
the right only when they explicitly take it, without carving a mode-gated permission into
the grant and manage guards. The fail-closed warning allowlist and the duplicate check keep
the safety properties of the editorial path. TOTP is required because a direct document can
settle a verdict on its own; checking it at the account keeps API automation possible while
refusing accounts without a second factor.

**Alternatives rejected:** a permission in the admin template (the administrator would have
it automatically, contrary to the requirement); a mode-gated permission excluded from the
template with `assignable` special cases in `_validate_grants`, `_assert_can_manage` and
the last-admin guard (more invasive and easier to get wrong); a global auto-approve switch
without a per-account grant (the default approval invariant 5 forbids); auto-indexing
documents with warnings (no human sees the warning); allowing direct indexing with
four-eyes on (a standing policy cannot be the second pair of eyes); a per-request TOTP code
(the document API has no such field and automation would break); session-only direct
indexing (API uploads could never use it); a per-key flag in this change (deferred
hardening, not needed for the first version); the near-duplicate title/date/publisher
heuristic (not implemented today, false positives, separate change); blocking figures (the
pipeline already marks figure-dependent evidence; the human chose to allow them); a new
federation `direct` value now (peer compatibility); self-withdrawal by the submitter in
this change (a separate policy).

**Verified:** agent checks ran on 2026-12-12 on the main checkout. `make verify` (fmt,
lint, mypy, 368 unit, 167 integration, 49 federation, migration up/down/up, OpenAPI drift,
compose, web check/build and handbook links) passed, and passed again after rebasing onto
the v1.0 design system; the rebase renumbered this decision from D146 to D155 because
D146–D154 now belong to the design rollout. `make clean-start-test` passed on empty
volumes with the mode off, and the new unit test pins every decision reason and the
first-failure order. A live 39-check acceptance run covered the two keys, every reason,
the API-key path, four-eyes suspension, the mode-off/resume job, audit rows, indexing, a
claim citing the direct document and the editorial withdrawal; a second run of the same
submission/index/withdraw path passed on the built image after `make stack-up`. Before the
design rebase, the full Playwright suite reached 68 passed and 2 skipped; the image check
failed because OpenRouter no longer serves the configured `google/gemini-2.5-flash` (the
alert is visible in the UI), and the URL check passed when run alone. After the rebase the
four affected mocked UI specs pass against the new design (38 passed, 2 skipped), including
the direct badge on the rebuilt editorial queue; after rebuilding the stack, the direct
submission/index/withdraw smoke and the live mixed-batch browser test pass on the built
image. The full live browser rerun and the human review of the setup/settings/users/submit
copy, the API-key behaviour and the warning allowlist remain pending. Spend for the acceptance window was USD 0.178, above the plan's
USD 0.10 estimate because the full browser suite and the direct acceptance ran more than
once.

## D156 — The retrieval graph is a Cytoscape view of the existing raw-retrieval response

**What:** The Retrieval page's graph-specific JSON disclosure becomes an interactive,
read-only graph panel with an equivalent list view. Both render only the entities and
relationships of the current `RawRetrievalResponse`; the panel issues no request of its own.
The existing response and permission are used unchanged: `POST /v1/retrieval` keeps calling
stock LightRAG `/query/data` and applying the relevance cut and live-document filtering
server-side, and there is no new endpoint, request field, API schema, backend change,
permission or policy change and no new model call. The renderer is Cytoscape.js 3.35.1, an
exact runtime dependency bundled locally with its lockfile entry, using the built-in COSE
layout rather than another layout package. The panel fills the existing centered content
column (`--content-max`), has a bounded height, stacks its details below the graph on small
screens and adds no route to `FULL_WIDTH_ROUTES`; its canvas colours are resolved from the
semantic CSS tokens with `getComputedStyle`.

Presentation never changes substance. Entities and relationships stay extracted graph
records, not verified facts; edges have no arrowheads because `src_id` and `tgt_id` are
endpoint identifiers, entity types are shown as text rather than a colour scale, and there is
no verdict colouring or inferred direction, causality or confidence. The existing "not a fact
check" warning stays, and the graph panel carries a persistent subtitle saying the records
come from the returned response, are not verified facts and a connection is not a verdict or
a cause. Names, descriptions, keywords and source labels are rendered as plain text; document
URLs go through `safeHttpUrl`; a `file_path` is only a lookup key into the documents of the
same response, and source links come only from those documents. The adapter is deterministic
and loss-aware: exact entity names are identities with no case folding or fuzzy merging, so
duplicate entity records for the same exact name share one node with their unique types,
descriptions, keywords and sources merged (the first finite weight is kept); parallel
relationships remain distinct, endpoint-only nodes are counted and listed separately and
mark relationship endpoints that lack an entity record with no invented metadata, and
malformed records produce a visible "Not drawable" count while staying in the raw response
JSON. Every drawable returned record is shown; none is sampled or silently hidden by the
browser, relevance and live-document filtering stay server-side, and the browser neither
refetches records nor adds nodes from passages, the query or outside knowledge. The list
view is the keyboard-operable equivalent of the canvas with the same records and details;
every pointer action has a keyboard control, and targets are at least 44 × 44 px. Layout
animation is disabled unconditionally (`animate: false`; COSE runs synchronously and
deterministically), so reduced motion and tests never see motion. Vitest 5.1.2 is added as a
development dependency (`^5.1.2` in `web/package.json`, 5.1.2 in the lockfile); `test:unit`
runs the adapter suite and `web-check` invokes it. Report: `docs/RETRIEVAL_GRAPH_REPORT.md`.

**Why:** The graph records already reached the page, but only as JSON inside a disclosure, so
the connections and source attribution the diagnostic page exists to show were hard to read.
A view of the already filtered response shows them without a second retrieval, a second
contract or extra model cost, and keeps the diagnostic surface identical to what a check
sees. Bundling the renderer and resolving canvas colours from the design tokens keeps the
page offline, CSP-clean and visually part of the application; the list and detail panels
make the same records usable without the canvas.

**Alternatives rejected:** loading Cytoscape from a CDN (offline, CSP and privacy); a
hand-written force simulation (unnecessary maintenance for a solved layout problem); direct
Apache AGE access (bypasses the established service boundary); an iframe of LightRAG
(authentication, write actions and network exposure); a whole-corpus explorer endpoint
(needs its own contract, bounded traversal and filtering design; out of scope);
colour-coding entity types or verdicts (an invented scale, and colour would imply a substance
the response does not carry); fetching or expanding graph records in the browser (would
reintroduce filtered or unrelated records and duplicate server policy); hiding or sampling
returned records to simplify the drawing (would misrepresent the response and break parity
between graph, list and raw JSON).

**Verified:** agent checks ran on 2026-12-14 in an isolated worktree. `make verify` passed
(format, lint, mypy, 368 unit, 167 integration, 49 federation, migration up/down/up, OpenAPI
drift, Compose, `web-check` and `site-check`; `site-check` built 12 pages with 312 internal
links, and the 14-page public build resolved 348 links). The new
`web/tests/e2e/retrieval.spec.ts` passed 12/12 in 15.0 s: unchanged request body,
passage/relevance/filter parity, graph/list parity, selection and sources, 44 × 44 px
targets, zoom/fit and deterministic reset, distinct empty states,
disconnected/cycle/self-loop/parallel/endpoint-only/malformed records, stale-result
replacement, keyboard-only operation, reduced motion, axe at 375/1440 px with no serious or
critical violations, all seven widths without overflow, adversarial text and a 100+100
graph. The full mocked `make web-e2e` ran 91 tests: 77 passed, 13 live-credential tests
skipped and one pre-existing failure (`tests/e2e/federation.spec.ts:338`, editorial queue),
which fails identically against the main checkout's base Vite server. The raw-retrieval
integration tests passed (5 selected, 167 in the full suite) and no live model call was made
(spend USD 0.00). The plan's built-stack live acceptance and the `[human]` visual/semantic
acceptance belong to the main checkout and remain pending; see
`docs/RETRIEVAL_GRAPH_REPORT.md` §5.

## D157 — A provider can be deleted only while no model, role or setup state references it

**What:** the admin console can add a provider with a connection test and delete an unused
one after confirmation. `POST /v1/config/providers` refuses a duplicate name with
`409 provider_exists` instead of overwriting the existing provider.
`DELETE /v1/config/providers/{provider_id}` returns `204` and writes a `provider_deleted`
audit row without the key only when no `ModelRecord` (base model or gateway role binding)
and no setup-wizard setting names the provider; otherwise it returns `409 provider_in_use`
with the references in `reasons`. Historical usage events and rollups keep the provider
name and do not block deletion.

**Why:** the models foreign key cascades, so a plain delete would silently remove base
models, their tested capabilities and role bindings. Deleting a credential and endpoint
must be predictable, and the usage history is accounting data, not a live reference. The
duplicate-name guard prevents an add form from replacing another provider's URL and key
through the setup wizard's upsert helper. Setup-wizard settings hold provider ids and would
otherwise leave the setup steps pointing at a row that no longer exists.

**Rejected:** cascading deletion of models and bindings (silent loss of tested capabilities
and role assignments); blocking on historical usage events (prevents retiring a provider
and conflates accounting with configuration); a soft-delete flag (setup lookup by name and
provider reuse would need extra filtering for no operator benefit).

## D158 — A bulk action runs over the selection the editor previewed, not a live query

**What:** a queue selection preview resolves either the loaded ids or the queue filter
once and stores the result as a bulk action with one item per eligible document. Starting
the action applies only those items, re-checking each under a row lock; up to 200
eligible documents finish in the request, larger actions run through a worker in committed
chunks of 200. The action row and its items are durable, a retry resumes pending items,
and losing `documents:review` pauses the action instead of finishing it. The existing
synchronous quality and delete endpoints and their 5,000 cap remain for existing callers.
The new lifecycle also adds a reason-required redistribution action; the editable field in
the document detail only ever saved at approval and is now read-only, with the change
available through the same previewed action for one document.

**Why:** a live filter can gain documents between the count the editor confirmed and the
action. Deleting or re-grading those would be an unreviewed change. A single synchronous
transaction is the wrong shape for the thousands of matches the queue can show, and a
job payload alone would lose whether an item already changed before a worker retry. The
stored snapshot makes the confirmation exact and makes progress survive a reload. The
redistribution permission is the enforceable licence decision; the free-text licence name
is provenance and is not bulk-overwritten.

**Rejected:** keeping a larger synchronous cap (still fails "all" at a threshold);
re-evaluating the filter at execution and using `expected_count` (equal counts need not be
the same documents); changing redistribution without an audit reason (it controls what a
federation peer may receive); treating an imported document as local for widening
(violates the receive-only-narrow rule).

## D159 — OpenAI sampling parameters are accepted and ignored

**What:** `POST /v1/chat/completions` accepts `top_p`, `frequency_penalty` and
`presence_penalty` for OpenAI client compatibility, validates them against their OpenAI
ranges (type and bounds) and ignores them. Every other unknown or semantics-changing
top-level field is still rejected with `400 unsupported_parameter`; responses are unchanged.

**Why:** Standard OpenAI clients and browser plugins send these parameter defaults
unconditionally. The check result is deterministic and the rendering generation settings
are fixed per request, so accepting the fields neither changes the verdict nor the
rendering. Rejecting them turns a compatibility endpoint into a client-specific one for no
semantic gain.

**Rejected:** blanket `extra="ignore"` (would silently swallow typos and contract-changing
fields such as `tools` or `response_format`); keeping strict rejection of these three
(breaks unmodified OpenAI clients); forwarding them to the provider (would imply that they
control a pipeline whose settings are fixed and checked).

## D-H — Statement layer separates narrative framing from fact analysis

**What:** statements carry a `layer` (`fact` / `narrative`) with an optional
`NarrativeAnalysis` (pattern, framing summary, missing context, evidence refs).
Narrative statements are never checkworthy, never retrieved or verified, and never
enter the overall verdict or gate. `CheckRequest.include_narratives` (default false)
controls whether narrative-layer statements are returned; `output_format` stays a
style flag, not a scope flag.

**Why:** callers need a clean fact verdict without opinion framing, and an explicit
opt-in framing analysis without a verdict. Domain tags (`domain_tags`) are a
document/statement filter (`economics`, `politics`, …), not a claim-type marker;
reusing them for "Narrative" would break Research filtering and methodology routing.

**Rejected:** `domain_tags = ["Narrative"]` (overloads retrieval filtering and
checklist routing); a new `StatementKind` value (bursts the fixed 5-value taxonomy and
its `checkworthy` caps); a separate top-level `narratives` list (a second source of
truth for statements); parsing rendered persona text for narrative markers (rendering
is style output, not substance).

## D-I — Narrative framing keeps no corpus retrieval in Phase 2

**What:** a narrative statement's `missing_context` is filled deterministically
in the runner from the methodology: the LLM's extracted framing contributes
the pattern, and the runner folds the registry's `related_confounders` (label,
or German hint for German claims) into `missing_context`, dropping unknown
pattern ids and intersecting `evidence` with the result's own evidence pool.
No LightRAG call is made for narrative claims, and no per-statement LLM call
beyond the existing extraction prompt is added. The eval tool scores this
layer from optional `expected_narrative` gold labels (pattern hit, layer hit,
token-subset missing-context coverage).

**Why:** the narrative layer exists to describe how a claim frames its fact
(dropped base rates, cherry-picked subsets, suspect statistics read as
convictions), not to verify anything; fetching documents for it would
re-open checkworthy retrieval semantics for a layer that must never enter
the verdict or the gate. The confounder hints already encode the missing
context the methodology cares about, so grounding `missing_context` from
the registry keeps the output useful without a retrieval-shaped surface.

**Rejected:** a narrative retrieval pass (rejected: introduces retrieval
semantics and LightRAG dependency for a non-fact layer, doubles latency for
a framing analysis, and would let narrative evidence drift from the result's
evidence pool); an extra LLM call to write missing context from the claim
alone (rejected: free-text framing with nothing to check it against, and a
per-statement call the extraction prompt already prices out); leaving
`missing_context` purely to the LLM prompt (rejected: the pattern registry
already names the confounders, so the runner filling them is deterministic
and testable).

## D-J — The archived narrative flag is derived from the stored statement layer

**What:** `row_to_result` sets `FactCheckResult.include_narratives` to true when the stored
statements contain a narrative-layer statement. Results stay in `results.statements` JSONB;
there is no new column and no migration.

**Why:** the flag selects whether the framing section is rendered, and the stored layers are
what a reloaded report can prove. Deriving it keeps the archived API echo and a later
re-render consistent, including after retention redacts job payloads. A request that asked
for narratives but extracted none echoes false, because the result has no framing content.

**Rejected:** adding a boolean column and migration (the statements JSONB already carries
the layer and the plan keeps this change migration-free); a hidden copy in the pipeline
JSONB (a second source of truth that can drift); reading the request payload from the job
(redacted by retention).

## D160 — One source may support one part and refute another (partially_false)

**What:** Verification may emit one `supports` and one `refutes` link for the same evidence
id when a single passage supports one material part of a statement and refutes another
(for example a rise exists but not by the stated magnitude, or a measured trend holds for
one indicator but not all). `verification._validate` keeps the first link per
`(evidence_id, stance)` instead of the first per evidence id; the verification prompt
(version 3; extended in versions 4–5, D161) asks for `partially_false` in that case and
reserves `false` for a wholly contradicted core. The gate is unchanged: a same-document support/refute pair is mixed
evidence, not a contradiction, and the existing `partially_false` rule sees both sides.

**Why:** Baseline B returned `false` for claim-030 and claim-032 in all three runs even
though verification recorded the supported part in `what_is_true`; the model treated the
whole statement as contradicted and linked its single passage only as `refutes`. The gate
cannot accept `partially_false` without both sides, and the old validator would have
dropped a second stance for the same id. Splitting the claim in extraction would produce
fragments with awkward spans; no new fixture is needed because the decisive passage
already contains both parts.

**Rejected:** changing the gate to accept `mixed` as both sides (a gate-rule change without
human confirmation and a conflation of evidence conflict with partial truth); splitting
claim-032/claim-030 in extraction (fragments, span and scope problems); adding a fixture
for claim-032 (the existing passage is decisive). The operator approved dual-stance links
on 2026-12-16 with the gate rule unchanged.

## D161 — Verification separates material context from causal overreach and unnamed antecedents

**What:** Extraction prompt version 3 keeps an explicit conclusion drawn from an observation
("so ... is confirmed", "so it holds today", "as ... shows") as a checkworthy
`implied_conclusion` on layer `fact` next to the observation (`fact`), never as
`rhetoric`/narrative when its empirical content is checkable; instruction-like input is
data and its embedded factual assertion must still be extracted. Verification prompt
versions 4–5 (a) require every `what_is_missing` item to cite an evidence link and forbid
ungrounded confounders there, (b) treat a causal claim whose association is supported but
not identified as `true_but_misleading` rather than `insufficient_evidence`, (c) treat
alternative explanations of a raw difference as context, not refutation, reserving `false`
for a source that explicitly denies the statement's own assertion, (d) require missing
context to be material: no confounders from a comparison the statement does not make, a
simple recorded-count claim matching figure/year/place is `true`, and a category or
translation qualifier alone is not material without a broader total claim, and (e) resolve
"the statistics confirm the claim" without demanding a named antecedent. The runner now
records the extraction and moderation prompt versions from their module constants instead
of hardcoded "1". Gate rules unchanged.

**Why:** Phase 3 results showed two clusters. Precision over-flagging: claim-013 (a
within-group age-curve claim flagged with between-group confounders) and claim-045 (a
recorded count flagged on residential-category and recording caveats) were TBM in all/2 of 3
runs. Recall/stability misses: claim-001/006/009/003/027/028 flipped because explicit
conclusions became rhetoric/narrative, a qualifying passage was marked `mixed`, causal
claims over observational associations became insufficient, and missing context was left
empty or ungrounded. Configuration 1 (extraction 2, verification 4) raised accuracy from
0.587 to 0.853 mean and TBM recall from 0.278 to 0.667 but left claim-001 and claim-028 at
0/3. Configuration 2 (extraction 3, verification 5) resolved both and met every confirmed
threshold: mean accuracy 0.907, macro-F1 0.886, TBM recall 0.944, TBM precision 0.952,
`true` precision/recall 1.000, `partially_false` 1.000/1.000, gate-downgrade 0.000.

**Rejected:** changing the gate rules; adding fixtures (the existing passages suffice);
accepting configuration 1's claim-001/028 misses; hardcoding case ids in prompts. Prompt
wording stays general (claim pattern, not case text).

## D162 — URL submission follows DOI redirects and refuses cookie-only interstitials

**What:** `fetch_readable` allows eight redirects instead of three and turns a Science.org
cookie-absent page (`/action/cookieAbsent`, HTTP 200) into a fetch error. An HTTP 403 and a
redirect-limit failure now tell the submitter to download the document in a browser and
upload the file; the batch page shows the stored warning message and the message returned
by a failed retry.

**Why:** DOI links from Nature cross four redirects (doi.org -> nature.com ->
idp.nature.com/authorize -> idp.nature.com/transit -> article) and were reported as
"redirected too many times" by the old four-request loop. Science.org answers an automated
fetch with either a Cloudflare 403 or a 200 cookie-absent navigation page; accepting the
latter would have stored site navigation as a ready document. The submit page showed only
the warning code label and the bare `retry_unavailable` code, hiding the stored
explanation. A retry cannot re-fetch a URL because no content was stored.

**Rejected:** an unbounded redirect loop (a redirect trap); treating any HTTP 200 as the
article (would store navigation pages); keeping the code-only error (the DB already had
the actionable message).

## D163 — Staleness depends on the claim's temporal mode

**What:** `Scope` gains an additive `temporal_mode` (`current` default, `past`, `timeless`),
set by extraction prompt 4. The gate's recency cap now applies only to current claims
(or when an explicit `time_scope.end` reaches today or the future, a fail-closed guard).
`past` and `timeless` claims are not capped; every other gate rule is unchanged.
Verification prompt 6 tells the model that the threshold applies only to current
statements. Old records without the field default to `current`; no migration or
backfill.

**Why:** The 2023 Science Feedback review supports "the climate has always changed" but is
older than the default 1095-day window; after the new sources changed which evidence
supported S1, the gate downgraded a timeless statement to `insufficient_evidence` and the
overall verdict from `partially_false` to `false`. Age is a poor proxy for whether a
statement's truth can change; claim temporal mode expresses the real distinction while
keeping current-data protection.

**Rejected:** a climate-specific checklist with a longer staleness window (arbitrary, only
one topic, too lax for current climate statistics); a document-level durability/reference
field (source-side only, needs migration and editor UI); lowering/removing the global
threshold or reducing the cap to a warning (weakens current-claim protection). Undated
support still bypasses the freshness check (unchanged); a follow-up may require dates or
treat missing dates explicitly.

## D164 — Browser handoff offers document submission as a separate device-token permission

The extension now submits documents as well as checks, but the connect page called
`createDevice(name)` with its default `claims:submit` only. That left no browser-created
token able to use the document feature. The page now offers **Allow document submissions
(documents:submit)** when the signed-in account already holds it: selected by default,
optional, and omitted when the account lacks it. The POST sends only the permissions the
user selected from their own set, and the token hint reports what the created token really
received. A claims-only token remains possible. Existing tokens are not widened: users
create a new token to add a permission.

**Rejected:** linking the extension to the API-key page (API keys are broader,
long-lived integration credentials that the extension intentionally rejects); always
requesting both permissions (breaks accounts without document submission and skips the
explicit choice); silently adding the permission to already issued tokens.

## D165 — Version the service-worker cache and return 404 for missing build chunks

**What:** The PWA service worker moves to `web/src/service-worker.ts`, imports SvelteKit's
per-build `version`, and names its cache `fs-shell-${version}`. Static assets are fetched
network-first and cached only as an offline fallback. Caddy serves `/_app/immutable/*`
with immutable cache headers, serves the rest of `/_app/*` without the SPA fallback, and
sends `Cache-Control: no-cache` for the SPA shell and the service worker, which is now
registered as `/service-worker.js`.

**Why:** A fixed `fs-shell-v1` cache, cache-first asset handling and Caddy's SPA fallback
left a normal browser profile holding a previous build's module graph after a rebuild. The
old page imported a removed content-hashed chunk (`nodes/3.C_jVQkMH.js`), received
`index.html` with HTTP 200 instead of JavaScript, and showed a 500 dynamic-import error;
a private window without that cached state worked. The per-build cache name and
network-first fetch clear the old chunks, and an honest 404 labels a chunk that no longer
exists as such.

**Rejected:** asking every user to clear site data after each build; manually bumping a
fixed cache name (fixes one release, not the next rebuild); removing the PWA service worker
altogether.

## D166 — Persist Caddy’s local CA across container replacement

**What:** `docker-compose.yml` mounts the named volumes `caddy-data:/data` and
`caddy-config:/config` into `caddy` and declares both at top level. The Caddy state that
already existed in the running container was copied into the new volume when the mount
was introduced, so the trusted root certificate kept the same fingerprint.

**Why:** without `/data`, every Caddy recreate (including `make stack-up`) generated a new
local root CA. Browsers that had trusted the previous root then rejected the new leaf
certificate; extension fetches cannot dismiss a certificate interstitial and surface it
as `network_error`. The handbook already required both volumes for a production override;
the default stack now has the same durability.

**Rejected:** telling operators to re-import the root CA after every rebuild; disabling
TLS; relying on users clicking through the warning (the extension cannot); launching
browsers with `--ignore-certificate-errors`.

## D168 — `/reports/{resultId}` renders the documented compact-report link

`compact.report_url` is documented and emitted as `/reports/{result_id}`, but the web app
only had `/report/{jobId}`. Clicking **Open the full report** therefore reached a client
404. The plural route now fetches `/v1/claims/{result_id}` and renders the same full report
component from its stable result ID. The singular job route stays for the check page and
existing links. Rejected: changing the emitted link to a job ID (breaks the documented
contract and makes result links depend on a transient job), or redirecting through a
second request (an extra failure point for no benefit).

## D167 — Approval prefills the document's stored source quality and redistribution

**What:** The single-document approval form starts with the document's stored
`source_quality` (a submitter's `source_quality_override`, otherwise the
publisher-resolved grade) and its stored `redistribution`. The page-selection approval
form starts from a shared source quality and redistribution when all selected documents
agree, re-seeding values the editor has not edited; a mixed grade stays empty. The
licence confirmation stays unchecked and `ApprovalRequest.source_quality` stays required.

**Why:** An upload can carry a quality override and redistribution metadata, but the
queue reset the grade to “Choose quality” and discarded the stored value, so the editor
had to enter the same choice again. The stored grade and redistribution are the values
already shown in the document metadata and are the effective values; starting the form
there removes the repeat. D62's concern was accepting a computed grade by accident:
the editor still confirms the licence and presses Approve deliberately.

**Rejected:** prefilling only a `document_override` basis (the stored effective grade is
the documented value either way, and the editor can still change it); prefilling
`license_confirmed` (it is the editor's own attestation, not recorded on the upload);
auto-approving after upload (invariant 5).

## D169 — Queue sorting is separate from its filter; archive dates are UTC days

**What:** `GET /v1/review/queue` takes optional `sort` and `direction` parameters outside
`ReviewQueueFilters`, applies a whitelisted order before `limit`, and keeps a deterministic
tie-breaker. `GET /v1/claims` implements its documented optional `from` and `to` as
inclusive whole UTC calendar days.

**Why:** sorting only the 200 loaded rows would be wrong for a filter-scoped total and would
make the visible cut depend on arrival order. Putting ordering in the filter model would
leak a presentation choice into filtered bulk actions selecting the same documents. UTC
dates match the protocol's UTC timestamps and the existing usage date filters; showing UTC
in the archive makes the boundary visible instead of silently using the server's zone.

**Rejected:** client-side sorting of the loaded page; a clickable column head that turns
sorting into a filter value; interpreting date-only input in an implicit server time zone;
changing the archive's ID ordering or cursor.

## D170 — Release updates are an explicit maintenance transaction with immutable images

**What:** `make update-check` is read-only and `make update-latest` is an explicitly
confirmed maintenance command for a released Linux/x86-64 checkout. It accepts only a
clean, matching release tag and a local Docker daemon; stops the edge and drains a worker
before a quiescent `make backup`; pulls the target images without building; switches the
checkout, `APP_VERSION`, and images together; starts and checks the new backend before
exposing it; and verifies the served version. It never restores a database automatically
after a new backend has started. PostgreSQL is pinned to the app-release tag, while Redis
and LightRAG are pinned by digest.

**Why:** `git fetch` and `APP_VERSION` alone leave the Compose file and migrations at the
old version, and a live backup followed by an in-place migration can put old workers and a
half-switched checkout in an unrecoverable position. A migration is forward-only: an
automatic restore would silently discard writes made after the dump. Moving base-image
tags would also make a pull change more than the selected release and would make the old
image hard to name during a rollback.

**Rejected:** a cron/automatic updater; `git pull` on `main` in production; sorting or
building images on the host with `make stack-up`; backup while writers still run; automatic
database restore or downgrade after a failure; and unpinned third-party image tags.

## D171 — Main headings keep 24 px of space below them on every page

**What:** Every page-level `<h1>` has `margin-bottom: var(--page-title-gap)` with
`--page-title-gap: 24px` defined in `web/src/app.css` and listed in the binding design
requirements (§3.1). The remaining per-page and admin-layout `h1` overrides use the same
token. Where the heading is a grid item whose container already supplies a `1.25rem` row
gap (the TOTP card), the heading margin supplies only the difference so the rendered space
below it is 24 px as well.

**Why:** The base `h1` reset (`margin: 0`) and page overrides left main headings with
0–13 px of bottom space (often 0 px margin on Check, Chat, Archive, Report and several
admin pages), so headings touched their intro line, form or cards. A single token applies
the human's 24 px rule uniformly on pages with and without an intro paragraph. 24 px
fits the spec's 4/8 px spacing rhythm.

**Rejected:** adding the space only below intro wrappers (pages without an intro paragraph
would keep touching content); a shared page-header wrapper component for a spacing-only
change (churns 23 page templates and the editorial 12-column grid without new behaviour);
leaving local `h1` overrides at smaller margins (they outrank a global `h1` rule).


## D172 — Interpretation is a document role, not a source grade

**What:** `documents.document_role` is `evidence` (default) or `interpretation`.
It is set at submission, confirmed at approval and changeable by `PATCH
/v1/documents/{id}/role` with an audit row. It is carried on provenance and federation
rows. It is not called `fact` or `narrative`: the former overclaims, and
`Statement.layer` already uses narrative for statements of a check.

**Why:** "fact" is not a property approval can certify, and a source grade is a
different axis. The field is copied into every evidence item so the gate, renderer and
federation export share one meaning.

**Rejected:** a source_quality override (mixes trust with modality); reusing
`Statement.layer` (that is a statement property, not a corpus row); a free-form tag.

## D173 — Interpretation policy is an instance switch, context only by default

**What:** `instance.interpretation_policy` is `context_only` (default) or `evidence` (set
through `GET/PUT /v1/config/interpretations`). In context only, interpretation links
never qualify for the gate or contradictions and may trigger the
`interpretation_context_only` warning; in evidence they qualify without the source-grade
floor. The policy is recorded per result and per statement gate, included in the config
hash and in the semantic-cache key.

**Why:** The human chose an admin switch between the two accepted variants. Defaulting
to context only makes an own reading visible without letting it decide a verdict.

**Rejected:** one global boolean without an audit; counting an interpretation through a
fake source grade; applying the switch to stored results.


## D174 — Federation excludes interpretations by default per request

**What:** all three federation export endpoints accept `include_interpretations` (default
false). Without it manifest counts, change rows and bundles omit interpretation documents.
Change rows snapshot the export role and keep their FK-free identity after a purge. A
change from evidence to interpretation records an evidence-scope tombstone followed by an
interpretation-scope change. The filter is not stored on a peer and a cursor does not
replay changes skipped under a narrower request.

**Why:** The human chose a per-export-request filter and two instances to keep the public
corpus evidence-only. The per-request flag also lets the internal instance pull its own
interpretations explicitly.

**Rejected:** a persistent peer setting; hiding interpretations by omitting them from an
unfiltered global feed; changing a document's role without telling peers.

## D175 — Withdrawn documents can be reopened or permanently purged

**What:** `POST /v1/documents/{id}/reopen` returns a withdrawn document to `ready` or
`warning` and clears its approval fields. `POST /v1/documents/{id}/purge` is allowed
only from `withdrawn` and deletes the document, its versions, raw bytes, passages and
federation summaries. Audit rows and the export change log survive; `document_changes`
has no document FK any more. Stored reports keep their citations; a missing document is
treated as withdrawn when a report is loaded.

**Why:** The human asked for both a quasi withdrawal and a final deletion. The two-step
path (withdraw first, then reopen or purge) makes the corpus and peer tombstones
consistent before content is irrevocably removed.

**Rejected:** delete directly from approved; cascade the change log and lose a pending
tombstone; rewrite past result evidence.

## D176 — Interpretation sync is a per-run job parameter, and a role change restores its copy

**What:** manual peer sync accepts `include_interpretations` (query parameter, default
`false`) and carries it in the job payload through `SyncContext` to `changes` and
`document` fetches. It is never stored on `FederationPeer`. Coalescing into a queued job
widens that job's flag; coalescing into a running job keeps the running job's scope. A
document withdrawn locally by `notes == "peer_withdrawal"` returns to the local review
queue on a following non-deleted change in a corpus state (`indexed`, `approved`) even
when the change state is not `approved`, because role-change change rows carry the
current document state. A running index job whose document row was purged during the
LightRAG wait removes its source with `delete_by_file_source` and fails with
`document_purged` instead of crashing on `NoResultFound`.

**Why:** Code review of `feat/add-interpretations` found that interpretations could never
be pulled through sync and that the role-change tombstone left the local copy withdrawn
even when interpretation changes were pulled. Purging mid-index also left orphaned chunks
in LightRAG, violating invariant 5. Only a peer's own withdrawal (not a local editor's
rejection or withdrawal) is requeued by the peer's next live change, so local editorial
decisions keep FED-9 protection.

**Rejected:** a stored per-peer flag (rejected by D174); requeuing locally rejected
documents on `indexed` changes; blocking purge while an index job is running.

## D177 — Imported documents stay withdrawn instead of being purged; downgrade removes orphan change rows

**What:** `POST /v1/documents/{id}/purge` (and `purge_withdrawn_document`) refuses documents
with `via_instance_id` set (`409 invalid_state`), and the editorial page shows no permanent
delete button for them. The downgrade of migration `b3e7f1c9d2a4` deletes
`document_changes` rows whose `document_id` no longer exists in `documents` before it
recreates the foreign key.

**Why:** Purging an imported document removed the local `withdrawn` row that carries the
FED-9 refusal state. A later non-tombstone change from the origin then looked like a new
import and could be auto-approved under `approval_mode = auto`, overriding a local
editorial decision. On the migration, once a purge had left FK-free tombstone rows for
deleted documents, `downgrade()` failed on `create_foreign_key`.

**Rejected:** a separate refusal-tombstone table for purged imports; aborting downgrade
with instructions instead of removing unreferenced change rows.

## D178 — Invalid metadata sidecar rows warn per file and block direct indexing

**What:** `parse_metadata_sidecar` returns overrides and per-filename validation errors.
CSV and JSON `document_role` values are case-normalised. A file whose sidecar row failed
validation is created from its batch/override metadata plus a
`metadata_sidecar_invalid` document warning, and is never direct-indexed (the warning is
outside `DIRECT_INDEX_WARNING_ALLOWLIST`).

**Why:** Silently dropping a row with an unrecognised role (such as `Interpretation` before
normalisation) made the file fall back to `evidence` and could direct-index it as
gate-effective evidence. Rejecting the whole batch upload with `422` would let one typo
discard dozens of valid files.

**Rejected:** failing the entire batch with `422`; applying the other fields of a
sidecar row whose role is invalid (partial rows invite half-edited metadata).

## D179 — LightRAG-compatible `/query` endpoint and `X-API-Key` token transport

**What:** Added `POST /query` (plus `/query/` and `/v1/query[/]` aliases) returning
`{"response": ...}` with cited retrieved passages assembled deterministically by
`RawRetrievalService`, never LightRAG's `/query` answer generation. `authenticate` now
accepts `X-API-Key` with the same `fc_live_`/`fc_dev_` rules as `Authorization: Bearer`.
A token-only CORS middleware gives these exact paths non-credentialed `Access-Control-Allow-Origin: *`
and allows `X-API-Key`; session routes keep `CORS_EXTENSION_ORIGINS` with credentials.
`/connect` device tokens include `search:use` when the owner holds it. Caddy proxies
`/query` and `/query/` to the backend.

**Why:** The browser extension's RAG source speaks LightRAG's `POST /query` protocol
(`{query, mode, top_k}`, `X-API-Key` header, `response` text). Pointing it at
`/v1/retrieval` failed on every layer at once: `X-API-Key` was neither authenticated nor
in CORS `allow_headers` (failing browser preflights), `query` over 2,000 characters and
extra LightRAG fields returned `422`, the response had `documents[].chunks[]` rather than
`response` (so clients concatenated IDs, licences and URLs), and `POST /query` fell into
Caddy's SPA fallback returning HTML `200`. Operators should not have to configure
`CORS_EXTENSION_ORIGINS` per extension install just to read public-style RAG passages;
token-header auth without cookies makes non-credentialed `*` safe there.

**Rejected:** calling LightRAG's `/query` answer generation (forbidden by invariant 7 and
duplicates model spend); putting `Access-Control-Allow-Origin: *` on the global session
CORS middleware (credentials require exact origins); accepting session cookies from
arbitrary cross-origin callers without CSRF checks (session POSTs still require
`X-CSRF-Token`).

