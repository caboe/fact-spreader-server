# Fact Spreader — Phase 1
#
# The target commands are fixed in IMPLEMENT.md §1.1 and §15. `web-check` joins
# `verify` in Phase 7, when the SvelteKit app exists.
SHELL := /bin/bash
BACKEND := backend

# Keep uv and buildx state inside the workspace. This also makes the build work in
# sandboxed environments that cannot write to ~/.cache or ~/.docker.
export UV_CACHE_DIR := $(CURDIR)/.local/uv-cache
export BUILDX_CONFIG := $(CURDIR)/.local/buildx
export TESTCONTAINERS_RYUK_DISABLED := true
# Astro telemetry writes outside the workspace and is irrelevant in tests and builds.
export ASTRO_TELEMETRY_DISABLED := 1
COMPOSE := docker compose
# The development overlay (compose.dev.yml, DECISIONS D115): checkout code, live reload.
COMPOSE_DEV := $(COMPOSE) -f docker-compose.yml -f compose.dev.yml
WEB := web
SITE := site
API_KEY_FILE := .local/api-key
EVAL_API_KEY_FILE ?= .local/eval-api-key
EVAL_PREDICTIONS ?= ../tests/eval/predictions.baseline-2026-12-17-run1.jsonl \
	../tests/eval/predictions.baseline-2026-12-17-run2.jsonl \
	../tests/eval/predictions.baseline-2026-12-17-run3.jsonl
EVAL_OUT ?= ../.local/eval-live.jsonl
# Narrow a test run while iterating, e.g. PYTEST_ARGS="tests/unit/test_gate.py -k stale"
# or PYTEST_ARGS=--lf; E2E_ARGS="tests/e2e/check.spec.ts". Empty means the whole suite.
PYTEST_ARGS ?=
E2E_ARGS ?=

.PHONY: install fmt fmt-check lint typecheck test test-integration federation-check \
	migrate migrate-check \
	openapi openapi-check compose-check web-install web-check web-e2e site-install site-check \
	verify verify-fast stack-up dev-up web-dev \
	stack-down stack-logs bootstrap seed-fixtures stack-smoke spend clean \
	eval-check eval-recorded eval-live backup backup-test clean-start-test schemathesis \
	update-check update-latest \
	release-check

RELEASE_CHECK_FLAGS ?=

install:
	mkdir -p $(UV_CACHE_DIR) $(BUILDX_CONFIG)
	cd $(BACKEND) && uv sync --frozen
	cd $(WEB) && pnpm install --frozen-lockfile
	cd $(SITE) && pnpm install --frozen-lockfile --store-dir $(CURDIR)/.local/pnpm-store

fmt:
	cd $(BACKEND) && uv run ruff format .

fmt-check:
	cd $(BACKEND) && uv run ruff format --check .

lint:
	cd $(BACKEND) && uv run ruff check .

typecheck:
	cd $(BACKEND) && uv run mypy app

test:
	cd $(BACKEND) && uv run pytest -m "not integration and not live" $(PYTEST_ARGS)

test-integration:
	cd $(BACKEND) && uv run pytest -m "integration and not federation and not live" $(PYTEST_ARGS)

# Two real application instances, two databases, signed pulls and an import. The harness
# injects the transport, so it opens no socket and uses no model (IMPLEMENT_V2 §1).
federation-check:
	cd $(BACKEND) && uv run pytest -m federation -q

migrate:
	$(COMPOSE) exec -T backend alembic upgrade head

migrate-check:
	cd $(BACKEND) && uv run python -m app.tools.migrate_check

openapi:
	cd $(BACKEND) && uv run python -m app.tools.export_openapi

openapi-check:
	cd $(BACKEND) && uv run python -m app.tools.export_openapi --check

# VERSION is the release source; the check compares it with the packaging metadata, the
# OpenAPI document, the changelog and the Compose images. The release workflow adds
# RELEASE_CHECK_FLAGS="--require-tag --require-clean" (docs/RELEASING.md).
release-check:
	cd $(BACKEND) && uv run python -m app.tools.check_release $(RELEASE_CHECK_FLAGS)

compose-check:
	$(COMPOSE) config -q
	$(COMPOSE_DEV) config -q
	cd $(BACKEND) && uv run python -m app.tools.check_compose

web-install:
	cd $(WEB) && pnpm install --frozen-lockfile --store-dir $(CURDIR)/.local/pnpm-store

web-check:
	cd $(WEB) && pnpm test:unit
	cd $(WEB) && pnpm check && pnpm build
	cd $(WEB) && pnpm gen:api
	git diff --exit-code -- $(WEB)/src/lib/openapi.d.ts

