# Pinned build image for the backend and worker. Python dependencies are locked in
# uv.lock; the runtime image has no compiler or package manager writes.
FROM ghcr.io/astral-sh/uv:0.9.26 AS uv

# pyproject.toml and uv.lock both carry the project's own version, so copying them in front
# of the install would rebuild the whole dependency layer on every release bump (measured:
# 20 minutes). This stage reduces the lock to the pinned, hashed third-party requirements;
# the output does not contain the project version, so BuildKit's content check on the COPY
# below keeps the dependency layer cached until a dependency really changes (DECISIONS D115).
FROM python:3.12.9-slim-bookworm AS requirements
COPY --from=uv /uv /bin/
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv export --frozen --no-dev --no-emit-project --no-header --format requirements-txt \
        -o /requirements.txt

FROM python:3.12.9-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY --from=uv /uv /uvx /bin/

COPY --from=requirements /requirements.txt ./requirements.txt
# Large wheels (lingua) can outlast uv's default HTTP timeout on a slow link. The
# BuildKit cache keeps downloaded wheels across rebuilds. The requirements carry hashes,
# so uv verifies every wheel against the lock.
ARG UV_HTTP_TIMEOUT=600
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
    uv venv /app/.venv --python /usr/local/bin/python3.12 \
    && UV_HTTP_TIMEOUT=$UV_HTTP_TIMEOUT uv pip sync --python /app/.venv/bin/python \
        --require-hashes requirements.txt

# The release version is read from this file at runtime (app/version.py). It is copied
# after the dependency layer so a version bump does not rebuild the wheels.
COPY VERSION /VERSION
COPY backend/pyproject.toml backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY methodology /methodology
COPY tests/fixtures/corpus /tests/fixtures/corpus
COPY PERSONAS.md /PERSONAS.md
RUN chmod -R a+rX /methodology /tests/fixtures/corpus /PERSONAS.md

RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && chmod 0644 pyproject.toml alembic.ini \
    && chmod 0444 /VERSION \
    && chmod -R a+rX app alembic

USER app

EXPOSE 8000

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
