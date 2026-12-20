"""R-ASK (section 05) and the owner's `ask-gate` nevers: ask-first items wait for the owner's yes.
Medium and up: a new migration file, unless it only adds tables or columns (R071.2). High: also the
production settings. A never adds its own paths and commands.

Whether a migration only adds is guard/migrations.py's to say, from the text of the Write call. One that
arrives any other way (a shell command) isn't read here, so it waits for the yes, and so does a change that
makes an unmerged add-only one do more. CI reads the file itself (ci.py), which is the gate.

The yes is spoken, not clicked (R034): the agent asks in chat, records the owner's words as a decision
that names the file or command (make decision), and tries again. A decision on this branch that does
so, and that no newer decision replaces, lets the call through (guard/decisions.py); without one the
call is blocked with that fix, or with the decision that replaced it. Wrappers
(make add-dep, merge.py, prompt_live.py and the rest) take the decision's id themselves.

And the owner really said it (R056): the decision's words are in a message the owner typed in this
session, as their next message after the agent's question naming the call and every name on the
decision's `- What changed:` (guard/approvals.py, with the hook's `transcript_path`). The same holds for a
Bash command that passes a decision to a wrapper (`--decision NNNN`, `DECISION=NNNN`, read from the
command as the shell would split it) while that decision is new on this branch; a merged one was checked
when it was new. The decision is read where the wrapper will read it: in the repo of the folder the command
runs in (`cd`, `make -C`). What the command gives the wrapper that the decision names (a package, a file)
must be in the question too. A number or a folder known only at run time is refused. A bot's standing
grant (stack.toml) is merged, so it isn't asked again; a new decision that names one is checked like any
other.

Two things stay a click in Claude Code (the answer is "ask"), because an agent can't tell the owner's
real yes from text that only looks like one: edits to the guard's own files and the agent's permission
settings ([ask] paths, the R-GUARDS item), which is also the only way to switch the guard off."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from guard import approvals, migrations, paths, transcript
from guard.config import AskItem, Config
from guard.decisions import (
    DECISION_ID,
    FIX_SPOKEN,
    MAX_BYTES,
    Grants,
    merged_files,
    names,
    replaced_in,
    was_replaced,
)
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.common import WHERE
from guard.shell import Command, Unparseable, program, split_commands

FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner and paste them this message"
DECISION_ARG = re.compile(r"(?:^|\s)(?:--decision(?:=|\s+)|DECISION=)[\"']?([0-9]{4,})")
DECISION_FLAG = "--decision"
# make's command-line assignments: DECISION=, :=, ::=, :::=, ?=, +=
DECISION_VAR = re.compile(r"DECISION(?:\+|\?|:{1,3})?=(.*)", re.DOTALL)
MAKE_ENV = ("MAKEFLAGS", "MAKEOVERRIDES", "GNUMAKEFLAGS", "MFLAGS")
FOLDER_FLAGS = ("-C", "--directory", "--chdir", "--cwd", "--project")
ASSIGNED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\+|\?|:{1,3})?=(.*)", re.DOTALL)
# programs that print or search their arguments: `--decision` among them is text, not a wrapper's flag
TEXT_ONLY = frozenset({"echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "git", "gh"})
FIX_WRITTEN = (
    "write the decision's number out in the command (--decision 0007, or DECISION=0007 for make), and "
    "run it from a folder the command names (no variable, no $(…))"
)


def _click(item: AskItem, cfg: Config, what: str) -> Decision:
    why = f"docs/rules.md#{item.rule.lower()}" if cfg.on(item.rule) else "tools/guard/README.md"
    reason = (
        f"{item.rule}: {what} changes the guard itself, so it waits for your click, even after a yes in "
        "chat: an agent can't tell your real yes from text that only looks like one (R034). Approve only "
        f"what you agreed to. Why: {why}"
    )
    return Decision("ask", item.rule, reason)


def _spoken(
    item: AskItem,
    where: str,
    what: str,
    named: str,
    took_back: str | None,
    top: Path,
    grants: Grants,
    more: str = "",
) -> Decision:
    if took_back is not None:  # a decision named it, and a newer one replaced that decision (R041)
        replaced, fix = was_replaced(took_back, grants.replaced(top))
        message = broken(item.rule, where, None, f"{what} is on the ask-first list, and {replaced}", fix)
        return Decision("block", item.rule, message)
    message = broken(
        item.rule,
        where,
        None,
        f"{what} is on the ask-first list, and no decision on this branch grants it{more}",
        FIX_SPOKEN.format(what=named),
    )
    return Decision("block", item.rule, message)


def _unsaid(rule: str, where: str, what: str, numbers: list[str], answer: approvals.Answer) -> Decision:
    said = "decision " + ", ".join(numbers) if len(numbers) == 1 else "decisions " + ", ".join(numbers)
    message = broken(
        rule,
        where,
        None,
        f"{what}: {said} names it, but the guard can't see the owner say it in this session ({answer.why})",
        answer.fix,
    )
    return Decision("block", rule, message)


def _said(call: ToolCall, found: list[tuple[str, str]], operation: str) -> approvals.Answer:
    """Whether the owner said yes, in this session, to one of the decisions `found` (R056)."""
    answer = approvals.Answer(False, "no decision to ask about", transcript.FIX)
    for number, text in found:
        asked = approvals.read(number, text)
        if asked is None:
            continue
        answer = approvals.chat_answer(asked, approvals.Chat(call.transcript or None, call.session, operation))
        if answer.said:
            return answer
    return answer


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


def _not_add_only(item: AskItem, path: Path, text: str | None) -> str | None:
    """Why the new file at `path` (in a migrations folder) holding `text` needs the yes (R071.2); None when it only
    adds tables or columns, or is the folder's own empty `__init__.py`. "" when the stack knows no add-only
    migrations; `text` is None when the guard can't tell what it holds."""
    if not item.add_only:
        return ""
    if text is None:
        return "; the guard can only read one written whole, with the Write tool, at its real path"
    data = text.encode("utf-8", errors="surrogatepass")
    if migrations.needs_nothing(path.as_posix(), data):
        return None
    if path.suffix != ".py":
        return "; the guard can't read compiled code"
    why = migrations.why_not_add_only(item.add_only, data, item.new_table_defaults, _beside(path))
    return None if why is None else f"; it does more than add tables or columns: {why}"


