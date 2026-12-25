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
# Both the readable version and the exact platform manifest are part of the pin. A
# deliberate bump updates this expectation, the Compose file, and DECISIONS.md together.
LIGHTRAG_IMAGE = (
    "ghcr.io/hkuds/lightrag:v1.5.8@"
    "sha256:a7c3b98cd3f46a63c339d186b52d2048661b5de0c1297637b414119633d6248c"
)
REDIS_IMAGE = (
    "redis:7.4-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe"
)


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
    if lightrag != LIGHTRAG_IMAGE:
        errors.append(f"lightrag image must be pinned to {LIGHTRAG_IMAGE}, got {lightrag!r}")
    redis = services.get("redis", {}).get("image", "")
    if redis != REDIS_IMAGE:
        errors.append(f"redis image must be pinned to {REDIS_IMAGE}, got {redis!r}")
    for name in ("backend", "worker"):
        build = services.get(name, {}).get("build") or {}
        if build.get("context") != "." or build.get("dockerfile") != "backend/Dockerfile":
            errors.append(f"{name}: expected root context and backend/Dockerfile")

    # Network segmentation and the worker's egress path are load-bearing: a worker on the
    # internal network only cannot reach peers, so federation sync silently stops (retest
    # regression). LightRAG must not reach the cache or the edge; Redis must not be
    # reachable from LightRAG or Caddy.
    expected_networks = {
        "backend": {"edge", "internal", "cache"},
        "worker": {"edge", "internal", "cache"},
        "lightrag": {"internal"},
        "caddy": {"edge"},
        "redis": {"cache"},
        "postgres": {"internal"},
    }
    for name, expected in expected_networks.items():
        actual = set((services.get(name) or {}).get("networks") or [])
        if actual != expected:
            errors.append(f"{name}: networks {sorted(actual)} != expected {sorted(expected)}")
    declared = data.get("networks") or {}
    for network in ("internal", "cache"):
        if not (declared.get(network) or {}).get("internal"):
            errors.append(f"network {network!r} must be internal")
    if (declared.get("edge") or {}).get("internal"):
        errors.append("network 'edge' must not be internal (it is the egress path)")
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
