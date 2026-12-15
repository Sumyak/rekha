import os
import stat
import subprocess
import sys
from pathlib import Path

from tests.pack.conftest import TEMPLATES


def fake_bin(tmp: Path, **scripts: str) -> dict[str, str]:
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in scripts.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(tmp)}


def setup_repo(tmp: Path) -> Path:
    (tmp / "tools").mkdir(parents=True)
    for name in ("setup.py", "worktree_env.py"):
        (tmp / "tools" / name).write_bytes((TEMPLATES / "tools" / name).read_bytes())
    (tmp / "docker-compose.yml").write_text("services: {}\n")
    return tmp


def run_setup(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/setup.py", *args], cwd=repo, env=env, text=True, capture_output=True, timeout=60
    )


def test_setup_explains_docker_down(tmp_path):
    repo = setup_repo(tmp_path)
    env = fake_bin(tmp_path, docker="echo 'Cannot connect to the Docker daemon' >&2; exit 1", uv="exit 0")
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 1
    assert "Start Docker" in done.stderr
    assert "Traceback" not in done.stderr and "Cannot connect" not in done.stderr


def test_setup_without_docker_installed_says_install(tmp_path):
    repo = setup_repo(tmp_path)
    env = {"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path)}
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 1 and "Install Docker" in done.stderr and "Traceback" not in done.stderr


def test_setup_names_the_variable_when_the_port_is_taken(tmp_path):
    import socket

    repo = setup_repo(tmp_path)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    port = sock.getsockname()[1]
    try:
        env = fake_bin(tmp_path, docker='case "$1" in info) exit 0;; compose) exit 0;; *) exit 0;; esac', uv="exit 0")
        env["APP_DB_PORT"] = str(port)
        done = run_setup(repo, env, "--db-only")
    finally:
        sock.close()
    assert done.returncode == 1
    assert "APP_DB_PORT" in done.stderr and str(port) in done.stderr and "Traceback" not in done.stderr


def test_setup_locks_only_when_no_lockfile(tmp_path):
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    docker = 'case "$1" in info) exit 0;; esac; exit 0'
    uv = f'echo "uv $*" >> {log}; exit 0'
    pnpm = f'echo "pnpm $*" >> {log}; exit 0'
    env = fake_bin(tmp_path, docker=docker, uv=uv, pnpm=pnpm, git="exit 0")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text("{}")
    (repo / "pyproject.toml").write_text("")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stderr
    calls = log.read_text()
    assert "uv lock" in calls and "pnpm install --lockfile-only" in calls  # none existed: created once
    assert "uv sync --locked" in calls and "pnpm install --frozen-lockfile" in calls  # then installed locked
    log.write_text("")
    (repo / "uv.lock").write_text("")
    (repo / "pnpm-lock.yaml").write_text("")
    assert run_setup(repo, env, "--no-db").returncode == 0
    calls = log.read_text()
    assert "uv lock" not in calls and "lockfile-only" not in calls
    assert "uv sync --locked" in calls and "pnpm install --frozen-lockfile" in calls


def test_setup_installs_git_hooks_only_if_pre_commit_config_exists(tmp_path):
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    # the stand-in git answers as git does in a repo: `rev-parse --show-toplevel` prints the repo's folder
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}', git=f'echo "{repo}"')
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    run_setup(repo, env, "--no-db")
    assert "pre-commit" not in log.read_text()
    log.write_text("")
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    run_setup(repo, env, "--no-db")
    assert "pre-commit install" in log.read_text()


def test_setup_is_stdlib_only():
    import ast

    for name in ("setup.py", "verify.py", "worktree_env.py"):
        tree = ast.parse((TEMPLATES / "tools" / name).read_text())
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert mods <= set(sys.stdlib_module_names) | {"worktree_env"}, (name, mods - set(sys.stdlib_module_names))
    assert os.path.exists(TEMPLATES / "tools" / "setup.py")


def bound_port() -> tuple[object, int]:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock, sock.getsockname()[1]


def test_dev_names_the_variable_when_the_web_port_is_taken(tmp_path):
    repo = setup_repo(tmp_path)
    sock, port = bound_port()
    try:
        env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
        env["APP_WEB_PORT"] = str(port)
        done = run_setup(repo, env, "--dev")
    finally:
        sock.close()  # type: ignore[attr-defined]
    assert done.returncode == 1
    assert "APP_WEB_PORT" in done.stderr and str(port) in done.stderr and "Traceback" not in done.stderr


def test_dev_checks_the_frontend_port_too(tmp_path):
    repo = setup_repo(tmp_path)
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text("{}")
    sock, port = bound_port()
    try:
        env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
        env["APP_WEB_PORT"] = str(port - 1000)  # the frontend dev server runs 1000 above Django
        done = run_setup(repo, env, "--dev")
    finally:
        sock.close()  # type: ignore[attr-defined]
    assert done.returncode == 1
    assert "APP_WEB_PORT" in done.stderr and str(port) in done.stderr


def test_dev_passes_when_the_ports_are_free(tmp_path):
    repo = setup_repo(tmp_path)
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
    done = run_setup(repo, env, "--dev")
    assert done.returncode == 0, done.stderr


def test_make_dev_checks_the_ports_before_starting(rendered):
    text = (rendered("min-low") / "Makefile").read_text()
    recipe = text.split("\ndev:\n", 1)[1].split("\n\n", 1)[0]
    assert "tools/setup.py --dev" in recipe and "--db-only" not in recipe