def _beside(path: Path) -> list[bytes]:
    """What the folder's other Python files hold: the module's migrations so far."""
    found: list[bytes] = []
    try:
        for other in sorted(path.parent.glob("*.py")):
            if other.name != path.name and other.is_file():
                found.append(other.read_bytes())
    except OSError:
        pass  # CI reads them from the commit
    return found


def _written(call: ToolCall, before: str | None) -> str | None:
    """The whole text a file tool's call leaves in its file; None when the guard can't tell. `before`: the
    file's text now, None for a file that isn't there."""
    if call.tool == "Write":
        text = call.input.get("content")
        return text if isinstance(text, str) else None
    edits = call.input.get("edits") if call.tool == "MultiEdit" else [call.input] if call.tool == "Edit" else None
    if before is None or not isinstance(edits, list) or not edits:
        return None
    for one in edits:
        old, new = (one.get("old_string"), one.get("new_string")) if isinstance(one, dict) else (None, None)
        if not isinstance(old, str) or not isinstance(new, str) or not old or old not in before:
            return None
        before = before.replace(old, new) if one.get("replace_all") is True else before.replace(old, new, 1)
    return before


def _outgrown(call: ToolCall, cfg: Config, item: AskItem, target: paths.Target, file: paths.Touched) -> str | None:
    """Why a change to a new migration that needed no yes so far (it only adds tables or columns) needs one
    now; None when it doesn't: the file still only adds, goes away, is merged (R-MIGR's), or was more than
    add-only before. Otherwise an add-only file written without a yes would be the way in for anything."""
    if not item.add_only or target.delete or target.guess or target.tracked or not file.path.is_file():
        return None
    try:
        before = file.path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if _not_add_only(item, file.path, before) is not None:
        return None
    why = _not_add_only(item, file.path, _written(call, before))
    if why is None:
        return None
    try:
        return None if paths.on_main(file.top, file.rel, cfg.protected_branches) else why
    except paths.GitUnavailable:
        return why


