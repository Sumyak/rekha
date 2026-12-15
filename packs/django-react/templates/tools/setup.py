#!/usr/bin/env python3
"""Set up this worktree: install the locked dependencies, start Postgres, migrate, install git hooks.

    tools/setup.py             everything
    tools/setup.py --db-only   only make sure the database is running (what `make test` calls)
    tools/setup.py --dev       the database, and the ports `make dev` serves on are free
    tools/setup.py --no-db     everything except the database

A lockfile is created only when there is none yet (so the first setup works from a fresh render);
after that installs are always locked. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktree_env  # noqa: E402

HOW = {
    "uv": "Install uv: https://docs.astral.sh/uv/getting-started/installation/",
    "pnpm": "Install pnpm: https://pnpm.io/installation (it needs Node 24 LTS)",
    "docker": "Install Docker: https://docs.docker.com/get-docker/",
}


class SetupError(Exception):
    """Something to tell the person in plain words (no traceback)."""


def need(tool: str) -> None:
    if shutil.which(tool) is None:
        raise SetupError(f"`{tool}` isn't installed. Fix: {HOW[tool]}, then run `make setup` again.")


def run(env: dict[str, str], *argv: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=ROOT, env=env, text=True, capture_output=capture, check=False)


def step(env: dict[str, str], what: str, *argv: str) -> None:
    print(f"setup: {what}", flush=True)
    if run(env, *argv).returncode != 0:
        raise SetupError(f"`{' '.join(argv)}` failed (see above). Fix that, then run `make setup` again.")


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_database(env: dict[str, str]) -> None:
    need("docker")
    if run(env, "docker", "info", capture=True).returncode != 0:
        raise SetupError(
            "Docker isn't running. Fix: Start Docker (open Docker Desktop), wait until it says it is running, "
            "then run `make setup` again."
        )
    mine = run(env, "docker", "compose", "ps", "--status", "running", "-q", "db", capture=True)
    port = int(env["APP_DB_PORT"])
    if not mine.stdout.strip() and port_in_use(port):
        raise SetupError(
            f"Port {port} is already used by something else, so the database can't start. "
            f"Fix: set APP_DB_PORT to a free port, for example `APP_DB_PORT={port + 1} make dev`."
        )
    step(env, f"starting Postgres on port {port}", "docker", "compose", "up", "-d", "--wait", "db")


FRONTEND_PORT_OFFSET = 1000  # the Makefile runs the frontend dev server this far above Django


def ensure_dev_ports_free(env: dict[str, str]) -> None:
    web = int(env["APP_WEB_PORT"])
    ports = [("Django", web)]
    if (ROOT / "frontend" / "package.json").exists():
        ports.append(("the frontend dev server", web + FRONTEND_PORT_OFFSET))
    for what, port in ports:
        if port_in_use(port):
            raise SetupError(
                f"Port {port} (for {what}) is already in use, perhaps by another `make dev`. "
                f"Fix: stop that, or set APP_WEB_PORT to a free port, for example `APP_WEB_PORT={web + 1} make dev`."
            )


def install(env: dict[str, str]) -> None:
    need("uv")
    if not (ROOT / "uv.lock").exists():
        step(env, "no uv.lock yet: resolving the Python dependencies once", "uv", "lock")
    step(env, "installing Python dependencies (locked)", "uv", "sync", "--locked")
    if (ROOT / "frontend" / "package.json").exists():
        need("pnpm")
        if not (ROOT / "pnpm-lock.yaml").exists():
            step(
                env,
                "no pnpm-lock.yaml yet: resolving the frontend dependencies once",
                "pnpm",
                "install",
                "--lockfile-only",
            )
        step(env, "installing frontend dependencies (locked)", "pnpm", "install", "--frozen-lockfile")
        step(
            env,
            "installing the browser the end-to-end tests use (Chromium; quick if it is already there)",
            "pnpm",
            "--dir",
            "frontend",
            "exec",
            "playwright",
            "install",
            "chromium",
        )


SEMGREP = "tools/checks/scanners/semgrep"  # its own project, so none of its packages is in the app's


def scanners(env: dict[str, str]) -> None:
    """The secret scan's gitleaks (a pinned, sha256-checked download, kept outside the repo) and, from
    Medium, Semgrep in its own locked environment, .rekha/venvs/semgrep (R-SAST)."""
    if (ROOT / "tools" / "checks" / "secret_scan.toml").exists():
        step(
            env,
            "installing gitleaks for the secret scan (pinned; quick if it is already there)",
            "uv",
            "run",
            "python",
            "tools/checks/scanners.py",
            "install",
            "gitleaks",
        )
    if (ROOT / SEMGREP / "pyproject.toml").exists():
        own = {**env, "UV_PROJECT_ENVIRONMENT": str(ROOT / ".rekha" / "venvs" / "semgrep")}
        if not (ROOT / SEMGREP / "uv.lock").exists():
            step(own, "no uv.lock for Semgrep yet: resolving it once", "uv", "lock", "--project", SEMGREP)
        step(own, "installing Semgrep in its own environment (locked)", "uv", "sync", "--locked", "--project", SEMGREP)


def ensure_client(env: dict[str, str]) -> None:
    """The generated API client is committed once it exists; a fresh render has none, so make it now."""
    client = ROOT / "frontend" / "src" / "shared" / "api"
    if (ROOT / "frontend" / "package.json").exists() and not (client / "sdk.gen.ts").exists():
        step(env, "generating the API client from the backend's schema", "uv", "run", "python", "tools/api.py")


def hooks(env: dict[str, str]) -> None:
    """The pre-commit and pre-push hooks (.pre-commit-config.yaml). They live in the git repo, so a
    folder that isn't one yet gets them from the first `make setup` after `git init`. A folder inside
    another repo gets none: `pre-commit install` would put them in that repo, for all of its commits."""
    if not (ROOT / ".pre-commit-config.yaml").exists():
        return
    top = run(env, "git", "rev-parse", "--show-toplevel", capture=True) if shutil.which("git") else None
    if top is None or top.returncode != 0 or not top.stdout.strip():
        print(
            "setup: not a git repo yet, so the git hooks aren't installed. Run `make setup` again after `git init`.",
            flush=True,
        )
        return
    try:
        own_repo = os.path.samefile(top.stdout.strip(), ROOT)
    except OSError:
        own_repo = False
    if not own_repo:
        print(
            f"setup: this folder is inside another git repo ({top.stdout.strip()}), so the git hooks aren't "
            "installed: they would run for that whole repo. If this folder is meant to be its own repo, run "
            "`git init` here, then `make setup` again.",
            flush=True,
        )
        return
    step(
        env,
        "installing git hooks (pre-commit, pre-push)",
        "uv",
        "run",
        "pre-commit",
        "install",
        "--hook-type",
        "pre-commit",
        "--hook-type",
        "pre-push",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up this worktree.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--db-only", action="store_true", help="only start the database")
    group.add_argument("--dev", action="store_true", help="start the database and check the dev ports are free")
    group.add_argument("--no-db", action="store_true", help="skip the database")
    args = parser.parse_args(argv)
    try:
        env = {**os.environ, **worktree_env.current()}
    except (ValueError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        if args.db_only or args.dev:
            ensure_database(env)
            if args.dev:
                ensure_dev_ports_free(env)
            return 0
        install(env)
        scanners(env)
        if not args.no_db:
            ensure_database(env)
            if (ROOT / "backend" / "manage.py").exists():
                step(env, "applying migrations", "uv", "run", "python", "backend/manage.py", "migrate", "--noinput")
        ensure_client(env)
        hooks(env)
    except SetupError as e:
        print(str(e), file=sys.stderr)
        return 1
    print("setup: done. Next: `make dev`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
