#!/usr/bin/env python3
"""make db-reset: throw away this folder's own local database and start an empty one (then `make dev` migrates and
makes the demo logins again).

It deletes only the Postgres container and volume that this folder's own Docker Compose project made on this
computer, and only after the person types the database's name in a terminal. So it refuses when:
- an agent runs it, with or without a terminal (an agent can make itself one);
- Docker here means another machine (DOCKER_HOST or a Docker context);
- the shell names another database or Compose project than this folder's (tools/worktree_env.py);
- the container was made from another folder with the same name, which is whose data it holds.
This file and docker-compose.yml are passed to Compose by path, so no COMPOSE_FILE in the shell or in an .env
file adds another project's volumes.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(Path(__file__).resolve().parent))
import worktree_env  # noqa: E402

# Set by coding agents in the shells they start.
AGENT_ENV = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "AI_AGENT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CURSOR_AGENT",
    "GROK_SESSION_ID",
    "GEMINI_CLI",
)
AGENT_PROGRAM = re.compile(r"(^|/)(claude|codex|grok|cursor-agent|agy)$|/claude/versions/")
THIS_COMPUTER = ("unix://", "npipe://")
OWNER = "Fix: ask the owner to run `make db-reset` themselves in a terminal, in this folder."


def refuse(why: str) -> int:
    print(f"db-reset: {why}", file=sys.stderr)
    return 2


def parents() -> list[str]:
    """The programs this one was started by, nearest first ([] where `ps` can't say)."""
    found: list[str] = []
    pid = os.getppid()
    for _ in range(40):
        if pid <= 1:
            break
        try:
            done = subprocess.run(
                ["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=10, check=False
            )
        except (OSError, subprocess.SubprocessError):
            break
        parent, _, program = done.stdout.strip().partition(" ")
        if not parent.isdigit():
            break
        found.append(program.strip())
        pid = int(parent)
    return found


def run_by_an_agent(env: Mapping[str, str], programs: list[str]) -> bool:
    return any(env.get(name) for name in AGENT_ENV) or any(AGENT_PROGRAM.search(p) for p in programs)


def docker(*argv: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(["docker", *argv], cwd=ROOT, text=True, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(["docker", *argv], 1, "", str(e))


def wrong_target(own: worktree_env.Env, used: Mapping[str, str]) -> str | None:
    """Why what would be deleted isn't this folder's own database on this computer, or None."""
    for name, mine in (("COMPOSE_PROJECT_NAME", own.compose_project), ("APP_DB_NAME", own.db_name)):
        if used[name] != mine:
            return (
                f"{name} is set to `{used[name]}` in this shell, which isn't this folder's own database (`{mine}`). "
                f"Nothing was deleted. Fix: `unset {name}`, or open a new terminal, then run it again."
            )
    host = (
        os.environ.get("DOCKER_HOST")
        or docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").stdout.strip()
    )
    if not host:
        return "Docker can't be asked where it runs. Nothing was deleted. Fix: open Docker Desktop, then run it again."
    if not host.startswith(THIS_COMPUTER):
        return (
            f"Docker here means another machine ({host.partition('://')[0]}://…), and this command only resets a "
            "database on this computer. Nothing was deleted. Fix: unset DOCKER_HOST and DOCKER_CONTEXT, or run "
            "`docker context use default`, then run it again."
        )
    label = "com.docker.compose.project"
    made = docker(
        "ps",
        "--all",
        "--filter",
        f"label={label}={own.compose_project}",
        "--format",
        f'{{{{.Label "{label}.working_dir"}}}}',
    )
    if made.returncode != 0:
        return "Docker isn't running. Nothing was deleted. Fix: open Docker Desktop, wait, then run it again."
    for folder in filter(None, (line.strip() for line in made.stdout.splitlines())):
        if Path(folder).exists() and Path(folder).resolve() != ROOT:
            return (
                f"this database was made from another folder with the same name, {folder}, so it may hold that "
                "folder's data. Nothing was deleted. Fix: run `make db-reset` in that folder, or rename this one "
                "(it then gets its own database)."
            )
    return None


def main(argv: list[str] | None = None, *, tty: bool | None = None) -> int:
    if argv:
        return refuse("takes no arguments. Fix: run `make db-reset` in a terminal.")
    if (os.environ.get("ENVIRONMENT") or "").lower() == "production" or "production" in os.environ.get(
        "DJANGO_SETTINGS_MODULE", ""
    ):
        return refuse("this shell is set up for production, and this command only resets a local database. Stopped.")
    if run_by_an_agent(os.environ, parents()):
        return refuse(f"only the owner deletes a database, and a coding agent started this. {OWNER}")
    interactive = (sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty
    if not interactive:
        return refuse(f"it asks you to confirm by typing, so it needs a terminal, and this isn't one. {OWNER}")
    try:
        used = worktree_env.current()
    except (ValueError, RuntimeError) as e:
        return refuse(str(e))
    own = worktree_env.derive(ROOT.name)
    if why := wrong_target(own, used):
        return refuse(why)
    name, project, port = own.db_name, own.compose_project, used["APP_DB_PORT"]
    print(
        f"This deletes the local database `{name}` (Docker project `{project}`, port {port}) and everything in it: "
        "the demo logins and anything you entered while trying the app. Nothing else is touched. It can't be undone."
    )
    try:
        typed = input(f"Type the database's name, {name}, to go on (anything else stops): ").strip()
    except (EOFError, KeyboardInterrupt):
        typed = ""
        print()
    if typed != name:
        print("db-reset: not confirmed, nothing was deleted.")
        return 1
    env = {k: v for k, v in os.environ.items() if k not in ("COMPOSE_FILE", "COMPOSE_ENV_FILES", "COMPOSE_PROFILES")}
    env |= used
    compose = ["docker", "compose", "--project-directory", str(ROOT), "-f", str(ROOT / "docker-compose.yml")]
    down = subprocess.run([*compose, "-p", project, "down", "--volumes"], cwd=ROOT, env=env, check=False)
    if down.returncode != 0:
        return refuse("`docker compose down --volumes` failed (see above). Is Docker running? Then try again.")
    up = subprocess.run(
        [sys.executable, "-P", str(ROOT / "tools" / "setup.py"), "--db-only"], cwd=ROOT, env=env, check=False
    )
    if up.returncode != 0:
        return refuse(
            "the old database is deleted, but the empty one didn't start (see above). Fix that, then run `make dev`: "
            "it starts it."
        )
    print("db-reset: done. The database is empty. Next: `make dev` (it migrates and makes the demo logins).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
