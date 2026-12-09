# Plan — Editing a user's individual permissions in the admin console

**Status:** proposal for approval. Nothing in this plan is implemented yet.
**Date:** 2026-12-09.

## 1. Goal

An operator with `users:manage` can add or remove a single permission for an existing
account under `/admin/users`, without changing that account's role and without using the
`PATCH /v1/users/{id}` API by hand.

Example: keep a user in the `researcher` role but grant `documents:submit`; or keep an
editor's role but deny `search:use`.

## 2. What already exists

| Piece | Where | State |
| --- | --- | --- |
| Per-user roles, grants and denials | `PATCH /v1/users/{user_id}` in `backend/app/api/v1/users.py` | works |
| Effective set = role templates ∪ grants − denials, intersected with the catalog | `backend/app/services/auth.py` (`effective_permissions`) | works |
| Immediate effect on open sessions, API keys and device tokens | permissions are recomputed on every request | works |
| Escalation guard (a manager cannot grant what they do not hold) | `_validate_grants` | works |
| Target guard (cannot manage an account holding rights the manager lacks) | `_assert_can_manage` | works |
| Last-admin guard | `_guard_last_admin` | works |
| `UserInfo` exposes `roles`, `permissions`, `denied_permissions`, `effective_permissions` | `backend/app/contracts/api.py` | works |
| Admin users page | `web/src/routes/admin/users/+page.svelte` | edits **one role**, limits, active flag only |
| Permission catalog exposed to the web app | — | **missing** |
| `denied_permissions` in the audit detail | `user_updated` audit row records only roles and grants | **gap** |
| Multi-role editing in the UI | the editor reads `roles[0]` and always sends `roles: [role]` | **bug** |

The feature is therefore mostly a UI and contract task; the authorisation model does not
change. Hard invariant 9 stays: the server decides, the UI only mirrors the decision.

## 3. Design

### 3.1 Three states per permission

Every permission row has one of three states:

| UI state | `permissions` | `denied_permissions` | Effect |
| --- | --- | --- | --- |
| Inherited | absent | absent | on iff a selected role grants it |
| Allow | present | absent | on, and stays on if the role is removed later |
| Deny | absent | present | off, even if a role grants it |

Initial state from `UserInfo`: `deny` if listed in `denied_permissions`; else `allow` if
listed in `permissions`; else `inherited`. If a legacy API caller set both, the UI shows
`deny` (deny wins on the server) and normalises the state on the next save.

Roles become checkboxes instead of a single-select. This fixes the multi-role bug: a user
with `["editor", "researcher"]` no longer collapses to one role when an operator saves the
form.

### 3.2 A permission catalog endpoint

The console cannot hardcode the catalog without creating a second source of truth. Add:

```
GET /v1/permissions          (session or bearer, users:manage)
200 {"data": [
  {"name": "chat:use", "roles": ["admin", "editor", "researcher", "user"]},
  {"name": "documents:review", "roles": ["admin", "editor"]},
  ...
]}
```

* Order follows `PERMISSIONS` in `backend/app/contracts/enums.py`.
* `roles` lists the templates whose definition contains the permission, in the order
  `admin, editor, researcher, user`.
* The UI derives the role list and the effective preview by inverting this map; no role
  templates are duplicated in TypeScript.
* Guarded by `users:manage`. The catalog is not secret (PROTOCOL §1.1 documents it), but it
  does not need to be anonymous.

Rejected alternatives: hardcoding the 13 permissions and four role templates in
`svelte`/TypeScript (drift, and the UI could silently disagree with the server); embedding
the catalog in `GET /v1/users` (mixes a list response with metadata and keeps OpenAPI
vague).

### 3.3 Save semantics

The form sends the complete state in one `PATCH`:

```json
{
  "roles": ["editor", "researcher"],
  "permissions": ["documents:submit"],
  "denied_permissions": ["search:use"],
  "requests_per_day": 500,
  "text_chars": 20000,
  "llm_budget_usd": 15
}
```

Limits keep today's behaviour (empty field = unchanged). Sending all three lists removes
the current partial-save surprise where the role was rewritten on every save.

### 3.4 Guards shown in the UI

* A permission the signed-in operator does not hold is visible but its control is
  disabled, with a hint ("You cannot grant or deny a right you do not hold"). The server
  still returns `403` if the client is bypassed.
