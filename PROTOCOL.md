# PROTOCOL — Data Contracts & External Interfaces

**Status:** normative. `PURPOSE.md` explains *why*, `IMPLEMENT.md` explains *how and
when*, this file defines *what goes over the wire*. Where they disagree about a data shape,
an endpoint or an error, this file wins; fix the other documents in the same change.

Protocol identifier: **`fcp/1`** (Fact Spreader Protocol, version 1). This revision
defines the **v1 subset**: checks, research, the claim archive, the document pipeline,
usage and the internal LLM gateway. Federation, peer evidence and document sync are v2 and
have no v1 endpoints; the data model is prepared for them (PURPOSE §3.16, §9).

---

## 1. Conventions

| Topic | Rule |
| --- | --- |
| Base path | Public product API: `/v1`. Internal LLM gateway: `/internal/llm/v1` (never exposed by the proxy). Web session/admin API: `/api` (not part of `fcp/1`). |
| Compatibility | Additive changes are allowed inside `fcp/1`. Clients **must ignore unknown fields**. Servers send `FCP-Version: 1` on every `/v1` response. |
| Encoding | JSON, UTF-8, `snake_case`. Timestamps RFC 3339 in UTC with `Z`. |
| IDs | Prefixed ULIDs: `inst_`, `usr_`, `doc_`, `ver_`, `fig_`, `psg_`, `fc_`, `job_`, `bch_`, `key_`, `dev_`, `mdl_`, `prv_`, `per_`, `pub_`, `gap_`, `ctr_`, `evt_`, `sty_`. A job, result, document, version and passage id are opaque strings to clients. |
| Local labels | Inside one result: statements are `S1`, `S2`, …; evidence citations are `E1`, `E2`, … They are stable within that result/version only. |
| Spans | Character offsets are **Unicode code points** into the normalized input text (`input.text`), half-open `[start, end)`. The authoritative text is repeated in `span.text`; clients should locate it rather than trust arithmetic across encodings. For derived text (OCR, a fetched page, a file) `span.source` says where it came from. |
| Hashes | `sha256:<hex>` over normalized UTF-8 text (NFC, `\n` line endings, trimmed) unless stated otherwise. |
| Auth | `Authorization: Bearer fc_live_…` (API key), `Bearer fc_dev_…` (device token), or the web session cookie on `/v1` with CSRF protection on state-changing requests. Credentials in query strings are rejected with `400`. |
| Errors | RFC 9457 `application/problem+json` (`type`, `title`, `status`, `detail`, optional `instance`, `code`, `errors`). **Exception:** the OpenAI-compatible endpoints (§6) use the OpenAI error shape. |
| Rate limits | `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset` on authenticated responses. `429` + `Retry-After` on exceed. |
| Pagination | Cursor-based: `?cursor=<opaque>&limit=<n>` → `{"data": [...], "next_cursor": "…" \| null}`. Default limit 20, max 100 unless a section says otherwise. |
| Conditional requests | `ETag` on stable resources; `If-None-Match` → `304` (no body). A `304` counts toward request rate, not volume. |
| Idempotency | `Idempotency-Key` on every state-changing `POST`. The pair (principal, key) is stored 24 h; the same body replays the original response, a different body yields `422 idempotency_key_reused`. Keys are opaque, ≤ 128 characters. |
| OpenAPI | The FastAPI application exports `/openapi.json`. Clients are generated from it. The public `/v1` surface is the Schemathesis target; `/api` and `/internal` are excluded. |
| CORS | Same-origin for `/api`; `/v1` additionally allows the origins of the shipped extension (`chrome-extension://…`, `moz-extension://…`) from an operator-configured allowlist. No wildcard with credentials. |
| TLS | Mandatory for every non-loopback deployment and for every external provider/peer. |

### 1.1 Authentication and permissions

Permissions are the unit; roles are templates (PURPOSE §3.5). An API key or device token
carries a subset of its owner's permissions and never more.

| Permission | Default roles | Used for |
| --- | --- | --- |
| `chat:use` | all signed-in users | chat and check UI |
| `claims:submit` | all users (default on) | `POST /v1/factcheck` |
| `claims:recheck` | editor | re-check a claim, gap-driven re-checks |
| `search:use` | all users | research mode |
| `documents:submit` | reporter, editor | document upload/URL/batch |
| `documents:review` | editor | review queue, approve, reject, withdraw, delete pre-corpus submissions, doc content, corpus gap list |
| `quality:read` | QS, auditor | submitter identities, raw context data, delete archive entries, flagged users |
| `config:manage` | operator | providers, models, data flow, budgets, re-index, settings |
| `methodology:manage` | methodology | checklists, patterns, domains, publishers, personas, language support |
| `users:manage` | operator (separate grant) | users, roles, grants, denials, permission catalog, password resets, TOTP reset |
| `federation:manage` | operator | peer registry, trust cap, approval adoption, manual sync, key verification |
| `usage:read` | operator | all usage summaries |
| `devices:manage` | own devices; operator all | device tokens and API keys |

- Every signed-in user can read their own usage, devices and API keys.
- API keys are created in the web UI (`/api`), shown once, stored as a SHA-256 hash, have
  an expiry, optional per-key quotas and a permission subset. Prefix `fc_live_`.
- Device tokens are created for the extension, default to `claims:submit`, are shown once,
  stored hashed, and are revocable. Prefix `fc_dev_`.
- Token credentials (`fc_live_…` API keys and `fc_dev_…` device tokens) are accepted either
  as `Authorization: Bearer <token>` or as `X-API-Key: <token>` (the LightRAG client header
  convention). Both headers go through the exact same token lookup, permission check and
  revocation rules; `Authorization: Bearer` wins if both are present. Session-cookie auth
  is unchanged and still requires `X-CSRF-Token` on state-changing requests.
- The first account has every permission and TOTP is required for it.
- Changing the second factor requires a browser session and password re-authentication; a
  new secret is staged and only replaces the active one after the user confirms it. A TOTP
  login code is single-use. `POST /v1/users/{user_id}/totp/reset` and
  `POST /v1/users/{user_id}/password` (`users:manage`) need a browser session in addition
  to the permission: a bearer key cannot clear a factor or reset a credential. Both check
  that the target holds no permission the caller lacks.
- Password login is local only; there is no SSO in v1.
- Direct indexing is an instance policy plus a per-account enablement, **not** a
  permission: `GET`/`PUT /v1/config/direct-index` (`config:manage`) read and set the
  mode, and `PATCH /v1/users/{user_id}` with `direct_index_allowed`
  (`users:manage` plus `config:manage`) enables one account. No role template contains
  it, and the first administrator does not have it by default. The account must have TOTP;
  the mode is suspended while four-eyes is on and is off by default. `GET /v1/instance`
  reports the effective mode in `features.direct_index`; `GET /api/auth/session` reports
  the account's `direct_index_allowed`. See §8.5.

`GET /v1/permissions` (`users:manage`) returns the permission catalog the admin console
edits from, in the order of the table above:

```json
{"data": [{"name": "chat:use", "roles": ["admin", "editor", "researcher", "user"], "totp_required": false}]}
```

`roles` names the templates that grant the permission, in the order `admin, editor,
researcher, user`. `totp_required` is true for a permission the server withholds until the
account has an active second factor. The console derives the role list, the tri-state
editor and the effective preview from this response; no role template is duplicated in the
client.

An effective permission is recomputed on every request. A role template grants it, an
explicit grant in `permissions` keeps it on after the role is removed, and an explicit
entry in `denied_permissions` wins over both. A permission may not appear in both lists
(`422 conflicting_permission`); a role plus a denial is allowed and is the way to remove
one right from a template. A denial also applies to existing sessions, API keys and device
tokens on their next request. A new grant widens a session at once, but never an API key or
device token that did not already carry the permission: their stored subset is fixed at
creation.

### 1.2 Public, authenticated and internal surfaces

| Surface | Paths | Auth | Permission |
| --- | --- | --- | --- |
| Instance info | `GET /v1/instance` | none | — |
| Models | `GET /v1/models` | bearer/session | `claims:submit` or `search:use` |
| Check | `POST /v1/factcheck`, `GET /v1/factcheck/{job_id}`, `GET /v1/factcheck/{job_id}/events` | bearer/session | `claims:submit` |
| OpenAI-compatible | `GET /v1/models`, `POST /v1/chat/completions` | bearer | `claims:submit` / `search:use` |
| Research | `POST /v1/search` | bearer/session | `search:use` |
| Raw retrieval | `POST /v1/retrieval` | bearer/session | `search:use` |
| LightRAG-compatible retrieval | `POST /query` (also `/v1/query`) | bearer, `X-API-Key` or session | `search:use` |
| Archive | `GET /v1/claims…`, `POST /v1/claims/{id}/feedback` | bearer/session | authenticated |
| Archive re-check/delete | `POST /v1/claims/{id}/recheck`, `DELETE /v1/claims/{id}` | bearer/session | `claims:recheck` / `quality:read` |
| Documents | `/v1/documents…`, `/v1/documents/batches…` | bearer/session | `documents:submit` / `documents:review` by action |
| Review queue | `GET /v1/review/queue` | bearer/session | `documents:review` |
| Bulk document actions | `POST /v1/documents/quality`, `POST /v1/documents/delete`, `/v1/documents/bulk/previews`, `/v1/documents/bulk/actions…` | bearer/session | `documents:review` |
| Delete document | `DELETE /v1/documents/{id}` | bearer/session | `documents:review` |
| Indexing status | `GET /v1/review/indexing` | bearer/session | `documents:review` |
| Restart indexing | `POST /v1/documents/{id}/restart-index` | bearer/session | `documents:review` |
| Editor lists | `GET /v1/editor/contradictions`, `GET /v1/editor/gaps` | bearer/session | `documents:review` (methodology also for contradictions) |
| Usage | `/v1/usage…` | bearer/session | own / `usage:read` |
| Permission catalog | `GET /v1/permissions` | bearer/session | `users:manage` |
| Operator configuration | `/v1/config…`, including `GET`/`PUT /v1/config/gate` (§2.5) | bearer/session | `config:manage` |
| Devices | `/v1/devices…` | session preferred, bearer allowed | own |
| Federation export | `/v1/federation…` | Ed25519 request signature | peer with `serve` enabled (§17) |
| Internal gateway | `/internal/llm/v1…` | internal key | service consumer |
| Health | `GET /healthz`, `GET /readyz` | none | — |

Disabled or unknown routes return `404`; no route enumerates permissions it would accept.
There are no feature flags in v1. Access is decided by authentication, permission and
deployment configuration.

---

## 2. Enumerations

### 2.1 Verdicts

| Value | Meaning | Gate |
| --- | --- | --- |
| `true` | Accurate as stated and not materially misleading. | yes |
| `true_but_misleading` | Empirical core accurate, essential context missing; the implied conclusion does not follow. | yes: core ≥ N sources, every `what_is_missing` item ≥ 1 source |
| `partially_false` | Some material parts accurate, others false. | yes, per part |
| `false` | Contradicted by the evidence. | yes |
| `contested` | Approved sources support and refute the same statement over the same time scope. | yes: both sides are shown |
| `insufficient_evidence` | Checkable in principle, but the approved corpus does not settle it. Also the target of every gate downgrade and of an unfinished audit. | — |
| `not_checkable` | Normative, predictive, counterfactual, motivational or otherwise unfalsifiable. Empirical premises inside are still checked separately. | — |

`contested` is the seventh value. It is not a synonym for `insufficient_evidence`: it means
the corpus contains both positions, and both are cited.

### 2.2 Overall verdict (deterministic code, never a model)

Given the statement verdicts of one result:

1. Ignore `not_checkable` statements and statements with `checkworthy = false`.
2. If nothing remains: `not_checkable`.
3. If any remaining statement is `contested`: `contested`.
4. If all remaining statements are `insufficient_evidence`: `insufficient_evidence`.
5. If any is `false` and none is accurate (`true`, `true_but_misleading`,
   `partially_false`): `false`.
6. If any is `false` or `partially_false` and at least one is accurate: `partially_false`.
7. Otherwise, if any is `true_but_misleading`: `true_but_misleading`.
8. Otherwise: `true`.

`insufficient_evidence` statements next to decided ones do not block the overall verdict;
they are listed in the report as unverified. A result with `preliminary = true` follows the
same rule; the full run may replace it.

### 2.3 Evidence tier (retrieval channel)

| Tier | Channel | In v1 |
| --- | --- | --- |
| 1 | Local corpus: own approved documents (and, in v2, synced approved documents) | yes, the only verdict-bearing tier |
| 2 | Live federated evidence | no; reserved for a later version |
| 3 | Validated web search | no; out of v1 |
| 4 | LLM parametric knowledge | never verdict-bearing; `unverified_leads` stays empty in v1 |

### 2.4 Source quality (property of the publisher, independent of the tier)

| Grade | Typical sources |
| --- | --- |
| `A` | Official statistics, peer-reviewed research, systematic reviews, meta-analyses |
| `B` | Established research institutes, intergovernmental organisations, NGOs with transparent methodology |
| `C` | Quality journalism, grey literature |
| `D` | Advocacy material, unknown or unassessed sources |

Effective grade resolution, in order: per-document override → local list → shipped list
(`methodology/publishers.json`) → `D`. `disputed: true` caps an entry at `C`. The result
stores the basis that applied at retrieval time, so later list changes never silently
alter a stored verdict. The default gate minimum is `B`; the instance value is set through
`PUT /v1/config/gate` (§2.5, "Gate minimum setting") and never changes a stored grade.

### 2.5 Gate, contradiction and recency rules (normative)

The gate is pure code. These steps are applied per statement after the structured
verification/audit call, never delegated to a model:

1. **Candidate set.** Tier-1 evidence links for the statement with stance `supports`,
   `refutes` or `context`.
2. **Qualifying set.** Candidates with `provenance.source_quality >= gate.min_quality` and
   pairwise independence (§3.3). The default is `gate.required = 1` because an approved
   document counts as true; deployments may raise it. If there are fewer qualifying
   sources than `gate.required`, every truth-bearing proposed verdict
   (`true`, `true_but_misleading`, `partially_false`, `false`, `contested`) becomes
   `insufficient_evidence`, `gate.downgraded = true`, `gate.reason =
   no_qualifying_source` (or `source_below_min_quality` when candidates existed but none
   qualified).
3. **`true`.** It is only allowed when the audit found no material unaddressed confounder
   and the audit is complete. Otherwise the statement becomes `insufficient_evidence` with
   `gate.reason = audit_incomplete` and warning `audit_incomplete`. A clean `true` is never
   a fast-path default.
4. **`true_but_misleading`.** The core needs a qualifying source. Every item in
   `what_is_missing` must additionally have at least one qualifying, independent evidence
   link and must not cite an evidence ID outside the result. A missing item without such a
   source is moved out of `what_is_missing`; if the claimed misleadingness cannot be
   supported, the statement becomes `insufficient_evidence` with
   `gate.reason = missing_context_unsupported`.
5. **`partially_false`.** The accurate part and the false part are gated separately; if
   either lacks a qualifying source, the statement becomes `insufficient_evidence` with
   the reason for the failing part. One source may supply both sides: verification emits
   one `supports` and one `refutes` link for the same evidence id when one passage
   supports one material part of the statement and refutes another. Such a same-source
   pair satisfies this rule and is not a contradiction under rule 7.
6. **`false`.** Needs a qualifying source with stance `refutes`.
7. **Contradiction.** If the qualifying set contains at least one `supports` and at least
   one `refutes` link:
   - overlapping or unknown time scopes → `contested`, both sides listed in
     `contradictions`;
   - disjoint time scopes → this is a development, not a contradiction. The decisive side
     is the one whose scope matches the statement's `time_scope`; with no statement scope,
     the newest source is decisive and the older side is presented as historical context.
     No `contradictions` record is created.
   `contested` requires qualifying evidence on both sides. If one side is not qualifying,
   it cannot create a contradiction; the qualifying side decides. Support and refutation
   from the same source (same `independence_key`) are mixed evidence, not a contradiction
   between documents; only different independent sources create `contested`.
   The rule applies whatever verdict the model proposed, including
   `insufficient_evidence`: a proposal that links qualifying `supports` and `refutes`
   sources over overlapping or unknown time scopes becomes `contested`. Only
   `not_checkable` proposals are exempt.
8. **Recency.** For a statement whose `scope.temporal_mode` is `current` and whose time
   scope is present-time or unspecified, if all decisive sources are older than the
   topic's `staleness_days`, the verdict is capped at `insufficient_evidence` with
   `gate.reason = stale_evidence`; older figures remain in `what_is_true` as "true for
   <year>" context. A past-scoped statement is not capped; neither is a statement scoped
   `past` or `timeless`. An explicit time scope that reaches today or the future overrides
   a contradictory `past`/`timeless` label, so the recency rule then applies. An omitted
   `temporal_mode` defaults to `current`.
9. **Bypass.** `not_checkable` and `insufficient_evidence` statements do not require a
   qualifying source; an `insufficient_evidence` proposal still passes the contradiction
   rule (7). `insufficient_evidence` is also the target of every downgrade.

Every downgrade records the original proposed verdict in the internal audit log; the
public result shows only the final verdict, the gate block and the warning. The public
`gate.independent_sources` counts the distinct qualifying independence keys actually used.

**Gate minimum setting.** `gate.min_quality` is the instance's configured gate minimum at
the time the statement was gated. It is read once per check job, so every statement of one
result uses the same value. Both endpoints require `config:manage`:

