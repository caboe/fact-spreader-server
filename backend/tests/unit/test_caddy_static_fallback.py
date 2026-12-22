"""Caddy must not disguise a removed build chunk as the SPA shell (D165)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _caddyfile() -> str:
    return (ROOT / "deploy" / "caddy" / "Caddyfile").read_text(encoding="utf-8")


def _block(config: str, matcher: str) -> str:
    start = config.index(matcher)
    brace = config.index("{", start)
    depth = 0
    for offset in range(brace, len(config)):
        if config[offset] == "{":
            depth += 1
        elif config[offset] == "}":
            depth -= 1
            if depth == 0:
                return config[brace + 1 : offset]
    raise AssertionError(f"unclosed Caddyfile block {matcher!r}")


def test_a_missing_app_chunk_is_a_404_not_the_spa_shell() -> None:
    """An old index.html-with-200 fallback turned a stale import into a misleading 500."""
    config = _caddyfile()
    app = _block(config, "handle /_app/* {")
    immutable = _block(config, "handle /_app/immutable/* {")
    assert "file_server" in app and "try_files" not in app
    assert "file_server" in immutable and "try_files" not in immutable
    assert config.index("handle /_app/immutable/* {") < config.index("handle /_app/* {")
    assert config.index("handle /_app/* {") < config.index("\thandle {")


def test_the_shell_and_the_service_worker_are_revalidated_after_a_build() -> None:
    """The new HTML and the build-versioned worker must not be hidden by cached copies."""
    config = _caddyfile()
    spa = _block(config, "\thandle {")
    assert 'header Cache-Control "no-cache"' in spa
    assert config.index("handle /_app/* {") < config.index("\thandle {")


def test_error_responses_cannot_inherit_the_immutable_asset_header() -> None:
    """A missing-chunk 404 must not be cached for a year as immutable."""
    errors = _block(_caddyfile(), "handle_errors {")
    assert 'header Cache-Control "no-store"' in errors
