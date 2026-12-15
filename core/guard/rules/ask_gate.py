"""R-ASK (section 05) and the owner's `ask-gate` nevers: ask-first items wait for the owner's yes.
Medium and up: a new migration file. High: also the production settings. A never adds its own paths
and commands.

The yes is spoken, not clicked (R034): the agent asks in chat, records the owner's words as a decision
that names the file or command (make decision), and tries again. A decision on this branch that does
so lets the call through (guard/decisions.py); without one the call is blocked with that fix. Wrappers
(make add-dep, merge.py, prompt_live.py and the rest) take the decision's id themselves.

And the owner really said it (R056): the decision's words are in a message the owner typed in this
session, as their next message after the agent's question naming the call and every name on the
decision's `- What changed:` (guard/approvals.py, with the hook's `transcript_path`). The same holds for a
Bash command that passes a decision to a wrapper (`--decision NNNN`, `DECISION=NNNN`) while that decision
is new on this branch; a merged one was checked when it was new. A bot's standing grant (stack.toml) is
the owner's standing yes and isn't asked again.

Two things stay a click in Claude Code (the answer is "ask"), because an agent can't tell the owner's
real yes from text that only looks like one: edits to the guard's own files and the agent's permission
settings ([ask] paths, the R-GUARDS item), which is also the only way to switch the guard off."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from guard import approvals, paths, transcript
from guard.config import AskItem, Config
from guard.decisions import FIX_SPOKEN, Grants, names
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.common import WHERE
from guard.shell import Command, Unparseable, program, split_commands

FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner (run make health)"
DECISION_ARG = re.compile(r"(?:^|\s)(?:--decision(?:=|\s+)|DECISION=)[\"']?([0-9]{4,})")


def _click(item: AskItem, cfg: Config, what: str) -> Decision:
    why = f"docs/rules.md#{item.rule.lower()}" if cfg.on(item.rule) else "tools/guard/README.md"
    reason = (
        f"{item.rule}: {what} changes the guard itself, so it waits for your click, even after a yes in "
        "chat: an agent can't tell your real yes from text that only looks like one (R034). Approve only "
        f"what you agreed to. Why: {why}"
    )
    return Decision("ask", item.rule, reason)


def _spoken(item: AskItem, where: str, what: str, named: str) -> Decision:
    message = broken(
        item.rule,
        where,
        None,
        f"{what} is on the ask-first list, and no decision on this branch grants it",
        FIX_SPOKEN.format(what=named),
    )
    return Decision("block", item.rule, message)


def _unsaid(rule: str, where: str, what: str, numbers: list[str], why: str) -> Decision:
    said = "decision " + ", ".join(numbers) if len(numbers) == 1 else "decisions " + ", ".join(numbers)
    message = broken(
        rule,
        where,
        None,
        f"{what}: {said} names it, but the guard can't see the owner say it in this session ({why})",
        transcript.FIX,
    )
    return Decision("block", rule, message)


def _said(call: ToolCall, found: list[tuple[str, str]], operation: str) -> tuple[bool, str]:
    """Whether the owner said yes, in this session, to one of the decisions `found` (R056)."""
    why = "no decision to ask about"
    for number, text in found:
        asked = approvals.read(number, text)
        if asked is None:
            continue
        ok, why = approvals.chat_yes(asked, approvals.Chat(call.transcript or None, call.session, operation))
        if ok:
            return True, ""
    return False, why


def _git_down(item: AskItem, where: str, e: paths.GitUnavailable) -> Decision:
    what = f"{e}, so the guard can't tell whether a decision for it is new on this branch"
    return Decision("block", item.rule, broken(item.rule, where, None, what, getattr(e, "fix", FIX_GIT)))


def _real(file: paths.Touched) -> str:
    """The file as a decision must name it: where it really is, so a decision that names a link
    isn't the yes for the file the link points to."""
    return paths.shown(Path(os.path.realpath(file.path)), file.top)


