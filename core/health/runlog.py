"""The run log in .rekha/logs (git-ignored): verify.jsonl, one line per `make verify`. A missing log is an empty one,
and a line that doesn't read is passed over: a log cut short by a stopped program is no finding. Written by Rekha;
standard library only.
"""

from __future__ import annotations

import json
from typing import Any

from health.repo import Repo

VERIFY = ".rekha/logs/verify.jsonl"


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


def number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
