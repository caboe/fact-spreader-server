# Releasing Fact Spreader

A release is an annotated Git tag on `main`, the GHCR images built from that exact commit,
and a changelog entry. The tag is the identity; the images and the GitHub release carry it.

## One source of truth

`VERSION` at the repository root is the only place the release number is chosen. These
mirrors must equal it, and `make release-check` compares all of them:

| Mirror | Why |
| --- | --- |
| `backend/pyproject.toml` | packaging metadata |
| `web/package.json`, `site/package.json` | the shipped frontend packages |
| `docs/openapi.json` | generated contract; `make openapi` rewrites it |
| `CHANGELOG.md` | the release notes are extracted from it |
| `docker-compose.yml` | `APP_VERSION` default of the application images |
| the Git tag | `v` + `VERSION` |

The backend reads `VERSION` at runtime (`backend/app/version.py`) and records it as
`software_version` in every result and in `/healthz`. That is why the version is a file and
not a build argument: the image must be able to state the build that produced a result
(`PROTOCOL.md` §16).

## Version numbers

The project is pre-1.0. Patches fix behaviour without changing a contract; minors add
fields, endpoints or capabilities; a breaking public change still needs `/v2` or a new
media type, exactly as `PROTOCOL.md` §16 requires — semver does not excuse it.

Do not reuse, move or delete a published tag. If a release is wrong, fix `main`, bump to
the next patch and release again. `latest` is never pushed; deployments pin a version.

## Checklist

Run this on a clean `main` checkout. `make release-check` is the mechanical part; the rest
is the evidence the release claims.

```bash
git switch main && git pull --ff-only
make install

# 1. Bump: edit VERSION and the three package metadata files together, add the
#    CHANGELOG section, then regenerate the contract. The handbook's install page names the
#    release in three places (`git checkout v…` twice and the `APP_VERSION` table row);
#    update them in the same commit, because a reader who copies a stale example installs
#    the release before last.
make openapi
make release-check
git commit -s -m "chore(release): prepare 0.1.0"

# 2. Evidence. These are the same gates CI runs on main.
make verify
make eval-recorded
# Optional, budgeted and only from the main checkout: make stack-smoke

# 3. Tag and publish. The workflow repeats the checks on the tag.
git tag -s v0.1.0 -m "Fact Spreader 0.1.0"
git push origin main v0.1.0
```

Tag with `-s` when a signing key exists, otherwise `-a`. The release workflow fails unless
the tag equals `v$(cat VERSION)`, the tree is clean and the commit is on `main`.

## What the workflow does

`.github/workflows/release.yml` runs on `v*` tags:

1. `make release-check RELEASE_CHECK_FLAGS="--require-tag --require-clean"`, then
   `make verify` and `make eval-recorded`. A tag that points at untested code publishes
   nothing.
2. Builds and pushes the images to GHCR with OCI labels (source, revision, version):
   - `ghcr.io/<owner>/<repo>/backend:VERSION` and `:VERSION-<shortsha>` (also runs the
     worker),
   - `ghcr.io/<owner>/<repo>/edge:VERSION` and `:VERSION-<shortsha>`,
   - `ghcr.io/<owner>/<repo>/postgres-age-pgvector:16` and `:16-VERSION`.
3. Extracts the `## [VERSION]` section from `CHANGELOG.md` and creates the GitHub release
   from it.

The Compose defaults name `caboe/fact-spreader-server`; a fork sets `GHCR_REPOSITORY` (and
the workflow publishes under the fork's own coordinates). Packages are private by default:
set the three GHCR packages to public if anonymous `docker compose pull` should work,
otherwise document `docker login ghcr.io`.

## Upgrading an instance

A release changes code and may change the schema; the backend entrypoint applies
`alembic upgrade head` on start. That makes the backup the rollback.

```bash
make backup                            # dump before the upgrade, keep it off the host
APP_VERSION=0.1.0 docker compose pull   # the released images from GHCR
APP_VERSION=0.1.0 docker compose up -d  # recreates; the entrypoint migrates
curl -k https://localhost:8443/healthz  # must report the new version
```

`make stack-up` builds from the checkout and is for development, not for running a
release: it would tag local code with the release number.

If the upgrade fails, restore the dump into the previous `APP_VERSION`. Downgrades are
tested (`make migrate-check` runs up/down/up on a disposable database) but are not a
supported rollback path.

Two changes are not reversible by restoring the database and need an explicit step in the
release notes:

- **Corpus model changes.** Embedding, extraction, vision and figure-description models are
  immutable per corpus (hard invariant 11). A release that changes one requires the
  explicit, confirmed re-index job; results produced before it are not comparable.
- **Publisher or methodology lists.** They are versioned with the release
  (`PURPOSE.md` §3.1b). Old results keep the version they recorded; a later list never
  rewrites them.

## After the release

- Confirm the images are pullable and report the right version:
  `curl -k https://localhost:8443/healthz`.
- Check the GitHub release notes render the changelog section (links, headings).
- Leave the tag and the images untouched. Corrections ship as the next patch.
