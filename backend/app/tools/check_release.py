"""Fail when the release version disagrees with the tree (docs/RELEASING.md).

`VERSION` is the only place a release number is chosen; the packaging metadata, the
committed OpenAPI document, the Compose defaults and the changelog are mirrors of it.
This check compares all of them plus, during a release, the Git tag and a clean tree, so
a version bump cannot ship half-applied. It runs in the release workflow and by hand.

Why not a version from the tag at build time: the backend records its software version in
every result (PROTOCOL §16), so the value must be readable inside the image without Git.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml

from app.version import __version__

ROOT = Path(__file__).resolve().parents[3]
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
IMAGE_ROOT = "ghcr.io/${GHCR_REPOSITORY:-caboe/fact-spreader-server}"


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)


def _json_version(path: Path) -> str:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return str(data.get("version", ""))


def _collect(require_tag: bool, require_clean: bool) -> list[str]:
    errors: list[str] = []
    if not SEMVER.match(__version__):
        errors.append(f"VERSION {__version__!r} is not a semantic version")

    if (ROOT / "VERSION").read_text(encoding="utf-8").strip() != __version__:
        errors.append("VERSION does not match the imported app.version.__version__")

    pyproject = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text("utf-8"))
    expected = {
        "backend/pyproject.toml": str(pyproject["project"]["version"]),
        "web/package.json": _json_version(ROOT / "web" / "package.json"),
        "site/package.json": _json_version(ROOT / "site" / "package.json"),
    }
    for name, found in expected.items():
        if found != __version__:
            errors.append(f"{name} says {found!r}, VERSION says {__version__!r}")

    openapi = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    if openapi["info"]["version"] != __version__:
        errors.append(f"docs/openapi.json says {openapi['info']['version']!r}; run `make openapi`")

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{__version__}]" not in changelog:
        errors.append(f"CHANGELOG.md has no section '## [{__version__}]'")

    expected_images = {
        "backend": f"{IMAGE_ROOT}/backend:${{APP_VERSION:-{__version__}}}",
        "worker": f"{IMAGE_ROOT}/backend:${{APP_VERSION:-{__version__}}}",
        "caddy": f"{IMAGE_ROOT}/edge:${{APP_VERSION:-{__version__}}}",
        "postgres": f"{IMAGE_ROOT}/postgres-age-pgvector:16-${{APP_VERSION:-{__version__}}}",
    }
    compose: dict[str, Any] = yaml.safe_load(
        (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    services: dict[str, Any] = compose.get("services") or {}
    for service, image in expected_images.items():
        actual = str((services.get(service) or {}).get("image", ""))
        if actual != image:
            errors.append(
                f"docker-compose.yml service {service!r} uses {actual!r}, expected {image!r}"
            )

    tag = _git("describe", "--tags", "--exact-match", "HEAD")
    if tag.returncode == 0:
        name = tag.stdout.strip()
        if name != f"v{__version__}":
            errors.append(f"HEAD is tagged {name!r}, expected v{__version__!r}")
    elif require_tag:
        errors.append(f"HEAD has no exact tag; expected v{__version__!r}")

    if require_clean:
        status = _git("status", "--porcelain")
        if status.returncode != 0:
            errors.append("git status failed; cannot prove a clean tree")
        elif status.stdout.strip():
            errors.append("the working tree is not clean")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the release version and its mirrors")
    parser.add_argument(
        "--require-tag", action="store_true", help="fail unless HEAD is tagged vVERSION"
    )
    parser.add_argument(
        "--require-clean", action="store_true", help="fail unless the tree is clean"
    )
    args = parser.parse_args()
    errors = _collect(require_tag=args.require_tag, require_clean=args.require_clean)
    if errors:
        print("release check failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        raise SystemExit(1)
    tag = _git("describe", "--tags", "--exact-match", "HEAD")
    tag_text = tag.stdout.strip() if tag.returncode == 0 else "not tagged"
    print(f"release check passed: {__version__} ({tag_text})")


if __name__ == "__main__":
    main()
