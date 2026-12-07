# Federation live check (release gate)

This is the Phase 4 release gate from `IMPLEMENT_V2.md`: two independently operated
instances, two hosts, one document each way, `review` and `auto`, inside the approved
budget (USD 1.00, hard stop USD 2.00). `make federation-check` covers the protocol in
process; this check covers two real HTTP instances, TLS, clocks, databases and the worker.

Do not tag `v0.2.0` until the acceptance table at the end is filled in.

## Prerequisites

- Two hosts, A and B, each running the release candidate (or a build from `main`) at a
  public HTTPS address. `curl -s "$FED_A/v1/instance"` must show `"protocol_version":
  "fcp-fed/1"` and at least one key.
- An admin API key on each host (UI → API keys, or `make bootstrap`). Export them as
  `KEY_A` and `KEY_B`; never put them in shell history on a shared host.
- Both clocks synchronised (NTP). A skew over five minutes is rejected.
- A second channel to compare fingerprints: a signed message, a phone call, or the
  operator console of the other host.
- `curl` and `jq` on the machine that runs the commands (your laptop, not necessarily A).

```bash
export FED_A=https://a.example.org
export FED_B=https://b.example.org
export KEY_A=fc_live_...
export KEY_B=fc_live_...
API_A=(-H "Authorization: Bearer $KEY_A")
API_B=(-H "Authorization: Bearer $KEY_B")
```

Every `/api` call below uses an API key; the `/v1/federation` export endpoints are signed by
the instances themselves and are never called with the key by hand.

## 1. Fingerprints and registration

Read B's fingerprint from B's public instance document:

```bash
curl -fsS "$FED_B/v1/instance" | jq -r '.federation.keys[] | select(.retired_at == null) | .public_key' \
  | while read -r key; do
      python3 -c 'import base64,hashlib,sys; raw=base64.urlsafe_b64decode(sys.argv[1]+"="*(-len(sys.argv[1])%4)); print(base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode())' "$key"
    done
```

Compare that fingerprint out of band with B's operator. Register B on A **with** the
fingerprint; registration refuses a mismatch:

```bash
curl -fsS -X POST "$FED_A/api/federation/peers" "${API_A[@]}" \
  -H 'Content-Type: application/json' \
  -d "{\"base_url\":\"$FED_B\",\"expected_fingerprint\":\"<fingerprint>\",\"pull\":true}" | jq .
```

Register A on B with `serve` (B allows A to pull from it):

```bash
curl -fsS -X POST "$FED_B/api/federation/peers" "${API_B[@]}" \
  -H 'Content-Type: application/json' \
  -d "{\"base_url\":\"$FED_A\",\"expected_fingerprint\":\"<A fingerprint>\",\"serve\":true}" | jq .
```

Check both cards: A's peer for B has `pull: true` and `serve: false`; B's peer for A has
`serve: true`. Confirm the displayed fingerprints match the ones you compared.

## 2. One document each way

On B, submit and approve one document with full text. Use a licence you are allowed to
share; the text needs at least 20 words so the summary cap is meaningful.

```bash
DOC_B=$(curl -fsS -X POST "$FED_B/v1/documents" "${API_B[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"input":{"type":"text","text":"Housing costs in the sample city rose faster than incomes between 2015 and 2025. The statistics office reports a 32 percent increase in rents and a 12 percent increase in wages over the same period, with the gap widening after 2021."},"metadata":{"title":"Live check B document","publisher":"Live check","license":"CC-BY-4.0","language":"en","redistribution":"full_text"}}' \
  | jq -r '.document.id')
curl -fsS -X POST "$FED_B/v1/documents/$DOC_B/approve" "${API_B[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"license_confirmed":true,"redistribution":"full_text","source_quality":"A","note":"live check"}' | jq '.state'
```

Wait until `GET "$FED_B/v1/documents/$DOC_B"` shows `indexing` or `indexed` (the worker
indexes it), then sync A:

```bash
PEER_A=$(curl -fsS "$FED_A/api/federation/peers" "${API_A[@]}" | jq -r '.data[0].id')
curl -fsS -X POST "$FED_A/api/federation/peers/$PEER_A/sync" "${API_A[@]}" | jq .
sleep 10
curl -fsS "$FED_A/api/federation/peers" "${API_A[@]}" | jq '.data[0] | {last_sync_at,cursor_position,last_error}'
curl -fsS "$FED_A/v1/review/queue?origin=imported&state=all" "${API_A[@]}" \
  | jq '.data[] | {id,title,origin_instance_id,origin_version,peer_approved_at,source_quality,source_quality_basis,peer_summary}'
```

Approve the imported document on A. Its citation must show B as the origin:

```bash
DOC_A_IMPORTED=$(curl -fsS "$FED_A/v1/review/queue?origin=imported&state=all" "${API_A[@]}" | jq -r '.data[0].id')
curl -fsS -X POST "$FED_A/v1/documents/$DOC_A_IMPORTED/approve" "${API_A[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"license_confirmed":true,"redistribution":"full_text","source_quality":"B","note":"live check import"}' \
  | jq '{state,approval,source_quality,origin_instance_id}'
```

For the reverse direction, register A on B with `pull` and B on A with `serve`, then submit
and approve a document on A and repeat the sync and queue steps on B.

## 3. Metadata-only refusal

On B, approve a second document with `"redistribution":"metadata_only"`. Sync A and open
the imported entry: it has state `received`, `federation_no_content` and no text. Approving
it must fail:

