"""R-ASK (section 05) and the owner's `ask-gate` nevers: ask-first items wait for the owner's yes.
Medium and up: a new migration file. High: also the production settings and `make add-dep`. A never
adds its own paths and commands. The answer is "ask": Claude Code shows the owner the reason."""

from __future__ import annotations

import re
import shlex

from guard import paths
from guard.config import AskItem, Config
from guard.model import Decision, ToolCall
from guard.shell import Command, Unparseable, program, split_commands


def _ask(item: AskItem, what: str) -> Decision:
    reason = (
        f"{item.rule}: {what} is on the ask-first list, so it waits for your yes. Approve only what you "
        f"agreed to. Why: docs/rules.md#{item.rule.lower()}"
    )
    return Decision("ask", item.rule, reason)


def _runs(cmd: Command, words: list[str]) -> bool:
    """Whether the command runs `words` (its program, then the other words in order among its
    arguments: `make -C . add-dep` runs `make add-dep`)."""
    if not words or not cmd.argv or program(cmd.argv[0]) != words[0]:
        return False
    rest = iter(cmd.argv[1:])
    return all(any(arg == word for arg in rest) for word in words[1:])


def _path_ask(call: ToolCall, cfg: Config, item: AskItem) -> Decision | None:
    """A change to a listed path, or to a file inside a folder the call deletes, moves or restores
    from history (`rm -rf backend/config`, `git restore --source=… backend/config`)."""
    for target in paths.write_targets(call):
        for file in paths.touched(target, cfg.root):
            if item.paths and paths.hit_inside(target, file, item.paths):
                return _ask(item, f"a change to {file.rel}")
            if (
                item.new_paths
                and not target.delete
                and paths.hit_inside(target, file, item.new_paths)
                and not file.path.exists()
            ):
                return _ask(item, f"a new file at {file.rel}")
    return None


def _command_ask(call: ToolCall, item: AskItem) -> Decision | None:
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str) or not item.commands:
        return None
    try:
        commands = split_commands(text)
    except Unparseable:
        for command in item.commands:
            if all(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in shlex.split(command)):
                return _ask(item, f"`{command}`")
        return None
    for cmd in commands:
        for command in item.commands:
            if _runs(cmd, shlex.split(command)):
                return _ask(item, f"`{command}`")
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    for item in cfg.ask:
        decision = _path_ask(call, cfg, item) or _command_ask(call, item)
        if decision:
            return decision
    return None
