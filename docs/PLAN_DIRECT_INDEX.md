# Plan — Direct indexing for trusted submitters

**Status:** implemented on 2026-12-12. The spec text (AGENTS.md hard invariant 5, PURPOSE
§3.4, §3.5 and §3.15, PROTOCOL §1.1, §3.10, §8.1, §8.5, §8.7 and §17.5) and
`DECISIONS.md` D155 are updated, Phases 1-4 are complete, and the agent checks of Phase 5
have run on the main checkout. The image check is blocked because OpenRouter no longer
serves the configured `google/gemini-2.5-flash`; the URL check passed when run alone. The
human review in Phase 5 is the remaining gate.
**Date:** 2026-12-12.
**Plan owner:** operator.

## 1. Goal

An administrator can enable an instance-wide **direct indexing** mode and then enable
individual accounts for it. A clean, licensed document uploaded by an enabled account is
approved by that submitter at upload and enters the normal index job without a separate
editorial approval step. The mode is off by default, no account — including the first
administrator — is enabled by default, and enabling an account is a separate audited act.

Direct indexing removes the editorial review step, not the safety checks: duplicates,
missing licences, injection-like text, OCR-transcribed text, four-eyes review, TOTP and the
normal index-job guard still apply.

## 2. What already exists

| Piece | Where | State |
| --- | --- | --- |
| Document states, `approved → indexing → indexed`, index job | `backend/app/db/models.py`, `backend/app/api/v1/documents.py` | works; approval sets `approved`, queues `document_index`, audits |
| Index job re-checks the approval before inserting | `backend/app/services/documents.py` (`index_job_abort_reason`, `index_job_lost_approval_reason`) | works; hard invariant 5 guard |
| Permission model, roles, grants and denials | `backend/app/contracts/enums.py`, `backend/app/services/auth.py`, `backend/app/api/v1/users.py` | works; the first administrator holds every permission |
| Per-user permission editor | `web/src/routes/admin/users/+page.svelte` | works; not used for this feature |
| Setup organisation step and policy service pattern | `backend/app/services/setup.py`, `backend/app/services/gate_policy.py` | works; template for the mode |
| Admin settings and audit | `web/src/routes/admin/settings/+page.svelte`, `backend/app/api/v1/config.py` | works; template for the panel |
| Four-eyes policy | `backend/app/services/four_eyes.py` | works; must suspend direct indexing |
| Batch upload, per-file states and counts | `backend/app/api/v1/documents.py`, `backend/app/services/batches.py` | works; counts need `approved` / `direct_indexed` |
| Warning collection | `backend/app/services/documents.py` (`_warnings`, `_ocr_warning`) | works; `duplicate_suspected`, `unsupported_language`, `license_missing`, `low_source_grade`, `injection_suspected`, `ocr_transcription` |
| Exact duplicate check | `create_document` queries `content_hash` before creating | works; the near-duplicate heuristic named in PROTOCOL §8.9 is **not** implemented |
| Federation approval method | `backend/app/services/federation/export.py` | `editor` or `peer_adoption`; a local `direct` approval has no wire value yet |
| Audit and provenance | `AuditLog`, `Document.approval_method`, `DocumentChange` | works; extend with `direct` |

## 3. Design

### 3.1 The two keys

Direct indexing needs **both** of the following:

1. **Instance mode** `instance.direct_index_enabled`, default `false`, set by a principal
   with `config:manage` (setup administrator or admin console); every change is audited.
2. **Per-account enablement** `user.direct_index_allowed`, default `false`, changed by a
   principal with `users:manage` **and** `config:manage`; every change is audited.

It is deliberately **not** a permission:

- No role template contains it, so the first administrator does not get it automatically.
- A permission excluded from the admin template would force special cases into
  `_validate_grants`, `_assert_can_manage`, the last-admin guard and the admin editor.
  The per-account flag keeps the permission model unchanged.
- The flag is checked at request time, so revoking it stops new direct approvals at once.
- TOTP is checked against the account, not against the credential (see §3.5).