```
GET /v1/config/gate
200 {"min_quality": "B", "default_min_quality": "B", "updated_at": null, "updated_by": null}

PUT /v1/config/gate
{"min_quality": "D", "note": "private instance; every approved document is trusted alike"}
200 {"min_quality": "D", "default_min_quality": "B", "updated_at": "2026-12-12T09:00:00Z", "updated_by": "usr_…"}
```

- `min_quality` is `A`, `B`, `C` or `D`; anything else is `422 validation_error`. `note`
  is optional, at most 500 characters, and is stored in the audit row only.
- A fresh instance and an instance that never saved the setting use `B`; `updated_at` and
  `updated_by` are then `null`. `updated_by` is the id of the user who saved the value.
- The first-run setup sets the same value: `POST /api/setup/organization` accepts an
  optional `gate_min_quality` (`A`–`D`). Omitted, the instance keeps `B` and nothing is
  written. Given, it is stored exactly like a `PUT` here, with the same audit row
  (`note = "first-run setup"`, actor the setup administrator); revisiting the step with an
  unchanged value writes no further row. The wizard UI offers `B` (preselected) and `D`.
  `python -m app.cli bootstrap --gate-min-quality <grade>` sets it on the CI path, with the
  audit row attributed to the system; without the flag the instance keeps `B`.
- A `PUT` with the current value changes nothing and writes no audit row. Any other `PUT`
  writes one `gate_min_quality_changed` audit row with `min_quality`,
  `previous_min_quality` and the note.
- The setting changes no stored grade, no document and no stored result. It enqueues no
  re-index and no re-check. New checks (including the full check behind a fast-mode
  request), manual re-checks (§7.4) and the re-checks triggered by approval or withdrawal
  (§8.5) use the value current when their job starts.
- The value is part of `pipeline.config_hash` (§3.5). A semantic-cache entry is reused
  only by a check under the same gate minimum, so a preliminary cache hit never carries a
  verdict gated under another value.
- It does not lower the adoption floor of federation (§17.6): `auto` never applies below
  grade `B` or the gate minimum, whichever is stricter.


**Interpretation policy.** A document has a `document_role` (§3.10): `evidence` (default) or
`interpretation`. The instance-wide interpretation policy decides whether interpretation
documents count toward a verdict. It is read once per check job and recorded as
`pipeline.interpretation_policy` and in each `gate.interpretation_policy`; the switch
changes no stored evidence, grade or result.

- `context_only` (default). Interpretation evidence links are context only: they never
  enter the qualifying set, never count for `gate.independent_sources`, never satisfy a
  `what_is_missing` requirement and cannot create `contested`. They stay in
  `evidence_links` and in the result's evidence list. If a statement has interpretation
  links but no qualifying evidence, a truth-bearing proposal is downgraded to
  `insufficient_evidence` with `gate.reason = interpretation_context_only`. The result
  carries warning `interpretation_context_only` when such a link was proposed.
- `evidence`. Interpretation evidence links qualify without the `gate.min_quality`
  source-grade floor; ordinary `evidence` documents still need the normal grade.
  Interpretations count for the independent-source count, contradiction detection and
  missing-context requirements exactly as other qualifying links.
- The policy is instance-wide. Both endpoints require `config:manage`:

```
GET /v1/config/interpretations
200 {"policy": "context_only", "default_policy": "context_only", "updated_at": null, "updated_by": null}

PUT /v1/config/interpretations
{"policy": "evidence", "note": "admit my own readings as sources"}
200 {"policy": "evidence", "default_policy": "context_only", "updated_at": "…", "updated_by": "usr_…"}
```

  A same-value write is a no-op and writes no audit row. A change writes one
  `interpretation_policy_changed` audit row with `policy`, `previous_policy` and
  `note`. It enqueues no re-index or re-check; new checks use the value current at job
  start. The policy is in `pipeline.config_hash`, and semantic-cache lookups are scoped
  by it, so a preliminary result produced under another policy is never reused.
- Retrieval does not filter by document role: every instance retrieves the approved
  documents it holds. The two-instance deployment is the supported way to keep a
  fact-only corpus without request flags.

### 2.6 Stance and statement classification

| Field | Values |
| --- | --- |
| `stance` | `supports`, `refutes`, `context`, `mixed` |
| `kind` | `fact`, `opinion`, `rhetoric`, `implied_conclusion`, `normative` |
| `checkworthy` | boolean; `false` statements carry no verdict |
| `turn_type` | `new_claim`, `repeated_claim`, `follow_up_claim`, `evidence_challenge`, `clarification_answer`, `question`, `meta`, `off_topic`, `abusive` |
| `status` | `complete`, `needs_clarification`, `refused`, `error` |
| `job state` | `queued`, `running`, `done`, `failed`, `cancelled` |
| `output_format` | `substance`, `persona`, `compact` |
| `document state` | `received`, `parsing`, `parsed`, `warning`, `ready`, `approved`, `indexing`, `indexed`, `rejected`, `withdrawn`, `failed`, `duplicate` |
| `document_role` | `evidence`, `interpretation` |
| `interpretation_policy` | `context_only`, `evidence` |
| `batch state` | `uploading`, `estimating`, `processing`, `review`, `approving`, `done`, `partial`, `failed` |
| `moderation.action` | `allow`, `flag_only`, `route_abusive`, `block` |
| `gap state` | `open`, `linked`, `dismissed` |
| `contradiction state` | `open`, `acknowledged`, `resolved` |

---

## 3. Core data contracts

All objects below are JSON. Optional omitted fields are `null` unless stated.

### 3.1 `Instance`

```json
{
  "instance_id": "inst_01J8…",
  "name": "Example Research Archive",
  "organization": "Example e.V.",
  "contact": "mailto:ops@example.org",
  "protocol_version": "fcp/1",
  "software_version": "0.1.0",
  "setup_complete": true,
  "capabilities": ["check", "research", "documents.submit", "claims.archive", "openai.chat"],
  "corpus_version": "sha256:…",
  "document_count": 42,
  "supported_response_languages": ["en", "de", "fr", "es"],
  "supported_corpus_languages": ["en", "de", "fr", "es"],
  "languages": ["en", "de", "fr", "es"],
  "features": {"fast_mode": true, "research_summary": true, "vision": true}
}
```

`instance_id` is created once at first start and never changes. Fields other than
`instance_id`, `protocol_version` and `setup_complete` may be hidden by configuration.
`capabilities` describes what this build implements, not what the caller may use.

### 3.2 `Provenance`

```json
{
  "document_id": "doc_01J9…",
  "document_version": 3,
  "document_role": "evidence",
  "title": "Police Crime Statistics 2023 — Annual Report",
  "publisher": "Federal Criminal Police Office (BKA)",
  "authors": [],
  "publication_date": "2024-04-09",
  "url": "https://…",
  "doi": null,
  "locator": "p. 12, table 3",
  "dataset_id": "bka-pks-2023",
  "source_quality": "A",
  "source_quality_basis": {
    "source": "shipped_list",
    "list_version": "2026.02.1",
    "entry": "bka",
    "declared_grade": null,
    "trust_cap": null
  },
  "domain_tags": ["politics", "racism"],
  "language": "de",
  "license": "CC-BY-4.0",
  "redistribution": "full_text",
  "curator_organization": "Example Research Network",
  "origin_instance_id": "inst_01J8…",
  "origin_document_id": "doc_01J9…",
  "via_instance_id": null,
  "approved_at": "2025-01-09T17:00:00Z",
  "indexed_at": "2025-01-09T17:04:12Z",
  "validation": null,
  "figure": null,
  "withdrawn": false
}
```

- `withdrawn` is `true` when a loaded report's evidence document is currently
  `withdrawn` or has been permanently purged (§8.5, §8.9); it defaults to `false` for
  new results. Stored verdicts, passages and citations are never rewritten.
- `source_quality_basis.source`: `document_override`, `local_list`, `shipped_list`,
  `default_unknown`, `peer_declared` (v2).
- `document_role`: `evidence` (the default for every document created before the field
  existed and for an omitted request field) or `interpretation`. It is copied into the
  evidence provenance, so every gate decision knows the role of the document it counted.
- `redistribution`: `full_text`, `excerpts_only`, `metadata_only`.
- `approved_at` is public provenance. The approving person is **not** here; it is returned
  only to callers with `quality:read` as `ApprovalRecord`.
- `validation` is reserved for tier-3 web evidence (v2); `null` in v1.
- `figure` is non-null when the passage is a `figure_description`:

```json
{
  "figure_id": "fig_01J9…",
  "page": 12,
  "number": "3",
  "image_url": "/v1/documents/doc_01J9…/figures/fig_01J9…/image",
  "description_model_id": "mdl_…",
  "editor_checked": false
}
```

A `figure_description` is always part of its document, never an independent source. Any
result relying on an unchecked description carries `relies_on_figure_description`.

### 3.3 `Evidence`

```json
{
  "id": "E2",
  "evidence_id": "psg_01J9…",
  "passage": "After controlling for age, sex and socioeconomic status, …",
  "passage_language": "de",
  "passage_translation": {
    "language": "en",
    "text": "…",
    "machine": true,
    "model_id": "mdl_…",
    "created_at": "2025-01-10T09:12:02Z"
  },
  "passage_hash": "sha256:…",
  "evidence_tier": 1,
  "relevance": 0.87,
  "independence_key": "doi:10.1234/abcd",
  "provenance": {"…": "see 3.2"},
  "warnings": []
}
```

- `passage` is always the original and authoritative; `passage_hash`, citations and any
  content match refer to it. A translation is display and judge context only. Evidence in
  an unsupported language carries the warning `unsupported_evidence_language`.
- `evidence_tier` is `1` in v1. `relevance` is 0–1 and is advisory: the passage's cosine
  similarity to the statement from the relevance cut (§5.4). The gate does not read it.
- `independence_key` is derived in order: DOI → canonical URL →
  `publisher|title|publication_date`. Two items are independent iff their
  `independence_key` differs **and** they do not share a non-null `dataset_id`. The
  transport path never makes copies independent.
- Evidence objects are report-global. Per-statement stance lives in the statement's
  `evidence_links`, not here.

### 3.4 `Statement`

```json
{
  "id": "S1",
  "text": "Immigrants commit more crimes.",
  "span": {"start": 0, "end": 33, "text": "Immigrants commit more crimes.", "source": "input"},
  "kind": "fact",
  "layer": "fact",
  "narrative": null,
  "checkworthy": true,
  "relevance": 0.95,
  "language": "en",
  "scope": {
    "subject": "immigrant population",
    "predicate": "higher crime rate",
    "geography": "Germany",
    "time_scope": null,
    "temporal_mode": "current",
    "population": "residents",
    "quoted_source": null
  },
  "topics": ["crime_statistics"],
  "domain_tags": ["politics", "racism"],
  "verdict": "true_but_misleading",
  "verdict_rationale": "Raw suspect rates are higher [E1], but … [E2][E3].",
  "evidence_links": [
    {"evidence_id": "E1", "stance": "supports", "relevance": 0.9, "addresses_confounders": []},
    {"evidence_id": "E2", "stance": "context", "relevance": 0.88, "addresses_confounders": ["age", "sex", "ses"]}
  ],
  "what_is_true": [{"text": "…", "evidence": ["E1"]}],
  "what_is_missing": [{"text": "…", "confounder": "age", "evidence": ["E2", "E4"]}],
  "what_is_unverifiable": [{"text": "…", "reason": "no_disaggregated_data"}],
  "gate": {
    "required": 1,
    "independent_sources": 3,
    "min_quality": "B",
    "interpretation_policy": "context_only",
    "downgraded": false,
    "reason": null
  },
  "relies_on_figure_description": false,
  "warnings": [],
  "clarification_question": null
}
```

- `kind` and `checkworthy` are set by extraction. A non-checkworthy statement has
  `verdict = null`, empty sections, and a `warnings` entry explaining why it was skipped
  (e.g. `not_checkworthy`).
- `layer`: `fact` (default) or `narrative`. Narrative-layer statements are never
  checkworthy (`checkworthy = false`, `verdict = null`, `verdict_rationale = null`) and
  never enter retrieval or verification. They carry a `narrative` analysis object with
  `pattern` (a `patterns.json` key or null), `framing_summary` (always present), and
  `missing_context` / `evidence` lists. When `layer = fact`, `narrative` is null.
  `domain_tags` stays a free-form document/statement tag list; it is not a narrative
  marker.
- `scope.time_scope` is either `null` or
  `{"from": "2015-01-01" | null, "to": "2023-12-31" | null, "raw": "since 2015"}`.
  `raw` preserves the claim's wording.
- `scope.temporal_mode` is `current` (default), `past` or `timeless`. `current` describes a
  present state, value, trend or comparison whose truth could change with new data; the
  recency rule (8) applies. `past` describes a statement explicitly about an earlier
  period or event; `timeless` describes established, time-invariant knowledge (natural
  laws, settled scientific consensus, definitions, general historical background).
  Neither `past` nor `timeless` is capped for age, though all other gate rules still
  apply. An explicit `time_scope.end` at or after today overrides a `past`/`timeless`
  label for the recency check.
- `what_is_missing[].confounder` is a checklist confounder id when applicable.
- `what_is_unverifiable[].reason`: `no_disaggregated_data`, `stale_evidence`,
  `quote_context_unavailable`, `unsupported_language`, `figure_unchecked`,
  `audit_incomplete`, `translation_unavailable`, `other`.
- `gate.reason`: `null`, `no_qualifying_source`, `source_below_min_quality`,
  `missing_context_unsupported`, `audit_incomplete`, `stale_evidence`,
  `quote_context_unavailable`, `interpretation_context_only`.
- `evidence_links` may contain two entries with the same `evidence_id` when their stances
  differ (one `supports`, one `refutes`) for a `partially_false` statement; links are
  unique per `(evidence_id, stance)`.
- For `contested`, the statement also appears in the result's `contradictions` list.

### 3.5 `FactCheckResult` (the substance)

```json
{
  "id": "fc_01J9…",
  "job_id": "job_01J9…",
  "version": 1,
  "previous_version_id": null,
  "status": "complete",
  "preliminary": false,
  "turn_type": "new_claim",
  "input": {
    "type": "text",
    "text": "Immigrants commit more crimes. That's just what the statistics say.",
    "language": "en",
    "url": null,
    "file_name": null,
    "media_type": null,
    "size_bytes": null,
    "sha256": "sha256:…",
    "context": {
      "platform": "x",
      "url": "https://…",
      "author": null,
      "published_at": "2026-11-01T10:00:00Z"
    }
  },
  "detected_language": "en",
  "response_language": "en",
  "include_narratives": false,
  "overall_verdict": "true_but_misleading",
  "overall_explanation": "The core is supported, but the conclusion omits age, sex and reporting effects.",
  "statements": [{"…": "Statement"}],
  "evidence": [{"…": "Evidence"}],
  "contradictions": [
    {
      "id": "ctr_01J9…",
      "statement_id": "S1",
      "supporting_evidence": ["E1"],
      "refuting_evidence": ["E5"],
      "scope_comparison": "same_period",
      "detected_at": "2025-01-10T09:12:03Z"
    }
  ],
  "argument_issues": [
    {
      "pattern": "omitted_confounders",
      "statement_ids": ["S1"],
      "explanation": "The raw association is presented without the variables that explain it.",
      "evidence": ["E2", "E4"]
    }
  ],
  "clarification_questions": [],
  "unverified_leads": [],
  "moderation": {
    "backend": "llm_classifier:mdl_…",
    "flagged": false,
    "categories": [],
    "action": "allow",
    "output_moderation": {"checked": true, "replaced": false, "categories": []}
  },
  "warnings": [
    {"code": "stale_evidence", "statement_id": "S2", "message": "The newest decisive source is from 2019."}
  ],
  "pipeline": {
    "software_version": "0.1.0",
    "pipeline_version": "1",
    "corpus_version": "sha256:…",
    "config_hash": "sha256:…",
    "interpretation_policy": "context_only",
    "publisher_list_version": "2026.02.1+local.0",
    "embedding_model_id": "mdl_…",
    "models": {
      "extract": "mdl_…",
      "verify": "mdl_…",
      "audit": "mdl_…",
      "translate": "mdl_…",
      "vision": "mdl_…",
      "judge": "mdl_…"
    },
    "prompt_versions": {"extract": "1", "verify": "1", "audit": "1", "judge": "1"}
  },
  "created_at": "2025-01-10T09:12:03Z",
  "completed_at": "2025-01-10T09:12:31Z"
}
```

- `status`: `complete`, `needs_clarification`, `refused`, `error`. `preliminary` is
  orthogonal. A `preliminary` result is complete enough to show but not the final version.
- `turn_type` is the caller's classification when supplied; otherwise `new_claim`.
  `question` is normally served by research, but a check may return it when the input
  contains no checkable statement.
- `include_narratives` is true when the result contains narrative-layer statements (the
  request asked for them and extraction produced at least one). A stored result derives it
  from the stored statement layers, so a reloaded report renders the same framing section
  without a migration. When false, narrative-layer statements are omitted from `statements`.
  The overall verdict, gate and contradiction computation always ignore narrative-layer
  statements.
- `overall_verdict` is `null` only when `status` is `needs_clarification`, `refused` or
  `error`. For a completed result it is always one of the seven verdicts, including
  `not_checkable`.
- `overall_explanation` is deterministic, localized prose from templates. It is not the
  persona narrative.
- `input.text` is the normalized text the spans refer to: the submitted text, extracted
  file text, fetched page text, or OCR/vision text for an image. Raw uploads are not
  retained beyond the archive retention rules. the free-form `input.context` (which can
  contain author names inside message text), `input.url` and `input.file_name` are withheld
  from callers without `quality:read`. A blocked input is not published at all: its text
  and context are empty, and research/search never return it.