```bash
DOC_META=$(curl -fsS "$FED_A/v1/review/queue?origin=imported&state=all" "${API_A[@]}" \
  | jq -r '.data[] | select(.state == "received") | .id' | head -1)
curl -sS -o /tmp/no-content.json -w '%{http_code}\n' -X POST "$FED_A/v1/documents/$DOC_META/approve" "${API_A[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"license_confirmed":true,"redistribution":"metadata_only","source_quality":"B"}'
jq . /tmp/no-content.json   # 409, code "no_content"
```

## 4. Adoption and withdrawal

On A, switch the peer to `auto` with a note and a typed confirmation (the API only needs the
note and the mode):

```bash
curl -fsS -X PATCH "$FED_A/api/federation/peers/$PEER_A" "${API_A[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"approval_mode":"auto","note":"release gate"}' | jq '{approval_mode,approval_mode_by,auto_suspended}'
```

Approve another full-text document on B, sync A, and confirm it arrived approved with
`approval.method = peer_adoption`, the acting editor and B's approval time. Then withdraw
that document on B (`POST /v1/documents/{id}/withdraw` with a reason), sync A and confirm the
imported document is `withdrawn` while its origin is kept.

## 5. Rotation and limits

Rotate A's key in the console (**Admin → Federation → Signing keys**, or
`POST /api/federation/keys/rotate` as `federation:manage`). Both keys must be published in
`GET "$FED_A/v1/instance"`; the old one has a `retired_at` 24 hours ahead. Trigger a sync
from B to A: B refreshes A's key set on the first signed request and the sync succeeds.
Within 24 hours the old key still verifies; after it, it is `401 signature_unknown_key`.

A peer that exceeds 300 requests per minute receives `429 rate_limited` with `Retry-After`.
The sync client honours it and does not count it as a failure; five consecutive failures
pause that peer for five minutes (`circuit_open`).

## 0.2.0 local acceptance (documented deviation)

The 0.2.0 gate was run on 2026-12-07 as two independent Compose instances on one development
host, each exposed over a public HTTPS Cloudflare quick tunnel, so the production VPS stayed
clean. The operator accepted the deviation: the run covers real HTTP, public TLS/DNS, two
databases, two key pairs and the real worker, but not two physical hosts or independent
clocks. The evidence is in `docs/FEDERATION_LOCAL_ACCEPTANCE.md`; the decision is D116.
A later release should use two hosts again unless the operator repeats this decision.

## Acceptance

The table below records the 2026-12-07 local run. A later release should fill it from two
hosts.

| Check | Result |
| --- | --- |
| Fingerprints compared out of band, both registrations accepted | Passed. B `_5k8zS3MOoRZ4nAXJnbEf2fHze00vaYJRKsrPj6ChC4`; A `m0Rxv8RcpVVl1vFYgDnfea0DAX0tCEro9ZH4_3Oumnk`; both peers `active` with `review`, trust cap B. |
| A imported B's full-text document; origin and peer approval visible | Passed. B `doc_01M986WTYY8M05VCC6J3SXQF0K` → A `doc_01M986Y04GDXWAA0DM9C2PG5CC`; origin B, origin version 1, peer approval `2026-12-07T12:15:53.032798Z`, declared A/effective B; locally approved and indexed. |
| Approving the metadata-only import returned `409 no_content` | Passed. A `doc_01M986ZA6NDRPZ0KHJCPN1FKTX` was `received`; approve returned 409 with `no_content`. |
| B imported A's document (reverse direction) | Passed. A `doc_01M987501G19QAG7W9WS5A5X6D` → B `doc_01M9875PDX33MRQ5JP0DJJZMJG`; approved and indexed. |
| `auto` approved an import with `peer_adoption` and the acting editor | Passed. B `doc_01M986ZQ7QN6HSKKE809BNB5BQ` → A `doc_01M9870AZQAK7KJ232DJX65J1F`; `approval.method=peer_adoption`, acting editor `usr_01M986REP02KVWK46G44N3AKRX`, peer approval B. |
| Withdrawal on the origin withdrew the import | Passed after fix `29c43c3`. The first sync returned `index_removal_unavailable`; after the worker fix A `doc_01M9870AZQAK7KJ232DJX65J1F` became `withdrawn` with its origin kept. Repeated on the final image with B `doc_01M987BZSARDCX91ZJZ6656ZCV` → A `doc_01M987CXV9XQJS3YCDDS6FHE7V`. |
| Rotation: two keys published, sync still works, old key valid during overlap | Passed. A old `key_01M986REQWN03K1WY4S3HYGE9G` retired `2026-12-08T12:21:00.781148Z`, new `key_01M9876GQD3130094TY5TYPFH5`; B refreshed both; a request signed with the old key returned 200; final syncs clean. |
| Spend stayed below USD 1.00 (report the actual sum) | Passed. A `$0.015828`, B `$0.021411`, total `$0.037239`. |
| Two-host check accepted by the operator | Accepted as a documented local two-instance deviation (one host; public HTTPS via two quick tunnels). The production VPS stayed clean. See `docs/FEDERATION_LOCAL_ACCEPTANCE.md` and D116. |

The tested code is `29c43c3`; the release is `v0.2.0` (tagged 2026-12-07), and the release
workflow published the images.

Only after the table is accepted: bump nothing else, tag the release commit (the tested
code is `29c43c3`; the acceptance commit adds documentation), push the tag and let the
release workflow publish the images.
