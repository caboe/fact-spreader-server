#!/usr/bin/env bash
# Back up the application database. Uploaded originals live in document_versions.raw_bytes,
# so the dump is the complete authored state; LightRAG is derived and rebuilt from approved
# documents (see docs/OPERATING.md).
set -euo pipefail
# A dump contains document content, user rows and hashed credentials. Create everything
# owner-only so a world-readable backup directory cannot leak the instance (finding M12).
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Coordinate scheduled backups with update-latest. The updater holds the same lock and
# marks its own child call so invoking this script from that flow does not deadlock.
if [[ "${FS_OPERATION_LOCK_HELD:-0}" != "1" ]] && command -v flock >/dev/null 2>&1; then
  mkdir -p .local
  exec 8>.local/maintenance.lock
  if ! flock -n 8; then
    echo "another backup or update is already running" >&2
    exit 1
  fi
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
CREATED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
BASE_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BASE_DIR"
chmod 700 "$BASE_DIR"
DIR="$BASE_DIR/$STAMP"
mkdir -p "$DIR"
chmod 700 "$DIR"

echo "dumping the application database into $DIR/app.dump"
docker compose exec -T postgres sh -ec \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' > "$DIR/app.dump"

GIT="$(git rev-parse HEAD)"
SUMMARY="$(docker compose exec -T postgres sh -ec \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select '\''documents='\'' || count(*) from documents; select '\''users='\'' || count(*) from users; select '\''raw_versions='\'' || count(*) from document_versions where raw_bytes is not null and octet_length(raw_bytes) > 0; select '\''raw_bytes='\'' || coalesce(sum(octet_length(raw_bytes)), 0) from document_versions;"')"
printf '%s\n' "$SUMMARY" > "$DIR/summary.txt"
echo "git=$GIT" >> "$DIR/summary.txt"
echo "created_at=$CREATED_AT" >> "$DIR/summary.txt"
DUMP_SHA="$(sha256sum "$DIR/app.dump" | awk '{print $1}')"
( cd "$DIR" && sha256sum app.dump summary.txt > SHA256SUMS )
chmod 600 "$DIR/app.dump" "$DIR/summary.txt" "$DIR/SHA256SUMS"
echo "backup written: $DIR"

# Best effort: the dump is complete even if the admin status cannot be updated.
DOCUMENTS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^documents=//p')"
USERS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^users=//p')"
RAW_VERSIONS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^raw_versions=//p')"
RAW_BYTES="$(printf '%s\n' "$SUMMARY" | sed -n 's/^raw_bytes=//p')"
docker compose exec -T backend python -m app.cli record-backup \
  --created-at "$CREATED_AT" \
  --documents "${DOCUMENTS:-0}" \
  --users "${USERS:-0}" \
  --raw-versions "${RAW_VERSIONS:-0}" \
  --raw-bytes "${RAW_BYTES:-0}" \
  --git "$GIT" \
  --sha256 "$DUMP_SHA" \
  >/dev/null || echo "warning: backup status not recorded (is the backend running?)" >&2
