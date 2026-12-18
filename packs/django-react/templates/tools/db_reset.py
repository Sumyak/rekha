#!/usr/bin/env python3
"""make db-reset: throw away this folder's own local database and start an empty one (then `make dev` migrates and
makes the demo logins again).

It touches only the Postgres container and volume of this folder's own Docker Compose project (the name comes from
the folder, see tools/worktree_env.py), never a host's database, and only after the person types the database's
name in a terminal. Agents have no terminal here, so it refuses them: tell the owner to run it themselves.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktree_env  # noqa: E402


def refuse(why: str) -> int:
    print(f"db-reset: {why}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, *, tty: bool | None = None) -> int:
    if argv:
        return refuse("takes no arguments. Fix: run `make db-reset` in a terminal.")
    if (os.environ.get("ENVIRONMENT") or "").lower() == "production" or "production" in os.environ.get(
        "DJANGO_SETTINGS_MODULE", ""
    ):
        return refuse("this shell is set up for production, and this command only resets a local database. Stopped.")
    interactive = (sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty
    if not interactive:
        return refuse(
            "it asks you to confirm by typing, so it needs a terminal, and this isn't one. "
            "Fix: ask the owner to run `make db-reset` themselves in a terminal, in this folder."
        )
    env = {**os.environ, **worktree_env.current()}
    name, project, port = env["APP_DB_NAME"], env["COMPOSE_PROJECT_NAME"], env["APP_DB_PORT"]
    print(
        f"This deletes the local database `{name}` (Docker project `{project}`, port {port}) and everything in it: "
        "the demo logins and anything you entered while trying the app. Nothing else is touched."
    )
    typed = input(f"Type the database's name, {name}, to go on (anything else stops): ").strip()
    if typed != name:
        print("db-reset: not confirmed, nothing was deleted.")
        return 1
    down = subprocess.run(["docker", "compose", "down", "--volumes"], cwd=ROOT, env=env, check=False)
    if down.returncode != 0:
        return refuse("`docker compose down --volumes` failed (see above). Is Docker running? Then try again.")
    up = subprocess.run([sys.executable, str(ROOT / "tools" / "setup.py"), "--db-only"], cwd=ROOT, env=env, check=False)
    if up.returncode != 0:
        return refuse("the empty database didn't start (see above). Fix that, then run `make db-reset` again.")
    print("db-reset: done. The database is empty. Next: `make dev` (it migrates and makes the demo logins).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
