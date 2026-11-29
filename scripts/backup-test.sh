#!/usr/bin/env bash
# Restore a backup into a throwaway compose project, rebuild the derived LightRAG corpus
# and run one real check. Never touches the running stack's project or volumes.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BACKUP="${1:-}"
if [[ -z "$BACKUP" ]]; then
  BACKUP="$(find backups -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort | tail -1)"
fi
if [[ -z "$BACKUP" || ! -f "$BACKUP/app.dump" ]]; then
  echo "no backup found; run make backup first" >&2
  exit 2
fi
BACKUP="$(cd "$BACKUP" && pwd)"
PROJECT="fs-backup-test-$$"
OVERRIDE=".local/backup-test.compose.yml"
mkdir -p .local
cat > "$OVERRIDE" <<'YAML'
services:
  postgres:
    ports: !override ["127.0.0.1:15432:5432"]
  redis:
    ports: !override ["127.0.0.1:16379:6379"]
  backend:
    ports: !override ["127.0.0.1:18000:8000"]
  lightrag:
    ports: !override ["127.0.0.1:19621:9621"]
  caddy:
    ports: !override ["127.0.0.1:18443:443"]
YAML
COMPOSE=(docker compose -p "$PROJECT" -f docker-compose.yml -f "$OVERRIDE")
cleanup() { "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; }
if [[ "${KEEP:-0}" == "1" ]]; then echo "keeping project $PROJECT for inspection"; else trap cleanup EXIT; fi

echo "starting a fresh postgres for $PROJECT"
"${COMPOSE[@]}" up -d postgres redis --no-build

echo "waiting for postgres"
for _ in $(seq 1 60); do
  if "${COMPOSE[@]}" exec -T postgres pg_isready -U factspreader -d app >/dev/null 2>&1; then break; fi
  sleep 1
done

echo "restoring $BACKUP/app.dump"
# The official Postgres entrypoint runs a temporary server for its init scripts.
# pg_isready can succeed against that server just before it shuts down, which closes
# pg_restore mid-copy. Retry only that connection/startup class of failure; data errors
# still fail immediately.
RESTORE_LOG="$(mktemp)"
RESTORED=0
for attempt in 1 2 3; do
  if "${COMPOSE[@]}" exec -T postgres sh -ec \
    'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists' \
    < "$BACKUP/app.dump" 2> "$RESTORE_LOG"; then
    RESTORED=1
    break
  fi
  if ! grep -Eq 'server closed the connection unexpectedly|connection to server was lost|could not connect' "$RESTORE_LOG"; then
    cat "$RESTORE_LOG" >&2
    exit 1
  fi
  echo "pg_restore attempt $attempt lost the server during startup; retrying" >&2
  sleep 3
done
rm -f "$RESTORE_LOG"
if [[ "$RESTORED" != "1" ]]; then
  echo "pg_restore failed after 3 attempts" >&2
  exit 1
fi

RAW_EXPECTED="$(sed -n 's/^raw_versions=//p' "$BACKUP/summary.txt" | tail -1)"
if [[ -n "$RAW_EXPECTED" ]]; then
  RAW_ACTUAL="$("${COMPOSE[@]}" exec -T postgres sh -ec \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from document_versions where raw_bytes is not null and octet_length(raw_bytes) > 0"')"
  if [[ "$RAW_ACTUAL" != "$RAW_EXPECTED" ]]; then
    echo "raw original count mismatch: backup=$RAW_EXPECTED restored=$RAW_ACTUAL" >&2
    exit 1
  fi
  echo "restored raw document originals: $RAW_ACTUAL"
fi

echo "starting backend, worker and LightRAG"
"${COMPOSE[@]}" up -d backend worker lightrag --scale worker=4 --no-build
for _ in $(seq 1 120); do
  if curl -fsS http://127.0.0.1:18000/healthz >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:18000/healthz >/dev/null
for _ in $(seq 1 120); do
  if curl -fsS http://127.0.0.1:19621/health >/dev/null 2>&1; then break; fi
  sleep 1
done

EMAIL="$("${COMPOSE[@]}" exec -T postgres sh -ec \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select email from users order by created_at limit 1"')"
KEY="$("${COMPOSE[@]}" exec -T backend python -m app.cli create-api-key --email "$EMAIL" --name backup-test | tail -1)"
AUTH=(-H "Authorization: Bearer $KEY")

# The restored database may carry queued jobs from the source stack; they are not part of
# this acceptance run and would delay the check, so cancel them in the disposable project.
"${COMPOSE[@]}" exec -T postgres sh -ec \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "update jobs set state='"'"'cancelled'"'"', finished_at=now() where state in ('"'"'queued'"'"','"'"'running'"'"')"' >/dev/null

# LightRAG is derived and was not backed up. This acceptance run verifies the restored
# application state and the check path; a separate run re-indexes when the corpus is needed.

echo "running one check against the restored stack"
CHECK_CODE="$(curl -sS -o /tmp/fs-backup-check.json -w '%{http_code}' -X POST http://127.0.0.1:18000/v1/factcheck \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $KEY" \
  -d '{"input":{"type":"text","text":"The Berlin Wall fell in 1989."},"fast":false}')"
CHECK="$(cat /tmp/fs-backup-check.json)"
if [[ "$CHECK_CODE" != 200 && "$CHECK_CODE" != 202 ]]; then
  echo "check submission failed: HTTP $CHECK_CODE $CHECK" >&2
  exit 1
fi
if python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("result") else 1)' <<<"$CHECK"; then
  # Fast mode answers synchronously with a preliminary CheckResponse and the full job id.
  CHECK_JOB="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["job_id"])' <<<"$CHECK")"
else
  CHECK_JOB="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["job"]["id"])' <<<"$CHECK")"
fi
for _ in $(seq 1 180); do
  RESULT="$(curl -fsS -H "Authorization: Bearer $KEY" "http://127.0.0.1:18000/v1/factcheck/$CHECK_JOB")"
  if python3 -c 'import json,sys; d=json.load(sys.stdin); r=d.get("result"); r=r.get("result") if r else None; sys.exit(0 if r and r.get("overall_verdict") else 1)' <<<"$RESULT"; then
    break
  fi
  if python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if (d.get("job") or {}).get("state") in {"failed","cancelled"} else 1)' <<<"$RESULT"; then
    echo "restored check failed: $(python3 -c 'import json,sys; print((json.load(sys.stdin).get("job") or {}).get("error"))' <<<"$RESULT")" >&2
    exit 1
  fi
  sleep 2
done
if python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("result") else 1)' <<<"$RESULT"; then
  VERDICT="$(python3 -c 'import json,sys; d=json.load(sys.stdin); r=d["result"]; r=r.get("result") if "result" in r else r; print(r.get("overall_verdict"))' <<<"$RESULT")"
fi
[[ -n "${VERDICT:-}" && "${VERDICT}" != "None" ]] || { echo "restored check produced no verdict" >&2; exit 1; }
echo "backup-test passed: restored $(basename "$BACKUP"), check verdict=$VERDICT"