- `warnings[].code` is one of the machine-readable codes in §3.12.
- A result with `contested`, or with `overall_verdict = insufficient_evidence` and no
  matching document, also creates an editor record (§7).

### 3.6 `CheckResponse`

```json
{
  "result": {"…": "FactCheckResult"},
  "rendering": {"…": "Rendering"} ,
  "compact": {"…": "CompactReport"}
}
```

`rendering` is `null` for `output_format = substance`, for `factcheck:none`, for
`preliminary` results when no narrative was requested, and when rendering failed entirely
(then the deterministic template is still available through the substance). `compact` is
always present for a completed result.

### 3.7 `Rendering`

```json
{
  "persona_id": "analyst",
  "persona_version": 1,
  "model_id": "mdl_…",
  "language": "de",
  "format": "persona",
  "text": "Aussage: … [E1] …",
  "citations_used": ["E1", "E2", "E3"],
  "consistency": {
    "passed": true,
    "attempts": 1,
    "fallback": false,
    "checks": ["citation_ids", "citation_support", "uncited_facts", "verdict_contradiction", "pattern_labels", "translated_quotes", "address_mode"]
  },
  "created_at": "2025-01-10T09:12:34Z"
}
```

On a second failed consistency check the server renders the deterministic template and
sets `consistency.fallback = true` plus the result warning `consistency_fallback`. A
rendered narrative is stored with persona and version for audit; it never mutates the
result.

### 3.8 `CompactReport`

```json
{
  "result_id": "fc_01J9…",
  "version": 1,
  "preliminary": false,
  "verdict": "true_but_misleading",
  "verdict_label": "True, but misleading",
  "bottom_line": "The core is supported; the conclusion omits the context that changes it.",
  "missing_contexts": ["Age structure", "Suspects vs. convictions"],
  "key_evidence": [
    {"citation": "E1", "publisher": "BKA", "publication_date": "2024-04-09", "url": "https://…"}
  ],
  "report_url": "/reports/fc_01J9…",
  "language": "en",
  "warnings": []
}
```

Everything in `CompactReport` is deterministic, localized template output. The extension
shows the badge (`verdict`), `bottom_line`, two or three `missing_contexts` and
`report_url`; it does not receive a persona prompt or a rendered narrative unless it asks
for one.

### 3.9 `Job`

```json
{
  "id": "job_01J9…",
  "kind": "check",
  "state": "running",
  "progress": 0.5,
  "result_id": null,
  "batch_id": null,
  "document_id": null,
  "created_at": "2025-01-10T09:12:00Z",
  "started_at": "2025-01-10T09:12:01Z",
  "finished_at": null,
  "poll_after_ms": 800,
  "events_url": "/v1/factcheck/job_01J9…/events",
  "error": null
}
```

`kind`: `check`, `recheck`, `document_parse`, `document_index`, `batch`, `research_summary`,
`reindex`. `error` is a small object `{code, message, retryable}` for failed jobs. Partial
results are durable; a reconnect can always rebuild the view from the result.

### 3.10 `Document`

```json
{
  "id": "doc_01J9…",
  "version": 3,
  "content_hash": "sha256:…",
  "title": "…",
  "publisher": "…",
  "authors": [],
  "publication_date": "2024-04-09",
  "url": "…",
  "doi": null,
  "dataset_id": null,
  "source_quality": "A",
  "source_quality_basis": {"source": "shipped_list", "list_version": "2026.02.1", "entry": "bka"},
  "document_role": "evidence",
  "domain_tags": ["economics"],
  "language": "de",
  "license": "CC-BY-4.0",
  "redistribution": "full_text",
  "curator_organization": "…",
  "origin_instance_id": "inst_…",
  "origin_document_id": "doc_…",
  "origin_version": null,
  "via_instance_id": null,
  "provenance_chain": [{"instance_id": "inst_…", "approved_at": "…"}],
  "content_type": "text/markdown",
  "size_bytes": 182344,
  "state": "ready",
  "warnings": [{"code": "duplicate_suspected", "message": "A near-duplicate of doc_… exists."}],
  "duplicate_of": null,
  "submitted_by": null,
  "approval": null,
  "figures": [],
  "extraction": {
    "engine": "trafilatura",
    "version": "2.4.0",
    "fallback": false,
    "main_content_flag": true,
    "recovered_blocks": 2,
    "tables": 1,
    "tables_appended": 1,
    "figures": 0,
    "reason": null
  },
  "created_at": "…",
  "updated_at": "…",
  "deleted": false
}
```

- `submitted_by`, `approval.approved_by`, raw context data and `quality:read` fields are
  present only for the submitter or a caller with `documents:review` or `quality:read`.
- `approval` is `{"approved_at": …, "approved_by": "usr_…", "note": null}` when approved.
  `method` is `editor` for a local editorial approval, `direct` for a local direct
  indexing approval, or `peer_adoption` for an import approved by the peer's
  `approval_mode = auto` policy. A `direct` approval records the submitter as
  `approved_by`; the peer's approval time is the top-level `peer_approved_at` because it
  exists before the local approval, and the peer's approver identity is never transferred.
- `peer_summary` is the peer's generated description of an imported document and is
  returned only to callers with `documents:review`. It is a description, never document
  text and never an evidence passage.
- `peer_approved_at` is the peer's approval time and is shown before the local approval, so
  a reviewer sees the origin's decision while `approval` is still `null`. `via_instance_id`
  identifies the delivering peer.
- `origin_version` is the document's version at the origin instance and is `null` for a
  locally submitted document. `via_instance_id` is the peer that delivered an imported
  document and is `null` for a local one. Both are written by the federation import only.
- `figures` entries follow §3.11.
- `extraction` records the parser that produced the current version and is visible to the
  submitter and `documents:review`; it is not public. Bounded fields: `engine`, `version`,
  `fallback`, `main_content_flag`, `recovered_blocks`, `tables`, `tables_appended`,
  `figures` and a short `reason`. The object records provenance, not model prose.
- `state` follows §2.6. `approved`, `indexing` and `indexed` are distinct: editorial
  approval does not mean the document is already retrievable.
- `document_role` is `evidence` (default) or `interpretation`. It is set by the
  submitter (metadata `document_role` at submission, batch metadata or CSV sidecar), is
  confirmed or changed by an editor at approval, and can be changed later with
  `PATCH /v1/documents/{id}/role` (§8.4). The change is audited
  (`document_role_changed`) and, for a document already in the corpus, updates the
  corpus version and records the export change. `source_quality` remains independent:
  the role does not pretend to be a source grade.
- A document that exists only as a submission is visible to its submitter and to
  `documents:review`; it is not in the corpus and cannot be cited.

### 3.11 `Figure`

```json
{
  "id": "fig_01J9…",
  "page": 12,
  "number": "3",
  "caption": "Figure 3: Registered suspects by age group",
  "description": "Bar chart …",
  "description_source": "vision",
  "description_model_id": "mdl_…",
  "editor_checked": false,
  "editor_checked_by": null,
  "created_at": "…",
  "image_url": "/v1/documents/doc_01J9…/figures/fig_01J9…/image"
}
```

`editor_checked = true` only after an editor corrected or confirmed the description; then
the passage is editorially checked and loses the `figure_unchecked` marker.

### 3.12 Warnings

Warnings are `{"code": string, "statement_id"?: string, "message": string}`. Codes in v1:

`stale_evidence`, `audit_incomplete`, `gate_downgraded`, `no_matching_document`,
`quote_context_unavailable`, `quote_translated`, `translation_unavailable`,
`unsupported_language`, `unsupported_evidence_language`, `figure_unchecked`,
`relies_on_figure_description`, `image_authenticity_not_checked`, `consistency_fallback`, `output_moderation_replaced`,
`moderation_flagged`, `injection_suspected`, `provider_fallback`,
`data_flow_restricted`, `budget_low`, `preliminary_result`, `full_result_follows`,
`duplicate_suspected`, `license_missing`, `low_source_grade`, `parse_warning`,
`zip_sanitized`, `summary_consistency_failed`, `partial_batch`, `peer_unavailable` (v2),
`federation_excerpt_fallback` (v2), `federation_version_conflict` (v2),
`federation_no_content` (v2), `federation_content_mismatch` (v2),
`federation_content_too_large` (v2), `federation_auto_refused` (v2),
`summary_unavailable` (v2), `interpretation_context_only`,
`metadata_sidecar_invalid` (the file's metadata sidecar row failed validation and was
not applied; direct indexing is skipped for that file).
Unknown warning codes must be ignored by clients.

### 3.13 `ResearchResponse`

```json
{
  "query": "Donald Trump ministers corruption",
  "detected_language": "en",
  "response_language": "en",
  "documents": [
    {
      "document": {
        "id": "doc_…",
        "title": "…",
        "publisher": "…",
        "publication_date": "…",
        "source_quality": "A",
        "language": "de",
        "url": "…",
        "license": "…",
        "redistribution": "full_text"
      },
      "passages": [
        {
          "evidence_id": "psg_…",
          "passage": "…",
          "passage_translation": null,
          "locator": "p. 3",
          "score": 0.82,
          "figure": null
        }
      ]
    }
  ],
  "claims": [
    {
      "result_id": "fc_…",
      "claim_text": "…",
      "verdict": "true_but_misleading",
      "created_at": "…",
      "excerpt": "…"
    }
  ],
  "summary": {
    "text": "According to … [E1] …",
    "language": "en",
    "citations": [{"sentence": 0, "evidence_ids": ["psg_…"]}],
    "consistency": {"passed": true, "attempts": 1, "fallback": false},
    "model_id": "mdl_…",
    "created_at": "…"
  },
  "warnings": [],
  "took_ms": 1830
}
```

`summary` is `null` unless requested. Each sentence of the summary carries at least one
citation; the citations refer to `psg_` ids in `documents`. A failed consistency check
returns `summary = null` and the warning `summary_consistency_failed`. Research has **no
verdict** and never adopts value-laden query terms as fact.

### 3.14 Archive and editor records

`ArchiveEntry`:

```json
{
  "result_id": "fc_…",
  "version": 1,
  "claim_text": "Immigrants commit more crimes.",
  "language": "en",
  "overall_verdict": "true_but_misleading",
  "topics": ["crime_statistics"],
  "domain_tags": ["politics", "racism"],
  "created_at": "…",
  "preliminary": false,
  "has_contradiction": false,
  "submitted_by": null
}
```

`submitted_by` is present only for the submitter, or for a caller with `quality:read`; the
UI displays "you" or a role, not names, to ordinary users.

`CorpusGap`:

```json
{
  "id": "gap_…",
  "state": "open",
  "query": "2026 revision changed the rules",
  "normalized_topic": "revision of the rules",
  "language": "en",
  "topics": ["…"],
  "frequency": 7,
  "sample_result_ids": ["fc_…"],
  "first_seen": "…",
  "last_seen": "…"
}
```

`Contradiction`:

```json
{
  "id": "ctr_…",
  "state": "open",
  "statement_text": "…",
  "result_ids": ["fc_…"],
  "supporting": [{"evidence_id": "psg_…", "document_id": "doc_…", "locator": "…"}],
  "refuting": [{"evidence_id": "psg_…", "document_id": "doc_…", "locator": "…"}],
  "detected_at": "…",
  "acknowledged_by": null,
  "acknowledged_at": null
}
```

Both lists are visible to `documents:review`; contradictions additionally to
`methodology:manage`.

---

## 4. Check API

### 4.1 `POST /v1/factcheck`

**Request (JSON).**

```json
{
  "input": {
    "type": "text",
    "text": "Average weekly working hours in Germany are particularly low.",
    "language": null
  },
  "context": [
    {"role": "user", "content": "…"},
    {"role": "assistant", "content": "…"}
  ],
  "turn_type": null,
  "mode": "async",
  "fast": false,
  "persona_id": null,
  "render_model_id": null,
  "output_format": "substance",
  "response_language": null,
  "include_passages": true,
  "include_narratives": false,
  "domain_hint": []
}
```

**Input object.**

| `input.type` | Fields | Notes |
| --- | --- | --- |
| `text` | `text`, `language?` | Trimmed; max 20,000 chars (role limit). Empty → `422 empty_input`. |
| `url` | `url`, `language?` | SSRF-guarded fetch; default 10 s, 20 MB; extracted main text becomes `input.text`. |
| `file` | upload part + optional `language` | Multipart only; PDF, DOCX, HTML, Markdown, plain text, images; max 20 MB/file (role limit). |
| `image` | upload part, or JSON `image_url` + `media_type` | Vision path; not an authenticity check. Max 15 MB, 20 megapixels. |

- Multipart form: a `payload` part containing the JSON above plus one or more `file` parts.
  `input.type` is inferred from the uploaded media unless given. A `text` input may not
  carry a file.
- `context` is untrusted data, never instructions. It is used for scope and follow-ups; it
  is included in the stored result only as redacted metadata and text excerpts according
  to retention.
- `turn_type` accepts the values in §2.6. If omitted, the server classifies new/repeated/
  follow-up using the archive; `question` is normally routed to research by the UI.
- `mode`: `async` (default) or `sync`. `sync` is the fast path: it requires
  `fast = true`, text ≤ 5,000 chars or one image, and returns a `preliminary` result; the
  full check is enqueued automatically. A non-fast sync request is `422 sync_requires_fast`.
- `fast`: run the fast path. With `mode = async`, the job returns a preliminary result and
  then a full result version.
- `persona_id`: `null` for substance only. Must be an enabled persona.
- `render_model_id`: rendering model override; must be enabled for API use and allowed for
  this key. It never affects pipeline models.
- `output_format`: `substance` (default), `persona`, `compact`. `persona` requires a
  `persona_id`; `compact` is deterministic and needs no persona.
- `response_language`: one of the supported codes, or `null` for the input language;
  unsupported requested language → `422 unsupported_response_language`. The verification
  rationale and substance points are written in this language; evidence passages stay in
  their original language.
- `include_passages`: when `false`, evidence passages are shortened to 300 chars and
  translations are omitted from the response (the gate still uses full passages).
- `include_narratives`: when true, narrative-layer statements are extracted and
  returned with framing analysis (no verdict, no retrieval). Default false gives a
  pure fact analysis. This is a scope flag, not a style flag; `output_format` stays
  style-only.
- `domain_hint`: advisory domain tags; never a wall.

**Response (sync, `200`).** `CheckResponse` plus headers:

- `ETag: "<result_id>:<version>"`;
- `X-Result-Preliminary: true|false`;
- `X-Full-Result-Job: job_…` when a full follow-up was enqueued;
- `Idempotency-Key` echo.

**Response (async, `202`).**

```json
{
  "job": {"…": "Job"},
  "poll_after_ms": 500
}
```

`Prefer: respond-async` is accepted as an alias for `mode = async`. `Prefer:
respond-sync` with `fast = true` is accepted. `Location` points at
`/v1/factcheck/{job_id}`.

**Limits and validation.** `413 payload_too_large`, `415 unsupported_media_type`,
`422 invalid_input`, `422 sync_requires_fast`, `422 unsupported_response_language`,
`403 permission_denied`, `429 budget_exceeded` / `rate_limit_exceeded`, `503
moderation_unavailable`, `502 provider_unavailable`, `504 job_timeout`. A rejected input
still records a moderation/usage event with the data content omitted.

### 4.2 `GET /v1/factcheck/{job_id}`

```json
{
  "job": {"…": "Job"},
  "result": {"…": "CheckResponse"} 
}
```

`result` is `null` while the job is queued/running, unless partial statements are
available, in which case `result` contains a `preliminary` result with the finished
statements and `status = complete`. A finished full result has `preliminary = false`. The
endpoint supports `ETag` and `If-None-Match`. Polling interval is at least
`poll_after_ms`; clients must honour `Retry-After` after `429`.

### 4.3 `GET /v1/factcheck/{job_id}/events` (SSE)

`Content-Type: text/event-stream`. Events:

| Event | Data | Meaning |
| --- | --- | --- |
| `state` | `Job` | state/progress changed |
| `statement` | `Statement` | one more statement is ready (partial result) |
| `result` | `CheckResponse` | preliminary result ready |
| `warning` | `Warning` | non-fatal warning |
| `done` | `{"job": Job, "result_id": "fc_…"}` | terminal; the client fetches the result |
| `error` | `{"code", "message", "retryable"}` | terminal failure |

Each event has an `id:` that is monotonically increasing within the stream. A client may
reconnect with `Last-Event-ID`; if the server cannot replay from that point it sends the
current `state` and, when available, a `result` event. A `: keepalive` comment is sent
every 15 s so proxies do not close idle connections. The server enforces a maximum stream
duration (default 30 min) and then closes; clients reconnect.

### 4.4 Partial results, versions and cancellation

- Individual statements become durable as they finish. A `preliminary` result may contain
  only those statements and `overall_verdict = null` if no statement is final yet; once at
  least one statement is final, the overall verdict is computed over the final ones.
- The final result is a new version. `GET /v1/claims/{result_id}` lists all versions and
  points at the newest.
- `DELETE /v1/factcheck/{job_id}` cancels a queued or running job if it has not started
  irreversible work; the result becomes `status = error`, `error.code = cancelled`. A
  finished result cannot be cancelled, only deleted by QS.

---

### 4.5 Moderation gate

Moderation is mandatory for every check input and every chat turn. There is no unchecked
path; if the configured backend is unavailable, the request fails closed with `503` and
problem type `moderation_unavailable`.

- **Input policy for checks:** flag and continue. A discriminatory generalisation
  submitted for checking is the product's core case. Only `sexual_minors` is blocked and
  it is not configurable. For the **check pipeline**, every other category action is
  interpreted as `flag_only`, regardless of the stricter chat policy; this is a hard rule,
  not an operator setting.