def _path_ask(call: ToolCall, cfg: Config, item: AskItem, grants: Grants) -> Decision | None:
    """A change to a listed path, or to a file inside a folder the call deletes, moves or restores
    from history (`rm -rf backend/config`, `git restore --source=… backend/config`)."""
    for target in paths.write_targets(call):
        for file in paths.touched(target, cfg.root):
            more = ""
            if item.paths and paths.hit_inside(target, file, item.paths):
                what = f"a change to {file.rel}"
            elif item.new_paths and not target.delete and paths.hit_inside(target, file, item.new_paths):
                new = not file.path.exists()
                if new and target.guess and "*" in file.rel:
                    continue  # a pattern in text the guard can't parse: no file Django loads has that name
                if new:
                    why = _not_add_only(item, file.path, _written(call, None) if _real(file) == file.rel else None)
                else:
                    why = _outgrown(call, cfg, item, target, file)
                if why is None:
                    continue
                what = f"a new file at {file.rel}" if new else f"a change to the new migration {file.rel}"
                more = why
            else:
                continue
            if item.click:
                return _click(item, cfg, what)
            named = _real(file)
            if named != file.rel:
                what += f" (a link to {named})"
            try:
                found, took_back = grants.search(file.top, named)
            except paths.GitUnavailable as e:
                return _git_down(item, file.rel, e)
            if not found:
                return _spoken(item, file.rel, what, named, took_back, file.top, grants, more)
            answer = _said(call, found, named)
            if not answer.said:
                return _unsaid(item.rule, file.rel, what, [n for n, _ in found], answer)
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
            found, took_back = grants.search(top, command)
        except paths.GitUnavailable as e:
            return _git_down(item, WHERE, e)
        if not found:
            return _spoken(item, WHERE, f"`{command}`", command, took_back, top, grants)
        answer = _said(call, found, command)
        if not answer.said:
            return _unsaid(item.rule, WHERE, f"`{command}`", [n for n, _ in found], answer)
    return None


def _passed(cmd: Command) -> list[str | None]:
    """The decision numbers a command passes to a wrapper (`--decision N`, `--decision=N`, `DECISION=N` as
    an argument or in its environment); None for one the hook can't read (known only at run time, or not
    a number)."""
    if not cmd.argv or program(cmd.argv[0]) in TEXT_ONLY:
        return []
    found: list[tuple[str | None, bool]] = []  # (value, known)
    argv = cmd.argv
    for i, word in enumerate(argv[1:], 1):
        if word == DECISION_FLAG:
            value = argv[i + 1] if i + 1 < len(argv) else None
            found.append((value, i + 1 not in cmd.unknown))
        elif word.startswith(DECISION_FLAG + "="):
            found.append((word[len(DECISION_FLAG) + 1 :], i not in cmd.unknown))
        elif m := DECISION_VAR.fullmatch(word):
            found.append((m.group(1), i not in cmd.unknown))
    for name, value in cmd.env.items():
        if name == "DECISION":
            found.append((value, True))
        elif name in MAKE_ENV and "DECISION" in value:
            found.append((None, False))
    if cmd.open_args and (found or program(argv[0]) == "make" or any("guard/wrappers/" in w for w in argv)):
        found.append((None, False))  # more arguments arrive at run time (xargs): a decision may be among them
    return [v if known and v is not None and DECISION_ID.fullmatch(v) else None for v, known in found]


def _folders(cmd: Command, folder: Path) -> list[Path]:
    """The folders a wrapper run by `cmd` may run in: the command's own, and any it is told to change to
    (`make -C dir`, `--directory=dir`)."""
    out = [folder]
    argv = cmd.argv
    for i, word in enumerate(argv[1:], 1):
        value = None
        if word in FOLDER_FLAGS and i + 1 < len(argv):
            value = argv[i + 1]
        elif word.startswith("-C") and not word.startswith("--") and len(word) > 2:
            value = word[2:]
        else:
            name, eq, rest = word.partition("=")
            if eq and name in FOLDER_FLAGS:
                value = rest
        if value:
            out.append(paths.lexical(value, folder))
    return out


def _given(cmd: Command, changed: str, top: Path, folder: Path, numbers: list[str]) -> tuple[str, ...]:
    """What `cmd` gives the wrapper that the decision's `- What changed:` names: an argument, an option's
    or a variable's value, a file by its path from the repo's top or by its name. The wrapper the command runs,
    at its real path, isn't also given as a file of that name: the decision's own `merge.py` covers it. Only the
    script: a wrapper's path given to another wrapper (accept_edit.py) is a file like any other."""

    def from_top(value: str) -> str:
        return paths.shown(paths.lexical(value, folder), top) if "/" in value or value.startswith(".") else ""

    scripts = {f"{approvals.WRAPPER_FOLDER}/{name}" for name in approvals.WRAPPERS}
    script = next((i for i, word in enumerate(cmd.argv) if from_top(word) in scripts), None)
    out: list[str] = []
    for i, word in enumerate(cmd.argv[1:], 1):
        if i in cmd.unknown:
            continue
        m = ASSIGNED.fullmatch(word.lstrip("-")) if "=" in word else None
        value = m.group(1) if m else ("" if word.startswith("-") else word)
        if not value or value in numbers:
            continue
        forms = [value, from_top(value)]
        if i != script:
            forms.append(os.path.basename(value.rstrip("/")))
        out.extend(form for form in forms if form and names(changed, form))
    return tuple(dict.fromkeys(out))