The mode is **suspended** while the effective four-eyes setting is on:
`effective = enabled and not four_eyes`. The stored mode stays on; the API reports
`suspended_reason = "four_eyes"`, and no document is directly indexed until four-eyes is
turned off again. This mirrors the peer `approval_mode = auto` suspension (D106). Turning
four-eyes on also records `suspended_direct_index: true` in the `four_eyes_changed` audit
row when the mode is on; turning it off lets the mode resume without a second
direct-index audit row.

### 3.2 Storage and migration

One Alembic revision, additive and reversible:

- `instance.direct_index_enabled Boolean NOT NULL DEFAULT false`
- `instance.direct_index_updated_at DateTime(timezone=True) NULL`
- `instance.direct_index_updated_by String(64) NULL`
- `users.direct_index_allowed Boolean NOT NULL DEFAULT false`
- `users.direct_index_allowed_by String(64) NULL`
- `users.direct_index_allowed_at DateTime(timezone=True) NULL`

Existing rows backfill to `false` / `NULL`. The two `users` provenance columns record
the last grant or revocation, so the admin page and the approval audit can say who enabled
the account and when. The mode columns mirror the gate-minimum columns of D145.

No new table, no new index, no change to `documents`, `document_versions` or the semantic
cache.

### 3.3 Mode API and setup

```
GET /v1/config/direct-index          config:manage
200 {
  "enabled": false,
  "effective": false,
  "suspended_reason": null,
  "updated_at": null,
  "updated_by": null
}

PUT /v1/config/direct-index          config:manage
{"enabled": true, "note": "trusted newsroom"}
200 { same shape }
```

- `suspended_reason` is `"four_eyes"` or `null`.
- A `PUT` with the current `enabled` value is a no-op and writes no audit row, consistent
  with the gate-minimum setting.
- A changed `PUT` writes one `direct_index_changed` audit row with `enabled`,
  `previous_enabled`, `effective_after`, `suspended_reason` and the optional `note`
  (at most 500 characters, stored in the audit row only).
- Enabling the mode while four-eyes is on is accepted and audited, but the response says
  `effective = false`; the admin settings page shows the suspension. This avoids a
  dead-end in the setup wizard, which does not expose four-eyes.
- There is no environment variable and no restart; the API and the worker read the stored
  value.

First-run setup: `SetupOrganizationRequest.direct_index_enabled: bool | None = None`;
`SetupOrganizationConfigured.direct_index_enabled: bool` returns the stored value for the
prefill. When the field is given, `set_organization` calls the same service with
`note = "first-run setup"` and the setup administrator as actor; an omitted field changes
nothing, so older clients keep working. The wizard shows a checkbox, default off, with a
warning that an enabled submitter can put documents into the corpus without editorial
review, and that per-account enablement happens later under **Admin → Users**.

`app.cli bootstrap` gets an optional `--direct-index` flag for the mode (system audit
actor). The bootstrap administrator's account flag stays false; the live check enables it
through the API. Without the flag the instance keeps the mode off.

`GET /v1/instance.features` gains `direct_index: effective` so the SPA can show the mode.
`GET /api/auth/session` gains `user.direct_index_allowed`; the submit page combines it with
`features.direct_index` and `user.totp_enabled` to decide whether to offer the direct path.

### 3.4 Per-account enablement

`UserInfo` gains `direct_index_allowed`, `direct_index_allowed_by` and
`direct_index_allowed_at`. `UserUpdateRequest` gains
`direct_index_allowed: bool | None = None`.

`PATCH /v1/users/{user_id}`:

- A **change** to `direct_index_allowed` requires `config:manage` in addition to the
  route's `users:manage`. An **unchanged** value is accepted without `config:manage`, so a
  delegated user manager can still save a display name or a limit on an enabled account.
- On a change, set the boolean, `direct_index_allowed_by = principal.user_id` and
  `direct_index_allowed_at = now`; the existing `user_updated` audit row includes
  `direct_index_allowed`, `previous_direct_index_allowed`, `direct_index_allowed_by` and
  `direct_index_allowed_at`.
- `UserCreateRequest` does not set the flag; the admin enables the account in the edit
  panel. This keeps user creation unchanged.