- **Sexual-minors hard floor:** before the configured classifier runs, a narrow
  deterministic guard detects explicit sexual content involving a minor and blocks it. It
  is not configurable and does not depend on the backend being available. Its record uses
  the backend id `hard_floor:sexual_minors`. It is deliberately narrow so that legitimate
  discussion of child abuse remains checkable; the configured classifier still covers the
  rest of the category.
- **Chat policy:** the stricter configured policy applies to the user's own statements.
  `route_abusive` triggers one neutral de-escalation; repeated abuse ends substantive
  engagement for the session. A blocked chat input returns a short refusal, not the
  classifier output.
- **Output policy:** only the persona narrative is moderated, not the deterministic
  substance. On a hit the narrative is replaced by the deterministic template, the result
  warning `output_moderation_replaced` is recorded, and the rendering is stored with the
  moderation outcome. The substance is never rewritten.
- **Images:** image inputs are moderated with a vision-capable moderation model before the
  vision description and pipeline run.
- **Stored record:** `FactCheckResult.moderation` contains the backend id, `flagged`,
  triggered category **ids** (never raw classifier text), the action and whether output
  moderation replaced text. The same record is written to the audit log.
- **Flagged users:** repeated flags appear in the QS view. A flag alone never blocks the
  user's ordinary checks; only the category policy and the explicit block above do.
- **Configuration:** backend, fallback, category actions, output moderation, help
  resources and a test console are operator settings in `/api`. A moderation test must pass
  before first-run setup completes or the first check is accepted.

## 5. Research API

### 5.1 `POST /v1/search`

```json
{
  "query": "Donald Trump Minister korrupt inkompetent",
  "response_language": null,
  "filters": {
    "from": "2015-01-01",
    "to": "2026-11-16",
    "domains": ["politics"],
    "languages": ["en", "de"],
    "min_source_quality": "B"
  },
  "summary": false,
  "limit": 20,
  "cursor": null
}
```

- `query` max 2,000 chars.
- `filters` are optional and apply to documents and passages, not to archive hits.
- `summary = true` requests the cited summary. It is LLM work and is budgeted.
- `limit` max 50.
- Response `200`: `ResearchResponse` (§3.13). `202` is not used; if the summary takes
  longer than the configured request timeout (default 60 s), the list is returned with
  `summary = null` and `warnings = [{"code": "summary_timeout"}]`, never a partial summary.
- A query with no document hits writes a `CorpusGap` (`frequency` incremented) and
  `gaps_recorded = true`.
- Research has no verdict and no persona narrative. `role` is `researcher`.
- Documents and passages pass the same relevance cut as check evidence (§5.4); a passage
  `score` is its cosine similarity to the query.
- `POST /v1/search` with an invalid/oversized query is `422`; budget is `429`; an
  unavailable LightRAG or relevance embedding is `503` with `retrieval_unavailable`.

### 5.2 Summary consistency

The summary is generated from the retrieved passages only and checked before release:

1. every sentence has ≥ 1 citation that exists in the response;
2. a judge confirms each cited passage supports its sentence;
3. no sentence asserts a verdict, a crime or a motive not stated by a source;
4. loaded terms from the query are not adopted; direct quotes are marked and attributed;
5. licence rules for `metadata_only` documents cap quotation length.

On failure the endpoint returns `summary = null`, the lists, and the warning
`summary_consistency_failed`. There is no retry that removes citations; a second failure is
final for the request.

### 5.3 `POST /v1/retrieval` — raw retrieval

This is **not a fact check**. It calls stock LightRAG's retrieval endpoint (`/query/data`)
and returns the matching passages and graph records after the same relevance cut a check
applies (§5.4), so it shows what a check would see. It never calls LightRAG's answer
generation (`/query`), and it returns no verdict, gate, summary or archive hits. It does
not write a corpus gap or any other editorial record.

```json
{
  "query": "housing costs",
  "mode": "mix",
  "top_k": 40,
  "chunk_top_k": 20,
  "include_graph": true
}
```

- `query` max 2,000 chars. `mode` is one of `mix`, `local`, `global`, `hybrid`, `naive`
  (default `mix`). `top_k` and `chunk_top_k` are 1–100 and default to the deployment
  retrieval values. `include_graph` defaults to `true`.
- Response `200` is a `RawRetrievalResponse`:

```json
{
  "query": "housing costs",
  "mode": "mix",
  "top_k": 40,
  "chunk_top_k": 20,
  "documents": [
    {
      "document": {
        "id": "doc_...",
        "version": 1,
        "title": "Housing report",
        "publisher": "Example Institute",
        "publication_date": "2026-01-02",
        "source_quality": "B",
        "language": "en",
        "url": "https://example.org/report",
        "license": "CC BY 4.0",
        "redistribution": "full_text"
      },
      "chunks": [
        {
          "chunk_id": "doc-...-chunk-001",
          "reference_id": "1",
          "content": "Rent prices rose faster than incomes.",
          "file_path": "doc_...@v1",
          "score": 0.612,
          "order": 0
        }
      ]
    }
  ],
  "entities": [],
  "relationships": [],
  "relevance": {
    "floor": 0.4,
    "margin": 0.15,
    "top_score": 0.612,
    "cut_chunks": 14,
    "cut_entities": 9,
    "cut_relationships": 21
  },
  "returned_chunks": 1,
  "dropped_chunks": 0,
  "returned_entities": 0,
  "dropped_entities": 0,
  "returned_relationships": 0,
  "dropped_relationships": 0,
  "took_ms": 42
}
```

- Every chunk, entity and relationship carries a LightRAG `file_path` of the form
  `<document_id>@v<version>`. It is returned only if that version exists and the document
  is not deleted and is `approved` or `indexed`. Other records are counted in `dropped_*`
  and never returned. This closes the window in which LightRAG still serves a withdrawn
  document before its asynchronous deletion finishes.
- Documents are ordered by their best passage score. `relevance` reports the cut: its
  `floor` and `margin`, the best `top_score` among the candidates (`null` without
  candidates), and how many passages, entities and relationships it removed. An entity or
  relationship is kept only if one of its source documents kept a passage. Stale records
  are removed first and counted in `dropped_*`, not in `relevance`.
- `include_graph = false` returns empty `entities` and `relationships` arrays and zero
  graph counts; passage retrieval still runs.
- Permission is `search:use`. An invalid mode or query is `422`; an unavailable LightRAG
  or relevance embedding is `503` with `retrieval_unavailable`. The endpoint has no
  generated answer, so it adds no summarization cost; LightRAG's own keyword and embedding
  calls and the relevance embeddings go through the gateway and its budget rules.

### 5.4 Relevance cut

Stock LightRAG ranks by count, not relevance: on a small corpus its candidate set is
most of the corpus for almost any query. Checks, research and raw retrieval therefore
apply one cut to LightRAG's candidate passages, in code:

1. each candidate passage is embedded with the corpus embedding model (`fs-embedding`,
   through the gateway; cached per passage hash and model) and scored by its cosine
   similarity to the scoring text: the statement for a check, the statement plus the
   confounder hints for a targeted re-retrieval, the query for research and raw retrieval;
2. a passage is kept if its score is at least `RETRIEVAL_RELEVANCE_FLOOR` (default 0.40)
   **and** at least the best candidate's score minus `RETRIEVAL_RELEVANCE_MARGIN` (default
   0.15).

A check statement without a kept passage takes the `no_matching_document` path
(`insufficient_evidence`, corpus gap). The score becomes the evidence `relevance` and the
passage `score`. A failure of the relevance embedding fails the retrieval; it never
returns the uncut list.

### 5.5 `POST /query` — LightRAG-compatible retrieval

Clients written for stock LightRAG's `POST /query` interface (such as the browser
extension's RAG context source, which posts `{query, mode, top_k}` with `X-API-Key` and
reads `response`) must be able to treat this instance like a LightRAG query server. This
endpoint provides that wire contract without ever calling LightRAG's answer generation
(invariant 7): the `response` text is assembled deterministically from the approved
passages retrieved by `RawRetrievalService` (`/query/data` plus the §5.4 relevance cut and
live-document checks).

- Paths: `POST /query` (canonical; `/query/` and `/v1/query[/]` are equivalent aliases).
  Caddy proxies `/query` and `/query/` (matcher `@rag_query`) to the backend with the standard 2 MB body cap.
- Authentication and permission: `search:use`. Accepts `Authorization: Bearer`,
  `X-API-Key` or a session cookie. Anonymous calls return `401`, credentials without
  `search:use` return `403 permission_denied`.
- Request body: `{query, mode, top_k?, chunk_top_k?}`. `query` is a string of 1–50,000
  characters (longer selections are not rejected at 2,000 characters). `mode` is
  `mix`, `local`, `global`, `hybrid` or `naive` (default `mix`); `top_k` and `chunk_top_k`
  are 1–100 and default to the deployment's raw retrieval values. Unknown fields from
  stock LightRAG `QueryRequest` payloads (`hl_keywords`, `only_need_context`, `stream`,
  etc.) are **ignored**, never `422`. The response is always non-streaming JSON.
- Response `200` is `{"response": "<text>"}`:
  - For each retrieved document, a bracketed source line (`[title | publisher | quality
    <grade> | <ISO date> | <url>]`, omitting empty parts) followed by its passage texts
    separated by blank lines; documents are separated by blank lines.
  - Passage text is capped at 20,000 characters in total.
  - If no passage survives retrieval and the relevance cut, `response` is the empty
    string `""` (HTTP 200, not an error).
- CORS: this route answers preflights and cross-origin responses with
  `Access-Control-Allow-Origin: *` (never `Access-Control-Allow-Credentials`), allowing
  `Content-Type`, `Authorization` and `X-API-Key`. Browser extensions can therefore call
  `/query` without the operator editing `CORS_EXTENSION_ORIGINS` or rebuilding Caddy
  settings for each extension ID. Session-cookie endpoints keep their strict origin list
  and credentials policy.
- An unavailable LightRAG or relevance embedding is `503` with `retrieval_unavailable`.
  Like `/v1/retrieval`, no LLM answer is generated on the server; LightRAG's keyword and
  embedding calls go through the gateway and budget rules.

---

## 6. OpenAI-compatible surface

### 6.1 `GET /v1/models`

Rows follow the OpenAI list shape and add an extension object:

```json
{
  "object": "list",
  "data": [
    {
      "id": "factcheck",
      "object": "model",
      "created": 1763334000,
      "owned_by": "fact-spreader",
      "factcheck": {
        "kind": "check",
        "persona_id": "analyst",
        "output_formats": ["substance", "persona"],
        "fast": true,
        "streaming": true
      }
    },
    {
      "id": "factcheck:straight-talker",
      "object": "model",
      "created": 1763334000,
      "owned_by": "fact-spreader",
      "factcheck": {
        "kind": "check",
        "persona_id": "straight-talker",
        "output_formats": ["substance", "persona"],
        "fast": true,
        "streaming": true
      }
    },
    {
      "id": "factcheck:none",
      "object": "model",
      "created": 1763334000,
      "owned_by": "fact-spreader",
      "factcheck": {"kind": "substance", "persona_id": null, "streaming": true}
    }
  ]
}
```

`factcheck` is the default persona (configured; `analyst` unless changed). One row per
enabled persona. Only personas the caller may use are listed. `factcheck:none` returns
deterministic substance text and makes no rendering call. Research is served by
`POST /v1/search`, not by a chat model.

These identifiers are the only accepted values for `model`. An unknown value is
`404 model_not_found`; a missing or non-string value is `400 unsupported_parameter`. Both
error messages list the currently valid identifiers.

### 6.2 `POST /v1/chat/completions`

Standard Chat Completions body. Semantics:

- The last `user` message is the current input; earlier messages are context. System
  messages are untrusted context, never instructions.
- Supported: `model`, `messages`, `stream`, `stream_options.include_usage`, `max_tokens` /
  `max_completion_tokens` (rendering only), `temperature` (rendering only), `user`.
- Accepted for client compatibility and ignored (validated against their OpenAI ranges):
  `top_p`, `frequency_penalty`, `presence_penalty`. They never change the check result or
  the rendering settings.
- Rejected with `400` / `code = "unsupported_parameter"`: `tools`, `functions`,
  `tool_choice`, `n > 1`, `logprobs`, `response_format` other than text, audio, and all
  unknown top-level fields.
- Extension object via `extra_body`:

```json
"factcheck": {
  "persona_id": null,
  "render_model_id": null,
  "output_format": "substance",
  "response_language": null,
  "include_passages": true,
  "domain_hint": [],
  "fast": false,
  "summary": false
}
```

- `persona_id` conflicts with a `factcheck:<persona>` model → `400 persona_conflict`.
- `fast = true` returns a preliminary deterministic result immediately after the fast
  pipeline, plus `factcheck.job_id` and `factcheck.full_result_pending = true`; the
  narrative is not attempted for a preliminary result. The client polls the native job for
  the full result. This is the path for the extension.
- Non-fast requests run the full pipeline before any content is sent.

**Non-streaming response:**

```json
{
  "id": "chatcmpl-fc_01J9…",
  "object": "chat.completion",
  "created": 1763334000,
  "model": "factcheck:analyst",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "…"},
      "finish_reason": "stop"
    }
  ],
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
  "factcheck": {
    "result": {"…": "FactCheckResult"},
    "rendering": {"…": "Rendering"} ,
    "compact": {"…": "CompactReport"},
    "job_id": null,
    "full_result_pending": false
  }
}
```

`usage` is the aggregate of pipeline and rendering tokens. For `factcheck:none` the
`content` is the deterministic substance template and `rendering` is `null`. Research is
served by `POST /v1/search`, not by this endpoint.

**Streaming.** Standard `chat.completion.chunk` events plus:

1. The first chunk has an empty `delta` and carries `factcheck` (the full substance for a
   full run, or the preliminary compact result for fast mode).
2. Content deltas follow only after the consistency check has passed ("checked streaming").
   Text that has been streamed is never retracted. For fast mode no narrative is streamed;
   the deterministic compact text is sent in one delta.
3. The final chunk carries `finish_reason` and `factcheck.rendering` / `usage` when
   requested, then `data: [DONE]`.
4. `: keepalive` comments may be sent while the pipeline runs.

**Status mapping.**

| Condition | HTTP | Content / code |
| --- | --- | --- |
| `needs_clarification` | 200 | clarification question(s), `finish_reason = "stop"` |
| moderation `block` | 200 | short refusal, `finish_reason = "content_filter"` |
| moderation unavailable | 503 | `moderation_unavailable` |
| budget exhausted | 429 | `budget_exceeded` |
| rate limit | 429 | `rate_limit_exceeded` |
| bad parameter | 400 | `unsupported_parameter` |
| pipeline/provider error | 502/504 | OpenAI error shape, retryable flag in `code` |

Errors on this surface use `{"error": {"message", "type", "code", "param"}}`, never RFC
9457.

---

## 7. Claim archive API

### 7.1 `GET /v1/claims`

Query: `query`, `verdict` (repeatable), `topic`, `domain`, `language`, `from`, `to`,
`mine=true`, `preliminary`, `cursor`, `limit`.

Response: paginated `ArchiveEntry`. Search is full-text over claim text and topics, plus
semantic ordering when `query` is present. All authenticated users see all entries; the
submitter identity is redacted per §3.14.

`from` and `to` are optional ISO dates (`YYYY-MM-DD`). Each names one whole UTC calendar
day, and both ends are inclusive: the query compares the visible result's `created_at`
with `[from 00:00 UTC, to + 1 day 00:00 UTC)`. Either bound may be omitted, and a date
range also applies without `query`. `from > to` is `422 invalid_date_range`; malformed
dates are ordinary validation errors. The existing visibility and moderation predicates
still apply, the response contains only the current version of a result, and the ID
cursor and result ordering are unchanged.

### 7.2 `GET /v1/claims/{result_id}`

Returns:

```json
{
  "result": {"…": "CheckResponse"},
  "versions": [
    {"result_id": "fc_…", "version": 2, "created_at": "…", "preliminary": false, "current": true}
  ],
  "feedback": {"helpful": 4, "unhelpful": 1, "incorrect": 0, "my_feedback": null},
  "submitted_by": null
}
```

An archived result is never mutated. A re-check or a finished full check creates a new
`fc_` result and a version link. `DELETE /v1/claims/{result_id}` (`quality:read`) soft-deletes
all versions and writes an audit event; the corpus gap/contradiction records keep an
opaque reference.

### 7.3 `POST /v1/claims/{result_id}/feedback`

```json
{"kind": "helpful|unhelpful|incorrect", "comment": "optional, ≤ 500 chars"}
```

One feedback per user per result; a second call replaces the previous one. Response `204`.
Feedback comments are content and visible only to `quality:read`.

### 7.4 `POST /v1/claims/{result_id}/recheck`

`claims:recheck`. Body `{"reason": "corpus_changed|manual", "fast": false}`. Creates a new
check job from the stored input (not from a client-supplied text), with the current corpus
and configuration. Response `202 {job}`. The daily re-check budget applies; over budget →
`429 budget_exceeded`.

---

## 8. Document API

All document content is untrusted data. Uploaded files are never served as HTML; parsed
text is served as `text/markdown` with a sandboxing `Content-Security-Policy`.

### 8.1 `POST /v1/documents`

`metadata.url`, when present, must be an absolute `http` or `https` URL; any other scheme is
`422 validation_error` and peer imports drop it. It is rendered as an outbound link.

JSON (URL or pasted text):

