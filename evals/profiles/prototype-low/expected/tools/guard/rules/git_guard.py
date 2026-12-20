"""R-GIT (section 05): no force-push, no push to a protected branch, no skipped hooks, and no commit
or history change on a protected branch. It reads only git's own arguments; the branch comes from the
folder each git command runs in (`cd`, `git -C`, worktrees), read with git itself. Whatever it can't
read where it matters is blocked, never guessed.

It also keeps the session's GitHub identity as `make agent` set it (section 07): no command changes
the token or config variables git and gh read, prints or switches the gh login, or asks git for a
stored credential. And git's own files (.git/config, .git/hooks, refs) change only through git.

Known limits (the pre-push hook and server-side branch protection are the other half): scripts run
from a file, a file passed to `source`, and programs the shell reader doesn't know aren't looked
into; text built at run time from pieces (`X=gi; ${X}t push`) isn't followed; `git push` with no
refspec is checked against the branch, its push target and `push.default`, not `remote.*.push`
settings already in the repo."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from guard import branches, paths
from guard.config import Config
from guard.ghargs import parse_api, parse_gh
from guard.gitargs import GitCall, parse_git
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.common import UNREADABLE_FIX, NoCommand, bash_text, block, no_command
from guard.shell import Command, Unparseable, inline_code, may_run, mentions, program, split_commands

RULE = "R-GIT"
TIMEOUT_S = 2.0  # one git read; the whole PreToolUse budget is 1 s, so this only bounds a hang
MAX_ALIAS_DEPTH = 5

FIX_BRANCH = "make a branch: git switch -c <task-id>, commit there, and open a pull request"
FIX_PUSH = "push your task branch (git push -u origin <task-id>) and open a pull request"
FIX_FORCE = "push without force; if the branch moved, rebase on it or start a new branch"
FIX_HOOKS = "let the hooks run; if one fails, fix what it reports"
FIX_RUNTIME = "write the git command out in full, with plain-text arguments"
FIX_SWITCH = "switch branch in its own call (git switch <branch>), then run this one"
FIX_FOLDER = "cd into the folder in its own call, or use git -C <path> with a plain path"
FIX_GUARD = "tell the owner the guard couldn't read git and paste them this message; don't work around it"
FIX_IDENTITY = (
    "leave the session's GitHub identity as make agent set it; if a command needs another login, "
    "ask the owner to run it"
)
FIX_NAMED = "name the branch: git push -u origin <task-id>"
FIX_GIT_FILES = "change git's settings and hooks with git itself (git config ..., pre-commit install), in its own call"
FIX_OWN_CALL = "run it in its own call, after the worktree exists"
FIX_WORKTREE = "make the worktree beside this folder, as a new branch: git worktree add ../<task-id> -b <task-id>"
FIX_PROGRAM = "leave git's settings as they are, and run the program yourself as a plain command the guard can read"
FIX_MAKE = (
    "run the target as the Makefile defines it, with plain values (make <target> NAME=<value>); to change "
    "what a target does, change the Makefile with the owner's decision"
)

FIX_MAKE_VALUE = (
    "write each value out, one plain make line per value (make <target> NAME=<value>), with no loop and no variable"
)

# git's own commands. A name not here may be an alias, which is read from the repo's settings.
_KNOWN = frozenset(
    {
        "add",
        "am",
        "annotate",
        "apply",
        "archive",
        "backfill",
        "bisect",
        "blame",
        "branch",
        "bugreport",
        "bundle",
        "cat-file",
        "check-attr",
        "check-ignore",
        "check-mailmap",
        "check-ref-format",
        "checkout",
        "checkout-index",
        "cherry",
        "cherry-pick",
        "citool",
        "clean",
        "clone",
        "column",
        "commit",
        "commit-graph",
        "commit-tree",
        "config",
        "count-objects",
        "credential",
        "describe",
        "diagnose",
        "diff",
        "diff-files",
        "diff-index",
        "diff-tree",
        "difftool",
        "fast-export",
        "fast-import",
        "fetch",
        "fetch-pack",
        "filter-branch",
        "for-each-ref",
        "for-each-repo",
        "format-patch",
        "fsck",
        "gc",
        "get-tar-commit-id",
        "grep",
        "gui",
        "hash-object",
        "help",
        "hook",
        "index-pack",
        "init",
        "init-db",
        "instaweb",
        "interpret-trailers",
        "log",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "mailinfo",
        "mailsplit",
        "maintenance",
        "merge",
        "merge-base",
        "merge-file",
        "merge-index",
        "merge-tree",
        "mergetool",
        "mktag",
        "mktree",
        "multi-pack-index",
        "mv",
        "name-rev",
        "notes",
        "pack-objects",
        "pack-refs",
        "prune",
        "prune-packed",
        "pull",
        "push",
        "range-diff",
        "read-tree",
        "rebase",
        "receive-pack",
        "reflog",
        "refs",
        "remote",
        "repack",
        "replace",
        "replay",
        "request-pull",
        "rerere",
        "reset",
        "restore",
        "rev-list",
        "rev-parse",
        "revert",
        "rm",
        "send-email",
        "send-pack",
        "shortlog",
        "show",
        "show-branch",
        "show-index",
        "show-ref",
        "sparse-checkout",
        "stash",
        "status",
        "stripspace",
        "submodule",
        "switch",
        "symbolic-ref",
        "tag",
        "unpack-file",
        "unpack-objects",
        "update-index",
        "update-ref",
        "update-server-info",
        "upload-archive",
        "upload-pack",
        "var",
        "verify-commit",
        "verify-pack",
        "verify-tag",
        "version",
        "whatchanged",
        "worktree",
        "write-tree",
    }
)
# Commands that run git hooks: settings or variables that turn hooks off are refused on these.
_HOOKED = frozenset({"commit", "push", "merge", "rebase", "am", "cherry-pick", "revert", "pull"})
# Variables hook managers read to skip hooks (pre-commit, husky, lefthook).
_SKIP_VARS = frozenset({"SKIP", "HUSKY", "HUSKY_SKIP_HOOKS", "LEFTHOOK", "LEFTHOOK_EXCLUDE"})
_EXPORTS = frozenset({"export", "declare", "typeset", "readonly", "local"})
# Variables that decide which GitHub identity git and gh act as (wrappers/agent_session.py sets them).
_IDENTITY_VARS = frozenset(
    {
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "GH_CONFIG_DIR",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
        "SSH_AUTH_SOCK",
        "REKHA_AGENT_LOGIN",
    }
)
# Variables that move where git and gh read their settings from (aliases, hooksPath, stored logins).
_SETTINGS_VARS = frozenset({"HOME", "XDG_CONFIG_HOME", "GIT_EXEC_PATH"})

# git options that name a program for git to run (on the other end of a fetch or push, or as an archiver)
_PROGRAM_OPTIONS = ("--upload-pack", "--receive-pack", "--exec")
_PROGRAM_SUBS = frozenset(
    {"fetch", "pull", "clone", "ls-remote", "push", "send-pack", "fetch-pack", "archive", "remote"}
)
# make's options and variables that run code the guard can't read: another makefile, text evaluated as
# make code, another shell. A command-line variable's value may reach a recipe's shell, so it stays plain.
_MAKE_LONG = ("--eval", "--file", "--makefile", "--directory", "--include-dir")
_MAKE_SHORT = frozenset("fCEI")
_MAKE_VALUED = frozenset("jlOoW")  # short options whose value is the rest of the word
_MAKE_VARS = frozenset(
    {"SHELL", ".SHELLFLAGS", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES", "MAKESHELL", "MAKE"}
)
_SHELL_CHARS = re.compile(r"[;&|$`'\"<>(){}\\\n\r#]")
_GH_AUTH = frozenset({"token", "switch", "login", "logout", "refresh", "setup-git"})
_FORCE = ("force", "force-with-lease", "force-if-includes")
_REF_MUTATION = re.compile(r"\b(createCommitOnBranch|updateRefs?|createRef|deleteRef)\b", re.IGNORECASE)
# An account with write access can change or delete anyone's comment, and the comment keeps its author: an agent
# could write the owner's yes there, or take their stop away (R059, R079).
_COMMENT_MUTATION = re.compile(r"\b(updateIssueComment|deleteIssueComment)\b", re.IGNORECASE)
# R086: the repository itself. Deleting, archiving, renaming, moving or publishing it can't be taken back with git.
_REPO_ACTIONS = frozenset({"delete", "archive", "unarchive", "rename", "transfer"})
_REPO_ADDRESS = re.compile(r"(?:repos/[^/]+/[^/]+(?:/transfer)?|repositories/[^/]+)")  # every write there is a setting
_REPO_MUTATION = re.compile(r"\b(delete|archive|unarchive|update|rename|transfer)Repository\b", re.IGNORECASE)
THE_OWNERS = "deleting, archiving, renaming, moving or changing who sees the repository is the owner's to do"
FIX_REPO = (
    "tell the owner what you think it needs and why; they do it by hand, on the repository's Settings page on GitHub"
)
FIX_COMMENT = (
    "write a new comment (gh pr comment <number> --body …), or change your own last one (gh pr comment --edit-last), "
    "but never one that asks the owner for a yes: an edited question doesn't count"
)


@dataclass(frozen=True)
class _Spec:
    """A git command's options that take a value: short letters, and long names (value as the next
    word when written without `=`). Only options whose value is required belong here; an optional
    value is always attached (`-S<key>`), so listing one would swallow the next flag."""

    shorts: str = ""
    longs: frozenset[str] = frozenset()


def _spec(shorts: str, *longs: str) -> _Spec:
    return _Spec(shorts, frozenset(longs))


_SPECS = {
    "push": _spec("o", "repo", "receive-pack", "exec", "push-option", "recurse-submodules"),
    "send-pack": _spec("", "receive-pack", "exec", "remote"),
    "commit": _spec(
        "mFCct", "message", "file", "reuse-message", "reedit-message", "fixup", "squash", "author", "date",
        "template", "cleanup", "trailer", "pathspec-from-file",
    ),
    "merge": _spec("mFsX", "message", "file", "strategy", "strategy-option", "cleanup", "into-name"),
    "pull": _spec("sXo", "strategy", "strategy-option", "depth", "deepen", "shallow-since", "shallow-exclude",
                  "upload-pack", "server-option", "negotiation-tip"),
    "rebase": _spec("sXxC", "onto", "strategy", "strategy-option", "exec", "whitespace"),
    "branch": _spec("u", "set-upstream-to", "format", "sort", "points-at"),
    "switch": _spec("cC", "create", "force-create", "orphan", "conflict"),
    "checkout": _spec("bB", "orphan", "conflict", "pathspec-from-file"),
    "worktree": _spec("bB", "reason"),
    "config": _spec("f", "file", "blob", "type", "default", "comment"),
    "update-ref": _spec("m"),
}  # fmt: skip


class _Block(Exception):
    def __init__(self, what: str, fix: str):
        super().__init__(what)
        self.what = what
        self.fix = fix


@dataclass
class _Args:
    """A git command's arguments, read with its _Spec. `opts` holds each option as written (`-n`,
    `--message`) with its value; `dynamic` is set when a word known only at run time sits where an
    option or a positional goes (it could be any flag)."""

    opts: list[tuple[str, str | None]] = field(default_factory=list)
    positionals: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)  # after `--`
    dynamic_pos: set[int] = field(default_factory=set)
    dynamic: bool = False

    def short(self, letter: str) -> str | None:
        return f"-{letter}" if any(name == f"-{letter}" for name, _ in self.opts) else None

    def long(self, *names: str) -> str | None:
        """The first long option given that names one of `names`, also abbreviated (git takes any
        unambiguous prefix of two letters or more)."""
        for given, _ in self.opts:
            if given.startswith("--") and len(given) >= 4 and any(n.startswith(given[2:]) for n in names):
                return given
        return None

    def value(self, *names: str) -> str | None:
        for given, value in self.opts:
            if given in names:
                return value
        return None


def _scan(args: list[str], unknown: set[int], spec: _Spec) -> _Args:
    out = _Args()
    i = 0
    dashdash = False
    while i < len(args):
        arg = args[i]
        if dashdash:
            out.paths.append(arg)
        elif i in unknown and not _late_option(arg, spec, out):
            out.dynamic = True
            out.dynamic_pos.add(len(out.positionals))
            out.positionals.append(arg)
        elif i in unknown:
            pass  # an option whose own value is known only at run time (`--message=$MSG`)
        elif arg == "--":
            dashdash = True
        elif arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if eq:
                out.opts.append((name, value))
            elif name[2:] in spec.longs and i + 1 < len(args):
                out.opts.append((name, args[i + 1]))
                i += 1
            else:
                out.opts.append((name, None))
        elif arg.startswith("-") and len(arg) > 1:
            for j in range(1, len(arg)):
                letter = arg[j]
                if letter in spec.shorts:
                    rest = arg[j + 1 :]
                    if rest:
                        out.opts.append((f"-{letter}", rest))
                    elif i + 1 < len(args):
                        out.opts.append((f"-{letter}", args[i + 1]))
                        i += 1
                    else:
                        out.opts.append((f"-{letter}", None))
                    break
                out.opts.append((f"-{letter}", None))
        else:
            out.positionals.append(arg)
        i += 1
    return out


def _late_option(arg: str, spec: _Spec, out: _Args) -> bool:
    """For a word known only at run time: True when its known start already makes it an option with
    a value (`--message=$MSG`, `-m"$MSG"`), recording the option; False when the unknown part could
    still be a flag."""
    known = re.split(r"[$`]", arg, maxsplit=1)[0]
    if known.startswith("--") and "=" in known:
        out.opts.append((known.partition("=")[0], None))
        return True
    if known.startswith("-") and not known.startswith("--"):
        for j in range(1, len(known)):
            if known[j] in spec.shorts:
                out.opts.append((f"-{known[j]}", None))
                return True
            out.opts.append((f"-{known[j]}", None))
    return False


@dataclass(frozen=True)
class _Head:
    """Where a repo's HEAD is. `key` is its git folder (one per worktree; "" outside a repo). `names`
    holds the branches it may be on: "" for a detached HEAD, "?" for one the guard can't name.
    `read`: it came from git, not from an earlier command in the same call."""

    key: str
    names: frozenset[str]
    unborn: bool = False
    read: bool = False


@dataclass
class _Git:
    """One git command to check."""

    call: GitCall
    args: _Args
    env: dict[str, str]
    folder_known: bool
    depth: int


def _branch(ref: str) -> str:
    """A branch name from a ref; "" for refs that aren't branches (tags, notes). `heads/main` is main
    too: git matches a push target against refs/<name> on the remote."""
    if ref.startswith("refs/heads/"):
        return ref[len("refs/heads/") :]
    if ref.startswith("heads/"):
        return ref[len("heads/") :]
    return "" if ref.startswith("refs/") else ref


def _first(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0][:200] if lines else "no message"


def _existing(path: Path) -> Path:
    """The folder itself, or its nearest parent that exists (a `cd` into a folder made earlier in the
    same call; the branch is then the parent's, which is also where a failed `cd ;` leaves git)."""
    p = Path(os.path.normpath(path))
    while not p.is_dir() and p != p.parent:
        p = p.parent
    return p


def _guarded_key(key: str) -> str | None:
    k = key.lower()
    if k == "core.hookspath":
        return "can turn the git hooks off"
    if k.startswith("alias."):
        return "defines a git alias, which the guard can read only when the alias runs"
    if k == "include.path" or (k.startswith("includeif.") and k.endswith(".path")):
        return "loads git settings from another file, which can turn the hooks off"
    if k.startswith("remote.") and k.rsplit(".", 1)[-1] in ("push", "mirror"):
        return "changes what git push sends"
    if k == "push.default" or (k.startswith("branch.") and k.endswith(".merge")):
        return "changes where a plain git push lands"
    if k.startswith("credential.") or k in ("core.sshcommand", "core.askpass") or k.endswith(".extraheader"):
        return "changes the identity git pushes as"
    if (
        k in ("core.fsmonitor", "core.editor", "sequence.editor", "diff.external", "core.gitproxy")
        or k in ("core.alternaterefscommand", "interactive.difffilter")
        or (k.startswith("remote.") and k.rsplit(".", 1)[-1] in ("uploadpack", "receivepack", "vcs"))
        or k in ("gpg.program", "uploadpack.packobjectshook", "protocol.allow")
        or (k.startswith("protocol.") and k.endswith(".allow"))
        or (k.startswith("diff.") and k.endswith((".textconv", ".command")))
        or (k.startswith("filter.") and k.endswith((".clean", ".smudge", ".process")))
        or (k.startswith("merge.") and k.endswith(".driver"))
        or (k.startswith("gpg.") and k.endswith(".program"))
    ):
        return "names a program for git to run, which the guard can't read"
    return None


def _env_reason(name: str, *, git_or_gh: bool) -> str | None:
    """Why setting, unsetting or exporting `name` is refused, if it is."""
    if name in _IDENTITY_VARS:
        return f"`{name}` decides which GitHub identity git and gh act as; this session's is fixed"
    if not git_or_gh:
        return None
    if name == "*":
        return "`env -i` drops the session's GitHub identity before git or gh runs"
    if name in _SETTINGS_VARS:
        return f"`{name}=` makes git and gh read their settings and logins from another place"
    if name.startswith("GIT_CONFIG") and name != "GIT_CONFIG_NOSYSTEM":
        return f"git settings passed in {name} can turn the hooks off or add an alias the guard can't read"
    return None


def _tracked(remote_branch: str) -> set[str]:
    """The local branches `--track <remote>/<branch>` may make: every split of the name (a remote's
    name may hold a `/`)."""
    parts = remote_branch.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))}