- The first administrator and the bootstrap administrator are created with the flag false.
  The admin must enable their own account explicitly if they want to use the mode.
- The flag is not a permission: it does not appear in `GET /v1/permissions`, no role
  template changes and `all_permissions()` is unchanged.
- The admin users page shows a separate **Direct indexing** switch, disabled unless the
  operator has `config:manage`, with a hint that the account also needs
  `documents:submit` and TOTP. It shows “Granted by … on …” from the provenance fields. The
  user table gets a small `Direct` badge when the flag is on. The page always sends the
  current value in the save body; the server accepts an unchanged value from a
  `users:manage`-only manager and rejects an actual change with `403`.

### 3.5 TOTP and API uploads

TOTP is an **account prerequisite**, not a per-request factor:

- The direct decision loads the account and requires `user.totp_enabled`. This applies to
  browser sessions, API keys and device tokens alike.
- A bearer key or device token needs `documents:submit` in its stored subset, as today.
  Direct eligibility is the account flag; there is no per-key flag in v1.
- The API request carries no TOTP code. A key belonging to an enabled, TOTP-protected
  account can direct-index; a key belonging to an account without TOTP cannot.
- Flag, TOTP and mode are read per request. Revoking the flag, resetting TOTP or turning
  the mode off stops new direct approvals immediately; documents already approved or
  queued keep their jobs.
- Residual risk: a leaked key of an enabled account can direct-index without an interactive
  prompt. A per-key opt-in is the natural hardening (option C in the decision), deliberately
  deferred. The admin console and handbook state this.

### 3.6 The direct decision

A pure function over plain data returns the first failing reason or `None`:

```
mode_disabled             mode stored false
four_eyes                 mode stored true but four-eyes is effective
not_allowed               user.direct_index_allowed false
totp_required             user.totp_enabled false
license_not_confirmed     body.license_confirmed false
force_not_supported       body.force true
duplicate                 document.state == "duplicate" or document.duplicate_of set
not_eligible_state        state not in {"ready", "warning"}
source_quality_override   source_quality_basis["source"] == "document_override"
blocking_warning          any warning code outside the allowlist
```

The order is deterministic and part of the contract: the API's `direct_index.reason` and
the tests use it. A non-applied decision never rejects the upload; the document is created
normally and stays in the editorial queue.

The function is unit-tested without a database. The service loads the mode, the account,
the document and the warnings, then applies the result.

### 3.7 Warning policy and duplicates

**Allowlist, fail closed.** The only warning codes that may be present during direct
indexing are:

- `low_source_grade` — a publisher grade `D`; the gate minimum decides whether the
  document can settle a verdict, so this is a query-time policy, not an admission block.
- `unsupported_language` — the document is indexed but may not be retrievable for a
  supported-language claim; the report shows the warning.

Every other warning code blocks, including future codes: an unknown warning is not silently
trusted. This blocks `injection_suspected`, `license_missing`, `duplicate_suspected`,
`ocr_transcription` and `parse_warning` (the last one normally also leaves the document
`failed`, which is not an eligible state).

**Duplicates.** The existing exact `content_hash` check runs before the document is
created. A duplicate is `state = duplicate`; the direct decision refuses it. `force = true`
is treated as an editorial duplicate override and never direct-indexes; the document is
created normally and stays in the queue. The near-duplicate heuristic named in PROTOCOL
§8.9 is not implemented; this plan does not add it (it can produce false positives and is a
separate change). A batch with `force = true` queues every file for the same reason.

**Figures.** Allowed. The vision description stays `editor_checked = false`; the pipeline
already marks a figure-dependent evidence passage with `figure_unchecked` /
`relies_on_figure_description`, so the report is explicit about the limitation.

**Source quality.** A submitter's `metadata.source_quality_override` is an editorial act.
If the basis is `document_override`, the direct path queues the document; an editor can
approve it. A direct approval keeps the publisher-resolved grade and basis and never records
a `document_override`.

### 3.8 Single submit

`DocumentSubmitRequest` gains `license_confirmed: bool = False`. The submit path:

