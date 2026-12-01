"""The software version recorded in every result (PROTOCOL §16).

The repository-root ``VERSION`` file is the only place a release number is chosen;
``make release-check`` compares it with the tag and the packaging metadata, and the
container image copies it next to the application. Reading it here keeps the provenance
field honest: an image cannot report a version other than the one it was built from.

The module fails loudly when the file is missing. A build that cannot say which version
it is must not produce provenance.
"""

from __future__ import annotations

from pathlib import Path

_FILENAME = "VERSION"


def _read_version() -> str:
    # Repository checkout: backend/app/version.py -> <root>/VERSION.
    # Container image: /app/app/version.py with VERSION copied to /VERSION.
    here = Path(__file__).resolve()
    candidates = (Path("/") / _FILENAME, here.parents[2] / _FILENAME)
    for candidate in candidates:
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            continue
        if not value:
            raise RuntimeError(f"{candidate} is empty")
        return value
    raise RuntimeError(
        "cannot read the software version: expected VERSION at the repository root "
        "or at /VERSION in the container image"
    )


__version__ = _read_version()
