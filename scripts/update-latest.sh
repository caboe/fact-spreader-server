#!/usr/bin/env bash
# Controlled upgrade of a released Linux Compose installation to the newest stable tag.
#
# The updater is deliberately not an unattended deployer: it validates an existing
# released checkout, stops writers, takes a backup, switches to released images, and
# verifies the version that is actually serving. A migration makes a database rollback
# an explicit operator decision. See docs/OPERATING.md and DECISIONS.md D170.
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
OVERRIDE_FILE="$ROOT/docker-compose.override.yml"
LOCK_FILE="$ROOT/.local/maintenance.lock"
STATE_ROOT="$ROOT/.local/update-latest"
CHECK_ONLY=0
WORKER_STOP_TIMEOUT=${UPDATE_WORKER_STOP_TIMEOUT:-21600}

CURRENT_COMPOSE=(docker compose)
TARGET_COMPOSE=()
CHECK_COMPOSE=()

OLD_COMMIT=""
OLD_TAG=""
OLD_VERSION=""
TARGET_TAG=""
TARGET_VERSION=""
TARGET_COMMIT=""
CANDIDATE_DIR=""
STATE_DIR=""
ENV_SNAPSHOT=""
BACKUP_PATH=""
DOWNTIME_STARTED=0
CHECKOUT_CHANGED=0
ENV_CHANGED=0
ACTIVATION_STARTED=0
FINISHED=0

usage() {
  cat <<'EOF'
Usage: scripts/update-latest.sh --check
       scripts/update-latest.sh

  --check    Inspect the system, target, compatibility, and image availability without
             changing the checkout, environment file, images, or services.
  --help     Show this help.

Run the mutating form from a terminal in the released checkout. It asks for explicit
confirmation after printing the plan. No database restore is performed automatically.
EOF
}

log() { printf 'update-latest: %s\n' "$*"; }
warn() { printf 'update-latest: warning: %s\n' "$*" >&2; }
die() { printf 'update-latest: error: %s\n' "$*" >&2; handle_failure 1; }

usage_error() { usage >&2; exit 2; }

parse_args() {
  while (($#)); do
    case "$1" in
      --check) CHECK_ONLY=1 ;;
      --help|-h) usage; exit 0 ;;
      *) usage_error ;;
    esac
    shift
  done
}

require_command() {
  local name=$1
  command -v "$name" >/dev/null 2>&1 || die "required command not found: $name"
}