1. Parses and creates the document exactly as today.
2. Calls the direct decision and, when it applies, the shared direct-approval helper.
3. Adds `direct_index: {applied: bool, reason: string | null}` to
   `DocumentSubmitResponse`.
4. Commits the document, the parse job, the optional index job and the audit row in one
   transaction.

The response state is the source of truth: `approved` means direct indexing applied;
`ready` / `warning` / `duplicate` means it did not. The reason names the first failed
condition. Existing clients that omit `license_confirmed` keep working and queue.

### 3.9 Batch

`BatchSubmitRequest` gains `license_confirmed: bool = False`. The decision runs per file
after `create_document`, before `finalise_batch`; the existing per-file duplicate check
sees earlier files because each create flushes.

- `BatchFile` gains `direct_indexed: bool` (from `document.approval_method == "direct"`).
- `BatchCounts` gains `approved` (states `approved`, `indexing`, `indexed`) and
  `direct_indexed` (the subset of those states with `approval.method = "direct"`). A
  withdrawn direct document is not counted; the per-file state shows it.
- `finalise_batch`: `partial` when at least one file failed; `done` when no file is
  pending and none failed; otherwise `ready`. Pending means `received`, `ready`,
  `warning`, `parsed`.
- `license_confirmed` is one confirmation for the whole batch, matching the existing batch
  approval form. A missing licence in a file's metadata still blocks only that file.
- `force = true` queues the whole batch; the page says so before the upload.
- The batch page shows a `Direct` badge per file and a summary “X directly indexed, Y in the
  editorial queue”; queued files keep their warnings and the existing manual approve/reject
  controls.

### 3.10 Approval record, audit and lifecycle

When direct indexing applies:

- `state = approved`, `approved_by = submitter`, `approved_at = now`,
  `approval_method = "direct"`, `updated_at = now`. `notes` is set to the standard
  “Direct indexing: licence confirmed by the submitter.” when the submission carried no
  note, so the editorial detail says why there was no editor.
- No `apply_source_quality` call; the publisher grade and basis stay as created.
- The normal `document_index` job, payload `{document_id, version}`, `user_id = submitter`.
- `record_document_change` for federation export.
- One `document_approved` audit row with `approval_method = "direct"`,
  `direct_index = true`, `license_confirmed = true`, `source_quality`,
  `warning_codes`, `duplicate_check = "passed"`, `direct_index_allowed_by` (the
  administrator who enabled the account) and `instance_direct_index_updated_by` (the
  administrator who set the mode). Document content is never in the audit row.
- `DocumentInfo.approval.method` is `"direct"`; the local API already types `method` as a
  string. The federation models keep `editor` / `peer_adoption`.

The index job guard, the post-insert check, re-checks, withdrawal, reparse, retry and the
corpus version are unchanged. A direct document that fails indexing is retried/withdrawn
like any other approved document.

**Withdrawal stays editorial in this change.** The submitter cannot withdraw or replace
their own direct-indexed document; only `documents:review` can. This is a known limitation:
a trusted submitter who makes a mistake must ask an editor. A self-withdraw policy is a
separate decision (see §7).

### 3.11 Federation

A local direct approval is exported as `method = "editor"` in this version, because the
federation protocol has only `editor` and `peer_adoption`. The local document keeps
`direct` in `approval.method` and in the audit. A peer cannot distinguish a direct approval
from an editorial one; a future protocol version can add the value additively. Peer
`approval_mode = auto` and imported documents are unaffected: direct indexing applies only
to local submissions.

### 3.12 UI and copy

- **Setup:** checkbox “Allow trusted accounts to index documents directly”, default off,
  warning, note that each account is enabled later under **Admin → Users**, and that
  four-eyes review suspends the mode.
- **Admin settings:** panel “Direct indexing” with the switch, warning, “suspended while
  four-eyes is on”, “set by … on …”, and a link to **Admin → Users**. The save sends the
  `PUT` only when the value or note changed.
- **Admin users:** separate switch, disabled without `config:manage`, TOTP and
  `documents:submit` hints, “Granted by … on …”, table badge.