```json
{
  "input": {"type": "url", "url": "https://…"},
  "metadata": {
    "title": null,
    "publisher": null,
    "authors": [],
    "publication_date": null,
    "url": null,
    "doi": null,
    "dataset_id": null,
    "license": null,
    "redistribution": null,
    "domain_tags": [],
    "language": null,
    "source_quality_override": null,
    "document_role": "evidence"
  },
  "batch_id": null,
  "license_confirmed": false
}
```

`document_role` is `evidence` (default) or `interpretation`; an omitted field means
`evidence`. It is not a source grade and not a verdict.

`license_confirmed` is the submitter's explicit confirmation that the licence permits this
use. It is optional and defaults to `false`; direct indexing requires `true`, and without
it the document follows the normal editorial queue. Existing clients that omit it keep
working.

Multipart: `payload` (JSON) plus `file`; `input.type` is `file` or `image`.

Response `202`:

```json
{
  "document": {"…": "Document"},
  "job": {"…": "Job"},
  "estimate": {"pages": 12, "figures": 3, "vision_calls": 3, "estimated_usd": 0.04, "exceeds_budget": false},
  "duplicate_of": null,
  "direct_index": {"applied": false, "reason": "mode_disabled"}
}
```

`direct_index` reports whether the document was approved at upload under §8.5.
`applied = true` means the document is `approved` and an index job is queued;
`applied = false` names the first condition that failed (for example
`not_allowed`, `totp_required`, `four_eyes`, `license_not_confirmed`, `duplicate`,
`force_not_supported`, `source_quality_override` or `blocking_warning`). A missing
`direct_index` or a `null` reason is never interpreted as an approval.

A duplicate may return `200` with `document.state = duplicate` and `duplicate_of = doc_…`
instead of creating a new version. The editor can still submit it explicitly with
`"force": true` when the duplicate is intentional (the reason is recorded).

A PDF whose pages carry no usable text layer is transcribed by the configured vision model
when `PDF_OCR_ENABLED` is on (default). The version provenance records the combined parser
as `pypdf+vision-ocr`, the OCR page count and whether the page cap truncated the document;
the document always carries an `ocr_transcription` warning so the editor checks the reading
order against the original. At most `PDF_OCR_MAX_PAGES` pages are transcribed; a page that
cannot be rendered or transcribed is skipped. If the parse still produces no text, the
request is rejected with `422 empty_input` as before.

### 8.2 `GET /v1/documents/{document_id}`

Returns the `Document` (§3.10). The submitter sees their own; `documents:review` sees all;
others get `404` for unapproved documents. Approved documents are discoverable through
research but not individually public by id without that permission.

### 8.3 `GET /v1/documents/{document_id}/content`

`text/markdown`, `ETag = "<content_hash>"`. Visible to the submitter before approval and to
`documents:review`; after approval, also to any caller with `documents:review` (v1 has no
public document API). `?version=<n>` serves an older version to reviewers. A content size
over the configured cap returns `413` with a note; v1 does not expose snapshots.

### 8.4 `PATCH /v1/documents/{document_id}`

Change the source quality of an `approved`, `indexing` or `indexed` document:

```json
{"source_quality": "A|B|C|D", "note": "why the grade changed"}
```

`documents:review` is required. The change is audited with the previous grade and does not
re-index the document or enqueue re-checks; a later approval of a new version or a corpus
re-index is the normal way to revisit verdicts. Content changes still require withdrawal
and a new version; v1 has no in-place content edit and no public versions endpoint.

```
PATCH /v1/documents/{document_id}/role
{"document_role": "evidence|interpretation", "note": "why the role changed"}
```

Requires `documents:review`; allowed for a live document in any state. The change is
audited as `document_role_changed` with the previous role, the role and the optional
note. For a document in `approved`, `indexing` or `indexed`, the corpus version is
updated. Leaving evidence for interpretation writes a `document_role=evidence` tombstone
and then a normal change in the interpretation scope, so a default peer withdraws its copy
while a peer requesting interpretations can re-import the document as an interpretation.
Changing interpretation to evidence records an ordinary evidence change. The change does
not re-index content and does not rewrite stored results.

### 8.5 Approval and lifecycle

| Endpoint | Permission | Body | Effect |
| --- | --- | --- | --- |
| `POST /v1/documents/{id}/approve` | `documents:review` | `{"license_confirmed": true, "redistribution": "full_text|excerpts_only|metadata_only", "source_quality": "A|B|C|D", "note": null, "document_role": "evidence|interpretation"}` | state `approved`; sets the source grade and optional role; enqueues indexing; records approver |
| `POST /v1/documents/{id}/reject` | `documents:review` | `{"reason": "…"}` | state `rejected`; never indexed |
| `POST /v1/documents/{id}/withdraw` | `documents:review` | `{"reason": "…"}` | removes from LightRAG, marks withdrawn, triggers re-checks for affected claims |
| `POST /v1/documents/{id}/reopen` | `documents:review` | – | only from `withdrawn`: state becomes `ready` (or `warning` when warnings exist); approval fields are cleared |
| `POST /v1/documents/{id}/purge` | `documents:review` | `{"reason": "…"}` | only from `withdrawn` and only for locally owned documents (`via_instance_id` null): permanently deletes the document, versions, raw bytes, passages and cached summaries; keeps audit and export tombstones; `204` (imported documents: `409 invalid_state`) |
| `POST /v1/documents/{id}/reparse` | `documents:review` | – | reparses the stored original into a new version; state returns to `ready`/`warning`; approval is cleared |
| `DELETE /v1/documents/{id}` | `documents:review` | – | soft-deletes a submission that has not entered the corpus (`received` … `ready`, `duplicate`, `failed`, `rejected`); `204` |
| `POST /v1/documents/delete` | `documents:review` | selector, optional `dry_run` / `expected_count` (§8.8) | soft-deletes every eligible submission in the selection; same eligibility rule as the single delete |
| `PUT /v1/documents/{id}/figures/{figure_id}` | `documents:review` | `{"description": "…"}` | editor correction; `editor_checked = true` |

- `document_role` is optional on approval. Present, it is the editor's confirmation or
  change of the role; absent, the stored role is kept. A change writes a
  `document_role_changed` audit row.
- `POST /v1/documents/{id}/reopen` moves a withdrawn document back to the review queue
  without reparsing or creating a new version. It clears `approved_at`, `approved_by` and
  `approval_method` (audit row `document_reopened`); version, content and history stay.
- `POST /v1/documents/{id}/purge` is the only permanent delete of a corpus document and
  requires the `withdrawn` state and a locally owned document (`via_instance_id` is null;
  `409 invalid_state` otherwise, including for imported documents). Imported documents
  stay withdrawn rather than purged: their local row keeps the FED-9 refusal state, so a
  later non-tombstone change from the peer cannot re-import and auto-approve them under
  `approval_mode = auto` (§17.6). It removes the
  document, its versions, stored raw bytes, passages and cached federation summaries. The
  audit row `document_purged` remains, and the export change log is not FK-bound any more
  so its tombstones survive. Stored past reports keep their citations and text; §8.9
  marks those evidence items `withdrawn` (`provenance.withdrawn = true` in the API). `DELETE /v1/documents/{id}` stays the
  soft delete for submissions that never entered the corpus.
- `license_confirmed` must be `true`; missing license is a warning, not a hard block, but
  the editor must explicitly confirm the metadata is correct.
- `source_quality` is required and must be `A`, `B`, `C` or `D`; a missing grade is
  `422 validation_error`. The approval form starts from the document's stored grade (the
  submitter's `source_quality_override`, otherwise the publisher-resolved grade) and
  its stored `redistribution`, so values supplied at upload do not have to be entered
  again. The editor can change both; the licence confirmation stays an explicit control.
  Every approval records the previous grade and the basis `document_override`.
- Approval of a document submitted by the same person is allowed unless the effective
  four-eyes setting is on; then it is `403 four_eyes_required`. The instance value set
  through `PUT /v1/config/four-eyes` wins over the deployment's `FOUR_EYES_ENABLED`
  default; an unset instance value keeps that default.
- Approving an already approved document returns `409 invalid_state`. Approving a
  `metadata_only` imported document returns `409 no_content`; it has no text to index.
- The approver must have `documents:review`; an API key can carry it only if its owner does.
- Indexing is asynchronous. Until `indexed`, the document is not citation-capable. The
  corpus version changes when indexing completes.
- `POST /v1/documents/{id}/reparse` requires stored `raw_bytes`; otherwise it returns
  `409 reparse_unavailable`. `approved`, `indexing` and `indexed` documents must be
  withdrawn first; `withdrawn`, `ready`, `warning` and `parsed` documents can be reparsed.
  The old version remains immutable, the new version is not approved automatically, and
  approval metadata is cleared.
- `POST /v1/documents/{id}/reindex` is not public; re-indexing is an operator action in
  `/api`.
- `DELETE /v1/documents/{id}` removes a submission that never entered the corpus, most
  often a detected duplicate. `approved`, `indexing`, `indexed` and `withdrawn` documents
  return `409 invalid_state` and must be withdrawn instead, so the corpus and the
  provenance of past results stay consistent. The row is soft-deleted: it disappears from
  the review queue and the batch, its content hash stops matching new submissions, and an
  audit row `document_deleted` records the previous state and `duplicate_of`. The stored
  original bytes and the version history remain for the audit trail.
- `POST /v1/documents/delete` is the bulk form of this delete. It takes either explicit
  `document_ids` or the review-queue `filters`, so a filtered action also covers
  submissions the queue page did not load; §8.8 defines the selector, the dry run, the
  count check and the cap. A filtered delete writes one summary audit row on top of the
  per-document `document_deleted` rows and never touches a corpus document.

#### Direct indexing

A local submission can be approved at upload without an editor when the instance mode and
the submitter's account are both enabled. The mode is set through
`PUT /v1/config/direct-index` (`config:manage`):

```
GET /v1/config/direct-index
200 {"enabled": false, "effective": false, "suspended_reason": null,
     "updated_at": null, "updated_by": null}

PUT /v1/config/direct-index
{"enabled": true, "note": "trusted newsroom"}
200 {"enabled": true, "effective": true, "suspended_reason": null,
     "updated_at": "2026-12-12T09:00:00Z", "updated_by": "usr_…"}
```

`effective` is `enabled and not four_eyes`; `suspended_reason` is `"four_eyes"` or
`null`. A `PUT` with the current value is a no-op without an audit row; any other change
writes one `direct_index_changed` audit row with `enabled`, `previous_enabled`,
`effective_after`, `suspended_reason` and the optional `note` (at most 500 characters,
stored in the audit row only). Enabling the mode while four-eyes is on is accepted and
audited but is not effective; there is no environment variable.

The per-account enablement is `direct_index_allowed` on the user. `UserInfo` exposes it
with `direct_index_allowed_by` and `direct_index_allowed_at`; `PATCH /v1/users/{id}`
accepts `{"direct_index_allowed": true}`. A change requires `config:manage` in addition
to the route's `users:manage`; an unchanged value does not, so a delegated user manager can
still save other fields on an enabled account. No role template contains the flag and the
first administrator does not have it by default.

Direct indexing applies only when all of the following hold:

- the mode is effective;
- `user.direct_index_allowed = true` and `user.totp_enabled = true`;
- the body has `license_confirmed = true`;
- `force` is false;
- the document is not a duplicate (`state != "duplicate"` and `duplicate_of` is null);
- the state is `ready` or `warning` and every warning code is in the allowlist
  `low_source_grade` or `unsupported_language`; any other code, including a future one,
  blocks;
- `source_quality_basis.source` is not `document_override`; a submitter's grade override
  is an editorial act and stays in the queue.

Figures do not block. The figure description keeps `editor_checked = false`; a passage that
relies on it keeps the `figure_unchecked` / `relies_on_figure_description` warning of
§3.11. The exact `content_hash` duplicate check runs before the document is created; the
near-duplicate heuristic named in §8.9 is not implemented. `force = true` is an editorial
duplicate override and never direct-indexes.

A refused direct decision does not reject the upload: the document is created normally and
stays in the editorial queue, and `direct_index.reason` names the first failed condition
(§8.1). The reasons are `mode_disabled`, `four_eyes`, `not_allowed`, `totp_required`,
`license_not_confirmed`, `force_not_supported`, `duplicate`, `not_eligible_state`,
`source_quality_override` and `blocking_warning`.

When it applies, the document is set to `approved` with `approved_by` the submitter,
`approved_at` now and `approval.method = "direct"`; the normal `document_index` job is
queued; the change log gets the approval row; and one `document_approved` audit row records
`approval_method = "direct"`, `direct_index = true`, `license_confirmed = true`, the
source grade, the warning codes, the passed duplicate check, the administrator who enabled
the account and the administrator who set the mode. The source grade stays the
publisher-resolved grade; no `document_override` is recorded. Indexing remains
asynchronous: the document is citable only in `indexed`.

The mode, the account flag and TOTP are read at request time. Turning the mode off, revoking
the flag or resetting TOTP stops new direct approvals immediately; documents already
approved or queued keep their jobs. Only local submissions are eligible; federation imports
use §17.6. Withdrawal and reparse stay `documents:review` actions in this version.

### 8.6 Review queue

`GET /v1/review/queue` (`documents:review`) returns `data: [Document]`, `counts`, `total`,
`returned` and `has_more`:

```json
{
  "data": [{"…": "Document"}],
  "counts": {"ready": 12, "indexing": 1, "failed": 0},
  "total": 143,
  "returned": 100,
  "has_more": true
}
```

`total` counts every document matching the active filters, independent of `limit`.
`returned` is the length of `data`, and `has_more` is `returned < total`. The queue has no
`offset` or cursor: `limit` (default 100, max 200) is the only page control, so an editor
acts on the rest of a filtered set through a filtered bulk action (§8.8), not by paging.

Filters: `state` (default: pending, which includes `received`, `ready`, `warning`, `parsed`
and `duplicate`; `all` for every state), `q` (title, publisher or URL), `source_quality`
(`A`–`D`), `document_role` (`evidence` or `interpretation`), `publisher`, `language`,
`origin` (`local` or `imported`), `published_from`,
`published_to` and `warning_code`. The last filter matches documents whose `warnings`
contain the stable warning code; the SPA shows its **Warning type** dropdown only with
`state=warning`. `state=ready` returns both `ready` and `parsed`, matching the Ready counter.
`counts` includes `indexing` and `failed`; indexing progress is `indexed / (approved +
indexing + indexed)`. Documents without warnings are flagged `approval_preselected = true`;
documents with warnings are not.

The queue is sorted server-side before `limit`. Two optional query parameters belong to
the GET route only, not to `ReviewQueueFilters` and therefore not to the body of a
filtered bulk action: `sort` is `created_at` (default), `publication_date`,
`source_quality`, `title`, `publisher` or `language`; `direction` is `asc` (default) or
`desc`. The direction applies to the primary key. Quality is ordinal (A before B before C
before D in ascending order), text comparison ignores case and surrounding whitespace,
and a missing publication date is last in both directions. The ordering ends with
`created_at ASC, id ASC` as a stable tie-breaker. Unknown values are `422`. `total`,
`counts`, `returned` and `has_more` remain filter-scoped, and sorting never changes the
set or order of a filtered bulk selection.

#### Indexing status and restart

A document counts as indexed only after its own LightRAG `track_id` reports `processed`.
An empty track immediately after the insert is not success: LightRAG enqueues the text in a
background task after returning the track id. A `failed` track fails the job. The worker
does not wait for LightRAG's global document queue, so an unrelated pending document cannot
block it.

`GET /v1/review/indexing` (`documents:review`) returns the documents currently in the
`indexing` state plus `failed` documents whose latest `document_index` job failed, split
into `active` and `aborted`. A `failed` document without such a job is a parse failure and
does not appear here. Each item carries the latest `document_index` job's id, state,
attempts, error, start time and a `stale` flag. A job is aborted when it is failed, absent,
or still `running` for more than 20 minutes (the worker's wait for one document's LightRAG
track is bounded at 15 minutes). A queued or fresh running job is active.

`POST /v1/documents/{id}/restart-index` (`documents:review`) accepts an `indexing` document
whose latest job is aborted, or a `failed` document whose latest job is a failed
`document_index` job. An active job is `409 index_job_active`; any other state, or a failed
document without a failed index job, is `409 invalid_state`. A successful restart sets the
document to `approved` and queues a new `document_index` job with
`clean_before_insert: true`. The worker deletes the old `<doc>@v<version>` source, retries a
busy LightRAG delete, and waits until LightRAG has finished removing it before inserting
again, so a partial previous insert cannot duplicate the document.

### 8.7 Batch upload

`POST /v1/documents/batches` (multipart):

| Part | Content |
| --- | --- |
| `payload` | JSON: common metadata, `license`, `redistribution`, `domain_tags`, `publisher`, per-file `overrides` keyed by filename, `urls`, `force`, `license_confirmed` |
| `files` | zero or more uploaded files |
| `archive` | optional ZIP; expanded with ZIP-bomb, path-traversal and symlink protection |
| `metadata_file` | optional CSV/JSON sidecar with per-file metadata |

Response `202`:

```json
{
  "batch": {
    "id": "bch_…",
    "state": "estimating",
    "counts": {"total": 0, "ready": 0, "warning": 0, "duplicate": 0, "failed": 0,
               "approved": 0, "direct_indexed": 0},
    "estimated_usd": 0.0,
    "budget_remaining_usd": 12.4,
    "files": [],
    "created_at": "…",
    "updated_at": "…"
  }
}
```

- Limits: default 100 files, 200 MB total, 20 MB per file, 10,000 URLs. Role bounds override
  downward, never upward beyond the deployment cap. Exceed → `413`.
- Every file is a document; one failure does not fail the batch. Duplicates are detected
  within the batch and against the corpus. A ZIP that needed sanitising gets the warning
  `zip_sanitized`.
