"""R-GEN and R-MIGR (section 05), with the owner's own `generated-path` and `immutable-path` nevers:
generated files are never edited by hand; a file under an immutable glob never changes once it is on
origin/main (or main, in a repo with no remote). CI's drift and migration checks are the other half.

Also the guard's own log folder (.rekha/logs): it holds the Stop hook's try counter, so while R-DONE
is in force only the guard writes there (an agent that could set the counter could stop with failing
checks).

And the session's transcript (R056), at every level, whatever a decision says: the folder of the hook's
`transcript_path`, and Claude Code's `projects` folder above it (`~/.claude/projects`, or under
CLAUDE_CONFIG_DIR), where the owner's typed yes is read. An agent that could write there could put words
in the owner's mouth. Three things are blocked: a write or delete there; a Bash command that names a file
there, unless its program only reads and prints (the hook can't tell what any other program does with a
file it is given: `ln -s` and a write through the link, code in `-c`); and a `claude` run that joins a
session (`--resume`, `--continue` and the like), since the prompt it is given lands in that session's
transcript as a prompt, and with `--input-format stream-json` as a human's.

Accepted limits (the hook reads one call's text; CI's tools/guard/ci.py, which diffs the whole PR, is
the backstop for each): `git reset --hard`, `git stash pop` or `apply`, `git clean`, a
`git checkout <branch>` switch, `git merge`, `git rebase`, `git cherry-pick`, `git revert`,
`git checkout-index` and `git read-tree -u` change many files at once, which the hook doesn't list
path by path; `git apply` or `git am` reading a patch from stdin, or from a patch file written earlier
in the same call, isn't read, and neither is an archive (`tar -x`, `unzip`), a folder made and
copied in one call, or a tree fetched and restored from in one call (`git fetch … && git checkout
FETCH_HEAD -- …` brings in files git can't list yet); file names that arrive at run time
(`rm $(cat list)`, `"$F"` set outside the call, rsync `--files-from`) aren't known; `find -L` and
`cp -L` (rsync `-L`) follow links inside a folder that the walk doesn't; a change to the index alone
(`git restore --staged --source=…`, `git reset <tree> -- <path>`) is no file change, so a commit made
from it is CI's to catch. In CI, a decision
file the agent wrote itself can name a guard file; CODEOWNERS on docs/decisions/ and a person merging
are what stop that (plan 03)."""

from __future__ import annotations

import os
from pathlib import Path

from guard import log, paths
from guard.config import Config, PathRule
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules import stop_check
from guard.shell import Command, Unparseable, inline_code, may_run, mentions, program, split_commands

FIX_LOGS = "leave .rekha/logs alone; to finish, make the fast check pass or report the failure to the owner"
FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner and paste them this message"
TRANSCRIPTS = "R-ASK"  # the rule whose yes the transcript holds (R056)
FIX_TRANSCRIPT = (
    "leave Claude Code's transcripts alone: they are where the owner's typed yes is read, so nothing but "
    "Claude Code writes there"
)


FIX_NAMED = (
    "leave Claude Code's transcripts alone: read one with the Read tool, or with cat, head, tail, grep, "
    "wc or jq; nothing but Claude Code writes there"
)
FIX_SESSION = (
    "start a new session instead (claude -p '<the prompt, written out>'), without --resume, --continue, "
    "--session-id, --from-pr or --teleport; the owner's yes is typed by the owner, in this conversation"
)
# programs that read the files they are given and print: they write nowhere but where a redirect says
READERS = frozenset(
    {"cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "ls", "stat", "file", "less", "more", "jq", "cut"}
)
CLAUDE = frozenset({"claude"})
CLAUDE_PACKAGE = "@anthropic-ai/claude-code"
PACKAGE_RUNNERS = frozenset({"npx", "bunx", "pnpm", "yarn", "bun", "npm"})
# the flags that continue a session that exists (its transcript gets the new prompt)
JOINS = ("--resume", "--continue", "--session-id", "--fork-session", "--from-pr", "--teleport")
JOINS_SHORT = "rc"  # -r, -c, and inside a cluster (-pc)
JOINS_IN_CODE = ("resume", "continue", "session-id", "session_id", "from-pr", "teleport", "stream-json")


def transcript_folders(call: ToolCall) -> list[Path]:
    """The folders the session's transcripts live in: the transcript's own, and the `projects` folder
    above it, plus Claude Code's usual `projects` folders, followed through links."""
    found: list[Path] = [Path.home() / ".claude" / "projects"]
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    if config:
        found.append(Path(config) / "projects")
    if call.transcript:
        own = Path(call.transcript).parent
        found.append(own)
        if own.parent.name == "projects":
            found.append(own.parent)
    out: list[Path] = []
    for folder in found:
        for form in (Path(os.path.normpath(folder)), Path(os.path.realpath(folder))):
            if form not in out:
                out.append(form)
    return out


def _inside(path: Path, folders: list[Path]) -> bool:
    forms = {Path(os.path.normpath(path)), Path(os.path.realpath(path))}
    return any(form == folder or folder in form.parents for form in forms for folder in folders)


def _claude_args(cmd: Command) -> tuple[list[str], set[int]] | None:
    """The arguments of a `claude` run, and which of them are known only at run time; None when `cmd`
    isn't one. Also `npx @anthropic-ai/claude-code …` (and bunx, pnpm dlx, yarn dlx)."""
    if not cmd.argv:
        return None
    start = None
    if program(cmd.argv[0]) in CLAUDE:
        start = 1
    elif program(cmd.argv[0]) in PACKAGE_RUNNERS:
        for i, word in enumerate(cmd.argv[1:], 1):
            if word.startswith(CLAUDE_PACKAGE) or program(word) in CLAUDE:
                start = i + 1
                break
            if not word.startswith("-") and word not in ("dlx", "exec", "x"):
                break
    if start is None:
        return None
    return cmd.argv[start:], {i - start for i in cmd.unknown if i >= start}


def _joins(cmd: Command) -> str | None:
    """What makes `cmd` a `claude` run that may continue a session that exists, if anything."""
    found = _claude_args(cmd)
    if found is None:
        code = inline_code(cmd)
        if code is not None and _code_joins(code):
            return "code that runs claude on a session that exists"
        return None
    args, unknown = found
    if cmd.open_args:
        return "claude with arguments that arrive at run time"
    for i, arg in enumerate(args):
        if i in unknown:
            return "claude with an argument known only at run time"
        if arg == "--":
            break
        name = arg.partition("=")[0]
        if name in JOINS:
            return f"claude {name}"
        if arg.startswith("-") and not arg.startswith("--") and any(ch in arg[1:] for ch in JOINS_SHORT):
            return f"claude {arg}"
    return None


def _code_joins(text: str) -> bool:
    lowered = text.lower()
    return (mentions(text, CLAUDE) or CLAUDE_PACKAGE in lowered) and any(word in lowered for word in JOINS_IN_CODE)


def _session(call: ToolCall) -> Decision | None:
    """A Bash command that runs `claude` on a session that exists: the prompt it passes is written into
    that session's transcript, where the owner's typed yes is read."""
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str):
        return None
    try:
        commands = paths.bind(split_commands(text))
    except Unparseable as e:
        if may_run(text, e, CLAUDE) and _code_joins(text):
            what = "this may run claude on a session that exists (the guard can't read all of the command)"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, text[:80], None, what, FIX_SESSION))
        return None
    for cmd in commands:
        how = _joins(cmd)
        if how:
            what = f"{how} continues a session that exists, and its prompt would be read as typed in that session"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, " ".join(cmd.argv)[:80], None, what, FIX_SESSION))
    return None