- **Submit:** license confirmation checkbox; a notice when the mode is effective; a notice
  when the account is not enabled or TOTP is missing; after upload, per-file direct/queued
  status. The single-document response carries the exact reason; the batch page shows a
  file's warnings/duplicate state plus a page-level notice for the account/mode/licence/
  force conditions. Duplicate link; a note that a `D`-graded document at gate `B` is indexed
  but only context.
- **Editorial:** a “Approval” row/badge for `direct`, “Approved directly by the submitter”,
  and the existing withdraw/reparse controls. The pending queue does not contain directly
  approved documents.
- **Report and handbook wording:** “approved”, not “editorially approved”, where the method
  is `direct`. The API field is the source of truth; the report does not claim an editorial
  review that did not happen.
- i18n keys in en, de, fr, es; regenerate the setup, settings, users, submit and editorial
  screenshots with Playwright.

## 4. Phases

### Phase 1 — Storage, contracts and the two keys [agent]

- Alembic revision and model columns of §3.2.
- `services/direct_index.py`: mode policy, `read_policy`, `set_enabled`, the pure direct
  decision and the allowlist. The apply helper may land here or in Phase 2.
- `GET`/`PUT /v1/config/direct-index`; setup request/status and `set_organization`;
  `bootstrap --direct-index`.
- `UserInfo`/`UserUpdateRequest`, the `PATCH /v1/users/{id}` guard and audit fields, the
  session payload and `GET /v1/instance.features.direct_index`.
- Contracts, OpenAPI and the generated web client.
- Tests: mode default/no-op/audit/permission/four-eyes suspension; setup default/on/prefill/
  no second audit; user flag grant/revoke/unchanged-value guard/provenance; migration.

**Done when [agent]:** `make verify-fast`, `make migrate-check` and `make openapi-check`
pass; a fresh instance reports `enabled = false`, `effective = false`,
`updated_at = null`; the admin does not have the account flag after setup or bootstrap.

### Phase 2 — Single submit, batch and guardrails [agent]

- `license_confirmed` in both submit contracts; the shared direct-approval helper; the
  single response `direct_index`; batch per-file decision, counts and state.
- The full guard order of §3.6: mode, four-eyes, flag, TOTP, licence, force, duplicate,
  state, source-quality override, warning allowlist.
- Audit detail and `document_change`; `approval.method = "direct"`.
- Tests: every decision reason; clean direct; mode off; four-eyes; flag off; TOTP off;
  licence false; duplicate; force; injection/OCR/licence-missing queue; low grade and
  unsupported language direct; figures direct; source-quality override queue; API key and
  device token with and without account TOTP; a key without `documents:submit` is 403;
  batch mixed direct/queued/duplicate/failed; batch counts/state; audit; index job and
  worker completion; withdrawal/reparse; federation export method.

**Done when [agent]:** `make verify` passes; the new unit and integration tests cover every
reason and the API key/device paths; `make federation-check` is green.

### Phase 3 — Console, wizard and submit UI [agent]

- Setup checkbox, admin settings panel, admin users switch with provenance/TOTP hints,
  submit licence/direct notices, editorial approval badge, report wording.
- i18n in en/de/fr/es; the generated client is already current.
- Playwright: setup default/on/prefill; settings default/on/suspended/no-op save; users
  switch disabled for a `users:manage`-only manager, enabled for an admin, TOTP hint;
  submit clean direct, warning queued, duplicate, licence missing; editorial direct badge
  and withdraw. Regenerate screenshots.

**Done when [agent]:** `make web-check` passes and the new specs pass against
`make web-dev`; the full suite runs against the live stack in Phase 5.

### Phase 4 — Handbook, operating notes and changelog [agent]

- `handbook/content/operating/editorial.md`: direct approval, method badge, warning
  allowlist, duplicate/force, figures, withdrawal remains editorial.
- `handbook/content/operating/users.md`: the account switch, who may set it, TOTP,
  `documents:submit`, API keys/device tokens, the residual key-leak risk.
- `handbook/content/operating/install-linux.md`: the setup checkbox and later settings.
- `handbook/content/index.md`, `verdicts.md`, `reading-a-report.md`: “approved” wording
  where direct documents are meant.