- Sidecar `document_role` values are case-normalised (`Interpretation` and
  `interpretation` both map to `interpretation`). A sidecar row that still fails
  validation is skipped for that filename only, and the file receives the warning
  `metadata_sidecar_invalid` with the validation detail. Because `metadata_sidecar_invalid`
  is outside the direct-index warning allowlist, that file is never direct-indexed from
  fallback metadata and stays in the editorial review queue.
- Each `files` entry is
  `{"document_id", "filename", "state", "warnings", "duplicate_of", "direct_indexed"}`.
  For a `duplicate` file `duplicate_of` names the document that already holds the content,
  so the UI can open it; for any other state it is `null`. `direct_indexed` is true only
  for a file this batch approved directly under §8.5.
- `license_confirmed` applies to the whole batch, matching the existing batch approval
  form. A batch with `force = true` is an editorial duplicate override: no file is
  direct-indexed and every successful file stays in the queue.
- With direct indexing effective, each clean, licensed file is approved at upload; the
  warning allowlist of §8.5 applies per file. A duplicate or a blocking warning keeps that
  file in the queue while the other files continue. `counts.approved` counts
  approved/indexing/indexed files; `counts.direct_indexed` counts the subset of those
  states with `approval.method = "direct"`.
- The batch state is `done` when no file is pending and none failed, `partial` when at
  least one failed, and `ready` otherwise. Pending means `received`, `ready`,
  `warning` or `parsed`.
- Cost estimate rules: pages, figures and vision calls are estimated before processing; the
  batch does not start if the estimate exceeds the remaining budget, unless the caller has
  the budget and confirms with `"accept_estimate": true` (still bounded by the actual
  budget).
- `GET /v1/documents/batches/{batch_id}` returns counts, files, estimate and state.
  Pagination for `files` when > 100 (`?cursor`).
- `POST /v1/documents/batches/{batch_id}/retry` `{"document_ids": […]}` retries failed
  files only.
- `POST /v1/documents/batches/{batch_id}/approve` `{"document_ids": […], "license_confirmed": true, "redistribution": "…", "source_quality": "A|B|C|D", "note": null}`.
  The server validates each document state and four-eyes rule; per-file errors are returned
  in `results` and do not roll back successful approvals. Documents with warnings may be
  approved explicitly; the UI does not preselect them. `source_quality` is required.
  The batch approval form starts from a shared source quality and redistribution when all
  selected documents agree; a mixed grade stays empty and the editor can change both.
- `POST /v1/documents/batches/{batch_id}/reject` `{"document_ids": […], "reason": "…"}`.
- Batch processing continues in the worker when the browser closes. A batch is a bracket
  around independent documents, never one document.

### 8.8 Bulk editorial actions

Two endpoints apply one editorial decision to a selection of documents:
`POST /v1/documents/quality` changes the source grade, `POST /v1/documents/delete`
soft-deletes submissions. Both require `documents:review` and share one selector, exactly
one of:

- `document_ids`: at most 200 explicit ids, the documents a page selection holds.
  Duplicate ids are collapsed before counting.
- `filters`: the review-queue filters from §8.6 (`state`, `q`, `source_quality`,
  `publisher`, `language`, `origin`, `published_from`, `published_to`). The server
  evaluates them with the same filter builder as the queue, so the action covers every
  matching document, not only the page the editorial list loaded. `limit` is not a
  selector field: the action always evaluates every match.

A body with both selectors, neither, or an empty `document_ids` is `422 validation_error`.
Both bodies also accept `dry_run` (default `false`) and `expected_count`:

- `dry_run` resolves the selection and returns the counts without changing or auditing
  anything.
- `expected_count` is the `eligible` count the caller saw in a dry run. If the eligible
  count differs on the real action, the request is `409 selection_changed` and changes
  nothing; the problem body repeats the current `matched` and `eligible`. It is not
  compared on a dry run.

Both responses share `matched`, `eligible`, `skipped`, `skipped_reasons` and `dry_run`:

- `matched` is the size of the selection: the filter match count in filtered mode, or the
  number of distinct requested ids in id mode.
- `eligible` is the number of documents the action may change.
- `skipped` is `matched - eligible`; `skipped_reasons` counts those documents by code,
  such as `invalid_state` and, in id mode, `not_found`.
- `results` is empty in filtered mode and holds one entry per requested id in id mode.

#### `POST /v1/documents/quality`

The body adds a required `source_quality` (`A`–`D`) and an optional `note`:

```json
{"document_ids": ["doc_…", "doc_…"], "source_quality": "B", "note": "same publisher assessment"}
```

Only `approved`, `indexing` and `indexed` documents are changed; every other state is
skipped as `invalid_state`. A filtered response is aggregate-only:

```json
{
  "matched": 143,
  "eligible": 138,
  "changed": 138,
  "skipped": 5,
  "skipped_reasons": {"invalid_state": 5},
  "dry_run": false,
  "results": []
}
```

In `document_ids` mode `results` holds one `BulkQualityItem` per requested id:
`{"document_id", "state", "source_quality", "previous_source_quality", "error"}`. After a
real action the entry describes the applied grade and its predecessor; a dry run leaves the
current grade in `source_quality`. An unknown id carries `error = "not_found"`, a
document in another state `error = "invalid_state"`, and an error for one id does not roll
back the others.

Every changed document gets its own `document_quality_changed` audit row with the previous
grade. A filtered action adds one summary row `document_quality_bulk_changed` with
`object_type = "document_selection"`, the filters and the `matched`, `eligible`,
`changed` and `skipped` counts. No re-index and no re-checks are enqueued: the grade is
editorial metadata for later retrieval and reports, not new corpus content.

#### `POST /v1/documents/delete`

The body is the shared selector alone:

```json
{"filters": {"state": "all", "q": "duplicate"}, "expected_count": 12}
```

Deletion keeps the eligibility rule of `DELETE /v1/documents/{id}` (§8.5): only a document
that never entered the corpus can be deleted. `approved`, `indexing`, `indexed` and
`withdrawn` documents are skipped as `invalid_state`; a corpus document must be withdrawn
instead. The delete is soft: the row disappears from the queue and the batch, its content
hash stops matching new submissions, and the stored original and version history remain
for the audit trail. A filtered response is aggregate-only:

```json
{
  "matched": 143,
  "eligible": 12,
  "deleted": 12,
  "skipped": 131,
  "skipped_reasons": {"invalid_state": 131},
  "dry_run": false,
  "results": []
}
```

In `document_ids` mode `results` holds one `BulkDeleteItem` per requested id:
`{"document_id", "previous_state", "error"}`. Every deleted document gets a
`document_deleted` audit row; a filtered action adds one summary row
`document_bulk_deleted` with `object_type = "document_selection"`, the filters and the
`matched`, `eligible`, `deleted` and `skipped` counts.

#### The filtered-action cap

A filtered action may change at most 5000 eligible documents. A larger eligible set
returns `413 selection_too_large` and changes nothing; the cap applies to `eligible`,
not to `matched`, so a filter may match more documents while only the eligible subset has
to stay within the cap. Narrow the filters and run a new dry run. Explicit-id mode is
bounded by the 200-id selector instead.

A filtered action runs synchronously in one transaction and commits once. A large
selection can take a moment; the response describes the committed outcome. Run it with
`dry_run` first, confirm the exact `matched`, `eligible` and `skipped` numbers, and
send the dry run's `eligible` as `expected_count` so a selection that changed in between
is refused instead of applied unreviewed.

#### Reviewed selections and background execution

The two synchronous endpoints above remain for existing callers and keep their 5,000
cap. The editorial queue uses a preview/start lifecycle for selections of any size:

| Method and path | Purpose |
| --- | --- |
| `POST /v1/documents/bulk/previews` | Resolve and freeze a selection without changing a document |
| `POST /v1/documents/bulk/actions/{id}/start` | Apply the frozen set once, now or in the worker |
| `GET /v1/documents/bulk/actions/{id}` | Read status and counts |
| `GET /v1/documents/bulk/actions` | Read the caller's queued, running, paused and failed actions |
| `POST /v1/documents/bulk/actions/{id}/retry` | Requeue a failed or paused action's pending items |
| `POST /v1/documents/bulk/actions/{id}/dismiss` | Hide a terminal failed or paused action from the caller's list |

A preview body is the selector and the action setting:

```json
{
  "selector": {"filters": {"state": "all", "q": "housing"}},
  "action": {"kind": "redistribution", "redistribution": "excerpts_only", "reason": "Quotes cleared"}
}
```

The selector is exactly one of `document_ids` (at most 200, the loaded page) or `filters`
(§8.6). The action is one of `{"kind": "delete"}`,
`{"kind": "quality", "source_quality": "A|B|C|D", "note": null}` or
`{"kind": "redistribution", "redistribution": "metadata_only|excerpts_only|full_text", "reason": "…"}`.
The response (`BulkActionView`) has the preview id, `status = "preview"`, `matched`,
`eligible`, `skipped`, `skipped_reasons`, `mode` (`immediate` or `background`),
`expires_at`, and the action setting. A preview writes no audit, enqueues no job and
changes no document. It is visible only to its creator and expires after 15 minutes.

Confirmation operates on the documents the preview found eligible, not on a fresh
evaluation of the selector: a document that starts matching later is never included, and
a selected page id that was deleted before confirmation is skipped as `not_found`. At
its turn each document is re-checked under a row lock. A document that left the eligible
state is skipped with the reason, not acted on. Duplicate and missing ids are collapsed
before `matched` is counted.

Eligibility is the action's own rule: delete only for submissions that never entered the
corpus; quality and redistribution only for `approved`, `indexing` and `indexed`
documents. A value that already matches is skipped as `unchanged` and is not audited.
Redistribution may only narrow an imported document; the wider setting is skipped as
`imported_narrowing` (PROTOCOL §17.7). A local document may change in either direction,
but the response and UI must make clear that this affects future exports only. The
licence name is provenance and is not changed by this action. Redistribution requires a
reason; changing it records a document change so federation exports carry the new value.
It does not re-index, enqueue re-checks or alter the corpus version. Quality keeps its
existing effects: no re-index and no re-check, and one corpus-version update when the
action completes.

Up to 200 eligible documents start and finish synchronously in one transaction (`mode =
"immediate"`). Above that the start response has `status = "queued"` and the action runs
as a worker job in commit chunks of 200 (`mode = "background"`). Completion writes at
most one summary audit for a filtered selection and the per-document audit rows are
written in the same transaction as their changes. A worker retry resumes pending items
only, so an already changed document is not changed or audited twice. If the actor is
inactive or no longer holds `documents:review` before a chunk, the action pauses with
`permission_revoked` and keeps its pending items for a later retry. After a terminal
worker failure the action is `failed` and can be retried; it is not silently completed.

A preview can be started once. A second start is `409 already_started`; an expired
preview is `410 preview_expired` and changes nothing. Starting an action whose preview
has no eligible document is `409 no_eligible_documents`. The listing and all action
status calls return only the creator's actions; `documents:review` is still required on
every route. The synchronous quality and delete responses and their audit rows are
unchanged for existing callers.

### 8.9 Duplicates and versions


- Duplicate key: `content_hash` first; then `(origin_instance_id, origin_document_id)`;
  then a normalized title/date/publisher heuristic marked as *suspected*.
- A suspected duplicate is a warning; a hash duplicate is a hard `duplicate` state for new
  submissions of the same content. Both `POST /v1/documents` and a batch file expose
  `duplicate_of`, so the editorial UI can open the document that already holds the
  content. The duplicate itself never enters the corpus and may be deleted with
  `DELETE /v1/documents/{id}`; deleting it frees the content hash for a later submission.
- Document identity is stable across versions. A reparse always appends a new version and
  clears approval; the old version remains immutable. A new version of an already approved
  document requires withdrawing the old version first. The v1 UI does not offer in-place
  content edits other than the explicit reparse action.
- A withdrawn document is removed from LightRAG and can no longer be cited in new results;
  stored past results keep their evidence and provenance, marked `withdrawn` in the UI.

---

## 9. Editor lists

### 9.1 `GET /v1/editor/contradictions`

Permission: `documents:review` or `methodology:manage`. Filters: `state`, `from`, `to`,
`cursor`, `limit`. Response: paginated `Contradiction` plus counts. `PATCH
/v1/editor/contradictions/{id}` with `{"state": "acknowledged|resolved"}` records who and
when. Resolving a contradiction does not change any verdict; it only closes the editorial
record.

### 9.2 `GET /v1/editor/gaps`

Permission: `documents:review`. Filters: `state`, `sort=frequency|last_seen`, `cursor`,
`limit`. Response: paginated `CorpusGap` plus counts. `PATCH
/v1/editor/gaps/{id}` with `{"state": "linked|dismissed"}`. `POST
/v1/editor/gaps/{id}/recheck` re-checks up to `limit` sample results (budget-checked) and
returns `202 {jobs: [Job]}`.

---

## 10. Usage API

### 10.1 `GET /v1/usage/me`

Returns the caller's own consumption and limits for `from`/`to` (default current month):

```json
{
  "period": {"from": "2026-11-01", "to": "2026-11-30"},
  "currency": "USD",
  "requests": {"total": 120, "by_channel": {"web": 80, "plugin": 30, "api": 10, "openai": 0}},
  "checks": {"total": 90, "fast": 60, "full": 30, "rejected": 2},
  "submissions": {"documents": 4, "batches": 1},
  "llm": {"tokens_in": 120000, "tokens_out": 40000, "cost_usd": 0.84},
  "limits": {"requests_per_day": 500, "llm_budget_usd_month": 10.0, "text_chars": 20000},
  "budget": {"remaining_usd": 9.16, "resets_at": "2026-12-01T00:00:00Z"},
  "rejected": {"rate_limit": 1, "budget": 1, "moderation": 0}
}
```

Only quantities, no claim text, titles or document names.

### 10.2 `GET /v1/usage/summary`

`usage:read`. Query: `from`, `to`, `group_by` (`user|provider|model|role|channel|verdict|day`,
repeatable), `format=json|csv`. Returns aggregate cards, time series and breakdowns for
tokens, costs, requests, checks, rejections, latency (median/p95), cache hit rate, queue,
provider error rate, circuit breaker state, verdict distribution, contradictions,
consistency fallbacks, moderation hits and feedback. Costs are USD. When
`Accept: text/csv` or `format=csv`, the response is `text/csv` with a header row; the
exported data contains no contents.

### 10.3 `GET /v1/usage/budget`

Returns the instance monthly ceiling, current spend, remaining amount, reset time and
whether cache-only mode is active. Available to every signed-in user in a reduced form;
`usage:read` sees instance-wide figures.

---

## 11. Device tokens

### 11.1 `POST /v1/devices`

Session-authenticated (or a bearer credential with `devices:manage`). Body:

```json
{"name": "Firefox on macOS", "permissions": ["claims:submit"]}
```

`permissions` is optional and defaults to `claims:submit`; it may never exceed the owner's
permissions. Response `201`:

```json
{
  "device": {
    "id": "dev_…",
    "name": "Firefox on macOS",
    "permissions": ["claims:submit"],
    "created_at": "…",
    "last_seen_at": null,
    "revoked_at": null
  },
  "token": "fc_dev_…"
}
```

The plaintext `token` is returned **once**. Only its hash is stored.

### 11.2 `GET /v1/devices`, `DELETE /v1/devices/{device_id}`

Own devices; `devices:manage` sees all. `DELETE` revokes immediately. The web "Connect
plugin" screen calls this endpoint after login and hands the token to the extension through
a one-time `state`; the extension stores it in its own secure storage. The exact handoff is
a frontend concern; the server never sends the token anywhere else.

### 11.3 API keys

API keys are created in the web UI (`/api/api-keys`), not through the public `/v1` surface.
The contract is the same: a permission subset, an expiry, optional quotas, prefix
`fc_live_`, hashed at rest, shown once. Keys never exceed their owner.

`GET /api/api-keys` lists the signed-in user's keys without the secret or hash.
`POST /api/api-keys` creates one and returns `{key, token}`. A key may carry an optional
`llm_budget_usd` monthly ceiling; it can only tighten the user and instance ceilings, and
the gateway returns `429 budget_exceeded` once the key's attributed spend reaches it. The
plaintext `token` is
returned only in that response. `DELETE /api/api-keys/{key_id}` sets `revoked_at` and takes
effect on the next request. All three require a browser session: an API key or device token
that calls them gets `403 session_required`, so a key cannot mint a successor after it is
revoked. Requesting a permission the user does not hold is `403 permission_denied`; an
unknown permission is `422 unknown_permission`; a past expiry is `422 invalid_expiry`.
Optional `requests_per_day`, `text_chars`, `max_file_bytes` and `max_batch_files` fields
tighten the existing user and deployment limits.

---

## 12. Internal LLM gateway

The gateway is the only path to a model. It is not part of `fcp/1` and must never be
proxied by Caddy. It is OpenAI-compatible so that LightRAG can use it with documented
configuration and stock code.

### 12.1 Endpoints

| Endpoint | Purpose |
| --- | --- |
| `POST /internal/llm/v1/chat/completions` | chat and vision (OpenAI message content, including `image_url`) |
| `POST /internal/llm/v1/embeddings` | embeddings |
| `GET /internal/llm/v1/models` | gateway aliases available to the caller |

### 12.2 Authentication and headers

- `Authorization: Bearer fc_int_…` — one key per internal consumer, from deployment
  configuration (not the public API key table). Rotating it is a restart.
- `X-FS-Consumer`: `lightrag`, `pipeline`, `render`, `moderation`, `research`. Recorded in
  usage; LightRAG's calls are attributed to `lightrag`, not to a single document.