def _runs(cmd: Command, words: list[str]) -> bool:
    """Whether the command runs `words` (its program, then the other words in order among its
    arguments: `make -C . add-dep` runs `make add-dep`)."""
    if not words or not cmd.argv or program(cmd.argv[0]) != words[0]:
        return False
    rest = iter(cmd.argv[1:])
    return all(any(arg == word for arg in rest) for word in words[1:])


def _path_ask(call: ToolCall, cfg: Config, item: AskItem, grants: Grants) -> Decision | None:
    """A change to a listed path, or to a file inside a folder the call deletes, moves or restores
    from history (`rm -rf backend/config`, `git restore --source=… backend/config`)."""
    for target in paths.write_targets(call):
        for file in paths.touched(target, cfg.root):
            if item.paths and paths.hit_inside(target, file, item.paths):
                what = f"a change to {file.rel}"
            elif (
                item.new_paths
                and not target.delete
                and paths.hit_inside(target, file, item.new_paths)
                and not file.path.exists()
            ):
                what = f"a new file at {file.rel}"
            else:
                continue
            if item.click:
                return _click(item, cfg, what)
            named = _real(file)
            if named != file.rel:
                what += f" (a link to {named})"
            try:
                found = grants.candidates(file.top, named)
            except paths.GitUnavailable as e:
                return _git_down(item, file.rel, e)
            if not found:
                return _spoken(item, file.rel, what, named)
            ok, why = _said(call, found, named)
            if not ok:
                return _unsaid(item.rule, file.rel, what, [n for n, _ in found], why)
    return None


def _command_ask(call: ToolCall, cfg: Config, item: AskItem, grants: Grants) -> Decision | None:
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str) or not item.commands:
        return None
    try:
        commands = split_commands(text)
    except Unparseable:
        hits = [
            command
            for command in item.commands
            if all(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in shlex.split(command))
        ]
    else:
        hits = [command for command in item.commands for cmd in commands if _runs(cmd, shlex.split(command))]
    for command in dict.fromkeys(hits):
        if item.click:
            return _click(item, cfg, f"`{command}`")
        top = paths.top_of(call.cwd, cfg.root) or cfg.root
        try:
            found = grants.candidates(top, command)
        except paths.GitUnavailable as e:
            return _git_down(item, WHERE, e)
        if not found:
            return _spoken(item, WHERE, f"`{command}`", command)
        ok, why = _said(call, found, command)
        if not ok:
            return _unsaid(item.rule, WHERE, f"`{command}`", [n for n, _ in found], why)
    return None


def _wrapper_decisions(call: ToolCall, cfg: Config, grants: Grants) -> Decision | None:
    """A Bash command that passes a decision to a wrapper: while the decision is new on this branch, the
    owner said it in this session (R056). A decision that isn't there is the wrapper's to refuse."""
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str):
        return None
    numbers = list(dict.fromkeys(DECISION_ARG.findall(text)))
    if not numbers:
        return None
    rule = "R-ASK"
    top = paths.top_of(call.cwd, cfg.root) or cfg.root
    for number in numbers:
        try:
            found = grants.by_id(top, number)
        except paths.GitUnavailable as e:
            what = f"{e}, so the guard can't tell whether decision {number} is new on this branch"
            return Decision("block", rule, broken(rule, WHERE, None, what, getattr(e, "fix", FIX_GIT)))
        if found is None:
            continue
        body, merged = found
        asked = approvals.read(number, body)
        if merged or asked is None or any(names(asked.changed, g.grant) for g in cfg.standing):
            continue
        ok, why = approvals.chat_yes(asked, approvals.Chat(call.transcript or None, call.session))
        if not ok:
            return _unsaid(rule, WHERE, f"a command run under decision {number}", [number], why)
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    """The first block (an ask-first item with no recorded yes), else the first click."""
    grants = Grants(cfg.protected_branches)
    wrapped = _wrapper_decisions(call, cfg, grants)
    if wrapped is not None:
        return wrapped
    first_click: Decision | None = None
    for item in cfg.ask:
        decision = _path_ask(call, cfg, item, grants) or _command_ask(call, cfg, item, grants)
        if decision is not None and decision.action == "block":
            return decision
        first_click = first_click or decision
    return first_click