class _Checker:
    def __init__(self, cwd: Path, cfg: Config):
        self.cwd = cwd
        self.protected = cfg.protected_branches
        self.exported: dict[str, str] = {}
        self.assigned: dict[str, str] = {}  # bare `NAME=value` so far: exported by `export NAME` or `set -a`
        self.allexport = False
        self.upstream_changed = False  # an earlier command changed where the branch pushes
        self.new_worktree = False  # an earlier command made a worktree or a clone
        self.heads: dict[str, _Head] = {}
        self.handlers: dict[str, Callable[[_Git], None]] = {
            "commit": self.commit,
            "push": self.push,
            "send-pack": self.send_pack,
            "merge": self.merge,
            "pull": self.pull,
            "rebase": self.rebase,
            "reset": self.reset,
            "cherry-pick": self.sequencer,
            "revert": self.sequencer,
            "am": self.sequencer,
            "branch": self.branch,
            "update-ref": self.update_ref,
            "symbolic-ref": self.symbolic_ref,
            "fast-import": self.fast_import,
            "filter-branch": self.filter_branch,
            "switch": self.switch,
            "checkout": self.checkout,
            "config": self.config,
            "credential": self.credential,
            "worktree": self.worktree,
            "clone": self.worktree,
        }

    # --- walking the commands ------------------------------------------------------------------

    def run(self, commands: list[Command], base: Path, depth: int = 0) -> None:
        for cmd in commands:
            self.command(cmd, base, depth)

    def command(self, cmd: Command, base: Path, depth: int) -> None:
        name = program(cmd.argv[0]) if cmd.argv else ""
        for var in cmd.env:
            reason = _env_reason(var, git_or_gh=name in ("git", "gh"))
            if reason:
                raise _Block(reason, FIX_IDENTITY if var in _IDENTITY_VARS or var == "*" else FIX_HOOKS)
        if not cmd.argv:  # a bare assignment: exported later by `export NAME`, or now under `set -a`
            self.assigned.update(cmd.env)
            if self.allexport:
                self.exported.update(cmd.env)
            return
        if name in _EXPORTS:
            self.export(cmd)
            return
        if name == "unset":
            for var in cmd.argv[1:]:
                reason = _env_reason(var, git_or_gh=True)
                if reason and (var in _IDENTITY_VARS or var.startswith("GIT_CONFIG")):
                    raise _Block(f"unsetting {var} changes the identity or settings git and gh use", FIX_IDENTITY)
            return
        if name == "set":
            flags = [a for a in cmd.argv[1:] if a.startswith("-") and not a.startswith("--")]
            if any("a" in f[1:] for f in flags) or "allexport" in cmd.argv[1:]:
                self.allexport = True
            return
        code = inline_code(cmd)
        if code is not None and mentions(code, {"git", "gh"}):
            raise _Block("inline code that runs git or gh can't be checked", "run git and gh in the shell itself")
        if name in ("make", "gmake"):
            self.make(cmd)
            return
        if name == "gh":
            self.gh(cmd)
            return
        if name != "git":
            return
        folder = paths.folder_of(base, cmd)
        try:
            call = parse_git(cmd.argv, folder or base)
        except Unparseable as e:
            raise _Block(f"git's own options can't be read ({e.reason})", FIX_RUNTIME) from None
        if call is None:
            return
        offset = len(cmd.argv) - len(call.args)  # where the subcommand's arguments start
        if call.subcommand and offset - 1 in cmd.unknown:
            raise _Block("the git subcommand is known only at run time", FIX_RUNTIME)
        folder_known = folder is not None and not any(i < offset for i in cmd.unknown)
        unknown = {i - offset for i in cmd.unknown if i >= offset}
        if cmd.open_args and (call.subcommand in self.handlers or call.subcommand not in _KNOWN):
            raise _Block(f"`git {call.subcommand}` gets more arguments at run time (xargs)", FIX_RUNTIME)
        self.check(call, unknown, {**self.exported, **cmd.env}, folder_known, depth)

    def export(self, cmd: Command) -> None:
        for i, word in enumerate(cmd.argv[1:], start=1):
            if word.startswith("-"):
                continue
            name, eq, value = word.partition("=")
            reason = _env_reason(name, git_or_gh=False)
            if reason:
                raise _Block(reason, FIX_IDENTITY)
            if eq:
                self.exported[name] = "$?" if i in cmd.unknown else value
            elif i not in cmd.unknown:  # `export NAME`: the value set earlier, or one the guard can't see
                self.exported[name] = self.assigned.get(name, "$?")

    def check(self, call: GitCall, unknown: set[int], env: dict[str, str], folder_known: bool, depth: int) -> None:
        sub = call.subcommand
        for key, value in call.config.items():
            reason = _guarded_key(key)
            if reason:
                raise _Block(f"`git -c {key}` {reason}", FIX_HOOKS)
            if key.lower().startswith("alias.") and value.startswith("$"):
                raise _Block(f"the git alias in `--config-env={key}` is known only at run time", FIX_RUNTIME)
        for name in env:  # also what an earlier `export` set
            reason = _env_reason(name, git_or_gh=True)
            if reason:
                raise _Block(reason, FIX_IDENTITY if name in _IDENTITY_VARS or name == "*" else FIX_HOOKS)
            if name in _SKIP_VARS and sub in _HOOKED:
                raise _Block(f"`{name}=` skips the git hooks", FIX_HOOKS)
        if sub in _PROGRAM_SUBS:
            self.program_options(call)
        if sub.startswith("credential-"):
            self.credential(_Git(call, _Args(), env, folder_known, depth))
        if sub == "subtree":
            self.subtree(_Git(call, _scan(call.args, unknown, _spec("P", "prefix")), env, folder_known, depth))
            return
        if sub and sub not in _KNOWN:
            self.alias(call, unknown, env, folder_known, depth)
            return
        handler = self.handlers.get(sub)
        if handler is not None:
            handler(_Git(call, _scan(call.args, unknown, _SPECS.get(sub, _Spec())), env, folder_known, depth))

    def program_options(self, call: GitCall) -> None:
        """`--upload-pack=<cmd>`, `--receive-pack`, `--exec` (git takes any unambiguous start of them),
        and clone's and ls-remote's `-u <cmd>`: git runs the program, which the guard can't read."""
        for arg in call.args:
            if arg == "--":
                return
            name = arg.partition("=")[0]
            if arg.startswith("--") and len(name) > 2 and any(o.startswith(name) for o in _PROGRAM_OPTIONS):
                raise _Block(f"`git {call.subcommand} {name}` names a program for git to run", FIX_PROGRAM)
            short = arg.startswith("-") and not arg.startswith("--")
            if short and call.subcommand in ("clone", "ls-remote") and "u" in arg[1:]:
                raise _Block(f"`git {call.subcommand} -u` names a program for git to run", FIX_PROGRAM)

    def make(self, cmd: Command) -> None:
        """make with another makefile, folder or shell, `--eval` text, or a variable whose value a recipe's
        shell could run: what runs is known only to make, so the guard can't check it (a push may hide there)."""
        for var, value in {**self.exported, **cmd.env}.items():
            if var in _MAKE_VARS:
                raise _Block(f"`{var}=` changes what make runs", FIX_MAKE)
            if _SHELL_CHARS.search(value):  # make reads the environment as variables a recipe may expand
                raise _Block(
                    f"the value of `{var}` holds `$`, quotes or shell characters, which a recipe's shell may run",
                    FIX_MAKE,
                )
        if cmd.open_args:
            raise _Block("make gets more arguments at run time (xargs)", FIX_MAKE)
        for i, arg in enumerate(cmd.argv[1:], start=1):
            if i in cmd.unknown:
                raise _Block("an argument to make is known only at run time", FIX_MAKE_VALUE)
            if arg.startswith("--"):
                name = arg.partition("=")[0]
                if len(name) > 2 and any(o.startswith(name) for o in _MAKE_LONG):  # make takes any start
                    raise _Block(f"`make {name}` runs make code the guard can't read", FIX_MAKE)
                continue
            if arg.startswith("-") and len(arg) > 1:
                for letter in arg[1:]:
                    if letter in _MAKE_SHORT:
                        raise _Block(f"`make -{letter}` runs make code the guard can't read", FIX_MAKE)
                    if letter in _MAKE_VALUED:
                        break
                continue
            name, eq, value = arg.partition("=")
            if not eq:
                continue  # a target
            base = name.rstrip(":+?!").split()[-1] if name.rstrip(":+?!").split() else ""
            if base in _MAKE_VARS or name.endswith("!"):
                raise _Block(f"`make {name}=` changes what make runs", FIX_MAKE)
            if _SHELL_CHARS.search(arg):  # make expands the name too: `X$(shell …)=1`
                raise _Block(
                    f"`{base or name}=` holds `$`, quotes or shell characters, which make or a recipe's shell may run",
                    FIX_MAKE,
                )

    # --- the branch ------------------------------------------------------------------------------

    def git(self, g: _Git, *args: str) -> subprocess.CompletedProcess[str]:
        """Run git read-only in the command's repo (its folder, --git-dir and --work-tree)."""
        if not g.folder_known:
            raise _Block("the folder git runs in is known only at run time", FIX_FOLDER)
        git_dir, work_tree = g.call.git_dir, g.call.work_tree
        for var in ("GIT_DIR", "GIT_WORK_TREE"):
            value = g.env.get(var)
            if value is None:
                continue
            if "$" in value or "`" in value:
                raise _Block(f"{var} is known only at run time", FIX_RUNTIME)
            path = g.call.cwd / Path(value).expanduser()
            if var == "GIT_DIR" and git_dir is None:
                git_dir = path
            if var == "GIT_WORK_TREE" and work_tree is None:
                work_tree = path
        exe = shutil.which("git")
        if exe is None:
            raise _Block(
                "git isn't on PATH, so the guard can't read which branch this runs on",
                "put git on the PATH the agent's shell uses, or tell the owner and paste them this message",
            )
        argv = [exe, "-C", str(_existing(g.call.cwd))]
        if git_dir is not None:
            argv += ["--git-dir", str(git_dir)]
        if work_tree is not None:
            argv += ["--work-tree", str(work_tree)]
        env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
        try:
            return subprocess.run(
                [*argv, *args],
                capture_output=True,
                text=True,
                timeout=TIMEOUT_S,
                env=env,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise _Block(f"git took over {TIMEOUT_S:g} s to answer the guard", FIX_GUARD) from None
        except OSError as e:
            raise _Block(f"git couldn't run ({type(e).__name__})", FIX_GUARD) from None

    def head(self, g: _Git) -> _Head:
        if self.new_worktree and g.folder_known and not g.call.cwd.is_dir():
            raise _Block(
                "this runs in a folder that an earlier command in the same call makes (a worktree or a clone), "
                "so the guard can't read its branch yet",
                FIX_OWN_CALL,
            )
        r = self.git(g, "rev-parse", "--absolute-git-dir")
        if r.returncode != 0:
            if "not a git repository" in r.stderr:
                return _Head("", frozenset())
            raise _Block(f"git couldn't read the repo ({_first(r.stderr)})", FIX_GUARD)
        key = r.stdout.strip()
        if key in self.heads:
            return self.heads[key]
        r = self.git(g, "symbolic-ref", "-q", "HEAD")
        if r.returncode == 0:
            name = _branch(r.stdout.strip()) or r.stdout.strip()
        elif r.returncode == 1:
            name = ""  # detached
        else:
            raise _Block(f"git couldn't read the branch ({_first(r.stderr)})", FIX_GUARD)
        unborn = bool(name) and self.git(g, "rev-parse", "-q", "--verify", "HEAD").returncode != 0
        head = _Head(key, frozenset({name}), unborn=unborn, read=True)
        self.heads[key] = head
        return head

    def is_protected(self, name: str) -> bool:
        if name == "?":
            return True
        return branches.is_protected(name, self.protected)  # the one matcher, push.py's too (R054)

    def names(self, g: _Git) -> frozenset[str]:
        """The branches the command's HEAD may be on; blocks when the guard can't tell."""
        head = self.head(g)
        if "?" in head.names:
            raise _Block("an earlier command in this call switched to a branch the guard can't name", FIX_SWITCH)
        return head.names

    def on_protected(self, g: _Git, action: str, *, first_commit_ok: bool = False) -> _Head:
        head = self.head(g)
        if not head.key:
            return head  # not a repo: nothing to protect
        if "?" in head.names:
            raise _Block(f"{action} after a branch switch the guard can't follow", FIX_SWITCH)
        hit = sorted(n for n in head.names if self.is_protected(n))
        if not hit or (first_commit_ok and head.unborn):
            return head
        if len(head.names) > 1:
            raise _Block(
                f"{action} on a branch the guard can't name after `git checkout` (it may be {hit[0]})",
                "switch with git switch <branch> in its own call, then run this one",
            )
        raise _Block(f"{action} on the protected branch {hit[0]}", FIX_BRANCH)

    def set_head(self, g: _Git, names: set[str]) -> None:
        head = self.head(g)
        if head.key:
            self.heads[head.key] = _Head(head.key, frozenset(names))

    # --- the commands ------------------------------------------------------------------------------

    def commit(self, g: _Git) -> None:
        flag = g.args.short("n") or g.args.long("no-verify")
        if flag:
            raise _Block(f"`git commit {flag}` skips the commit hooks", FIX_HOOKS)
        if g.args.dynamic:
            raise _Block("a `git commit` argument is known only at run time (it could be --no-verify)", FIX_RUNTIME)
        head = self.on_protected(g, "committing", first_commit_ok=True)
        if head.key and head.unborn:
            self.heads[head.key] = replace(head, unborn=False)

    def push(self, g: _Git) -> None:
        a = g.args
        flag = a.short("f") or a.long(*_FORCE)
        if flag:
            raise _Block(f"a force-push (`{flag}`)", FIX_FORCE)
        flag = a.long("mirror", "all", "branches", "prune")
        if flag:
            raise _Block(f"`git push {flag}` pushes or deletes every branch, protected ones too", FIX_PUSH)
        flag = a.long("receive-pack", "exec")
        if flag:
            raise _Block(f"`git push {flag}` runs another program as the remote end", FIX_PUSH)
        flag = a.long("no-verify")
        if flag:
            raise _Block(f"`git push {flag}` skips the pre-push hook", FIX_HOOKS)
        if a.dynamic:
            raise _Block("a `git push` argument is known only at run time", FIX_RUNTIME)
        refspecs = a.positionals[1:]
        if not refspecs:
            if a.long("tags"):
                return  # tags only
            names = self.names(g)
            head = self.head(g)
            if head.key:
                mode = self.git(g, "config", "--get", "push.default").stdout.strip().lower()
                if mode == "matching":
                    raise _Block(
                        "push.default is `matching`, so a plain `git push` sends every matching branch", FIX_NAMED
                    )
                if mode in ("upstream", "tracking") and (not head.read or self.upstream_changed):
                    raise _Block(
                        "an earlier command in this call changed the branch or its upstream, and push.default is "
                        f"`{mode}`, so the guard can't tell where a plain `git push` lands",
                        FIX_NAMED,
                    )
                self.check_targets([*names, *self.push_targets(g, head)])
            return
        self.check_targets(self.destinations(g, refspecs, delete=bool(a.short("d") or a.long("delete"))))

    def send_pack(self, g: _Git) -> None:
        a = g.args
        flag = a.short("f") or a.long("force", "all", "mirror")
        if flag:
            raise _Block(f"`git send-pack {flag}` forces or pushes every branch", FIX_FORCE)
        if a.dynamic:
            raise _Block("a `git send-pack` argument is known only at run time", FIX_RUNTIME)
        if len(a.positionals) < 2:
            raise _Block("`git send-pack` with no refs pushes every matching branch", FIX_PUSH)
        self.check_targets(self.destinations(g, a.positionals[1:], delete=False))

    def destinations(self, g: _Git, refspecs: list[str], *, delete: bool) -> list[str]:
        out: list[str] = []
        for spec in refspecs:
            if spec.startswith("+"):
                raise _Block(f"a force-push (the `+` in {spec})", FIX_FORCE)
            src, colon, dst = spec.partition(":")
            if not colon:
                dst = src
            if not src and not dst:
                raise _Block("`git push <remote> :` pushes every matching branch", FIX_PUSH)
            if dst in ("HEAD", "@") and not delete:
                out.extend(self.names(g))
            elif any(ch in dst for ch in "*?["):
                out.append(dst if dst.startswith(("refs/", "heads/")) else _branch(dst))
            else:
                out.append(_branch(dst))
        return out

    def push_targets(self, g: _Git, head: _Head) -> list[str]:
        """Where a plain `git push` sends the branch read from git: its push target's branch name, with
        every remote-name split tried (a remote name may hold a `/`)."""
        if not head.read:
            return []
        r = self.git(g, "rev-parse", "--symbolic-full-name", "@{push}")
        ref = r.stdout.strip() if r.returncode == 0 else ""
        if ref.startswith("refs/remotes/"):
            parts = ref[len("refs/remotes/") :].split("/")
            return ["/".join(parts[i:]) for i in range(1, len(parts))]
        return [_branch(ref)] if ref.startswith("refs/heads/") else []

    def check_targets(self, names: list[str]) -> None:
        for name in names:
            # `refs/*:refs/*` or `refs/heads/*`: a pattern that takes in a protected branch's full name
            if (
                any(ch in name for ch in "*?[")
                and not self.is_protected(name)
                and branches.takes_in(name, self.protected)
            ):
                raise _Block(f"pushing to {name}, which takes in a protected branch", FIX_PUSH)
            if self.is_protected(name):
                if name == "?":
                    raise _Block("pushing a branch the guard can't name", FIX_SWITCH)
                if any(ch in name for ch in "*?["):
                    raise _Block(f"pushing to {name}, which takes in a protected branch", FIX_PUSH)
                raise _Block(f"pushing to the protected branch {name}", FIX_PUSH)

    def merge(self, g: _Git) -> None:
        flag = g.args.long("no-verify")
        if flag:
            raise _Block(f"`git merge {flag}` skips the merge hooks", FIX_HOOKS)
        if g.args.long("abort", "quit"):
            return
        if g.args.dynamic:
            raise _Block("a `git merge` argument is known only at run time", FIX_RUNTIME)
        self.on_protected(g, "merging")

    def pull(self, g: _Git) -> None:
        flag = g.args.long("no-verify")
        if flag:
            raise _Block(f"`git pull {flag}` skips the merge hooks", FIX_HOOKS)

    def rebase(self, g: _Git) -> None:
        a = g.args
        flag = a.long("no-verify")
        if flag:
            raise _Block(f"`git rebase {flag}` skips the rebase hook", FIX_HOOKS)
        if a.long("abort", "quit"):
            return
        if a.dynamic:
            raise _Block("a `git rebase` argument is known only at run time", FIX_RUNTIME)
        for name in a.positionals[1:]:  # `git rebase <upstream> <branch>` checks out <branch> first
            if self.is_protected(_branch(name)):
                raise _Block(f"rebasing the protected branch {name}", FIX_BRANCH)
        self.on_protected(g, "rebasing")

    def reset(self, g: _Git) -> None:
        a = g.args
        quiet_only = all(name in ("-q", "--quiet") for name, _ in a.opts)
        if not a.dynamic and not a.positionals and quiet_only:
            return  # `git reset` or `git reset -- <paths>`: unstaging, HEAD stays
        self.on_protected(g, "resetting")

    def sequencer(self, g: _Git) -> None:
        sub = g.call.subcommand
        flag = g.args.long("no-verify")
        if flag:
            raise _Block(f"`git {sub} {flag}` skips the git hooks", FIX_HOOKS)
        if g.args.long("abort", "quit"):
            return
        self.on_protected(g, f"`git {sub}`")

    def credential(self, g: _Git) -> None:
        raise _Block("asking git for a stored credential (`git credential`)", FIX_IDENTITY)

    def worktree(self, g: _Git) -> None:
        if g.call.subcommand == "clone" or g.args.positionals[:1] == ["add"] or g.args.dynamic:
            self.new_worktree = True
        if g.call.subcommand == "worktree" and (g.args.positionals[:1] == ["add"] or 0 in g.args.dynamic_pos):
            self.worktree_add(g)

    def worktree_add(self, g: _Git) -> None:
        """`git worktree add`, which the builder may run unasked: never a reset of a protected branch
        (`-B main`, as `git switch -C`), and the new folder only beside the repo's top. Anywhere else a
        checkout of the agent's own branch would write files the Edit tool asks about (`.claude/`,
        `tools/guard/`) or that other programs load (a skills folder in the home folder)."""
        a = g.args
        forced = a.value("-B")
        if forced is not None and self.is_protected(_branch(forced)):
            raise _Block(f"`git worktree add -B` resets the protected branch {forced}", FIX_BRANCH)
        if a.dynamic:
            raise _Block("a `git worktree add` argument is known only at run time", FIX_RUNTIME)
        pos = a.positionals[1:]
        if not pos:
            return  # git refuses it: no folder
        r = self.git(g, "rev-parse", "--show-toplevel")
        if r.returncode != 0:
            raise _Block(f"git couldn't read the repo ({_first(r.stderr)})", FIX_GUARD)
        top = Path(r.stdout.strip()).resolve()
        folder = (g.call.cwd / Path(pos[0]).expanduser()).resolve()
        project = paths.repo_top(self.cwd)
        inside = [t for t in (top, project.resolve() if project else None) if t and folder.is_relative_to(t)]
        if inside or folder.parent != top.parent:
            raise _Block(f"`git worktree add` makes the folder {pos[0]}, which isn't beside the repo", FIX_WORKTREE)

    def subtree(self, g: _Git) -> None:
        pos = g.args.positionals
        if g.args.dynamic:
            raise _Block("a `git subtree` argument is known only at run time", FIX_RUNTIME)
        if pos[:1] == ["push"]:
            self.check_targets(self.destinations(g, pos[2:], delete=False))

    def branch(self, g: _Git) -> None:
        a = g.args
        if a.short("u") or a.long("set-upstream-to", "unset-upstream", "track"):
            self.upstream_changed = True
        delete = a.short("d") or a.short("D") or a.long("delete")
        move = a.short("m") or a.short("M") or a.long("move")
        copy = a.short("c") or a.short("C") or a.long("copy")
        force = a.short("f") or a.long("force")
        if not (delete or move or copy or force):
            return
        if a.dynamic:
            raise _Block("a `git branch` argument is known only at run time", FIX_RUNTIME)
        pos = a.positionals
        if delete:
            targets, verb = pos, "deletes"
        elif move:
            targets, verb = (pos if len(pos) > 1 else [*pos, *self.names(g)]), "renames"
        elif copy:
            targets, verb = pos[-1:], "overwrites"
        else:
            targets, verb = pos[:1], "moves"
        for name in targets:
            if self.is_protected(_branch(name)):
                raise _Block(f"`git branch` {verb} the protected branch {name}", FIX_BRANCH)

    def update_ref(self, g: _Git) -> None:
        a = g.args
        if a.long("stdin"):
            raise _Block("`git update-ref --stdin` reads the refs it changes from its input", FIX_RUNTIME)
        if a.dynamic:
            raise _Block("a `git update-ref` argument is known only at run time", FIX_RUNTIME)
        if not a.positionals:
            return
        ref = a.positionals[0]
        names = self.names(g) if ref == "HEAD" and not a.long("no-deref") else {_branch(ref)}
        for name in names:
            if self.is_protected(name):
                raise _Block(f"moving the protected branch {name} with git update-ref", FIX_BRANCH)

    def fast_import(self, g: _Git) -> None:
        raise _Block("`git fast-import` reads the refs it moves from its input, protected branches too", FIX_RUNTIME)

    def filter_branch(self, g: _Git) -> None:
        a = g.args
        if a.long("all", "branches") or a.dynamic:
            raise _Block("`git filter-branch --all` rewrites every branch, protected ones too", FIX_BRANCH)
        for name in a.positionals:
            if self.is_protected(_branch(name)):
                raise _Block(f"`git filter-branch` rewrites the protected branch {name}", FIX_BRANCH)
        self.on_protected(g, "rewriting history")

    def symbolic_ref(self, g: _Git) -> None:
        a = g.args
        if len(a.positionals) == 2 and a.positionals[0] == "HEAD":
            self.set_head(g, {"?" if 1 in a.dynamic_pos else _branch(a.positionals[1])})

    def switch(self, g: _Git) -> None:
        a = g.args
        forced = a.value("-C", "--force-create", "--orphan")
        if forced is not None and self.is_protected(forced):
            raise _Block(f"`git switch` resets the protected branch {forced}", FIX_BRANCH)
        new = forced if forced is not None else a.value("-c", "--create")
        if any(name in ("-c", "-C", "--create", "--force-create", "--orphan") for name, _ in a.opts):
            target = new if new is not None else "?"  # a name known only at run time
        elif a.short("d") or a.long("detach"):
            target = ""
        elif a.positionals:
            first = a.positionals[0]
            if a.short("t") or a.long("track"):
                self.set_head(g, _tracked(first))  # `--track origin/main` makes and switches to main
                return
            target = "?" if 0 in a.dynamic_pos or first == "-" or "@{" in first else first
        else:
            return
        self.set_head(g, {target})

    def checkout(self, g: _Git) -> None:
        a = g.args
        forced = a.value("-B", "--orphan")
        if forced is not None and self.is_protected(forced):
            raise _Block(f"`git checkout` resets the protected branch {forced}", FIX_BRANCH)
        if any(name in ("-b", "-B", "--orphan") for name, _ in a.opts):
            new = forced if forced is not None else a.value("-b")
            self.set_head(g, {new if new is not None else "?"})
            return
        if a.short("d") or a.long("detach"):
            self.set_head(g, {""})
            return
        if a.paths or a.value("--pathspec-from-file") is not None or a.short("p") or a.long("patch"):
            return  # restores files; HEAD stays
        if not a.positionals:
            return
        first = a.positionals[0]
        if 0 in a.dynamic_pos or first == "-" or "@{" in first:
            self.set_head(g, {"?"})
        elif a.short("t") or a.long("track"):
            self.set_head(g, _tracked(first))  # `--track origin/main` makes and switches to main
        elif len(a.positionals) > 1:
            return  # `git checkout <tree-ish> <paths>`: restores files
        elif (
            self.is_protected(first) or self.git(g, "show-ref", "--verify", "-q", f"refs/heads/{first}").returncode == 0
        ):
            self.set_head(g, {first})
        else:  # a remote branch, a commit or a file: the guard can't tell which
            self.set_head(g, {*self.names(g), first, ""})

    def config(self, g: _Git) -> None:
        a = g.args
        pos = a.positionals
        if pos and pos[0] in ("get", "list", "set", "unset", "rename-section", "remove-section", "edit"):
            if pos[0] in ("get", "list"):
                return
            key_at = 1
        else:
            reads = ("get", "get-all", "get-regexp", "get-urlmatch", "list", "get-color", "get-colorbool")
            if a.short("l") or a.long(*reads):
                return
            writes = a.long("add", "replace-all", "unset", "unset-all", "rename-section", "remove-section")
            if len(pos) <= 1 and not writes and not a.dynamic:
                return  # `git config <name>` reads it
            key_at = 0
        if key_at in a.dynamic_pos or (a.dynamic and len(pos) <= key_at):
            raise _Block("the `git config` setting name is known only at run time", FIX_RUNTIME)
        for name in pos[key_at:]:
            reason = _guarded_key(name)
            if reason:
                raise _Block(f"`git config {name}` {reason}", FIX_HOOKS)

    def alias(self, call: GitCall, unknown: set[int], env: dict[str, str], folder_known: bool, depth: int) -> None:
        sub = call.subcommand
        if depth >= MAX_ALIAS_DEPTH:
            raise _Block("git aliases nested too deep", FIX_RUNTIME)
        value = next((v for k, v in call.config.items() if k.lower() == f"alias.{sub.lower()}"), None)
        if value is None:
            g = _Git(call, _Args(), env, folder_known, depth)
            r = self.git(g, "config", "--get", f"alias.{sub}")
            if r.returncode == 1:
                return  # not an alias: an outside git-<name> command, which the guard doesn't read
            if r.returncode != 0:
                raise _Block(f"git couldn't read the alias {sub} ({_first(r.stderr)})", FIX_GUARD)
            value = r.stdout.rstrip("\n")
        if unknown:
            raise _Block(f"an argument to the git alias {sub} is known only at run time", FIX_RUNTIME)
        if value.startswith("!"):
            text = value[1:] + "".join(" " + shlex.quote(arg) for arg in call.args)
            try:
                commands = split_commands(text)
            except Unparseable as e:
                if may_run(text, e, {"git", "gh"}):
                    raise _Block(f"the git alias {sub} can't be read ({e.reason})", FIX_RUNTIME) from None
                return
            for cmd in commands:
                self.command(cmd, call.cwd, depth + 1)
            return
        try:
            words = shlex.split(value)
        except ValueError:
            raise _Block(f"the git alias {sub} can't be read", FIX_RUNTIME) from None
        if not words:
            return
        if words[0].startswith("-"):
            raise _Block(f"the git alias {sub} passes git options the guard doesn't read", FIX_RUNTIME)
        expanded = replace(call, subcommand=words[0], args=[*words[1:], *call.args])
        self.check(expanded, set(), env, folder_known, depth + 1)

    # --- gh: branches changed through the GitHub API -------------------------------------------------

    def gh(self, cmd: Command) -> None:
        gh = parse_gh(cmd)
        if gh is None:
            return
        if gh.group is None:
            raise _Block("the gh command is known only at run time", FIX_RUNTIME)
        for name in {**self.exported, **cmd.env}:
            reason = _env_reason(name, git_or_gh=True)
            if reason:
                raise _Block(reason, FIX_IDENTITY)
        if gh.group == "auth":
            shows = gh.action == "status" and gh.has("-t", "--show-token")
            if gh.action is None or gh.action in _GH_AUTH or shows:
                raise _Block(
                    f"`gh auth {gh.action or '…'}` prints or changes the GitHub login this session uses", FIX_IDENTITY
                )
            return
        if gh.group == "repo" and gh.action == "sync" and (len(gh.positionals) > 2 or gh.has("--force")):
            raise _Block("`gh repo sync` onto a GitHub repo moves its branch with no pull request", FIX_PUSH)
        if gh.group == "repo":
            if gh.action is None or (gh.action == "edit" and gh.dynamic):
                raise _Block("what `gh repo` does is known only at run time", FIX_RUNTIME)
            if gh.action in _REPO_ACTIONS or (gh.action == "edit" and gh.has("--visibility")):
                raise _Block(f"`gh repo {gh.action}`: {THE_OWNERS}", FIX_REPO)
        if gh.group == "alias" and gh.action in ("set", "import"):
            words = gh.positionals[2:]
            text = " ".join(w or "" for w in words)
            if re.search(r"\brepo\s", text):
                raise _Block(f"a gh alias for `gh repo`: {THE_OWNERS}", FIX_REPO)
            shell = gh.has("-s", "--shell") or text.lstrip().startswith("!")
            if gh.action == "import" or shell or None in words or re.search(r"\bapi\b", text):
                raise _Block("a gh alias that runs gh api or a shell can't be checked when it runs", FIX_RUNTIME)
            return
        if gh.group != "api":
            return
        api = parse_api(gh)
        if not api.writes:
            return
        if api.endpoint is None:
            raise _Block("a GitHub API write to an address known only at run time", FIX_RUNTIME)
        if api.endpoint == "graphql":
            query = api.fields.get("query")
            if query is None or api.from_file or api.dynamic:
                raise _Block(
                    "a GraphQL call whose query the guard can't read", "pass it inline: gh api graphql -f query='…'"
                )
            if _REF_MUTATION.search(query):
                raise _Block("changing a branch through the GitHub GraphQL API", FIX_PUSH)
            if _COMMENT_MUTATION.search(query):
                raise _Block("changing a comment through the GitHub API: it may be the owner's", FIX_COMMENT)
            if _REPO_MUTATION.search(query):
                raise _Block(f"changing the repository through the GitHub API: {THE_OWNERS}", FIX_REPO)
            return
        if _REPO_ADDRESS.fullmatch(api.endpoint) and api.method != "HEAD":
            raise _Block(f"changing the repository through the GitHub API: {THE_OWNERS}", FIX_REPO)
        if re.search(r"(^|/)git/refs(/|$)", api.endpoint):
            raise _Block("changing a branch through the GitHub API", FIX_PUSH)
        if re.search(r"(^|/)issues/comments/[^/]+$", api.endpoint):
            raise _Block("changing a comment through the GitHub API: it may be the owner's", FIX_COMMENT)
        if re.search(r"(^|/)contents(/|$)", api.endpoint):
            raise _Block("writing a file to a branch through the GitHub API", FIX_BRANCH)


def _git_file(call: ToolCall) -> str | None:
    """A file inside a `.git` folder that the call writes or deletes, if any (also through a link)."""
    for target in paths.write_targets(call):
        if target.guess:
            continue  # a word in text the guard can't read; commands that run git are blocked anyway
        for form in paths.forms(target.path):
            if any(part.lower() == ".git" for part in form.parts):
                return target.raw
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.on(RULE):
        return None
    written = _git_file(call)
    if written is not None:
        what = "git's own files (.git/config, hooks, refs) change only through git"
        return Decision("block", RULE, broken(RULE, written, None, what, FIX_GIT_FILES))
    try:
        text = bash_text(call)
    except NoCommand:
        return no_command(RULE)
    if text is None:
        return None
    try:
        commands = split_commands(text)
    except Unparseable as e:
        if may_run(text, e, {"git", "gh"}):
            return block(
                RULE, f"the command can't be read with confidence ({e.reason}) and it may run git or gh", UNREADABLE_FIX
            )
        return None
    try:
        _Checker(call.cwd, cfg).run(commands, call.cwd)
    except _Block as b:
        return block(RULE, b.what, b.fix)
    return None
