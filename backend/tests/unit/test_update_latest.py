"""Exercise the release updater without Docker or network access."""

from __future__ import annotations

import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
REAL_SCRIPT = ROOT / "scripts" / "update-latest.sh"


def _run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(args, cwd=cwd, env=env, check=True, text=True, capture_output=True)
    return result.stdout.strip()


def _git(repo: Path, *args: str) -> str:
    return _run(["git", *args], repo)


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def _fake_tools(tmp_path: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write(
        bindir / "uname",
        textwrap.dedent("""\
        #!/bin/sh
        case "$1" in
          -s) echo Linux ;;
          -m) echo x86_64 ;;
          *) echo Linux ;;
        esac
        """).lstrip(),
        0o755,
    )
    _write(bindir / "flock", "#!/bin/sh\nexit 0\n", 0o755)
    _write(bindir / "stat", "#!/bin/sh\necho 600\n", 0o755)
    _write(
        bindir / "hostname",
        "#!/usr/bin/env python3\nimport socket\nprint(socket.gethostname())\n",
        0o755,
    )
    _write(
        bindir / "curl",
        textwrap.dedent("""\
        #!/usr/bin/env python3
        import json, os, pathlib, sys
        state = json.loads(pathlib.Path(os.environ["FAKE_DOCKER_STATE"]).read_text())
        url = sys.argv[-1]
        if url.endswith("/healthz"):
            print(json.dumps({"status": "ok", "version": state["running_version"]}))
        elif url.endswith("/readyz"):
            print(json.dumps({"status": "ready", "components": {}}))
        else:
            raise SystemExit(2)
        """).lstrip(),
        0o755,
    )
    _write(
        bindir / "make",
        textwrap.dedent("""\
        #!/usr/bin/env python3
        import hashlib, os, pathlib, sys
        log = pathlib.Path(os.environ["FAKE_MAKE_LOG"])
        with log.open("a") as handle: handle.write("make " + " ".join(sys.argv[1:]) + "\\n")
        if sys.argv[1:] != ["backup"] or os.environ.get("FAKE_MAKE_BACKUP_FAIL") == "1":
            print("fake backup failure", file=sys.stderr)
            raise SystemExit(1)
        directory = pathlib.Path.cwd() / "backups" / "fake"
        directory.mkdir(parents=True, exist_ok=True)
        data = directory / "app.dump"
        data.write_bytes(b"fake pg_dump archive")
        digest = hashlib.sha256(data.read_bytes()).hexdigest()
        (directory / "SHA256SUMS").write_text(f"{digest}  app.dump\\n")
        print(f"backup written: {directory}")
        """).lstrip(),
        0o755,
    )
    _write(bindir / "docker", _FAKE_DOCKER, 0o755)
    return bindir


_FAKE_DOCKER = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, pathlib, shlex, socket, sys
    state_path = pathlib.Path(os.environ["FAKE_DOCKER_STATE"])
    state = json.loads(state_path.read_text())
    args = sys.argv[1:]
    with pathlib.Path(os.environ["FAKE_DOCKER_LOG"]).open("a") as handle:
        handle.write(shlex.join(["docker", *args]) + "\\n")

    def version():
        if os.environ.get("APP_VERSION"):
            return os.environ["APP_VERSION"]
        for line in (pathlib.Path.cwd() / ".env").read_text().splitlines():
            if line.startswith("APP_VERSION="):
                return line.split("=", 1)[1].strip().strip('"')
        return state["running_version"]

    def save():
        state_path.write_text(json.dumps(state))

    if args[:2] == ["context", "inspect"]:
        print(os.environ.get("FAKE_CONTEXT_HOST", "unix:///var/run/docker.sock"))
        raise SystemExit(0)
    if args and args[0] == "info":
        fmt = args[args.index("--format") + 1]
        if "OSType" in fmt:
            print(os.environ.get("FAKE_DOCKER_PLATFORM", "linux/x86_64"))
        else:
            print(socket.gethostname())
        raise SystemExit(0)
    if args[:2] == ["image", "inspect"]:
        raise SystemExit(1 if os.environ.get("FAKE_IMAGE_MISSING") == "1" else 0)
    if args[:2] == ["manifest", "inspect"]:
        raise SystemExit(1 if os.environ.get("FAKE_MANIFEST_FAIL") == "1" else 0)
    if args and args[0] == "inspect":
        print("0")
        raise SystemExit(0)
    if args[:2] == ["compose", "version"]:
        print(os.environ.get("FAKE_COMPOSE_VERSION", "2.24.4"))
        raise SystemExit(0)
    if args[:2] != ["compose", "compose"] and args[:1] != ["compose"]:
        raise SystemExit(2)
    if "version" in args and args[-1] == "--short":
        print(os.environ.get("FAKE_COMPOSE_VERSION", "2.24.4"))
        raise SystemExit(0)
    if "config" in args and "--images" in args:
        v = version()
        print(f"ghcr.io/caboe/fact-spreader-server/backend:{v}")
        print(f"ghcr.io/caboe/fact-spreader-server/edge:{v}")
        print(f"ghcr.io/caboe/fact-spreader-server/postgres-age-pgvector:16-{v}")
        print("redis:7.4-alpine@sha256:" + "a" * 64)
        print("ghcr.io/hkuds/lightrag:v1.5.8@sha256:" + "b" * 64)
        raise SystemExit(0)
    if "config" in args:
        raise SystemExit(0)
    if "ps" in args and "--services" in args:
        stopped = set(state.get("stopped", []))
        for service in ["backend", "caddy", "lightrag", "postgres", "redis", "worker"]:
            if service not in stopped:
                print(service)
        raise SystemExit(0)
    if "pull" in args:
        if os.environ.get("FAKE_DOCKER_FAIL_PULL") == "1": raise SystemExit(1)
        state["pulled"] = True
        save()
        raise SystemExit(0)
    if "stop" in args:
        stopped = set(state.get("stopped", []))
        for service in ["backend", "caddy", "lightrag", "postgres", "redis", "worker"]:
            if service in args:
                stopped.add(service)
        state["stopped"] = sorted(stopped)
        save()
        raise SystemExit(0)
    if "up" in args:
        if os.environ.get("FAKE_DOCKER_FAIL_BACKEND") == "1" and "backend" in args:
            raise SystemExit(1)
        stopped = set(state.get("stopped", []))
        services = [
            s
            for s in ["backend", "caddy", "lightrag", "postgres", "redis", "worker"]
            if s in args
        ]
        if not services:
            services = ["backend", "caddy", "lightrag", "postgres", "redis", "worker"]
        stopped.difference_update(services)
        state["stopped"] = sorted(stopped)
        if "backend" in services:
            state["running_version"] = version()
        save()
        raise SystemExit(0)
    if "port" in args:
        print("127.0.0.1:8000")
        raise SystemExit(0)
    if "exec" in args:
        if "pg_restore" in args:
            sys.stdin.buffer.read()
        raise SystemExit(0)
    raise SystemExit(0)
""").lstrip()


@pytest.fixture
def deployment(tmp_path: Path) -> dict[str, object]:
    origin = tmp_path / "origin.git"
    _run(["git", "init", "--bare", "--initial-branch=main", str(origin)], tmp_path)
    author = tmp_path / "author"
    _run(["git", "init", "--initial-branch=main", str(author)], tmp_path)
    _git(author, "config", "user.name", "Update Test")
    _git(author, "config", "user.email", "update@test.invalid")
    _git(author, "remote", "add", "origin", str(origin))
    _write(author / ".gitignore", ".env\n.local/\nbackups/\ndocker-compose.override.yml\n")
    _write(author / "scripts/update-latest.sh", REAL_SCRIPT.read_text(), 0o755)
    _write(author / "docker-compose.yml", "services: {}\n")
    _write(author / "VERSION", "1.0.0\n")
    _write(author / "CHANGELOG.md", "# Changelog\n\n## [1.0.0] - 2026-01-01\n\nInitial.\n")
    _git(author, "add", ".")
    _git(author, "commit", "-m", "release 1.0.0")
    _git(author, "tag", "-a", "v1.0.0", "-m", "1.0.0")
    _git(author, "push", "origin", "main", "v1.0.0")
    _write(author / "VERSION", "1.1.0\n")
    (author / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.1.0] - 2026-02-01\n\nNext.\n\n## [1.0.0] - 2026-01-01\n\nInitial.\n"
    )
    _git(author, "add", ".")
    _git(author, "commit", "-m", "release 1.1.0")
    _git(author, "tag", "-a", "v1.1.0", "-m", "1.1.0")
    _git(author, "push", "origin", "main", "v1.1.0")
    deploy = tmp_path / "deploy"
    _run(["git", "clone", str(origin), str(deploy)], tmp_path)
    _git(deploy, "checkout", "--detach", "v1.0.0")
    _write(
        deploy / ".env",
        "APP_VERSION=1.0.0\nPUBLIC_BASE_URL=http://127.0.0.1:8000\nGHCR_REPOSITORY=caboe/fact-spreader-server\n",
        0o600,
    )
    bindir = _fake_tools(tmp_path)
    state = tmp_path / "docker-state.json"
    state.write_text(json.dumps({"running_version": "1.0.0", "stopped": []}))
    log = tmp_path / "docker.log"
    make_log = tmp_path / "make.log"
    env = os.environ.copy()
    for inherited in (
        "APP_VERSION",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "GHCR_REPOSITORY",
        "UPDATE_WORKER_STOP_TIMEOUT",
    ):
        env.pop(inherited, None)
    env["PATH"] = f"{bindir}:{env['PATH']}"
    env["FAKE_DOCKER_STATE"] = str(state)
    env["FAKE_DOCKER_LOG"] = str(log)
    env["FAKE_MAKE_LOG"] = str(make_log)
    return {
        "origin": origin,
        "author": author,
        "deploy": deploy,
        "env": env,
        "state": state,
        "docker_log": log,
        "make_log": make_log,
        "tmp": tmp_path,
    }


def _script(dep: dict[str, object], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(dep["deploy"] / "scripts/update-latest.sh"), *args],
        cwd=dep["deploy"],
        env=dep["env"],
        text=True,
        capture_output=True,
        timeout=60,
    )


def test_update_check_refuses_non_linux_or_non_amd64_hosts(deployment: dict[str, object]) -> None:
    deploy = deployment["deploy"]
    assert isinstance(deploy, Path)
    (deployment["tmp"] / "bin/uname").write_text(
        '#!/bin/sh\nif [ "$1" = -m ]; then echo arm64; else echo Darwin; fi\n'
    )
    result = _script(deployment, "--check")
    assert result.returncode == 1
    assert "requires a Linux host" in result.stderr
    assert not Path(deployment["docker_log"]).exists()


def test_update_check_rejects_a_remote_docker_context(deployment: dict[str, object]) -> None:
    env = deployment["env"]
    assert isinstance(env, dict)
    env["FAKE_CONTEXT_HOST"] = "tcp://192.0.2.1:2376"
    result = _script(deployment, "--check")
    assert result.returncode == 1
    assert "not a local Unix-socket daemon" in result.stderr
    assert _git(deployment["deploy"], "rev-parse", "HEAD") == _git(
        deployment["deploy"], "rev-parse", "v1.0.0^{commit}"
    )


def test_update_check_validates_without_changing_the_checkout(
    deployment: dict[str, object],
) -> None:
    deploy = deployment["deploy"]
    env_before = (deploy / ".env").read_text()
    head_before = _git(deploy, "rev-parse", "HEAD")
    result = _script(deployment, "--check")
    assert result.returncode == 0, result.stderr
    assert "update available: v1.0.0 -> v1.1.0" in result.stdout
    assert _git(deploy, "rev-parse", "HEAD") == head_before
    assert (deploy / ".env").read_text() == env_before
    log = Path(deployment["docker_log"]).read_text()
    assert "compose pull" not in log
    assert "compose stop" not in log
    assert "update-candidate" not in _git(deploy, "worktree", "list")
    assert _git(deploy, "status", "--porcelain") == ""


def test_update_check_accepts_a_changelog_larger_than_a_pipe_buffer(
    deployment: dict[str, object],
) -> None:
    """Prevents the release check from failing with a false "no changelog section" error.

    The changelog was piped into grep -q under pipefail; on a real, large changelog grep
    exits on the first match, git receives SIGPIPE, and the pipeline is treated as failed.
    """
    author = deployment["author"]
    assert isinstance(author, Path)
    _write(author / "VERSION", "1.2.0\n")
    _write(
        author / "CHANGELOG.md",
        "# Changelog\n\n## [1.2.0] - 2026-03-01\n\nLarge release.\n\n"
        + ("padding line to exceed the pipe buffer\n" * 4000),
    )
    _git(author, "add", ".")
    _git(author, "commit", "-m", "release 1.2.0")
    _git(author, "tag", "-a", "v1.2.0", "-m", "1.2.0")
    _git(author, "push", "origin", "main", "v1.2.0")
    result = _script(deployment, "--check")
    assert result.returncode == 0, result.stderr
    assert "update available: v1.0.0 -> v1.2.0" in result.stdout


def test_update_check_is_a_noop_at_the_newest_release(deployment: dict[str, object]) -> None:
    deploy = deployment["deploy"]
    _git(deploy, "checkout", "--detach", "v1.1.0")
    env_path = deploy / ".env"
    env_path.write_text(env_path.read_text().replace("APP_VERSION=1.0.0", "APP_VERSION=1.1.0"))
    state = json.loads(Path(deployment["state"]).read_text())
    state["running_version"] = "1.1.0"
    Path(deployment["state"]).write_text(json.dumps(state))
    result = _script(deployment, "--check")
    assert result.returncode == 0, result.stderr
    assert "already at the newest stable release" in result.stdout
    assert "compose pull" not in Path(deployment["docker_log"]).read_text()


def test_update_check_refuses_dirty_tracked_files_and_duplicate_app_version(
    deployment: dict[str, object],
) -> None:
    deploy = deployment["deploy"]
    (deploy / "VERSION").write_text("1.0.0\nchanged\n")
    dirty = _script(deployment, "--check")
    assert dirty.returncode == 1
    assert "tracked working tree is not clean" in dirty.stderr
    _git(deploy, "checkout", "--", "VERSION")
    with (deploy / ".env").open("a") as handle:
        handle.write("APP_VERSION=1.0.0\n")
    duplicate = _script(deployment, "--check")
    assert duplicate.returncode == 1
    assert "more than one APP_VERSION" in duplicate.stderr


def test_update_check_reports_missing_target_images_before_any_change(
    deployment: dict[str, object],
) -> None:
    env = deployment["env"]
    assert isinstance(env, dict)
    env["FAKE_IMAGE_MISSING"] = "1"
    env["FAKE_MANIFEST_FAIL"] = "1"
    result = _script(deployment, "--check")
    assert result.returncode == 1
    assert "target image is not available" in result.stderr
    assert _git(deployment["deploy"], "rev-parse", "HEAD") == _git(
        deployment["deploy"], "rev-parse", "v1.0.0^{commit}"
    )


def _run_apply(dep: dict[str, object], target: str = "1.1.0") -> tuple[int, str, str]:
    result = subprocess.run(
        [str(dep["deploy"] / "scripts/update-latest.sh")],
        cwd=dep["deploy"],
        env=dep["env"],
        input=target + "\n",
        text=True,
        capture_output=True,
        timeout=60,
    )
    return result.returncode, result.stdout, result.stderr


def test_a_wrong_confirmation_leaves_the_release_untouched(deployment: dict[str, object]) -> None:
    result, _out, err = _run_apply(deployment, "not-the-version")
    deploy = deployment["deploy"]
    assert result == 1
    assert "confirmation did not match" in err
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "v1.0.0^{commit}")
    log = Path(deployment["docker_log"]).read_text()
    assert "compose pull" not in log
    assert "compose stop" not in log
    assert not (deploy / "backups").exists()


def test_update_applies_the_target_release_and_verifies_the_served_version(
    deployment: dict[str, object],
) -> None:
    result, out, err = _run_apply(deployment)
    deploy = deployment["deploy"]
    assert result == 0, f"{out}\n{err}"
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "v1.1.0^{commit}")
    assert "APP_VERSION=1.1.0" in (deploy / ".env").read_text()
    assert (deploy / ".env").stat().st_mode & 0o777 == 0o600
    assert "update complete: running 1.1.0" in err + out
    log = Path(deployment["docker_log"]).read_text()
    assert any(line.endswith(" pull") for line in log.splitlines())
    assert "compose stop --timeout 21600 worker" in log
    assert "compose up -d --no-build --wait backend" in log
    assert json.loads(Path(deployment["state"]).read_text())["running_version"] == "1.1.0"
    assert (deploy / "backups/fake/app.dump").is_file()


def test_update_adds_a_missing_app_version_once(deployment: dict[str, object]) -> None:
    deploy = deployment["deploy"]
    env_path = deploy / ".env"
    env_path.write_text(env_path.read_text().replace("APP_VERSION=1.0.0\n", ""))
    result, out, err = _run_apply(deployment)
    assert result == 0, f"{out}\n{err}"
    assert env_path.read_text().count("APP_VERSION=1.1.0") == 1
    assert "PUBLIC_BASE_URL=http://127.0.0.1:8000" in env_path.read_text()


def test_a_pull_failure_leaves_the_running_release_untouched(
    deployment: dict[str, object],
) -> None:
    env = deployment["env"]
    assert isinstance(env, dict)
    env["FAKE_DOCKER_FAIL_PULL"] = "1"
    result, _out, err = _run_apply(deployment)
    deploy = deployment["deploy"]
    assert result == 1
    assert "target image pull failed" in err
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "v1.0.0^{commit}")
    assert "APP_VERSION=1.0.0" in (deploy / ".env").read_text()
    log = Path(deployment["docker_log"]).read_text()
    assert "compose stop" not in log
    assert not (deploy / "backups").exists()


def test_a_failure_after_starting_the_new_backend_does_not_restore_the_database(
    deployment: dict[str, object],
) -> None:
    env = deployment["env"]
    assert isinstance(env, dict)
    env["FAKE_DOCKER_FAIL_BACKEND"] = "1"
    result, out, err = _run_apply(deployment)
    deploy = deployment["deploy"]
    assert result == 1, f"{out}\n{err}"
    assert "database was NOT restored automatically" in err
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "v1.1.0^{commit}")
    assert "APP_VERSION=1.1.0" in (deploy / ".env").read_text()
    assert (deploy / "backups/fake/app.dump").is_file()


def test_a_backup_failure_restarts_the_previous_release(deployment: dict[str, object]) -> None:
    env = deployment["env"]
    assert isinstance(env, dict)
    env["FAKE_MAKE_BACKUP_FAIL"] = "1"
    result, out, err = _run_apply(deployment)
    deploy = deployment["deploy"]
    assert result == 1, f"{out}\n{err}"
    assert "previous release was restored and started" in err
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "v1.0.0^{commit}")
    assert "APP_VERSION=1.0.0" in (deploy / ".env").read_text()
    log = Path(deployment["docker_log"]).read_text()
    assert log.rstrip().endswith("compose up -d --no-build")
    assert json.loads(Path(deployment["state"]).read_text())["running_version"] == "1.0.0"
