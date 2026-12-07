"""Static safety checks on the Compose files (AGENTS.md image pins, no Docker socket).

``docker-compose.yml`` is the production stack. ``compose.dev.yml`` is the development
overlay (DECISIONS D115); it is checked more strictly because its only job is to run the
checkout's code in the existing backend and worker containers: it may set ``command`` and
read-only bind mounts from inside the repository, and nothing else. That keeps the overlay
from quietly changing images, ports, users, secrets or privileges.
"""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

DEV_OVERLAY_SERVICES = frozenset({"backend", "worker"})
DEV_OVERLAY_KEYS = frozenset({"command", "volumes"})


def check_production(data: dict[str, Any]) -> list[str]:
    services = data.get("services") or {}
    errors: list[str] = []
    for name, service in services.items():
        image = service.get("image")
        if image:
            if image.endswith(":latest"):
                errors.append(f"{name}: image uses :latest")
            last = image.rsplit("/", 1)[-1]
            if ":" not in last:
                errors.append(f"{name}: image {image!r} has no pinned tag")
        for volume in service.get("volumes") or []:
            text = str(volume)
            if "/var/run/docker.sock" in text:
                errors.append(f"{name}: mounts the Docker socket")
        if service.get("privileged"):
            errors.append(f"{name}: privileged container")
        if service.get("network_mode") == "host":
            errors.append(f"{name}: host network")
    lightrag = services.get("lightrag", {}).get("image", "")
    if lightrag != "ghcr.io/hkuds/lightrag:v1.5.0":
        errors.append(f"lightrag image must be pinned to v1.5.0, got {lightrag!r}")
    for name in ("backend", "worker"):
        build = services.get(name, {}).get("build") or {}
        if build.get("context") != "." or build.get("dockerfile") != "backend/Dockerfile":
            errors.append(f"{name}: expected root context and backend/Dockerfile")
    return errors


def _dev_volume_errors(name: str, volume: object) -> list[str]:
    if not isinstance(volume, str):
        return [f"dev {name}: volume {volume!r} must use the short 'src:dst:ro' syntax"]
    parts = volume.split(":")
    if len(parts) != 3 or parts[2] != "ro":
        return [f"dev {name}: volume {volume!r} must be a read-only bind mount"]
    source = parts[0]
    errors: list[str] = []
    if not source.startswith("./") or ".." in PurePosixPath(source).parts:
        errors.append(f"dev {name}: volume source {source!r} must be inside the repository")
    if "docker.sock" in volume:
        errors.append(f"dev {name}: mounts the Docker socket")
    return errors


def check_dev_overlay(data: dict[str, Any]) -> list[str]:
    services = data.get("services") or {}
    errors: list[str] = []
    for key in data:
        if key != "services":
            errors.append(f"dev overlay: top-level key {key!r} is not allowed")
    for name, service in services.items():
        if name not in DEV_OVERLAY_SERVICES:
            errors.append(f"dev overlay: service {name!r} is not allowed")
            continue
        for key in service or {}:
            if key not in DEV_OVERLAY_KEYS:
                errors.append(f"dev {name}: key {key!r} is not allowed")
        for volume in (service or {}).get("volumes") or []:
            errors.extend(_dev_volume_errors(name, volume))
    return errors


def _load(name: str) -> dict[str, Any] | None:
    for path in (Path(name), Path("..") / name):
        if path.exists():
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else {}
    return None


def main() -> None:
    production = _load("docker-compose.yml")
    if production is None:
        raise SystemExit("docker-compose.yml not found")
    errors = check_production(production)
    dev = _load("compose.dev.yml")
    if dev is not None:
        errors.extend(check_dev_overlay(dev))
    if errors:
        print("compose check failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        raise SystemExit(1)
    print(
        "compose check passed: images pinned, no Docker socket, no host network; "
        "dev overlay limited to read-only source mounts"
    )


if __name__ == "__main__":
    main()
