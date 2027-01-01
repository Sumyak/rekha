"""Level 3, the dev environment: this folder's local database and ports are its own.

They come from the folder's name (tools/worktree_env.py), so two working copies of one repo can land on the same
one. Written by Rekha; standard library only.
"""

from __future__ import annotations

from pathlib import Path

from health import gitread
from health.model import Finding
from health.registry import check
from health.repo import CantCheck, Repo

AREA = "dev-env"
ENV = "tools/worktree_env.py"
NAMES = {
    "APP_DB_NAME": "database",
    "APP_DB_PORT": "database port",
    "APP_WEB_PORT": "web port",
    "COMPOSE_PROJECT_NAME": "Docker project",
}


@check("dev-env.worktree", AREA, 3)
def worktree(repo: Repo) -> list[Finding]:
    """No other working copy of this repo uses this one's database name, Docker project or ports. The others' are
    worked out from their folder names, or read from what tools/setup.py settled there: a port set by hand in another
    terminal isn't seen."""
    id_ = "dev-env.worktree"
    listed = gitread.git(repo, "worktree", "list", "--porcelain", "-z")
    if listed is None:
        raise CantCheck("git", "git couldn't list this repo's working copies", "run `git worktree list` to read why")
    tool = repo.tool(ENV)
    here = repo.root.resolve()
    try:
        mine = tool.current(here.name)
    except (ValueError, RuntimeError) as exc:
        what, _, fix = str(exc).partition(" Fix: ")
        return [Finding(id_, AREA, 3, "fail", what.rstrip("."), "this terminal", fix.rstrip(".") or "unset it")]
    out: list[Finding] = []
    for entry in listed.split("\0"):
        if not entry.startswith("worktree "):
            continue
        other = Path(entry.removeprefix("worktree "))
        if other.resolve() == here or not other.is_dir():
            continue
        env = tool.of(other.resolve())
        theirs = {
            "APP_DB_NAME": env.db_name,
            "APP_DB_PORT": str(env.db_port),
            "APP_WEB_PORT": str(env.web_port),
            "COMPOSE_PROJECT_NAME": env.compose_project,
        }
        same = [k for k in NAMES if mine[k] == theirs[k]]
        if not same:
            continue
        shared = ", ".join(f"{NAMES[k]} {mine[k]}" for k in same)
        what = f"this folder and another working copy of the repo use the same {shared}, so running both mixes them up"
        out.append(Finding(id_, AREA, 3, "fail", what, f"{here} and {other}", _fix(tool, here.name, same, mine)))
    return out


def _fix(tool, name: str, same: list[str], mine: dict[str, str]) -> str:
    if "APP_DB_NAME" in same or "COMPOSE_PROJECT_NAME" in same:
        return "run `make setup` in the one used least, with the other's database running: it then gets its own"
    free = tool.derive(name, {int(mine["APP_DB_PORT"]), int(mine["APP_WEB_PORT"])})
    sets = [f"{k}={free.db_port if k == 'APP_DB_PORT' else free.web_port}" for k in same]
    return f"in this folder, run `export {' '.join(sets)}` in the terminal before `make dev`"