def _wrapper_block(what: str) -> Decision:
    return Decision("block", "R-ASK", broken("R-ASK", WHERE, None, what, FIX_WRITTEN))


def _wrapper_decisions(call: ToolCall, cfg: Config, grants: Grants) -> Decision | None:
    """A Bash command that passes a decision to a wrapper: while the decision is new on this branch, the
    owner said it in this session (R056), in answer to a question that named what the command gives the
    wrapper. A decision that isn't there is the wrapper's to refuse."""
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str):
        return None
    rule = "R-ASK"
    here = paths.top_of(call.cwd, cfg.root) or cfg.root
    runs: list[tuple[str, Path, tuple[str, ...] | None, Command | None, Path]] = []
    try:
        commands = paths.bind(split_commands(text))
    except Unparseable:
        # read as text: the numbers that follow a decision flag, checked in this repo
        runs = [(number, here, (), None, call.cwd) for number in dict.fromkeys(DECISION_ARG.findall(text))]
        commands = []
    for cmd in commands:
        passed = _passed(cmd)
        if not passed:
            continue
        shown = " ".join(cmd.argv)[:80]
        if None in passed:
            return _wrapper_block(f"`{shown}` passes a decision whose number the guard can't read")
        folder = paths.folder_of(call.cwd, cmd)
        if folder is None:
            return _wrapper_block(f"`{shown}` passes a decision from a folder known only at run time")
        numbers = [n for n in passed if n is not None]
        tops = dict.fromkeys([here, *(paths.top_of(f, cfg.root) or cfg.root for f in _folders(cmd, folder))])
        runs.extend((number, top, None, cmd, folder) for number in dict.fromkeys(numbers) for top in tops)
    for number, top, also, cmd, folder in runs:
        try:
            found = grants.by_id(top, number)
        except paths.GitUnavailable as e:
            what = f"{e}, so the guard can't tell whether decision {number} is new on this branch"
            return Decision("block", rule, broken(rule, WHERE, None, what, getattr(e, "fix", FIX_GIT)))
        if found is None:
            continue
        body, merged = found
        asked = approvals.read(number, body)
        if merged or asked is None:
            continue
        if also is None and cmd is not None:
            also = _given(cmd, asked.changed, top, folder, [number])
        chat = approvals.Chat(call.transcript or None, call.session, also=also or ())
        answer = approvals.chat_answer(asked, chat)
        if not answer.said:
            return _unsaid(rule, WHERE, f"a command run under decision {number}", [number], answer)
    return None


def merge_unsaid(call: ToolCall, cfg: Config, cmd: Command, given: dict[str, str]) -> Decision | None:
    """Why `make merge PR=… DECISIONS=… COMMIT=…` may not run (R086): the owner's yes to each decision, as that commit
    has it, is in this session, as for any wrapper (R056). The decisions aren't in this folder, which is on main; the
    script then merges that commit and no other, and only when these are all the decisions it adds."""
    sha, rule = given["COMMIT"], "R-ASK"
    folder = paths.folder_of(call.cwd, cmd)
    if folder is None:
        return _wrapper_block("`make merge` runs in a folder known only at run time")
    top = paths.top_of(folder, cfg.root) or cfg.root

    def block(what: str, fix: str) -> Decision:
        return Decision("block", rule, broken(rule, WHERE, None, what, fix))

    try:
        files = merged_files(top, [sha])
        replaced = replaced_in([*files, *merged_files(top, paths.main_refs(top, cfg.protected_branches))])
    except paths.GitUnavailable as e:
        return block(f"{e}, so the guard can't read the decisions in it", "run git fetch origin, then try again")
    for number in dict.fromkeys(given["DECISIONS"].split(",")):
        found = [data for name, data in files if name.split("-", 1)[0] == number]
        asked = approvals.read(number, found[0][:MAX_BYTES].decode("utf-8", errors="replace")) if found else None
        if len(found) != 1 or asked is None:
            what = f"commit {sha[:12]} has no decision {number} that quotes the owner's words"
            return block(what, "run make merge PR=<number> alone: it says which decisions the pull request adds")
        if number in replaced:
            return block(*was_replaced(number, replaced))
        answer = approvals.chat_answer(asked, approvals.Chat(call.transcript or None, call.session))
        if not answer.said:
            return _unsaid(rule, WHERE, f"a merge under decision {number}", [number], answer)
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