* If the selected account's effective rights are not a subset of the operator's rights,
  the form is read-only and explains why (mirrors `_assert_can_manage`).
* Denying the last active administrator's rights returns `409 last_admin`; show the
  message next to the save button instead of a generic error.
* Granting a TOTP-protected permission (`users:manage`, `config:manage`,
  `methodology:manage`, `documents:review`, `quality:read`, `federation:manage`,
  `devices:manage`) to an account without TOTP shows a hint: the right is withheld until
  the user enrols.
* Editing your own account is allowed, but a short warning names the last-admin guard.

### 3.5 Two small backend tightenings

1. Reject a permission that is both explicitly granted and denied with
   `422 conflicting_permission` (the UI never sends this, but the API should not accept a
   contradictory state). Roles + denial is *not* a conflict; it is the intended mechanism.
2. Record `denied_permissions` in the `user_updated` audit detail, together with the roles
   and grants already recorded there.

## 4. Phases

### Phase 1 — Contract and backend [agent]

* Add `PermissionInfo` (`name`, `roles`) to `backend/app/contracts/api.py`.
* Add `GET /v1/permissions` in `backend/app/api/v1/users.py`, before any dynamic user
  route, guarded by `users:manage`. `admin` includes every permission, so every entry
  names it.
* Add the conflict check and the audit field described in §3.5.
* Update `PROTOCOL.md` §1.1 with the endpoint and the three-state rule.
* Regenerate `docs/openapi.json` and `web/src/lib/openapi.d.ts` (`make openapi`,
  `pnpm gen:api`).
* Add decision entry D143 in `DECISIONS.md`.

**Done when [agent]:**

* `GET /v1/permissions` returns exactly the 13 catalog permissions in catalog order, with
  the correct role templates.
* A plain user gets `403 permission_denied`; an operator gets `200`.
* `PATCH` grants and denials round-trip, including `permissions: []` and
  `denied_permissions: []` to clear them.
* The same permission in both lists returns `422 conflicting_permission`.
* The audit row for a change contains the new `denied_permissions`.
* `make openapi-check` and `make test-integration` pass.

### Phase 2 — Admin console [agent]

In `web/src/routes/admin/users/+page.svelte`:

* Load the catalog once with `listPermissions()`; show a loading/error state.
* Replace the single role `<select>` with four checkboxes (order from the catalog).
* Add a permissions fieldset: one row per catalog permission with the permission code,
  a translated label and short description, the role badges ("via editor"), and a
  three-state control (Inherited / Allow / Deny).
* Show an "Effective permissions" summary that updates live: union of the selected roles'
  templates, plus Allow, minus Deny. Server response after save is authoritative.
* Keep limits, budget and the active toggle as they are; keep the user list table, but
  add a compact `+n / −n` marker for explicit grants and denials so deviations from the
  role are visible at a glance.
* Reset the form state when the selected user changes; disable Save while busy.
* Map `403` / `409 last_admin` / `422 conflicting_permission` to the existing error area
  with actionable text.

Add `listPermissions()` to `web/src/lib/api.ts`.

**i18n** (`web/src/lib/i18n.ts`, en/de/fr/es):

* 13 permission labels and 13 one-line descriptions, taken from the "Used for" column in
  PROTOCOL §1.1. Keep the raw code visible so an operator can match the API and the audit
  log.
* UI strings: roles, permissions, inherited/allow/deny, effective summary, "cannot grant",
  "not manageable", "needs TOTP", last-admin error, save notice.
* No missing-key fallback may reach the UI; check the four catalogs before finishing.

**Done when [agent]:**

* Selecting a user with two roles shows both boxes checked; saving without a role change
  keeps both roles (regression for the current collapse bug).
* Setting a right to Allow/Deny and saving sends exactly the expected `roles`,
  `permissions` and `denied_permissions` arrays.
* The effective preview matches the server response for the seeded user.
* A delegated manager sees permissions they lack as disabled; an account they cannot
  manage is read-only.
* `pnpm check`, `pnpm build` and the extended Playwright test pass.

### Phase 3 — Tests [agent]

Backend (`backend/tests/integration/test_users.py`, new):