- `docs/OPERATING.md`: mode/flag, audit actions, four-eyes suspension, API-key behavior,
  no environment variable.
- `CHANGELOG.md` under `Unreleased`: Added (mode endpoint, account flag, direct path,
  batch counts) and Changed (approval method, federation export). New endpoints are a minor
  release; the version bump stays in the release commit.
- Regenerate the handbook screenshots; the handbook travels with the UI change.

**Done when [agent]:** `make site-check` passes and the handbook links resolve.

### Phase 5 — Live verification and acceptance [agent] + [human]

- `make verify`, `make stack-up`, `make stack-smoke` on the main checkout.
- Live, budgeted run (estimate below USD 0.10, actual reported):
  1. Fresh/setup or admin console: enable the mode; grant the admin account the flag;
     confirm TOTP.
  2. Upload a short clean synthetic text document with a licence: expect `approved`,
     `approval.method = "direct"`, then `indexed`; check a claim citing it.
  3. Upload the same content again: expect `duplicate`, no index job.
  4. Upload a document with an injection-like sentence, a missing licence and an OCR
     transcription: each stays in the queue with the reason.
  5. Upload a low-grade and an unsupported-language document: direct with the warnings.
  6. Upload a PDF with a figure: direct; a claim relying on the figure shows
     `figure_unchecked`.
  7. Upload through an API key of the enabled account: direct; a second account without the
     flag or without TOTP: queue.
  8. Enable four-eyes: the mode reports suspended and the upload queues; turn it off again.
  9. Turn the mode off or revoke the flag: new uploads queue; already approved/indexing
     documents keep their jobs.
  10. Check the audit log for `direct_index_changed`, `user_updated` with
      `direct_index_allowed`, and `document_approved` with `approval_method = "direct"`;
      withdraw the test document; re-check.
- Full Playwright suite against the live stack.
- `make clean-start-test` on empty volumes: the setup wizard still completes with the
  direct mode off, and `GET /v1/config/direct-index` reports `enabled = false`,
  `updated_at = null`.
- Record the run in `DECISIONS.md` D155 (“Verified”).
- **[human]** review the setup/settings/users/submit copy (German labels, warnings,
  screenshots), the API-key behavior and the warning allowlist on the instance.

## 5. Files expected to change

| Area | Files |
| --- | --- |
| Backend | `backend/app/db/models.py`, `backend/app/contracts/api.py`, `backend/app/services/direct_index.py` (new), `backend/app/services/setup.py`, `backend/app/services/four_eyes.py`, `backend/app/services/documents.py`, `backend/app/services/batches.py`, `backend/app/services/federation/export.py`, `backend/app/api/v1/config.py`, `backend/app/api/v1/documents.py`, `backend/app/api/v1/users.py`, `backend/app/api/web/setup.py`, `backend/app/api/web/auth.py`, `backend/app/api/v1/instance.py`, `backend/app/cli.py`, one Alembic revision |
| Tests | `backend/tests/unit/test_direct_index.py` (new), `test_api.py`, `test_config.py`, `test_users.py`, `test_setup.py`, `test_worker.py`, `test_federation_export.py`, `test_federation_harness.py`; `web/tests/e2e/admin.spec.ts`, `setup.spec.ts`, `batch.spec.ts`, `editorial.spec.ts` |
| Contract | `docs/openapi.json`, `web/src/lib/openapi.d.ts` (generated) |
| Web | `web/src/lib/api.ts`, `web/src/lib/i18n.ts`, `web/src/routes/setup/+page.svelte`, `web/src/routes/admin/settings/+page.svelte`, `web/src/routes/admin/users/+page.svelte`, `web/src/routes/submit/+page.svelte`, `web/src/routes/editorial/+page.svelte` |
| Docs | `AGENTS.md`, `PURPOSE.md`, `PROTOCOL.md`, `DECISIONS.md` (D155), `docs/OPERATING.md`, `CHANGELOG.md`, `handbook/content/…`, screenshots |

No new runtime dependency, no pinned image bump, no LightRAG change, no persona or
methodology change, no semantic-cache change.

## 6. Risks, limits and blind spots