env_read() {
  local file=$1 key=$2 line value
  ENV_VALUE=""
  ENV_COUNT=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    if [[ "$line" =~ ^[[:space:]]*${key}[[:space:]]*=(.*)$ ]]; then
      ENV_COUNT=$((ENV_COUNT + 1))
      value=${BASH_REMATCH[1]}
      value="${value#"${value%%[![:space:]]*}"}"
      value="${value%"${value##*[![:space:]]}"}"
      if [[ "$value" =~ ^\"(.*)\"$ ]] || [[ "$value" =~ ^\'(.*)\'$ ]]; then
        value=${BASH_REMATCH[1]}
      fi
      ENV_VALUE=$value
    fi
  done < "$file"
}

json_version() {
  local body=$1
  if [[ "$body" =~ \"version\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
    JSON_VERSION=${BASH_REMATCH[1]}
    return 0
  fi
  return 1
}

semver_parts() {
  local value=${1#v} major minor patch
  [[ "$value" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || return 1
  major=${BASH_REMATCH[1]}
  minor=${BASH_REMATCH[2]}
  patch=${BASH_REMATCH[3]}
  SEMVER_MAJOR=$((10#$major))
  SEMVER_MINOR=$((10#$minor))
  SEMVER_PATCH=$((10#$patch))
}

semver_gt() {
  local a=$1 b=$2 am aj ap bm bj bp
  semver_parts "$a" && am=$SEMVER_MAJOR && aj=$SEMVER_MINOR && ap=$SEMVER_PATCH || return 1
  semver_parts "$b" && bm=$SEMVER_MAJOR && bj=$SEMVER_MINOR && bp=$SEMVER_PATCH || return 1
  ((am > bm || (am == bm && (aj > bj || (aj == bj && ap > bp)))))
}

check_platform() {
  local host_os host_arch daemon_os daemon_arch daemon_name host_name endpoint compose_version
  local tool
  host_os="$(uname -s)"
  [[ "$host_os" == Linux ]] || die "this command requires a Linux host; found $host_os (the published VPS install is Linux amd64)"
  host_arch="$(uname -m)"
  case "$host_arch" in
    x86_64|amd64) ;;
    *) die "this command requires an x86-64 host; found $host_arch (published images are amd64)" ;;
  esac
  for tool in bash git make curl flock sha256sum stat hostname docker awk sed grep sort tr tail head mktemp date; do
    require_command "$tool"
  done

  [[ -z "${DOCKER_HOST:-}" ]] || die "DOCKER_HOST is set; use the local Docker daemon selected by a local context, not a remote daemon"
  command -v docker >/dev/null 2>&1 || true
  endpoint="$(docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null)" || die "cannot inspect the active Docker context"
  case "$endpoint" in
    unix://*) ;;
    *) die "the active Docker context is not a local Unix-socket daemon: $endpoint" ;;
  esac
  daemon_os_arch="$(docker info --format '{{.OSType}}/{{.Architecture}}' 2>/dev/null)" || die "cannot reach the local Docker daemon (check docker group membership)"
  IFS=/ read -r daemon_os daemon_arch <<< "$daemon_os_arch"
  [[ "$daemon_os" == linux ]] || die "the Docker daemon is not a Linux daemon: $daemon_os"
  case "$daemon_arch" in
    x86_64|amd64) ;;
    *) die "the Docker daemon is not x86-64: $daemon_arch" ;;
  esac
  host_name="$(hostname 2>/dev/null || uname -n)"
  daemon_name="$(docker info --format '{{.Name}}' 2>/dev/null)" || die "cannot read the Docker daemon name"
  [[ "$daemon_name" == "$host_name" ]] || die "Docker is not the daemon on this host ($daemon_name != $host_name); refusing to edit local files for another machine"

  compose_version="$(docker compose version --short 2>/dev/null)" || die "docker compose (v2 plugin) is required"
  compose_version=${compose_version#v}
  if [[ "$compose_version" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+) ]]; then
    if (( BASH_REMATCH[1] < 2 || (BASH_REMATCH[1] == 2 && (BASH_REMATCH[2] < 24 || (BASH_REMATCH[2] == 24 && BASH_REMATCH[3] < 4))) )); then
      die "Docker Compose 2.24.4 or newer is required; found $compose_version"
    fi
  else
    die "cannot parse Docker Compose version: $compose_version"
  fi
}

check_checkout() {
  local mode dirty actual_version
  [[ -d "$ROOT/.git" || -f "$ROOT/.git" ]] || die "run this from a Git checkout of Fact Spreader"
  cd "$ROOT"
  [[ -f "$ENV_FILE" ]] || die ".env is missing in $ROOT"
  [[ -r "$ENV_FILE" && -w "$ENV_FILE" ]] || die ".env must be readable and writable by this user"
  [[ -O "$ENV_FILE" ]] || die ".env must be owned by the user running the update; refusing to replace its owner"
  mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null)" || die "cannot read .env permissions"
  if [[ "$mode" != 600 ]]; then
    warn ".env has mode $mode; the installation guide expects 600. Continuing only after the confirmation."
  fi

  dirty="$(git status --porcelain --untracked-files=no)" || die "cannot inspect the Git working tree"
  [[ -z "$dirty" ]] || die "the tracked working tree is not clean; commit, stash, or remove your changes first"
  [[ ! -e "$ROOT/.git/rebase-merge" && ! -e "$ROOT/.git/rebase-apply" && ! -e "$ROOT/.git/MERGE_HEAD" && ! -e "$ROOT/.git/CHERRY_PICK_HEAD" ]] || die "a merge, rebase, or cherry-pick is in progress"

  OLD_COMMIT="$(git rev-parse HEAD)" || die "cannot read HEAD"
  OLD_TAG="$(git describe --tags --exact-match HEAD 2>/dev/null)" || die "HEAD is not an exact release tag; this updater only changes a released checkout"
  semver_parts "$OLD_TAG" || die "HEAD is tagged $OLD_TAG, not a stable vMAJOR.MINOR.PATCH release"
  [[ "$(git cat-file -t "refs/tags/$OLD_TAG")" == tag ]] || die "$OLD_TAG is not an annotated release tag"
  actual_version="$(tr -d '\r\n' < "$ROOT/VERSION")" || die "cannot read VERSION"
  OLD_VERSION=${OLD_TAG#v}
  [[ "$actual_version" == "$OLD_VERSION" ]] || die "HEAD tag $OLD_TAG does not match VERSION $actual_version"

  env_read "$ENV_FILE" APP_VERSION
  if (( ENV_COUNT > 1 )); then die ".env has more than one APP_VERSION line" ; fi
  if (( ENV_COUNT == 1 )); then
    [[ "$ENV_VALUE" == "$OLD_VERSION" ]] || die ".env APP_VERSION=$ENV_VALUE does not match the checked-out release $OLD_VERSION"
  else
    warn ".env has no APP_VERSION line yet; it will be added when the update is applied"
  fi
  env_read "$ENV_FILE" PUBLIC_BASE_URL
  [[ $ENV_COUNT -eq 1 && -n $ENV_VALUE ]] || die ".env needs exactly one non-empty PUBLIC_BASE_URL"
  PUBLIC_BASE_URL=${ENV_VALUE%/}
  [[ "$PUBLIC_BASE_URL" =~ ^https?://[^[:space:]]+$ ]] || die "PUBLIC_BASE_URL is not an http(s) URL"
  env_read "$ENV_FILE" GHCR_REPOSITORY
  if (( ENV_COUNT > 1 )); then die ".env has more than one GHCR_REPOSITORY line" ; fi
  GHCR_REPOSITORY=${ENV_VALUE:-caboe/fact-spreader-server}
}

health_body() {
  curl --connect-timeout 5 --max-time 15 -fsS "$1" 2>/dev/null
}

check_health() {
  local body version
  body="$(health_body "$PUBLIC_BASE_URL/healthz")" || die "the current public instance is not healthy at $PUBLIC_BASE_URL/healthz"
  json_version "$body" || die "the current /healthz response has no version"
  version=$JSON_VERSION
  [[ "$version" == "$OLD_VERSION" ]] || die "the running version ($version) does not match the checkout ($OLD_VERSION); resolve that mismatch manually"
  health_body "$PUBLIC_BASE_URL/readyz" >/dev/null || die "the current instance is not ready; fix it before updating"
  local services
  services="$(docker compose ps --status running --services 2>/dev/null)" || die "cannot inspect the current Compose services"
  local service
  for service in backend caddy lightrag postgres redis worker; do
    grep -qx "$service" <<< "$services" || die "required current service is not running: $service"
  done
}

fetch_and_choose_target() {
  local remote_tags line tag best="" changelog
  git fetch --tags origin '+refs/heads/main:refs/remotes/origin/main' >/dev/null 2>&1 || die "git fetch from origin failed"
  git show-ref --verify --quiet refs/remotes/origin/main || die "origin/main is not available after fetch"
  remote_tags="$(git ls-remote --tags --refs origin 'refs/tags/v*' 2>/dev/null)" || die "cannot list release tags on origin"
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    tag=${line##*/}
    semver_parts "$tag" || continue
    if [[ -z "$best" ]] || semver_gt "$tag" "$best"; then best=$tag; fi
  done <<< "$remote_tags"
  [[ -n "$best" ]] || die "origin has no stable vMAJOR.MINOR.PATCH release tag"
  TARGET_TAG=$best
  TARGET_VERSION=${best#v}
  TARGET_COMMIT="$(git rev-parse -q --verify "refs/tags/$TARGET_TAG^{commit}")" || die "target tag $TARGET_TAG is not present locally after fetch"
  [[ "$(git cat-file -t "refs/tags/$TARGET_TAG")" == tag ]] || die "target $TARGET_TAG is not an annotated release tag"
  git merge-base --is-ancestor "$TARGET_COMMIT" refs/remotes/origin/main || die "target $TARGET_TAG is not on origin/main"
  git merge-base --is-ancestor "$OLD_COMMIT" "$TARGET_COMMIT" || die "target $TARGET_TAG is not a descendant of the current release; refusing to switch release lines"
  [[ "$(git show "$TARGET_COMMIT:VERSION" | tr -d '\r\n')" == "$TARGET_VERSION" ]] || die "target tag and its VERSION differ"
  changelog="$(git show "$TARGET_COMMIT:CHANGELOG.md")" || die "cannot read CHANGELOG.md in $TARGET_TAG"
  grep -Fq "## [$TARGET_VERSION]" <<< "$changelog" || die "target $TARGET_TAG has no changelog section for $TARGET_VERSION"
  if [[ "$TARGET_TAG" == "$OLD_TAG" ]]; then return 2; fi
  semver_gt "$TARGET_TAG" "$OLD_TAG" || die "target $TARGET_TAG is older than the running $OLD_TAG; downgrades are not supported"
  return 0
}

make_candidate_worktree() {
  mkdir -p "$ROOT/.local"
  CANDIDATE_DIR="$(mktemp -d "$ROOT/.local/update-candidate.XXXXXX")"
  rmdir "$CANDIDATE_DIR"
  git worktree add --quiet --detach "$CANDIDATE_DIR" "$TARGET_COMMIT" || die "cannot create a temporary checkout of $TARGET_TAG"
  TARGET_COMPOSE=(
    env "APP_VERSION=$TARGET_VERSION" docker compose
    --project-directory "$ROOT"
    --env-file "$ENV_FILE"
    -f "$CANDIDATE_DIR/docker-compose.yml"
  )
  if [[ -f "$OVERRIDE_FILE" ]]; then TARGET_COMPOSE+=(-f "$OVERRIDE_FILE"); fi
}

check_resolved_images() {
  local expected_version=$1 images image prefix has_backend=0 has_edge=0 has_postgres=0
  images="$("${CHECK_COMPOSE[@]}" config --images)" || die "cannot resolve the Compose image list"
  prefix="ghcr.io/${GHCR_REPOSITORY}"
  while IFS= read -r image; do
    [[ -n "$image" ]] || continue
    case "$image" in
      "$prefix/backend:$expected_version") has_backend=1 ;;
      "$prefix/edge:$expected_version") has_edge=1 ;;
      "$prefix/postgres-age-pgvector:16-$expected_version") has_postgres=1 ;;
      redis:*@sha256:*|ghcr.io/hkuds/lightrag:*@sha256:*)
        [[ "$image" =~ @sha256:[0-9a-f]{64}$ ]] || die "image is not digest-pinned: $image"
        ;;
      *) die "unexpected service image for release $expected_version: $image (an override or a changed Compose file needs manual review)" ;;
    esac
  done <<< "$images"
  (( has_backend == 1 )) || die "resolved images have no backend:$expected_version"
  (( has_edge == 1 )) || die "resolved images have no edge:$expected_version"
  (( has_postgres == 1 )) || die "resolved images have no postgres-age-pgvector:16-$expected_version"
}

check_target_images_available() {
  local images image
  images="$("${TARGET_COMPOSE[@]}" config --images)" || die "cannot resolve the target Compose image list"
  while IFS= read -r image; do
    [[ -n "$image" ]] || continue
    if docker image inspect "$image" >/dev/null 2>&1; then continue; fi
    docker manifest inspect "$image" >/dev/null 2>&1 || die "target image is not available locally or from the registry: $image"
  done <<< "$images"
}

show_release_notes() {
  log "changes from $OLD_TAG to $TARGET_TAG:"
  git log --oneline --no-decorate "$OLD_COMMIT..$TARGET_COMMIT" | sed 's/^/  /'
  printf '\n'
  log "release notes for $TARGET_VERSION:"
  git show "$TARGET_COMMIT:CHANGELOG.md" | awk -v heading="## [$TARGET_VERSION]" '
    index($0, heading) == 1 { show=1; next }
    show && /^## \[/ { exit }
    show { print }
  '
  if ! git diff --quiet "$OLD_COMMIT" "$TARGET_COMMIT" -- deploy/caddy/Caddyfile; then
    warn "the release changes deploy/caddy/Caddyfile; compare it with your server copy before starting"
  fi
  if ! git diff --quiet "$OLD_COMMIT" "$TARGET_COMMIT" -- .env.example docker-compose.yml; then
    warn "review changed environment or Compose defaults before confirming"
  fi
}

cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -n "$CANDIDATE_DIR" && -d "$CANDIDATE_DIR" ]]; then
    git -C "$ROOT" worktree remove --force "$CANDIDATE_DIR" >/dev/null 2>&1 || true
    rm -rf "$CANDIDATE_DIR"
  fi
  exit "$rc"
}

preflight() {
  check_platform
  check_checkout
  check_health
  CHECK_COMPOSE=("${CURRENT_COMPOSE[@]}")
  "${CHECK_COMPOSE[@]}" config --quiet || die "the current Compose configuration is invalid"
  check_resolved_images "$OLD_VERSION"
  local selection=0
  fetch_and_choose_target || selection=$?
  if (( selection == 2 )); then
    log "already at the newest stable release ($OLD_TAG); nothing to do."
    exit 0
  elif (( selection != 0 )); then
    die "cannot choose the target release"
  fi
  make_candidate_worktree
  "${TARGET_COMPOSE[@]}" config --quiet || die "the target Compose configuration is invalid with the existing .env and override"
  CHECK_COMPOSE=("${TARGET_COMPOSE[@]}")
  check_resolved_images "$TARGET_VERSION"
  check_target_images_available
  log "update available: $OLD_TAG -> $TARGET_TAG"
  show_release_notes
}


snapshot_state() {
  local stamp image id
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$STATE_ROOT"
  STATE_DIR="$STATE_ROOT/$stamp-$$"
  mkdir -p "$STATE_DIR"
  chmod 700 "$STATE_ROOT" "$STATE_DIR"
  ENV_SNAPSHOT="$STATE_DIR/env.before"
  cp -p "$ENV_FILE" "$ENV_SNAPSHOT"
  chmod 600 "$ENV_SNAPSHOT"
  if [[ -f "$OVERRIDE_FILE" ]]; then cp -p "$OVERRIDE_FILE" "$STATE_DIR/docker-compose.override.before"; fi
  if [[ -r /etc/fact-spreader/Caddyfile ]]; then cp -p /etc/fact-spreader/Caddyfile "$STATE_DIR/Caddyfile.before"; fi
  printf 'old_tag=%s\nold_commit=%s\nold_version=%s\ntarget_tag=%s\ntarget_commit=%s\ntarget_version=%s\n' \
    "$OLD_TAG" "$OLD_COMMIT" "$OLD_VERSION" "$TARGET_TAG" "$TARGET_COMMIT" "$TARGET_VERSION" \
    > "$STATE_DIR/update.txt"
  : > "$STATE_DIR/images.before.tsv"
  while IFS= read -r image; do
    [[ -n "$image" ]] || continue
    id="$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null || true)"
    printf '%s\t%s\n' "$image" "$id" >> "$STATE_DIR/images.before.tsv"
  done <<< "$("${CURRENT_COMPOSE[@]}" config --images)"
  log "saved the previous release state in $STATE_DIR"
}

write_app_version() {
  local wanted=$1 tmp="$STATE_DIR/env.new" line count=0 mode
  mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null)" || die "cannot read .env permissions"
  : > "$tmp"
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    if [[ "$line" =~ ^[[:space:]]*APP_VERSION[[:space:]]*= ]]; then
      count=$((count + 1))
      if (( count > 1 )); then rm -f "$tmp"; die ".env has more than one APP_VERSION line" ; fi
      line="APP_VERSION=$wanted"
    fi
    printf '%s\n' "$line" >> "$tmp"
  done < "$ENV_FILE"
  if (( count == 0 )); then printf 'APP_VERSION=%s\n' "$wanted" >> "$tmp"; fi
  chmod "$mode" "$tmp"
  mv -f "$tmp" "$ENV_FILE"
}

pull_target_images() {
  log "pulling the target images (no containers are being replaced yet)"
  if ! "${TARGET_COMPOSE[@]}" pull; then
    die "target image pull failed; the running release was left untouched"
  fi
}

stop_update_services() {
  local ids id exit_code service services
  DOWNTIME_STARTED=1
  log "closing the edge and allowing the current worker job to finish (up to ${WORKER_STOP_TIMEOUT}s)"
  "${CURRENT_COMPOSE[@]}" stop caddy >/dev/null
  "${CURRENT_COMPOSE[@]}" stop --timeout "$WORKER_STOP_TIMEOUT" worker >/dev/null

  ids="$("${CURRENT_COMPOSE[@]}" ps -a -q worker 2>/dev/null || true)"
  while IFS= read -r id; do
    [[ -n "$id" ]] || continue
    exit_code="$(docker inspect --format '{{.State.ExitCode}}' "$id" 2>/dev/null || true)"
    if [[ "$exit_code" == 137 ]]; then
      die "a worker did not finish within the grace period; no new release has been started"
    fi
  done <<< "$ids"

  "${CURRENT_COMPOSE[@]}" stop backend lightrag >/dev/null
  services="$("${CURRENT_COMPOSE[@]}" ps --status running --services 2>/dev/null)"
  for service in backend caddy lightrag worker; do
    if grep -qx "$service" <<< "$services"; then die "service did not stop cleanly: $service" ; fi
  done
}

backup_before_update() {
  local output path
  log "writing the pre-update database backup"
  if ! output="$(FS_OPERATION_LOCK_HELD=1 make backup 2>&1)"; then
    printf '%s\n' "$output" >&2
    die "the pre-update backup failed; the old release was not replaced"
  fi
  path="$(printf '%s\n' "$output" | sed -n 's/^backup written: //p' | tail -n1)"
  [[ -n "$path" ]] || die "make backup succeeded but did not report its directory"
  if [[ "$path" != /* ]]; then path="$ROOT/$path"; fi
  [[ -s "$path/app.dump" && -s "$path/SHA256SUMS" ]] || die "backup is missing app.dump or SHA256SUMS"
  (cd "$path" && sha256sum -c SHA256SUMS >/dev/null 2>&1) || die "the backup checksum check failed"
  "${CURRENT_COMPOSE[@]}" exec -T postgres pg_restore --list < "$path/app.dump" >/dev/null 2>&1 \
    || die "the backup is not a readable PostgreSQL archive"
  BACKUP_PATH=$path
  log "backup verified: $BACKUP_PATH"
  log "copy this backup off the host now and keep it until the new release is accepted"
}

wait_for_version() {
  local url=$1 expected=$2 body i
  for ((i=0; i<45; i++)); do
    if body="$(health_body "$url")"; then
      if json_version "$body" && [[ "$JSON_VERSION" == "$expected" ]]; then return 0; fi
    fi
    sleep 1
  done
  return 1
}

wait_for_ready() {
  local url=$1 i
  for ((i=0; i<45; i++)); do
    if health_body "$url" >/dev/null; then return 0; fi
    sleep 1
  done
  return 1
}

running_services_are_complete() {
  local services service
  services="$("${CURRENT_COMPOSE[@]}" ps --status running --services 2>/dev/null)" || return 1
  for service in backend caddy lightrag postgres redis worker; do
    grep -qx "$service" <<< "$services" || return 1
  done
}

activate_target() {
  local address
  log "starting the new backend and applying migrations before the edge accepts traffic"
  "${CURRENT_COMPOSE[@]}" up -d --no-build postgres redis
  "${CURRENT_COMPOSE[@]}" up -d --no-build --wait backend

  address="$("${CURRENT_COMPOSE[@]}" port backend 8000/tcp 2>/dev/null | head -n1 | tr -d '\r')" || true
  [[ -n "$address" ]] || die "cannot determine the loopback address of the new backend"
  wait_for_version "http://$address/healthz" "$TARGET_VERSION" \
    || die "the new backend did not report version $TARGET_VERSION"

  "${CURRENT_COMPOSE[@]}" up -d --no-build --wait lightrag worker
  wait_for_ready "http://$address/readyz" || die "the new backend did not become ready before the edge was exposed"
  "${CURRENT_COMPOSE[@]}" up -d --no-build --wait caddy

  wait_for_version "$PUBLIC_BASE_URL/healthz" "$TARGET_VERSION" \
    || die "the public edge did not report version $TARGET_VERSION"
  wait_for_ready "$PUBLIC_BASE_URL/readyz" || die "the public instance is not ready after the update"
  running_services_are_complete || die "not all expected services are running after the update"
}

recover_old() {
  local ok=1
  trap - ERR INT TERM
  set +e
  cd "$ROOT"
  if [[ "$(git rev-parse HEAD)" != "$OLD_COMMIT" ]]; then
    git checkout --quiet --detach "$OLD_COMMIT" || ok=0
  fi
  if [[ -n "$ENV_SNAPSHOT" ]]; then
    cp -p "$ENV_SNAPSHOT" "$ENV_FILE" || ok=0
  fi
  if (( ok )); then
    "${CURRENT_COMPOSE[@]}" up -d --no-build || ok=0
  fi
  if (( ok )); then
    printf 'update-latest: the previous release was restored and started.\n' >&2
  else
    printf 'update-latest: automatic recovery failed; restore %s manually.\n' "${ENV_SNAPSHOT:-the saved configuration}" >&2
  fi
}

handle_failure() {
  local code=${1:-1}
  trap - ERR INT TERM
  set +e
  if (( FINISHED )); then exit "$code"; fi
  if (( ACTIVATION_STARTED )); then
    printf 'update-latest: the new backend was already being started; a migration may have run.\n' >&2
    printf 'update-latest: the database was NOT restored automatically. Manual rollback is required.\n' >&2
    "${CURRENT_COMPOSE[@]}" stop --timeout 30 caddy >/dev/null 2>&1
    "${CURRENT_COMPOSE[@]}" stop --timeout 60 worker >/dev/null 2>&1
    printf 'update-latest: stopped the new edge and workers.\n' >&2
  elif (( DOWNTIME_STARTED || CHECKOUT_CHANGED || ENV_CHANGED )); then
    recover_old
  fi
  if [[ -n "$STATE_DIR" ]]; then printf 'update-latest: previous state: %s\n' "$STATE_DIR" >&2; fi
  if [[ -n "$BACKUP_PATH" ]]; then printf 'update-latest: backup: %s\n' "$BACKUP_PATH" >&2; fi
  exit "$code"
}

on_error() { local code=$?; printf 'update-latest: unexpected command failure at line %s\n' "${1:-?}" >&2; handle_failure "$code"; }
on_signal() { printf 'update-latest: interrupted.\n' >&2; handle_failure 130; }

apply_update() {
  local confirmation
  printf '\nType the target version %s to confirm the maintenance window: ' "$TARGET_VERSION" >&2
  if ! IFS= read -r confirmation; then die "no confirmation received; no changes were made" ; fi
  [[ "$confirmation" == "$TARGET_VERSION" ]] || die "confirmation did not match; no changes were made"

  snapshot_state
  pull_target_images
  stop_update_services
  backup_before_update

  log "switching the checkout and APP_VERSION to $TARGET_TAG"
  git checkout --quiet --detach "$TARGET_TAG"
  CHECKOUT_CHANGED=1
  write_app_version "$TARGET_VERSION"
  ENV_CHANGED=1
  "${CURRENT_COMPOSE[@]}" config --quiet || die "the updated Compose configuration is invalid"

  ACTIVATION_STARTED=1
  activate_target
  FINISHED=1
  log "update complete: running $TARGET_VERSION (backup at $BACKUP_PATH)"
}

trap cleanup EXIT
trap 'on_error $LINENO' ERR
trap on_signal INT TERM

parse_args "$@"
if [[ ! "$WORKER_STOP_TIMEOUT" =~ ^[0-9]+$ ]]; then die "UPDATE_WORKER_STOP_TIMEOUT must be a whole number of seconds"; fi

if (( CHECK_ONLY )); then
  cd "$ROOT"
  preflight
  log "update check passed; no changes were made."
  exit 0
fi

mkdir -p "$ROOT/.local"
exec 9>"$LOCK_FILE"
flock -n 9 || die "another backup or update is already running"
cd "$ROOT"
preflight
apply_update