* catalog: exact set, order, role templates, `403` for a plain user;
* grant and deny after creation, then clearing both, with `effective_permissions` checked;
* a manager cannot grant a permission they do not hold (`403`);
* a manager cannot edit an account holding rights they lack (`403`);
* the last active admin cannot be stripped by a denial (`409 last_admin`);
* explicit grant + denial for the same permission (`422`);
* audit detail contains roles, grants and denials;
* a denial on an existing session takes effect on the next request (no re-login).

Playwright (`web/tests/e2e/admin.spec.ts`):

* extend the `USERS` fixture with a multi-role user carrying one grant and one denial;
* mock `GET /v1/permissions`;
* assert multi-role checkboxes, initial tri-state values, the live effective summary;
* intercept `PATCH /v1/users/usr_…` and assert the exact body;
* one `409 last_admin` path;
* axe: no serious or critical violations.

**Done when [agent]:** `make test-integration` and
`pnpm test:e2e admin.spec.ts` pass; the `admin-users-*` screenshots are regenerated by the
existing `capture()` call, not edited by hand.

### Phase 4 — Handbook and release notes [agent]

* New page `handbook/content/operating/users.md`: roles versus grants versus denials, the
  three states, what "inherited" means, immediate effect on existing sessions, API keys
  and device tokens (a denial applies at once; a new grant does not retroactively widen an
  existing key or device token), TOTP-protected rights, the last-admin guard, and the
  difference between rights and limits/budget.
* Add the page to the sidebar in `site/astro.config.mjs` under "Operating Fact Spreader".
* Cross-link one sentence from `handbook/content/api-keys.md`.
* `CHANGELOG.md`: new `Unreleased` section with `Added` (catalog endpoint, per-permission
  editing) and `Fixed` (multi-role collapse). A new endpoint is a minor release; the
  `VERSION` bump happens in the release commit per `docs/RELEASING.md`.

**Done when [agent]:** `make site-check` passes and the handbook page is reachable from the
sidebar.

### Phase 5 — Verification [agent] and visual check [human]

* `make verify-fast` during the work.
* Before the commit: `make verify`, `make stack-up`, `make stack-smoke`.
* Live pass on the running stack: as operator, grant one right and deny another on a
  second account, sign in as that account, confirm the menu and the API agree; remove the
  right again.
* **[human]** review the regenerated `/admin/users` screenshots (light, dark, narrow,
  wide) and the German labels.

## 5. Files expected to change

| Area | Files |
| --- | --- |
| Backend | `backend/app/contracts/api.py`, `backend/app/api/v1/users.py`, `backend/tests/integration/test_users.py` |
| Contract | `docs/openapi.json`, `web/src/lib/openapi.d.ts`, `PROTOCOL.md` |
| Web | `web/src/routes/admin/users/+page.svelte`, `web/src/lib/api.ts`, `web/src/lib/i18n.ts`, `web/tests/e2e/admin.spec.ts` |
| Docs | `docs/screenshots/phase-8/admin-users-*.png`, `handbook/content/operating/users.md`, `site/astro.config.mjs`, `handbook/content/api-keys.md`, `CHANGELOG.md`, `DECISIONS.md` |

No database migration. No change to the verdict, gate, persona or data-flow invariants.

## 6. Risks

* **Escalation through the UI.** The client could be tricked into sending broader rights.
  Mitigation: the existing server checks stay the only authority; the UI mirrors them and
  the tests cover the `403` paths.
* **Translation accuracy.** A wrong one-line description could make an operator grant the
  wrong right. Mitigation: descriptions come from PROTOCOL §1.1 and are reviewed with the
  screenshots.
* **Multi-role fix changes existing behaviour.** Saving limits no longer rewrites roles to
  one; this is the intended fix and gets a regression test and a changelog line.
* **Catalog drift.** Only the backend catalog is authoritative; the UI derives everything
  from `GET /v1/permissions`, and `web-check` guards the generated client.
* **Scope creep.** Editing clearable limits, unsaved-change warnings and custom roles are
  deliberately out of scope.

## 7. Points to confirm before starting

1. **Three-state control** (Inherited / Allow / Deny) per permission, rather than two
   checkbox lists. Recommended: the three-state control, because it makes role-granted
   rights visible and avoids contradictory states.
2. **New `GET /v1/permissions` endpoint** instead of a hardcoded catalog in the SPA.
   Recommended: the endpoint.
3. **The `+n / −n` marker** in the user table is included; drop it if the table should stay
   as narrow as today.