web-e2e:
	cd $(WEB) && pnpm test:e2e $(E2E_ARGS)

# The SPA from source with hot reload on http://127.0.0.1:5173; /v1, /api and /healthz are
# proxied to the backend on 127.0.0.1:8000. Playwright reuses this server. The handbook and
# the Caddy edge are only in the built stack (docs/OPERATING.md, "Fast development loop").
web-dev:
	cd $(WEB) && pnpm dev

site-install:
	cd $(SITE) && pnpm install --frozen-lockfile --store-dir $(CURDIR)/.local/pnpm-store

# Build the handbook, check its links, then compose and check the public site tree.
site-check:
	cd $(SITE) && pnpm check
	cd $(SITE) && pnpm build
	cd $(SITE) && pnpm check:links
	cd $(SITE) && pnpm build:public
	cd $(SITE) && pnpm check:links:public

verify: fmt-check lint typecheck test test-integration federation-check migrate-check openapi-check compose-check web-check site-check

# The inner loop: seconds, no containers. `make verify` is still the gate before a commit.
verify-fast: fmt-check lint typecheck test openapi-check

stack-up:
	$(COMPOSE) up -d --build

# The same stack with the development overlay: backend and workers run the checkout's code
# and reload on change. `make stack-up` returns to the built images (main checkout only).
dev-up:
	$(COMPOSE_DEV) up -d --build

stack-down:
	$(COMPOSE) down

stack-logs:
	$(COMPOSE) logs -f --tail=200

# BOOTSTRAP_GATE_MIN_QUALITY=A|B|C|D sets the instance gate minimum on the CI path; unset
# keeps the default B and writes no audit row (D145).
bootstrap:
	$(COMPOSE) exec -T backend python -m app.cli bootstrap --print-api-key \
		$(if $(BOOTSTRAP_GATE_MIN_QUALITY),--gate-min-quality $(BOOTSTRAP_GATE_MIN_QUALITY)) > $(API_KEY_FILE)
	@chmod 600 $(API_KEY_FILE)
	@echo "API key written to $(API_KEY_FILE) (gitignored, mode 0600); value not printed."

seed-fixtures:
	$(COMPOSE) exec -T backend python -m app.cli seed-fixtures --approve

stack-smoke:
	cd $(BACKEND) && uv run python -m app.tools.smoke --api-key-file ../$(API_KEY_FILE)

spend:
	$(COMPOSE) exec -T backend python -m app.cli spend

retention:
	$(COMPOSE) exec -T backend python -m app.cli retention

backup:
	./scripts/backup.sh

backup-test:
	./scripts/backup-test.sh

# Read-only release inspection, then an explicitly confirmed maintenance update. These
# are host operators for a released checkout, never part of verify or a cron job.
update-check:
	./scripts/update-latest.sh --check

update-latest:
	./scripts/update-latest.sh

clean-start-test:
	./scripts/clean-start-test.sh

schemathesis:
	@test -f "$(EVAL_API_KEY_FILE)" || (echo "missing $(EVAL_API_KEY_FILE); see docs/EVALUATION.md" && exit 2)
	cd $(BACKEND) && uv run schemathesis run http://127.0.0.1:8000/openapi.json \
		--base-url http://127.0.0.1:8000 \
		-H "Authorization: Bearer $$(cat ../$(EVAL_API_KEY_FILE))" \
		--exclude-method POST --exclude-method PUT --exclude-method PATCH --exclude-method DELETE \
		--checks all --hypothesis-max-examples 20 --workers 4 --experimental=openapi-3.1

eval-check:
	cd $(BACKEND) && uv run python -m app.tools.eval --set ../tests/eval/claims.jsonl --check-only

eval-recorded:
	cd $(BACKEND) && uv run python -m app.tools.eval --set ../tests/eval/claims.jsonl \
		--predictions $(EVAL_PREDICTIONS)

eval-live:
	@test -f "$(EVAL_API_KEY_FILE)" || (echo "missing $(EVAL_API_KEY_FILE); create a key with: docker compose exec -T backend python -m app.cli create-api-key --email <admin> --name eval-live > $(EVAL_API_KEY_FILE)" && exit 2)
	cd $(BACKEND) && uv run python -m app.tools.eval --live --fresh --set ../tests/eval/claims.jsonl \
		--api-key-file ../$(EVAL_API_KEY_FILE) --out $(EVAL_OUT)

clean:
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.mypy_cache $(BACKEND)/.ruff_cache
