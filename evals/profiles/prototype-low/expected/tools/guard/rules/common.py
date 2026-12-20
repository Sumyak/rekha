"""What the Bash rules share: the command text, the block message, the fix for unreadable commands."""

from __future__ import annotations

from guard.message import broken
from guard.model import Decision, ToolCall

WHERE = "the Bash call"
UNREADABLE_FIX = (
    "run it as plain commands: no here-documents, eval, or a variable in place of a command; pass long "
    "text by file (git commit -F <file>, gh pr create --body-file <file>)"
)


class NoCommand(Exception):
    """A Bash call with no command text: the rules can't read it, so the call is blocked."""


def bash_text(call: ToolCall) -> str | None:
    """The command of a Bash call; None for other tools. Raises NoCommand when it has none."""
    if call.tool != "Bash":
        return None
    text = call.input.get("command")
    if not isinstance(text, str):
        raise NoCommand
    return text


def block(rule_id: str, what: str, fix: str) -> Decision:
    return Decision("block", rule_id, broken(rule_id, WHERE, None, what, fix))


def no_command(rule_id: str) -> Decision:
    return block(rule_id, "the call has no command text, so it can't be checked", "retry the call with its command")
