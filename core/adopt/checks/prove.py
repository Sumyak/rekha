"""Does each rule's check still catch what it is for? Each is given an example that breaks its rule, in a repo made for
it in a temporary folder, and must report it there and nothing else. The guard is asked for each command the owner keeps
to themselves. Written by Rekha; standard library only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

import against_main
import checklib

GUARD = ".claude/guard"


def _write(root: Path, path: str, text: str | None) -> None:
    file = root / path
    if text is None:
        file.unlink(missing_ok=True)
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    who = ["-c", "user.name=prove", "-c", "user.email=prove@localhost", "-c", "commit.gpgsign=false"]
    if against_main.git(root, *who, *args) is None:
        raise checklib.DataError(f"git {args[0]} failed in a temporary folder. Fix: check that git works here.")


def missed(check: ModuleType, instance: dict[str, Any], n: int, branch: str) -> str | None:
    """None when the check reports each of its examples; else what went wrong."""
    for path, (before, after) in check.planted(instance, n, checklib.ROOT).items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _git(root, "init", "-q", "-b", branch)
            _write(root, "README.md", "before\n")
            _write(root, path, before)
            _git(root, "add", "-A", "-f")
            _git(root, "commit", "-q", "--no-verify", "-m", "before")
            early = [v for v in check.check([instance], None, root) if not v.warn]
            against_main.of.cache_clear()
            if early:
                return f"it reports {early[0].path} before anything changed"
            _write(root, path, after)
            found = [v for v in check.check([instance], None, root) if v.path == path]
            against_main.of.cache_clear()
            if len(found) != 1:
                return f"its example in {path} gave {len(found)} reports, not one"
    return None


def _guarded(root: Path) -> list[str]:
    """The commands only the owner runs: the guard keeps those, not the checks here."""
    try:
        return list(json.loads((root / GUARD / "guard.json").read_text(encoding="utf-8"))["owner_commands"])
    except (OSError, ValueError, LookupError, TypeError):
        return []


def _refuses(root: Path, command: str) -> bool:
    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root)})
    env = {**os.environ, "GUARD_CHECK": "1"}  # it keeps no note of this one
    run = subprocess.run(
        [sys.executable, str(root / GUARD / "guard")], input=call, capture_output=True, text=True, env=env, check=False
    )
    return run.returncode == 2


def main(checks: list[tuple[ModuleType, dict[str, Any]]], branch: str) -> int:
    wrong, caught = [], []
    for n, (check, instance) in enumerate(checks, 1):
        name = f"{instance['rule']} ({instance['check']})"
        why = missed(check, instance, n, branch)
        if why:
            wrong.append(f"{name}: {why}")
        else:
            caught.append(name)
    for command in _guarded(checklib.ROOT):
        if not _refuses(checklib.ROOT, command):
            wrong.append(f"the guard: it lets `{command}` through, or python3 can't run it here")
        else:
            caught.append(f"the guard on `{command}`")
    if wrong:
        print("These checks don't catch what they are for:\n" + "\n".join(wrong))
        return 1
    print(f"Each check caught its example: {', '.join(caught) or 'there are none'}.")
    return 0