1. **The submitter cannot withdraw or replace a direct-indexed document.** Only
   `documents:review` can. This is a real operational gap for a trusted user who uploads a
   wrong file. This plan keeps withdrawal editorial; a self-withdraw policy (own document,
   audit, re-check trigger) is a separate decision.
2. **A leaked API key of an enabled account can direct-index.** TOTP is account-level, not
   per request. A per-key opt-in (option C) is the hardening path; this plan deliberately
   chooses account-level for v1.
3. **No content moderation or legal validation.** Direct indexing bypasses the editorial
   human. The moderation pipeline is for check inputs, not documents. The admin’s trust and
   the licence confirmation are the control; a document-content moderation would be a new
   model call and a separate policy.
4. **Mode, four-eyes and flag changes do not stop already approved or queued work.** They
   affect new submissions only. If the operator needs an immediate kill switch for queued
   direct-index jobs, that is a separate action (cancel jobs and/or withdraw).
5. **Direct documents can settle a verdict and create contradictions immediately.** The
   editorial contradiction list will show them, but there is no notification. The plan adds
   a `direct` badge and audit trail; notifications are out of scope.
6. **Federation exports a direct approval as `editor`.** A peer cannot distinguish it. A
   future protocol version can add `direct`; this plan keeps compatibility.
7. **The exact hash check does not catch near-duplicates.** The title/date/publisher
   heuristic in PROTOCOL §8.9 is not implemented; this plan does not add it. The check is
   also a read-before-write: two concurrent uploads of the same content can both pass. The
   existing path has the same race, and a unique constraint would conflict with `force`;
   this change does not alter it.
8. **One licence confirmation covers a whole batch.** A batch can mix files with different
   licence situations; a missing licence in a file still blocks only that file, but the
   confirmation itself is batch-wide. This matches the existing batch approval.
9. **Direct uploads can trigger re-checks and spend.** Indexing completion enqueues
   re-checks for affected claims under the existing daily budget. A bulk direct upload can
   therefore cost more than the batch estimate suggests; the instance budget and the
   re-check budget still apply.
10. **The admin must enable their own account.** No account is enabled by default. The
    settings page should say “No account is enabled yet” with a link to Users, so this is a
    visible step, not a silent no-op.
11. **A user flag without `documents:submit` is inert.** The admin UI warns; the server
    checks the route permission as today.
12. **TOTP reset stops direct indexing.** Existing approved documents stay; new API and
    browser uploads queue until the account enrols again. This should be in the handbook.

## 7. Out of scope

- Self-withdrawal or self-replacement by the submitter.
- A per-key `direct_index` opt-in.
- The near-duplicate title/date/publisher heuristic.
- A new federation `approval.method = "direct"` wire value.
- Editor notifications for direct approvals.
- Document-content moderation or licence validation.
- A kill switch that cancels already queued direct-index jobs.
- Per-file licence confirmation in a batch.

## 8. Confirmed decisions

- Hard invariant 5 is changed to allow an explicit admin policy plus a per-account
  enablement, audited, with no default approval (2026-12-12).
- The admin does **not** get the right automatically; a per-account flag is used, not a
  permission in the admin template.
- TOTP is required; API uploads use the account-level check (option A).
- Warning allowlist: `low_source_grade`, `unsupported_language`; every other warning
  blocks.
- Figures are allowed.
- Batch is supported.
- Federation exports a local direct approval as `editor` for now.
- The exact content-hash duplicate check is the duplicate policy; `force` never
  direct-indexes; no near-duplicate heuristic in this change.
- Operator permissions control the mode and the account flag; no hard role check.

## 9. Decision recorded before Phase 1

**May a submitter withdraw or replace their own directly indexed document?** No in this
version, as confirmed in D155: withdrawal and reparse stay `documents:review` actions, so a
trusted submitter who uploads a wrong file must ask an editor. This remains the most visible
operational gap of the feature. If it is revisited, a `POST /v1/documents/{id}/withdraw`
variant would accept the original submitter only for a document with
`approval.method = "direct"`, record the actor, run the normal withdrawal tombstone/re-check
path and audit the change. It must not let a submitter withdraw an editor-approved document
or another user's document.
