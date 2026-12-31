#!/usr/bin/env python3
"""The guard's answer to an agent's push or merge, asked again by the command itself.

Claude Code runs the guard before each tool call (.claude/settings.json), but not everywhere: a cloud thread of a
project, and a cloud session with several repositories, run none of a repo's hooks. A git hook and `make` run in every
session, so the two steps that change `main` for good ask here too:

    tools/guarded.py --push      git's pre-push hook, through pre-commit, which names the branch pushed to
    tools/merge.py               `make merge`, through `refusal`

A person is never stopped. An agent gets the guard's own words, from the guard's own settings. The first push of a new
branch is let through, `main` too: nothing is there yet that it could change.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(Path(__file__).resolve().parent))
import db_reset  # noqa: E402

GUARD = ROOT / ".claude" / "guard" / "guard.py"


def refusal(command: str) -> str:
    """Why an agent may not run `command`, in the guard's words. Empty for a person, and when the guard lets it run."""
    if not db_reset.run_by_an_agent(os.environ, db_reset.parents()) or not GUARD.is_file():
        return ""
    call = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(ROOT)}
    done = subprocess.run(["python3", str(GUARD)], input=json.dumps(call), text=True, capture_output=True, check=False)
    return done.stderr.strip() if done.returncode == 2 else ""


def is_there(url: str, branch: str) -> bool:
    """Whether the remote has this branch. A remote that gives no answer counts as having it."""
    done = subprocess.run(
        ["git", "ls-remote", "--exit-code", url, branch], cwd=ROOT, text=True, capture_output=True, check=False
    )
    return done.returncode != 2


def push() -> int:
    branch, url = os.environ.get("PRE_COMMIT_REMOTE_BRANCH", ""), os.environ.get("PRE_COMMIT_REMOTE_URL", "")
    why = refusal(f"git push origin HEAD:{branch}") if branch else ""
    if not why or not is_there(url, branch):
        return 0
    print(why, file=sys.stderr)
    return 1


if __name__ == "__main__":
    if sys.argv[1:] != ["--push"]:
        raise SystemExit(__doc__)
    raise SystemExit(push())
