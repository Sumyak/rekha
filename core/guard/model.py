"""What every guard rule reads and returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Action = Literal["allow", "block", "ask"]


@dataclass(frozen=True)
class ToolCall:
    """One tool call the agent is about to make. `cwd` is the folder it runs in (the hook input's
    `cwd`, or the repo root when the input has none). `transcript` is the session's transcript file (the
    input's `transcript_path`; "" when it has none), where the owner's typed yes is read (R056)."""

    tool: str
    input: dict[str, Any]
    cwd: Path
    session: str
    transcript: str = ""


@dataclass(frozen=True)
class Decision:
    """A rule's answer. `rule` is the rule id that decided (None for the guard's own errors).
    `message` is shown to the agent on a block, to the owner on an ask. `context` is only for the Stop
    hook: a note that keeps the agent working once without counting as a block."""

    action: Action
    rule: str | None
    message: str
    context: str = field(default="")


ALLOW = Decision("allow", None, "")
