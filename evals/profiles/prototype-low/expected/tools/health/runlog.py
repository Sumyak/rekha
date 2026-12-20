"""The run logs in .rekha/logs (git-ignored): verify.jsonl, one line per `make verify`, and hooks.jsonl, one per hook
run. A missing log is an empty one, and a line that doesn't read is passed over: a log cut short by a stopped program
is no finding. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
from typing import Any

from health.repo import Repo

VERIFY, HOOKS = ".rekha/logs/verify.jsonl", ".rekha/logs/hooks.jsonl"
PLANTED = "rekha-planted"  # the session the guard's planted cases give, so they never count as work


def lines(repo: Repo, rel: str) -> list[dict[str, Any]]:
    try:
        text = (repo.root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if isinstance(line, dict):
            out.append(line)
    return out


def from_sessions(repo: Repo) -> list[dict[str, Any]]:
    """The hook runs Claude Code made, without the guard's own planted cases."""
    return [x for x in lines(repo, HOOKS) if isinstance(s := x.get("session"), str) and not s.startswith(PLANTED)]


def number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
