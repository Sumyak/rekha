"""The hook log, .rekha/logs/hooks.jsonl (git-ignored): one line per hook run with its duration and
whether it blocked, so `health` can flag slow or noisy hooks (section 05, "Hooks must not annoy").

A line never holds the command, the file path or any text from the tool call: only the hook, the
tool's name, the rule id, the decision, the time taken and the session id."""

from __future__ import annotations

import contextlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

LOG_DIR = Path(".rekha/logs")
_SAFE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def safe_name(value: object, default: str = "unknown") -> str:
    """`value` if it is a short plain name (a tool name, a rule id, a session id), else `default`."""
    return value if isinstance(value, str) and _SAFE.match(value) and ".." not in value else default


def append(root: Path, name: str, line: dict[str, object]) -> None:
    folder = Path(root) / LOG_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=True, sort_keys=False) + "\n")


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(root: Path, *, hook: str, tool: str, rule: str | None, decision: str, ms: int, session: str) -> None:
    """Append one line to .rekha/logs/hooks.jsonl. Never raises: a log that can't be written must
    not change what the hook decided."""
    line = {
        "ts": now(),
        "hook": safe_name(hook),
        "tool": safe_name(tool),
        "rule": safe_name(rule, default="") or None,
        "decision": decision if decision in ("allow", "block", "ask") else "block",
        "ms": int(ms),
        "session": safe_name(session),
    }
    with contextlib.suppress(OSError, ValueError):
        append(root, "hooks.jsonl", line)