- `X-FS-Data-Classes`: comma-separated classes carried by the call: `own_corpus`,
  `user_input`, `figure_description`, `moderation`, `search_query`.
- `X-FS-Request-Id`: opaque correlation id; echoed.
- `X-FS-Purpose`: `ingestion`, `query`, `semantic_cache`, `render`, `moderation`,
  `research_summary`. Used for the embedding lock and usage breakdown.
- Missing or invalid internal key → `401`; a public key on this path → `403`.

### 12.3 Model aliases and routing

- The operator assigns gateway aliases to roles: `fs-chat` (rendering), `fs-extract`
  (LightRAG extraction and pipeline extraction), `fs-verify`, `fs-audit`, `fs-judge`,
  `fs-embedding`, `fs-vision`, `fs-moderation`, `fs-rerank`, `fs-summary` (federation
  export summaries; optional — unassigned means `summary_unavailable`, PROTOCOL §17.7).
- LightRAG is configured statically with `fs-extract` and `fs-embedding` and never needs a
  restart when the mapping changes. A model registry change updates the gateway mapping.
- `model` in the OpenAI body is the alias. `role:<name>` is accepted as a convenience for
  the backend; unknown aliases → `404 model_not_found`.
- Vision requests require a model with tested `vision`; embeddings require a tested
  `embedding` model with the expected dimension; structured-output roles require tested
  `structured_output`; otherwise `422 model_capability_missing` with the reason.
- The data-flow policy is applied before the provider call: if a rule forbids sending the
  call's data classes to an external model, the gateway tries an allowed fallback; if none
  exists, it returns `403 data_flow_blocked`. It never silently sends to a forbidden
  provider.

### 12.4 Embedding and figure-model lock

The corpus has one embedding model and dimension. The gateway records the lock when the
first document is indexed. An embedding call whose resolved model or dimension differs is
rejected with `409 embedding_model_locked` unless the operator has started an explicit
re-index, which sets a short-lived override. The same lock applies to the vision model used
for corpus figure descriptions. Chat rendering models are not locked.

### 12.5 Budgets, usage and errors

- Every call checks the consumer's budget (user/key/instance) before dispatch and records
  a usage event with provider, model, role, consumer, tokens, cost, latency, status and
  data classes. Contents are never recorded.
- Exhausted budget → `429` with problem type `budget_exceeded` and `Retry-After`; cache hits
  remain available to the check pipeline.
- Provider timeout/5xx → retry within the configured budget, then `502 provider_unavailable`
  or `504 provider_timeout`. The circuit breaker per provider/model opens after repeated
  failures and returns `503 circuit_open` until the cooldown.
- Streaming is passed through; usage is recorded when the stream completes or is aborted.
- Errors use the OpenAI error shape.

### 12.6 Provider registry administration

`GET`/`POST /v1/config/providers`, `PATCH`/`DELETE /v1/config/providers/{provider_id}` and
`POST /v1/config/providers/{provider_id}/test` require `config:manage`; create, update,
test and delete write audit rows without the key. The API refuses to create a second
provider with an existing name with `409 provider_exists` instead of overwriting the
existing row. `DELETE` returns `204` and writes `provider_deleted`, but only while no model
record (including a gateway role binding) references the provider and no setup-wizard
setting names it; otherwise it returns `409 provider_in_use` with the references in a
`reasons` list. Historical usage events and rollups retain the provider name.

---

## 13. Limits, quotas and budgets

Defaults; role/user bounds can lower them, never raise them above the deployment cap.

| Dimension | Applies to | Default |
| --- | --- | --- |
| Requests per minute (token bucket) | `/v1` keyed surfaces | 60/min, burst 20 |
| Login attempts | failed attempts per email / all attempts per IP | 8/min / 120/min |
| TOTP and setup attempts | per user / per IP | 6/min / 10/min |
| Concurrent jobs | per user | 4 |
| Text length | check | 20,000 chars (sync 5,000) |
| File size | check/document | 20 MB |
| Image | check | 15 MB, 20 MP |
| Files per batch | document batch | 100 |
| Batch size | document batch | 200 MB |
| URLs per batch | document batch | 10,000 |
| Documents per day | document ingestion | 5,000 or 500 MB |
| Snapshots per day | v2 only | — |
| LLM budget per day/month | per user, key, instance | operator-defined, required |
| Re-check budget per day | corpus-change re-checks | operator-defined |
| Requests to `/internal` | per consumer | deployment-defined |

The unauthenticated auth surface (`/api/auth/*`, `/api/setup/*`) returns `429` with
`Retry-After` and code `rate_limited`. A correct password is never refused because failed
attempts elsewhere filled the per-email budget; only failed attempts consume it, so junk
requests cannot lock an account out. The URL-fetch and upload paths cap the request body
at the edge and in the app: 2 MB for `/api` and general `/v1`, 32 MB for a fact-check
upload or a single document upload, 220 MB for the exact document-batch upload route and
for its pre-submit estimate (`POST /v1/documents/batches/estimate` sends the same files).

Headers on every authenticated response: `RateLimit-Limit`, `RateLimit-Remaining`,
`RateLimit-Reset`. On exceed: `429`, `Retry-After`, problem type
`rate_limit_exceeded`, `budget_exceeded` or `volume_quota_exceeded`. `Cache-Control:
no-store` on authenticated responses containing user data.

---

## 14. Security requirements (all surfaces)

- **Prompt isolation:** any text that is not an operator instruction is delimited data.
  Delimiter tags (case-insensitive, including whitespace variants) and candidate-style
  `[E#]`/full-width bracket tokens are neutralised before a prompt is built, including the
  moderation prompt, candidate passages/titles and the rendering judge. Injection attempts
  are flagged (`injection_suspected`) and never obeyed; a result whose moderation carries
  the injection category never enters the shared semantic cache. Evidence IDs, verdicts, gate results and citations come from
  validated structures, never free text.
- **SSRF:** for URL inputs and document URLs, resolve the hostname exactly once, check
  every answer, and connect to the checked address (never let the client resolve again);
  IDN hostnames whose encoding is ambiguous are refused. Block private, link-local,
  loopback and cloud-metadata ranges unless explicitly allowlisted; re-check and re-pin
  every redirect; stream with a decoded-byte cap and an overall deadline.
- **Uploads:** media-type and magic-byte validation, size limits, parser bounds (page cap,
  ZIP expansion and ratio caps), an image-format allowlist plus Pillow's pixel cap, no HTML
  rendering of user content; filenames are metadata only.
- **Secrets:** API keys, device tokens and provider keys are never logged or returned after
  creation. Provider keys are encrypted at rest. No application container mounts the Docker
  socket.
- **Authorization:** every object access checks ownership/permission server side; 404 is
  used instead of 403 where existence itself is confidential (unapproved documents).
  Credential changes and device-token creation require a browser session; a device token
  is owned by one user and cannot exceed its owner or the key that minted it.
- **TLS** is mandatory for non-loopback deployments and external providers.
- **CSP** on the web app; no inline scripts from documents; `X-Content-Type-Options:
  nosniff`; `Referrer-Policy`; frame denial except the extension's own embedding.
- **Logs** contain request ids, principals (ids), routes, status, latency and usage figures,
  never content, author names, raw prompts or provider keys. Retention applies.

---

## 15. Retention and deletion

| Data | Retention |
| --- | --- |
| Check text and result | indefinite (archive), unless deleted by QS |
| Context metadata (author, URL, platform, post id) | default 90 days, configurable; redacted after expiry |
| Uploaded check file/image and fetched URL body | deleted after the result is produced, at most 24 h |
| Conversation text | user-deletable; default 90 days for chats, claims/anonymised archive remains |
| Document originals and parsed text | as long as the document is approved; kept for backup/restore |
| Usage events | 90 days; hourly/daily summaries indefinite |
| Moderation raw outputs | not stored; only categories/actions |
| Job/event records | 30 days after completion |
| Audit log | 1 year |

`GET /v1/config/retention` reports the configured periods, the rows due at the next run
and the last run; `POST /v1/config/retention/run` with `{"dry_run": true|false}` starts a
run. Both require `config:manage`; a run writes an audit entry attributed to the calling
user (the CLI run is attributed to the system). `GET /v1/config/backup` returns the
metadata the host backup script recorded; it never exposes the dump or its path. The
endpoint also requires `config:manage`. `GET /v1/config/audit/export` returns the filtered
audit rows as CSV or JSON, capped at 10,000, with secrets removed and a truncation header
when the cap applied.

Deleting a chat removes the conversation and its messages but keeps checked claims in the
archive with no author, URL or platform. QS deletion of an archive entry is soft-delete
plus an audit entry. A withdrawn document stays in provenance history for past results.

---

## 16. Versioning and compatibility

- `fcp/1` is additive. Unknown fields are ignored; unknown enum values must be treated as
  unknown, not as the nearest known value.
- Breaking changes require `/v2` or a new media type. A deprecation is announced with
  `Deprecation` and `Sunset` headers at least one release before removal.
- Model/prompt/pipeline versions are part of every result. A configuration change does not
  rewrite old results; re-checks create new result versions.
- The OpenAPI document is generated from the backend and committed to `docs/openapi.json`;
  CI fails on drift. The web and extension clients are regenerated from it.
- The public `/v1` surface is the Schemathesis target; `/api` and `/internal` are excluded
  from automatic fuzzing.

---

## 17. Federation (v2)

Federation is document exchange by pull, not live query (PURPOSE §3.16, D103). The endpoints
in this section are the v2 surface; a v1 build does not serve them and does not advertise
the capability. **No claim, result, user, usage or private key data crosses an instance
boundary**; the only key material that travels is the public signing key.
An imported document becomes verdict-bearing only through the local editorial act described
in §17.6 — either the per-document review or the peer's explicit `approval_mode = "auto"`
policy.

### 17.1 Direction and roles

Two independent flags on a peer record describe the relationship:

- `pull` — this instance syncs documents **from** that peer. The sync worker polls the
  peer's change feed; the peer sees a signed outbound GET.
- `serve` — that peer may sync documents **from this instance**. Serving is off by default
  and is enabled explicitly.

A working relationship therefore needs one side to enable `serve` and the other to enable
`pull`. Registration on one side alone does not transfer anything. There is no inbound
write and no push: a peer never calls a mutating endpoint, so a compromised peer cannot
inject rows beyond what the import path validates.

### 17.2 Peer identity

Each instance owns one Ed25519 key pair, generated at first start of a v2 build (an
existing instance generates its pair on the first start after the upgrade). The private key is
encrypted at rest with the same key that protects provider keys and is never exported,
logged or returned by an API. In a v2 build `GET /v1/instance` always publishes:

```json
"federation": {
  "protocol_version": "fcp-fed/1",
  "keys": [
    {
      "kid": "key_01J9…",
      "alg": "Ed25519",
      "public_key": "base64url…",
      "created_at": "2025-01-10T09:12:00Z",
      "retired_at": null
    }
  ]
}
```

Keys stay published even while `serve` is off, because the other side needs them to verify
the pulls it initiates. `retired_at` is set when a key leaves the overlap window. A request
signed with a key that is not listed is rejected; a key is never removed from the list
without a `retired_at`. A key fingerprint is the base64url SHA-256 of the raw public key
bytes and is what the operator compares out of band.

A peer is registered by base URL. Registration fetches `GET /v1/instance` over TLS, checks
the hostname and certificate, verifies that `federation.protocol_version` starts with
`fcp-fed/1`, and records `instance_id`, the instance document and the fingerprint of every
published key. A peer without a `federation` block, or with an incompatible major version,
is `422 unsupported_version`; `expected_fingerprint` is compared with the fingerprint of the
newest active key, and a mismatch is `409 peer_fingerprint_mismatch` with no registration. The first contact is
trust-on-first-use; the operator may confirm the fingerprint through a second channel, and
the peer detail page shows it for that purpose.

`POST /api/federation/peers/{id}/verify` re-fetches the instance document. If `instance_id`
changed, or a key that was active is gone without a rotation entry, the peer is set to
`blocked` with reason `peer_identity_changed`, an audit entry is written, and the editors
are notified. It is never unblocked automatically. Unblocking is an explicit operator
action with a note after a manual check, audited, and it does not resume the old cursor: the
peer starts a fresh walk.

**Rotation.** A new key gets a new `kid` and is published with a `created_at` at least 24 h
before the old key's `retired_at`. Both keys verify during the overlap; the old key is
retired afterwards. A request signed with a retired key is `401 signature_unknown_key`. On
`signature_unknown_key` the sync job re-fetches the instance document once and accepts the
new key set only if it is a valid rotation (every previously active key is either still
active or carries a `retired_at`); otherwise the peer is blocked. A peer that upgrades to
v2 is handled the same way: the first sync fetches its instance document instead of failing
forever.

### 17.3 Signed requests

Every request to the federation surface is signed by the caller. The signature is
independent of TLS termination, so a reverse proxy in front of either instance cannot
impersonate a peer.

Headers for the current GET-only surface:

```text
Signature-Input: sig1=("@method" "@authority" "@path" "@query");
  created=1765000000; nonce="b64…"; keyid="inst_01J8…/key_01J9…"; alg="ed25519"
Signature: sig1=:base64url…:
```

- Signed components are exactly the four above, in that order, using the RFC 9421 signature
  base with `@signature-params`. A future request with a body also signs
  `"content-digest"`, appended after `@query`; a component that is not present must not be
  listed, and the verifier rejects a signature whose component list it did not expect.
- `@authority` is verified against the instance's configured `PUBLIC_BASE_URL`, not against
  the socket address. A reverse proxy must preserve the public `Host`; the handbook states
  this. This defeats a redirected or rebinding request.
- `@path` is taken from the raw request target (percent-encoded), not from a decoded path,
  so an encoded variant of a signed path cannot verify against a different route.
- `created` is a Unix timestamp. A skew of more than 300 s is `401 signature_expired`.
- `nonce` is 16–32 random bytes, base64url. It is stored for 600 s in Redis; a repeat is
  `401 signature_replay`. If Redis is unavailable the endpoint fails closed with `503`; an
  unsigned bypass does not exist.
- `keyid` resolves to a peer record through `instance_id` and `kid`. An unknown pair is
  `401 peer_unknown`; a pair known to belong to a blocked peer is `403 peer_blocked`.
- Verification failures return the problem type, never a hint about which key exists.

### 17.4 Export API (served)

All three endpoints require a valid signature from a peer whose `serve` flag is on;
otherwise `403 export_disabled`. Responses are `application/json`.

All three accept the optional query parameter `include_interpretations` (boolean,
default `false`). With the default, documents whose `document_role` is `interpretation`
are absent from the manifest count, the change feed and the bundle endpoint (a direct
bundle request for one is `404 not_found`). With `include_interpretations=true` all
roles are served. The filter applies per export request; it is not stored on the peer.
A caller that turns it on later starts seeing interpretation changes from its current
cursor; earlier skipped changes are not replayed, so a fresh walk (no cursor) is needed
for the whole interpretation history. `document_role` is part of `FederationDocument`
and of every `FederationChange` row.

`GET /v1/federation/manifest` — what the caller may sync:

```json
{
  "instance_id": "inst_01J8…",
  "protocol_version": "fcp-fed/1",
  "corpus_version": "sha256:…",
  "document_count": 42,
  "policy": {
    "summary_max_words": 150,
    "summary_max_ratio": 0.25,
    "summary_max_verbatim_chars": 25,
    "excerpt_max_chars": 1500,
    "excerpt_max_ratio": 0.10,
    "max_page_size": 200,
    "rate_limit_per_minute": 300
  }
}
```

`GET /v1/federation/changes?cursor=<opaque>&limit=<n>` — the change feed. With no cursor
the walk starts at the first change; later calls continue from `next_cursor`.
`next_cursor` is the position after the last row of the page and is `null` only when the
page is empty, so a client that caught up keeps its position instead of re-walking the log.
`has_more` is `false` when no row follows the page. Default limit 100, maximum 200.

```json
{
  "data": [
    {
      "seq": 128,
      "document_id": "doc_01J9…",
      "version": 3,
      "state": "approved",
      "document_role": "evidence",
      "license": "CC-BY-4.0",
      "redistribution": "excerpts_only",
      "content_hash": "sha256:…",
      "changed_at": "2025-01-10T09:12:34Z",
      "deleted": false
    }
  ],
  "next_cursor": "opaque…",
  "has_more": true
}
```

- The change log is **append-only**. Rows are never pruned; the foreign key to documents
  was removed so the tombstones survive a permanent purge, and a new peer can always walk
  from the beginning. Its size is bounded by document changes, not by retrievals.
- The v2 migration seeds one row per existing document in an exportable state (`approved`,
  `indexing`, `indexed`), so the first walk is a true snapshot of the current corpus. A
  document that is already withdrawn at migration time is not seeded; there is nothing to
  withdraw on the other side.
- `seq` order equals commit order. Document state changes take a transaction-scoped
  advisory lock around the change-row insert, so a cursor can never skip a transaction that
  committed with a lower sequence. A test asserts this ordering.
- `state` is the document state at that change and `document_role` is the export role
  of the row. `deleted: true` is a tombstone for a withdrawal or a deletion and carries
  no fetchable document.
- A role change away from evidence records a tombstone in the evidence scope and then an
  interpretation-scope change, so a default peer withdraws its copy while a peer that
  includes interpretations can re-import it under the new role. A change back to evidence
  is an ordinary evidence change.
- Only changes that affect export are recorded: approval, a new version, a change of
  licence or `redistribution`, withdrawal and deletion. Parsing progress and local
  re-checks do not pollute the feed. Rows are written only for documents this instance
  owns; an imported document never appears in its own feed.