def _only_reads(cmd: Command) -> bool:
    return bool(cmd.argv) and program(cmd.argv[0]) in READERS and not cmd.open_args


def _named(call: ToolCall, folders: list[Path]) -> Decision | None:
    """A Bash command that names a file in the transcript folders and isn't a plain read."""
    if call.tool != "Bash":
        return None
    for target in paths.bash_read_targets(call, skip=_only_reads):
        if _inside(target.path, folders):
            what = (
                "this command names one of Claude Code's session transcripts, and the guard can't tell what "
                "it does with it"
            )
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, target.raw, None, what, FIX_NAMED))
    return None


def _transcripts(call: ToolCall) -> Decision | None:
    session = _session(call)
    if session is not None:
        return session
    folders = transcript_folders(call)
    for target in paths.write_targets(call):
        if target.unknown:
            continue
        if _inside(target.path, folders):
            what = "Claude Code's session transcripts are never written by the agent"
            if target.guess:
                what += " (the command may write there; the guard can't read all of it)"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, target.raw, None, what, FIX_TRANSCRIPT))
        if target.delete and any(target.path == f or target.path in f.parents for f in folders):
            what = "deleting this would delete Claude Code's session transcripts"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, target.raw, None, what, FIX_TRANSCRIPT))
    return _named(call, folders)


def _block(rule: PathRule, shown: str, what: str, fix: str | None = None, *, guess: bool = False) -> Decision:
    fix = fix or rule.fix
    if guess:
        fix = f"{fix.rstrip('.')}; {paths.GUESS_FIX}"
    return Decision("block", rule.rule, broken(rule.rule, shown, None, what, fix))


def _own_logs(rel: str) -> bool:
    logs = log.LOG_DIR.as_posix()
    return rel == logs or rel.startswith(logs + "/")


def check(call: ToolCall, cfg: Config) -> Decision | None:
    transcripts = _transcripts(call)
    if transcripts is not None:
        return transcripts
    if not (cfg.generated or cfg.immutable or cfg.stop.enabled):
        return None
    refs: dict[Path, str | None] = {}
    for target in paths.write_targets(call):
        if cfg.stop.enabled:
            for file in paths.touched(target, cfg.root):
                if _own_logs(file.rel) and (target.delete or not target.guess or file.path.exists()):
                    what = "the guard's own log and Stop counter are written only by the guard"
                    return Decision("block", stop_check.RULE, broken(stop_check.RULE, file.rel, None, what, FIX_LOGS))
        verb = "deleted" if target.delete else "edited"
        may = f"the command may {'delete' if target.delete else 'change'} it (the guard can't read all of the command)"
        for file in paths.touched(target, cfg.root):
            for rule in cfg.generated:
                if file.hit(rule.globs):
                    if target.guess:
                        return _block(
                            rule, file.rel, f"a generated file is never changed by hand, and {may}", guess=True
                        )
                    return _block(rule, file.rel, f"a generated file is {verb} by hand")
            for rule in cfg.immutable:
                if not file.hit(rule.globs):
                    continue
                try:
                    committed = paths.on_main(file.top, file.rel, cfg.protected_branches, refs)
                except paths.GitUnavailable as e:
                    return _block(rule, file.rel, f"{e}, so the guard can't tell whether the file is merged", FIX_GIT)
                if committed and target.guess:
                    return _block(
                        rule, file.rel, f"this file is on origin/main and never changes, and {may}", guess=True
                    )
                if committed:
                    return _block(rule, file.rel, f"this file is on origin/main and is never {verb}")
    return None
