"""The release version has one source and every mirror agrees with it (PROTOCOL §16).

`make release-check` covers the tag, the changelog and the Compose images; these tests
cover the parts that run in the regular suite, so a half-done version bump fails `make
test` before it fails a release.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from app.contracts.api import PipelineInfo
from app.version import __version__

ROOT = Path(__file__).resolve().parents[3]
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def test_the_version_file_is_semantic() -> None:
    """A release number that is not X.Y.Z cannot be tagged or compared."""
    assert SEMVER.fullmatch(__version__)


def test_the_packaging_metadata_matches_the_version_file() -> None:
    """A packaged version different from the reported one breaks provenance."""
    pyproject = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == __version__


def test_the_frontend_manifests_match_the_version_file() -> None:
    """Both JavaScript packages ship with the instance and must not drift."""
    for name in ("web", "site"):
        data = json.loads((ROOT / name / "package.json").read_text("utf-8"))
        assert data["version"] == __version__, name


def test_the_openapi_document_carries_the_version_file() -> None:
    """The committed contract is generated, so a stale version is a drift failure."""
    data = json.loads((ROOT / "docs" / "openapi.json").read_text("utf-8"))
    assert data["info"]["version"] == __version__


def test_the_pipeline_info_defaults_to_the_version_file() -> None:
    """A result that omits the version would claim a build it cannot name."""
    field = PipelineInfo.model_fields["software_version"]
    assert field.default == __version__