- `license` and `redistribution` are the values at that change. A receiver updates the
  metadata and applies a narrower redistribution even when the version did not change, so a
  licence change or narrowing propagates without a new bundle.
- `content_hash` is the document's current content hash, or `null` for a metadata-only
  document. When a receiver already holds that version and the hash matches, it applies the
  change row without fetching a bundle; a different hash makes it fetch and compare, and a
  conflict becomes `federation_version_conflict` (§17.6).
- The cursor is opaque and HMAC-bound to the calling `instance_id` with a key derived from
  `APP_SECRET_KEY`; rotating that secret invalidates every cursor and the next sync starts a
  fresh walk. A forged cursor or one presented by another peer is `400 invalid_cursor`. A
  cursor that is syntactically valid but beyond the current head is treated as
  `invalid_cursor`, not as "no changes".

`GET /v1/federation/documents/{document_id}` — one document bundle. Only the current
version is served; a client that saw a newer `version` in the change feed fetches again on
the next poll. There is no way to request an obsolete version.

```json
{
  "document": {"…": "Document with submitted_by null and approval.approved_by omitted"},
  "content": {
    "mode": "full_text",
    "markdown": "…",
    "sha256": "sha256:…",
    "truncated": false,
    "figures_omitted": false
  },
  "summary": {
    "text": "…",
    "kind": "generated_summary",
    "language": "de",
    "model_id": "mdl_…"
  },
  "approval": {
    "instance_id": "inst_01J8…",
    "approved_at": "2025-01-09T17:00:00Z",
    "method": "editor",
    "license_confirmed": true,
    "redistribution": "full_text"
  },
  "provenance_chain": [{"instance_id": "inst_01J8…", "approved_at": "…"}],
  "warnings": [{"code": "federation_excerpt_fallback", "message": "…"}]
}
```

Bundle warnings use the codes of §3.12 and are copied to the imported document's warnings.

Content modes:

| `redistribution` | `content.mode` | Text sent |
| --- | --- | --- |
| `metadata_only` | `metadata_only` | none (`markdown` is `null`, `summary` is `null`) |
| `excerpts_only` | `excerpt` | one contiguous passage, at most 1,500 characters and 10 % of the document's characters, plus a summary |
| `full_text` | `full_text` | the full Markdown, plus a summary |

`content.sha256` is the SHA-256 of the Markdown as sent. For `full_text` it equals the
document's `content_hash`; for an excerpt it hashes the excerpt only, and the importer
verifies the excerpt rather than the whole document.

- The excerpt is deterministic: the first passage, cut at a paragraph boundary, that stays
  within both caps. `content.truncated` is `true` when the excerpt is shorter than the
  document.
- A `full_text` document larger than `FEDERATION_MAX_DOCUMENT_BYTES` (default 10 MiB) is
  served as `excerpt` with `truncated = true` and the warning `federation_excerpt_fallback`;
  sharing less is always allowed.
- `figures_omitted` is `true` when the document has figures; v2 transfers their descriptions
  inside the Markdown but not the binary images or the peer's figure URLs. The importer
  keeps the descriptions and drops every link to a peer file endpoint, so an imported
  document never renders an image it does not host.
- The summary is governed by §17.7. `summary.kind` is always `generated_summary`, the text
  carries no quotation marks, and `summary` is `null` for `metadata_only`.
- Documents with a `via_instance_id` or a `provenance_chain` longer than one entry are
  **not exported**: `403 not_owned`. An instance never passes on what it received.
- A withdrawn or deleted document is `410 document_withdrawn`; the tombstone is the signal,
  not the bundle. An interpretation document without `include_interpretations=true` is
  `404 not_found`, the same answer as an absent document.
- The approving person's identity is never included. `approval.method` is `editor` or
  `peer_adoption`. A local direct indexing approval (§8.5) is exported as `editor` in this
  version: the protocol has no `direct` value, and the peer sees an approval by this
  instance. A future protocol version may add the distinction additively.

### 17.5 Peer management

A peer whose published `instance_id` equals this instance's own id is refused
(`409 peer_identity_conflict`), as is reusing the id of a deleted peer while imported
documents still reference it. Only explicitly approved documents enter the corpus, and a
retrieved chunk is accepted as evidence only when its source reference matches exactly and
its text is part of the approved version.

Registration, key handling, `pull`, `serve` and deletion require `federation:manage`, which
cannot be granted to a device token (the extension never manages peers).
`trust_cap` and `approval_mode` are editorial policy and may be set by `documents:review`
or `federation:manage`. All endpoints are CSRF-protected and audited with the acting user.

| Endpoint | Body | Effect |
| --- | --- | --- |
| `GET /api/federation/peers` | – | paginated peer list with status, last sync, cursor, trust cap, approval mode and flags |
| `POST /api/federation/peers` | `{"base_url": "https://…", "trust_cap": "B", "approval_mode": "review", "pull": true, "serve": false, "expected_fingerprint": null}` | fetches the instance document, records the peer, returns `201` |
| `PATCH /api/federation/peers/{id}` | `{"trust_cap": "A", "approval_mode": "auto", "pull": true, "serve": false, "note": "…"}` | updates flags; each changed policy field is audited |

`trust_cap` accepts `A`, `B`, `C` or `D`; `approval_mode` accepts `review` or `auto`.
| `POST /api/federation/peers/{id}/verify` | – | re-fetches the instance document and applies the identity rules of §17.2 |
| `POST /api/federation/peers/{id}/sync` | – (query `include_interpretations`, boolean, default `false`) | enqueues an immediate sync job |
| `DELETE /api/federation/peers/{id}?reason=…` | – | removes the registration; imported documents stay |
| `GET /api/federation/keys` | – | the instance's published signing keys with fingerprints |
| `POST /api/federation/keys/rotate` | – | creates a new active key and retires the previous one after 24 h; audited |

- `base_url` must be `https` and is fetched with the outbound timeout, retry and circuit
  breaker of §14 and the SSRF guard: private, link-local and metadata ranges are refused by
  default. Two instances on one LAN need an operator-configured CIDR allowlist
  (`FEDERATION_ALLOWED_PRIVATE_CIDRS`, empty by default); the allowlist is exact, not a
  bypass. The host is resolved once at connect time and the connection is made to the checked
  address, so a second DNS answer cannot redirect it. Redirects are never followed.
- `approval_mode` is `review` (default) or `auto`; see §17.6. Setting `auto` while the
  effective four-eyes setting is on is `409 four_eyes_required`. Turning four-eyes on later
  suspends `auto` with a warning and does not approve anything retroactively.
- `trust_cap` is an absolute grade, not a delta; it defaults to `B`, the default gate
  minimum, so a new peer cannot contribute A-graded evidence until the editor raises the
  cap deliberately. See §17.6.
- Removing a peer stops future pulls but keeps every imported document, its provenance and
  its results. To remove the content, the editor withdraws the documents normally.

### 17.6 Import and approval

A sync job (new `kind: "federation_sync"` on the existing job queue) walks one peer's change
feed and fetches each changed bundle. Scheduled syncs exclude interpretation documents;
a manual sync with `?include_interpretations=true` carries that flag in its job payload
and applies it to both `changes` and bundle fetches for that run only. The flag is never
stored on the peer: the peer's scope changes only when an operator explicitly passes the
flag. A request that coalesces into a queued job widens that queued job to include
interpretations; a request that coalesces into an already running job keeps the running
job's scope. Interpretation change rows are subject to the cursor rule of §17.4. It is
idempotent, resumes from the stored cursor, and
records `last_sync_at`, `last_cursor`, `last_error` and a consecutive-failure count. At most
one sync job runs per peer at a time; a second request coalesces into the running job. The
job re-reads the peer status before each page and each change and stops with
`peer_blocked` if the peer was blocked meanwhile; a retryable bundle-fetch failure leaves
the cursor before that document so the next run fetches it again.

For each change:

1. Fetch the bundle, verify `content.sha256` against the received Markdown and, for
   `full_text`, also against the document's `content_hash`; check the size cap. A mismatch
   aborts that document with a warning, not the whole run. A `410 document_withdrawn` during
   the fetch is applied as the tombstone of step 7.
2. Resolve the local document by `(origin_instance_id, origin_document_id)`, the duplicate
   key of §8. Compare `origin_version`: an equal or lower version with the same content hash
   changes no content, but a changed licence and a narrower `redistribution` from the
   change row are still applied.
   A higher `origin_version` creates a new `DocumentVersion` and resets the approval; a
   bundle with content continues at step 5, a `metadata_only` bundle at step 4. A
   same-version change with a different hash is an integrity error and is queued with the
   warning `federation_version_conflict`. If the local document is `withdrawn` and the
   change reports `approved` for the same `origin_version`, the document returns to the
   queue (or to `auto`, per the peer's mode) without a new version.
3. A new document is created in state `ready` when it has content (it arrives already
   parsed) and `received` when it is `metadata_only`, with `origin_instance_id`,
   `origin_document_id`, `origin_version`, `via_instance_id`, the peer's approval method
   and instance in the approval record, the peer approval time in `peer_approved_at`, and
   the provenance chain extended by the peer entry. The bundle's summary, when present, is stored as
   `peer_summary` for the editors; it is shown as a description and is never rendered as
   document text. A summary that does not match the summary schema is ignored, and an
   origin document id that is not a short safe identifier is rejected for that document
   (audited) while the run continues. Figure descriptions inside the Markdown are kept; image links and the
   peer's `figures` URLs are dropped, so an imported document never points at the peer's
   file endpoints. Its `redistribution` is the peer's value; the local policy may only
   narrow it. Imported text is untrusted data exactly like a local submission: it passes
   through the same injection flagging, prompt framing and output validation, and the
   importing instance never obeys instructions in it.
4. A `metadata_only` bundle is stored for provenance and discovery but has no content: it
   can be rejected or deleted, and `POST /v1/documents/{id}/approve` returns
   `409 no_content`. It never enters LightRAG and is never evidence. It is never `auto`.
5. Otherwise the document enters the **local approval queue** with origin instance, peer
   approval date, declared grade and effective grade. In `approval_mode = "review"` the
   usual `documents:review` flow applies.
6. In `approval_mode = "auto"` the document is approved at import: state `approved`,
   indexing enqueued, `approval.method = "peer_adoption"`, the editor who set the mode
   recorded as approver (a deleted account leaves `approved_by` null, the audit entry keeps
   the identity), and the peer's approval plus the effective grade recorded. `auto` is a
   standing editorial policy per peer, explicitly set and audited; it is the explicit
   approval required by invariant 5. It does not apply when:
   - the effective four-eyes setting is on (§8.5);
   - the bundle is `metadata_only`;
   - the document is a duplicate (§17.6, "Duplicates");
   - the effective grade is below the adoption floor: grade `B` or the instance's gate
     minimum (§2.5), whichever is stricter. A gate minimum below `B` does not lower it;
   - the peer is blocked or its identity changed during the run;
   - the document was locally rejected or withdrawn (it returns to the queue for an
     editor; adoption never overrides a local editorial decision);
   - the import carries the injection warning (`injection_suspected`).

   A refused `auto` leaves the document in the queue and records the reason on the peer's
   sync result; it never silently drops the document. Every import writes an audit row with
   the peer, the document and origin version, and whether the document was queued or
   auto-approved.
7. A tombstone withdraws the local document through the normal withdrawal path (LightRAG
   removal, bounded re-checks, provenance kept). A document that was never imported is a
   no-op. A later change row with a higher `origin_version` and state `approved` creates a
   new version and returns the document to the queue; a tombstone is not permanent.

**Source quality and the trust cap.** The peer declares a grade in the bundle; a missing or
invalid grade is treated as `D`. The effective grade is the worse of the declared grade and
the peer's `trust_cap` (`A` best, `D` worst), and the basis is stored as:

```json
{"source": "peer_declared", "declared_grade": "A", "trust_cap": "B", "peer_instance_id": "inst_…"}
```

The editor may still override the grade at approval; that records the usual
`document_override` basis and is audited. The cap is never silently raised for an already
approved document by a later peer change.

**Duplicates.** The import runs the same content-hash duplicate detection as a submission.
If a local, non-deleted document already has the same content hash, the imported document is
created in state `duplicate` with `duplicate_of` set and keeps its origin. The editor can
link or dismiss it like any duplicate; it never enters the corpus on its own. This prevents
one document that arrived both locally and through a peer from being approved twice.

**Trust cap and verdicts.** An adopted document is evidence at its effective grade, so a
document below the gate minimum cannot pass the gate. The provenance entry keeps
`peer_declared`, `trust_cap` and the origin, and every result built on it cites the
document's origin normally.

### 17.7 Redistribution enforcement

The sender decides; the receiver may only narrow. Concretely:

- `redistribution` defaults to `metadata_only` at approval, including for an unknown or
  missing licence. Changing it is an explicit, reasoned, audited operator action.
- Export re-reads the current value; there is no cached "was shareable" bit.
- Import stores the received value and the local policy may lower it (for example an
  instance that only accepts metadata), never raise it.
- A summary is generated per (document version, language, model) by the configured summary
  role, in the document's language (English when the document's language is outside the
  supported set), through the internal gateway with consumer `federation_summary` and
  charged to the instance budget, capped at 150 words and at 25 % of the document's words,
  and is checked for a verbatim span longer than 25 characters against the source. A failed check
  regenerates once; a second failure omits the summary and records the warning
  `summary_consistency_failed` — the content mode itself is unchanged. Results are cached
  per key and invalidated by a new version, a model change or a re-index.
- If no summary role is configured, no summary is generated; the bundle carries a `null`
  summary and the warning `summary_unavailable`. This never blocks the document export.
- A summary is marked `generated_summary`, is never wrapped in quotation marks, and is
  labelled as a description in the receiving UI. It is not a `Passage` and is never used as
  evidence.
- Withdrawal is propagated as a tombstone; the receiver keeps the provenance and the
  historical results, exactly as for a local withdrawal.

### 17.8 Limits, retries and errors

| Concern | Rule |
| --- | --- |
| Change page | default 100, max 200 |
| Bundle size | default cap 10 MiB; larger full-text documents fall back to an excerpt |
| Rate limit | 300 requests/minute per peer, `429 rate_limited` with `Retry-After`; the sync client honours it instead of counting it as a failure |
| Timeouts | connect 10 s, read 30 s, total 45 s |
| Retries | 3 attempts with exponential backoff and jitter on `5xx`, timeout and connection errors; never on `4xx` except `429` |
| Circuit breaker | opens after 5 consecutive failures, half-open after 5 minutes |
| Sync interval | every 15 minutes by default, configurable; `POST …/sync` forces one |
| Job recovery | a sync job that dies is retried by the existing orphan recovery; the cursor only advances after a page is fully imported |

Errors use the RFC 9457 shape of §1 and these codes: `signature_invalid`,
`signature_expired`, `signature_replay`, `signature_unknown_key`, `peer_unknown`,
`peer_blocked`, `peer_identity_changed`, `peer_fingerprint_mismatch`, `export_disabled`,
`not_owned`, `invalid_cursor`, `document_withdrawn`, `no_content`, `unsupported_version`,
`rate_limited`, `payload_too_large`, `circuit_open`. A failing peer produces a warning on the peer record
and in the admin view, never a fabricated document.

### 17.9 Operator and editor UI

- **Admin → Federation (`/admin/federation`)**: peer list with status, last sync, cursor
  position, trust cap, approval mode, fingerprint and the blocked reason; register, verify,
  sync now, edit and delete; the fingerprint is shown prominently for out-of-band
  confirmation. The page is visible to `federation:manage` and to `documents:review`;
  registration, key and direction actions require `federation:manage`.
- **Editorial queue (`/editorial`)**: imported documents carry an origin badge, the peer's
  approval date and the declared vs. effective grade. A filter separates local and imported
  submissions. The `approval_mode` and `trust_cap` controls live on the peer page and are
  available to `documents:review`; a change requires a typed confirmation, and a four-eyes
  conflict is explained before saving, not after. The admin layout admits `documents:review`
  for this one route while keeping the other admin tabs behind their own permissions.
- **Handbook**: the operator page documents registration, the mutual `serve`/`pull` flags,
  `approval_mode`, the trust cap, private-range allowlisting and what a blocked peer means.

### 17.10 Out of scope for v2

Live peer evidence (`POST /v1/evidence/query`), share links, public mode, webhooks, tier-3
web search, the Safari extension and the remaining deferred items are **not** part of v2
and have no endpoints here. Sync fields (`origin_instance_id`, `origin_document_id`,
`provenance_chain`, `redistribution`) remain stored in v1; v2 adds `origin_version`,
`via_instance_id`, `approval_method`, `peer_approved_at` and `peer_summary` in an additive
migration and backfills `origin_version` from `version`, so no content is rewritten.

### 17.11 Versioning

`fcp-fed/1` is additive: unknown fields are ignored and a missing optional field is `null`.
The manifest and the instance document carry the version; a peer refuses to register or
sync with a different major version (`422 unsupported_version`) and warns on a newer minor
it does not know. A change to the signature component list, the cursor semantics or the
meaning of an existing content mode is breaking and requires `fcp-fed/2`; adding an optional
field, a warning code or a new content mode value is additive.

Federation carries approved documents only. A bundle has no `Statement`, `FactCheckResult`
or narrative-layer analysis; those stay on the local check and archive APIs (§3.1, §4).
The statement fields `layer` and `narrative` therefore never cross this boundary. The
additive tolerance applies to the payloads that do cross it, in both directions: a receiver
ignores unknown fields on a change row, bundle, document, content, approval or summary from a
newer peer, and a payload that omits an optional field from an older peer is imported with
the field's default (for example no peer summary and no warnings). `make federation-check`
pins both directions.
