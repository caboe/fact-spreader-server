---
title: API keys
description: Create and revoke keys for scripts and integrations.
---

API keys are for programs that call Fact Spreader without a browser session, such as an
import script or a monitoring job. They are not a substitute for the device token used by
the browser extension: a device token is limited to the extension flow and cannot manage
documents or read usage.

## Create a key

Open your account menu and choose **API keys**, then **Create a key**:

1. Give the key a name that says where it is used.
2. Select only the permissions the program needs. The list is limited to your own
   permissions; a key can never have more rights than its owner.
3. Optionally set an expiry and tighter request, text, file or batch limits. A key can only
   lower the limits that already apply to your account.
4. Copy the key when it appears. The full key is shown **once**; Fact Spreader stores only
   its prefix and a hash.

The form offers only the permissions your own account holds:

![The Create a key form with a name, permission checkboxes limited to the account's rights, an expiry choice and a collapsed Limits section](assets/api-key-create.png)

Send it as a bearer token (or as `X-API-Key: fc_live_…`, which clients using the
LightRAG header convention send):

```http
Authorization: Bearer fc_live_…
```

For retrieval-only integrations such as a LightRAG-compatible RAG context source, create
the key with the **search:use** permission and point the client at
`https://<your-instance>/query`. That endpoint accepts `X-API-Key` or `Authorization:
Bearer`, answers from the approved corpus passages without generating a model answer, and
allows cross-origin browser-extension calls via CORS without listing the extension ID in
`CORS_EXTENSION_ORIGINS`. It needs `search:use`; a key limited to `claims:submit` gets
`403` there.

Keep keys out of source code, browser storage and logs. Put them in the secret store of the
program that uses them.

## Revoke a key

The **API keys** page lists your keys with their prefix, permissions, last use and expiry.
**Revoke** stops requests immediately; the audit trail keeps the key id and prefix, never
the secret.

A key cannot create another key. Only a signed-in browser session can create or revoke
keys, so revoking a leaked key also cuts off any attempt to mint a successor with it.

An operator can grant or remove a single right on your account in **Admin → Users**
without changing your role; [User permissions](../operating/users/) explains the three
states and when a change reaches an existing key.

Device tokens are tied to their owner and to the credential that created them. A signed-in
user lists and revokes only their own devices; an operator with `devices:manage` sees all.
A device token minted by a key stops working when that key is revoked or expires, and it
never holds a permission the key did not have.
