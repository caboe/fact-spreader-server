"""The Compose checks: production pins and the narrow development overlay (DECISIONS D115)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from app.tools.check_compose import check_dev_overlay, check_production

ROOT = Path(__file__).resolve().parents[3]


def _load(name: str) -> dict[str, Any]:
    data = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_committed_compose_files_pass_their_checks() -> None:
    assert check_production(_load("docker-compose.yml")) == []
    assert check_dev_overlay(_load("compose.dev.yml")) == []


def test_redis_and_lightrag_must_keep_their_exact_digest_pins() -> None:
    data = _load("docker-compose.yml")
    data["services"]["redis"]["image"] = "redis:7.4-alpine"
    data["services"]["lightrag"]["image"] = "ghcr.io/hkuds/lightrag:v1.5.8"
    errors = check_production(data)
    assert any(error.startswith("redis image must be pinned") for error in errors)
    assert any(error.startswith("lightrag image must be pinned") for error in errors)


def test_caddy_state_survives_container_replacement() -> None:
    """Without the named volumes a rebuild generated a new CA and broke trusted clients."""
    data = _load("docker-compose.yml")
    volumes = data["services"]["caddy"].get("volumes") or []
    assert "caddy-data:/data" in volumes
    assert "caddy-config:/config" in volumes
    assert "caddy-data" in data["volumes"]
    assert "caddy-config" in data["volumes"]


def test_a_worker_without_egress_or_a_flat_data_plane_fails_the_check() -> None:
    """Retest regression: worker on internal-only lost federation sync."""
    data = _load("docker-compose.yml")
    data["services"]["worker"]["networks"] = ["internal"]
    data["services"]["lightrag"]["networks"] = ["internal", "cache"]
    errors = check_production(data)
    assert any("worker: networks" in error for error in errors)
    assert any("lightrag: networks" in error for error in errors)


def test_the_dev_overlay_may_only_touch_backend_and_worker() -> None:
    errors = check_dev_overlay({"services": {"postgres": {"command": ["postgres"]}}})
    assert errors == ["dev overlay: service 'postgres' is not allowed"]


def test_the_dev_overlay_cannot_change_image_ports_user_or_privileges() -> None:
    service = {
        "image": "python:3.12",
        "ports": ["0.0.0.0:8000:8000"],
        "user": "root",
        "privileged": True,
        "environment": {"X": "1"},
    }
    errors = check_dev_overlay({"services": {"backend": service}})
    assert len(errors) == 5
    assert all("is not allowed" in error for error in errors)


def test_the_dev_overlay_mounts_only_read_only_sources_from_the_repository() -> None:
    volumes = [
        "./backend/app:/app/app",
        "../secrets:/secrets:ro",
        "/var/run/docker.sock:/var/run/docker.sock:ro",
        {"type": "bind", "source": "./backend/app", "target": "/app/app"},
    ]
    errors = check_dev_overlay({"services": {"worker": {"volumes": volumes}}})
    assert any("must be a read-only bind mount" in error for error in errors)
    assert any("'../secrets' must be inside the repository" in error for error in errors)
    assert any("Docker socket" in error for error in errors)
    assert any("short 'src:dst:ro' syntax" in error for error in errors)


def test_the_dev_overlay_cannot_add_top_level_volumes_or_networks() -> None:
    errors = check_dev_overlay({"services": {}, "networks": {"host": {}}})
    assert errors == ["dev overlay: top-level key 'networks' is not allowed"]
