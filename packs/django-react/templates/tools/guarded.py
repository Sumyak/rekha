#!/usr/bin/env python3
"""The guard's answer to an agent's push or merge, asked again by the command itself.

Claude Code runs the guard before each tool call (.claude/settings.json), but not everywhere: a cloud thread of a
project, and a cloud session with several repositories, run none of a repo's hooks. A git hook and `make` run in every
session, so the two steps that change `main` for good ask here too:

    tools/guarded.py --push      git's pre-push hook (`make setup` installs it), given git's own list of what is pushed
    tools/merge.py               `make merge`, through `refusal`

A person in their own terminal is never stopped. An agent gets the guard's own words, from the guard's own settings. The
first push of a new branch is let through, `main` too: nothing is there yet that it could change.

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


def push(refs: str) -> int:
    """`refs` as git gives them to the hook: `<local ref> <local sha> <remote ref> <remote sha>`, one line each."""
    for line in refs.splitlines():
        local, sent, there, replaced = line.split()
        if not replaced.strip("0"):  # all zeros: the remote has no such branch yet
            continue
        deleted = not sent.strip("0")
        if why := refusal(f"git push origin --delete {there}" if deleted else f"git push origin {local}:{there}"):
            print(why, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] != ["--push"]:
        raise SystemExit(__doc__)
    raise SystemExit(push(sys.stdin.read()))
