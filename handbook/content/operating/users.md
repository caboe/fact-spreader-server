---
title: User permissions
description: Change one right on an account without changing its role, and understand what each state does.
---

Every account on a Fact Spreader instance combines a **role**, explicit **grants** and
explicit **denials**. The server recomputes the effective permissions on every request, so
a change applies without asking the user to sign in again.

You need `users:manage` to edit another account. The first administrator has every
permission; a delegated manager can only hand out or take away rights they hold themselves.

## Roles, grants and denials

| Piece | Meaning |
| --- | --- |
| Role | A template that grants a fixed set of rights. The four roles are `admin`, `editor`, `researcher` and `user`. |
| Grant | One right added to the account, independent of its roles. It stays on when a role is removed. |
| Denial | One right removed from the account. It wins over every role that would grant it. |

The effective set is the union of the selected role templates and the grants, minus the
denials. A role plus a denial is the normal way to remove one right from a template; you do
not need to move the account to another role for that.

## The three states

Each permission row in **Admin → Users** has one of three states:

| State | Effect |
| --- | --- |
| **Inherited** | The right is on exactly when a selected role grants it. No explicit grant or denial is stored. |
| **Allow** | The right is on, and it stays on if the role that granted it is removed later. |
| **Deny** | The right is off, even when a role grants it. |

A permission cannot be granted and denied at the same time. The form never sends that
combination, and the API refuses it with `422 conflicting_permission`.

## Edit a user's rights

Open **Admin → Users**, choose the account in **Edit user**, and set each permission row to
**Inherited**, **Allow** or **Deny**. The **Effective permissions** summary updates as you
change roles and states; after you save, the server response is authoritative.

Some rows and controls are read-only:

- A right you do not hold is visible but its control is disabled. You cannot grant or deny
  a right you do not have, and the server returns `403` if a client bypasses the page.
- An account whose current rights are not a subset of yours cannot be edited at all. The
  page explains why instead of letting you try.
- A role whose template contains a right you do not hold cannot be added. You can still
  remove it, because that only takes rights away.

The user table marks accounts that deviate from their roles with a compact `+n / −n`
counter: `n` explicit grants and `n` explicit denials. Use it to spot accounts whose rights
no longer match their role.

## What happens to existing credentials

A denial applies to existing credentials at once, because the effective permission set is
recomputed on every request:

- **A browser session** loses the right on its next request. No new sign-in is needed.
- **An API key or device token** loses the right on its next request too.

A new grant does not widen an existing API key or device token. Those credentials store a
subset of the rights the account had when they were created; a grant only widens a browser
session. To give an existing key or device token a right it does not carry, create a new
credential with that right. The same rule applies when a role change adds rights.

Revoking a key or device token is described in [API keys](../../api-keys/).

## TOTP-protected rights

Seven rights are privileged and need an active second factor: `users:manage`,
`config:manage`, `methodology:manage`, `documents:review`, `quality:read`,
`federation:manage` and `devices:manage`. The permission row is marked **TOTP-protected**.

If you grant one of them to an account that has not enrolled TOTP, the right stays
withheld for that account's browser sessions until the user enrols. The form shows a hint
when the effective preview contains such a right for a plain account. The account can
still sign in and use its other rights.

## Direct indexing

**Direct indexing** is a per-account enablement, not a permission. It does not appear in
the permission catalog or in any role template, and the first administrator does not start
with it. The switch is in the account editor; it also needs the instance mode under
**Admin → Settings** to be on. Both are off by default and every change is audited with
the acting administrator and the time.

Turning the switch on needs `config:manage` in addition to `users:manage`; an account
manager without `config:manage` sees the switch disabled. An unchanged value is accepted
from that manager, so they can still edit a display name or a limit on an enabled account.
The table marks an enabled account with a **Direct** badge and the editor shows who
granted the flag and when.

To be usable, the account also needs:

- **`documents:submit`** to upload anything at all. A flag without that right is inert.
- **TOTP**. Direct indexing is refused for an account without an active second factor,
  including when it uses an API key or device token. The editor shows a hint when either
  is missing.

The check is account-level, not per credential. An API key or device token belonging to an
enabled, TOTP-protected account can direct-index without sending a TOTP code; a key
belonging to an account without TOTP cannot. This keeps scripted uploads possible, but it
also means a leaked key of an enabled account can direct-index without an interactive
prompt. Keep keys scoped and revoke them when a device or script is retired.

Revoking the flag, resetting TOTP or turning the instance mode off stops new direct
approvals immediately. Documents that are already approved or queued keep their index
jobs. The editorial consequences, the warning allowlist and the editorial withdrawal rule
are described in [The editorial queue](../editorial/#direct-indexing).

## The last administrator

The instance needs at least one active administrator. A save that would remove the last
active administrator's rights, deactivate the account, or deny it every right through
`denied_permissions` is refused with `409 last_admin`. The message appears next to the
save button.

You may edit your own account, and a short warning reminds you of this guard while you do.

## Rights are not limits

Permissions decide **what** an account may do. Limits and the budget decide **how much**:

| Setting | Meaning |
| --- | --- |
| Requests per day | Request ceiling for the account. |
| Text characters | Longest input the account may submit. |
| Max file bytes | Largest upload the account may submit. |
| Max batch files | Largest batch the account may submit. |
| Monthly LLM budget | Ceiling for model spend caused by the account, in USD. |

A limit can only tighten the instance policy; an operator cannot raise one through this
form beyond the deployment ceiling. An empty limit field leaves the stored value unchanged.
Role and user budgets are ceilings, not reservations: the instance budget still applies.
