"""Which files a tool call reads, writes or deletes, and whether a file matches the guard's globs.

Globs work like .gitignore: `**` spans folders, a glob with no `/` matches a file or folder name at any
depth and anywhere on disk (`.env*`), `~/` is the home folder, and a glob ending in `/**` also
matches the folder itself. Every path is tried as written (with `..` folded) and with its symlinks
followed, so a link to a protected file is the protected file."""

from __future__ import annotations

import functools
import glob as globlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from guard.gitargs import parse_git
from guard.model import ToolCall
from guard.shell import Command, Unparseable, inline_code, program, split_commands

MAX_GLOB = 1000  # files a wildcard in a command may stand for; more are not looked at
MAX_WALK = 5000  # files looked at inside a folder that a command deletes
TIMEOUT_S = 2.0

# The input fields that name a file or folder, per file tool (docs/research/claude-code-facts.md).
FILE_FIELDS = {
    "Read": ("file_path",),
    "Write": ("file_path",),
    "Edit": ("file_path",),
    "MultiEdit": ("file_path",),
    "NotebookEdit": ("notebook_path",),
    "NotebookRead": ("notebook_path",),
    "Glob": ("path",),
    "Grep": ("path",),
}
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
_DEV = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"})
_WILD = re.compile(r"[*?\[]")
_DOWNLOADERS = {"curl": {"-o", "--output"}, "wget": {"-O", "--output-document"}}


@dataclass(frozen=True)
class Target:
    """A file a call touches. `raw` is how the call wrote it; `path` is absolute, with `..` folded."""

    raw: str
    path: Path
    write: bool = False
    delete: bool = False


class GitUnavailable(Exception):
    """git couldn't answer (missing from PATH, timed out, or failed)."""


# --- paths ---------------------------------------------------------------------------------------


def _home(raw: str) -> str:
    """`~`, `$HOME` and `${HOME}` at the start of a word, as the shell expands them."""
    for prefix in ("${HOME}", "$HOME"):
        if raw == prefix or raw.startswith(prefix + "/"):
            return str(Path.home()) + raw[len(prefix) :]
    return os.path.expanduser(raw) if raw.startswith("~") else raw


def lexical(raw: str, cwd: Path) -> Path:
    """The absolute path `raw` names from `cwd`, with `~` expanded and `..` folded (as `cd` does)."""
    return Path(os.path.normpath(Path(cwd) / _home(raw)))


def resolve(raw: str, cwd: Path) -> Path:
    """Like lexical(), with symlinks followed for the parts that exist."""
    return Path(os.path.realpath(lexical(raw, cwd)))


def glob_regex(glob: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:[^/]*/)*")
            i += 3
        elif glob.startswith("/**", i) and i + 3 == len(glob):
            out.append("(?:/.*)?")  # the folder itself and everything in it
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        elif glob[i] == "[" and (end := glob.find("]", i + 2)) != -1:
            body = glob[i + 1 : end]
            body = "^" + body[1:] if body.startswith("!") else body
            out.append("[" + body.replace("\\", "\\\\") + "]")
            i = end + 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return "".join(out)


@functools.lru_cache(maxsize=512)
def _compiled(glob: str, ignore_case: bool) -> re.Pattern[str]:
    return re.compile(glob_regex(glob), re.IGNORECASE if ignore_case else 0)


def _relative(path: Path, base: Path) -> str | None:
    try:
        rel = path.relative_to(base)
    except ValueError:
        return None
    return rel.as_posix()


def _forms(path: Path) -> list[Path]:
    """The path as given (`..` folded) and with symlinks followed."""
    folded = Path(os.path.normpath(path))
    real = Path(os.path.realpath(folded))
    return [folded] if real == folded else [folded, real]


@functools.lru_cache(maxsize=64)
def _base_forms(base: Path) -> list[Path]:
    return _forms(base)


def matching(path: Path, globs: tuple[str, ...] | list[str], root: Path, *, ignore_case: bool) -> str | None:
    """The first glob `path` matches, or None. Relative globs are read from `root`."""
    roots = _base_forms(root)
    homes = _base_forms(Path.home())
    for form in _forms(path):
        for glob in globs:
            pattern = _compiled(
                glob.removeprefix("~/").lstrip("/") if glob.startswith(("~/", "/")) else glob, ignore_case
            )
            if glob.startswith("~/"):
                bases = homes
            elif glob.startswith("/"):
                bases = [Path("/")]
            elif "/" not in glob.rstrip("/"):
                if any(pattern.fullmatch(part) for part in form.parts[1:]):
                    return glob
                continue
            else:
                bases = roots
            for base in bases:
                rel = _relative(form, base)
                if rel is not None and pattern.fullmatch(rel):
                    return glob
    return None


def matches(path: Path, globs: tuple[str, ...] | list[str], root: Path, *, ignore_case: bool) -> bool:
    return matching(path, globs, root, ignore_case=ignore_case) is not None


@functools.lru_cache(maxsize=64)
def ignores_case(folder: Path) -> bool:
    """Whether the disk under `folder` treats names that differ only in case as one (macOS, Windows)."""
    flipped = str(folder).swapcase()
    if flipped == str(folder):
        return False
    try:
        return os.path.samefile(folder, flipped)
    except OSError:
        return False


def repo_top(path: Path) -> Path | None:
    """The top folder of the repo or worktree `path` is in (the nearest folder holding `.git`)."""
    for folder in [path, *path.parents]:
        if (folder / ".git").exists():
            return folder
    return None


def shown(path: Path, top: Path) -> str:
    """`path` relative to `top` when it is inside it, else as an absolute path."""
    for form in _forms(path):
        for base in _base_forms(top):
            rel = _relative(form, base)
            if rel is not None:
                return rel
    return str(path)


def where(path: Path, root: Path) -> tuple[Path, str]:
    """The repo top relative globs are read from for `path` (its own worktree, else `root`), and the
    path as shown in messages (relative to that top when inside it)."""
    top = repo_top(path) or root
    return top, shown(path, top)


# --- git -----------------------------------------------------------------------------------------


def run_git(top: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            ["git", "-C", str(top), *args],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env=env,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        raise GitUnavailable("git isn't on PATH") from None
    except subprocess.TimeoutExpired:
        raise GitUnavailable(f"git took over {TIMEOUT_S:g} s") from None
    except OSError as e:
        raise GitUnavailable(f"git couldn't run ({type(e).__name__})") from None


def main_ref(top: Path, branches: tuple[str, ...]) -> str | None:
    """The ref holding what's merged: origin/<branch> for the first protected branch that has one,
    else the local branch; None in a repo with neither (nothing is committed yet)."""
    for ref in [f"refs/remotes/origin/{b}" for b in branches] + [f"refs/heads/{b}" for b in branches]:
        if run_git(top, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}").returncode == 0:
            return ref
    return None


def on_main(top: Path, rel: str, branches: tuple[str, ...], refs: dict[Path, str | None] | None = None) -> bool:
    """Whether the file at `rel` (relative to `top`) is on origin/main (or main, without a remote).
    `refs` remembers main_ref() per repo for the length of one call."""
    if rel.startswith("/") or repo_top(top) is None:
        return False
    refs = {} if refs is None else refs
    if top not in refs:
        refs[top] = main_ref(top, branches)
    ref = refs[top]
    if ref is None:
        return False
    return run_git(top, "cat-file", "-e", f"{ref}:{rel}").returncode == 0


# --- what a call touches -----------------------------------------------------------------------------


def folder_of(base: Path, cmd: Command) -> Path | None:
    """The folder a command runs in after the `cd`s before it; None when one is known only at run time."""
    folder = base
    for target in cmd.cd:
        if target is None:
            return None
        folder = folder / Path(_home(target))
    return Path(os.path.normpath(folder))


def expand(raw: str, folder: Path) -> list[Path]:
    """The paths a command word stands for: the word itself, and what its wildcards match on disk."""
    word = _home(raw)
    out = [lexical(word, folder)]
    if _WILD.search(word):
        pattern = word if os.path.isabs(word) else str(folder / word)
        for i, hit in enumerate(globlib.iglob(pattern)):  # `**` is `*`, as in a shell without globstar
            if i >= MAX_GLOB:
                break
            out.append(Path(os.path.normpath(hit)))
    return out


@dataclass(frozen=True)
class Touched:
    """One file a target stands for: the file itself, or a file inside a folder a command deletes.
    `top` is the repo or worktree it's in, `rel` its path there (absolute when outside); `walked` files
    are matched by `rel` alone, which is quick enough for a whole node_modules."""

    path: Path
    top: Path
    rel: str
    walked: bool = False

    def hit(self, globs: tuple[str, ...] | list[str]) -> str | None:
        ignore_case = ignores_case(self.top)
        if not self.walked:
            return matching(self.path, globs, self.top, ignore_case=ignore_case)
        return matching_rel(self.rel, globs, ignore_case=ignore_case)


def touched(target: Target, root: Path) -> list[Touched]:
    """The files a target stands for: itself, and for a deleted folder the files in it (up to
    MAX_WALK; .git is skipped)."""
    top, rel = where(target.path, root)
    out = [Touched(target.path, top, rel)]
    if not target.delete or not target.path.is_dir() or target.path.is_symlink():
        return out
    for folder, dirs, files in os.walk(target.path):
        dirs[:] = [d for d in dirs if d != ".git"]
        sub = Path(folder).relative_to(target.path).as_posix()
        for name in files:
            inner = name if sub == "." else f"{sub}/{name}"
            out.append(Touched(Path(folder) / name, top, f"{rel.rstrip('/')}/{inner}", walked=True))
            if len(out) > MAX_WALK:
                return out
    return out


def matching_rel(rel: str, globs: tuple[str, ...] | list[str], *, ignore_case: bool) -> str | None:
    """matching() for a path given as text relative to its repo top (absolute when outside it)."""
    for glob in globs:
        if glob.startswith(("~/", "/")):
            continue
        pattern = _compiled(glob, ignore_case)
        if "/" not in glob.rstrip("/"):
            if any(pattern.fullmatch(part) for part in rel.split("/") if part):
                return glob
        elif not rel.startswith("/") and pattern.fullmatch(rel):
            return glob
    return None


def _tool_paths(call: ToolCall) -> list[str]:
    raws: list[str] = []
    for key in FILE_FIELDS.get(call.tool, ()):
        value = call.input.get(key)
        if isinstance(value, str) and value:
            raws.append(value)
    return raws


def targets(call: ToolCall) -> list[Path]:
    """Every file or folder a call may read: a file tool's path fields (and Glob's pattern, Grep's
    glob), and for Bash every argument word, redirect target and `--opt=value` / `@file` value."""
    return [t.path for t in read_targets(call)]


def read_targets(call: ToolCall) -> list[Target]:
    out: list[Target] = []
    for raw in _tool_paths(call):
        out.append(Target(raw, lexical(raw, call.cwd)))
    if call.tool == "Glob":
        pattern = call.input.get("pattern")
        base = _tool_paths(call)[0] if _tool_paths(call) else "."
        if isinstance(pattern, str) and pattern:
            out.append(Target(pattern, lexical(os.path.join(_home(base), pattern), call.cwd)))
    if call.tool == "Grep":
        glob = call.input.get("glob")
        if isinstance(glob, str) and glob:
            out.append(Target(glob, lexical(glob, call.cwd)))
    if call.tool == "Bash":
        out.extend(bash_read_targets(call))
    return out


_TOKEN = re.compile(r"[\w.~$@{}/-]+")


def _text_targets(text: str, cwd: Path) -> list[Target]:
    """Path-like tokens in text the guard can't parse (inline code, unreadable commands)."""
    out: list[Target] = []
    for token in _TOKEN.findall(text):
        token = token.lstrip("@")
        if token and len(token) < 4096:
            out.append(Target(token, lexical(token, cwd)))
    return out


def bash_read_targets(call: ToolCall) -> list[Target]:
    text = call.input.get("command")
    if not isinstance(text, str):
        return []
    try:
        commands = split_commands(text)
    except Unparseable:
        return _text_targets(text, call.cwd)
    out: list[Target] = []
    for cmd in commands:
        folder = folder_of(call.cwd, cmd) or call.cwd
        code = inline_code(cmd)
        if code is not None:
            out.extend(_text_targets(code, folder))
        words = [*cmd.argv[1:], *(target for _, target in cmd.redirects)]
        for word in words:
            for raw in {word, word.partition("=")[2], word.lstrip("@")} - {""}:
                out.extend(Target(raw, p) for p in expand(raw, folder))
    return out


def write_targets(call: ToolCall) -> list[Target]:
    """Every file a call writes or deletes: a file tool's path, and for Bash its redirects and the
    files of commands that change files (rm, mv, cp, tee, sed -i, git rm, …)."""
    if call.tool in WRITE_TOOLS:
        return [Target(raw, lexical(raw, call.cwd), write=True) for raw in _tool_paths(call)]
    if call.tool != "Bash":
        return []
    text = call.input.get("command")
    if not isinstance(text, str):
        return []
    try:
        commands = split_commands(text)
    except Unparseable:
        return []  # the rules that read commands block what they can't read
    out: list[Target] = []
    for cmd in commands:
        out.extend(command_writes(cmd, folder_of(call.cwd, cmd) or call.cwd))
    return out


def _positionals(args: list[str], with_value: set[str]) -> tuple[list[str], dict[str, str]]:
    """The positional words of `args`, and the values of options in `with_value`."""
    pos: list[str] = []
    values: dict[str, str] = {}
    i = 0
    dashdash = False
    while i < len(args):
        arg = args[i]
        if dashdash or arg == "-" or not arg.startswith("-"):
            pos.append(arg)
        elif arg == "--":
            dashdash = True
        elif "=" in arg and arg.startswith("--"):
            name, _, value = arg.partition("=")
            values[name] = value
        elif arg in with_value and i + 1 < len(args):
            values[arg] = args[i + 1]
            i += 1
        i += 1
    return pos, values


def command_writes(cmd: Command, folder: Path) -> list[Target]:
    out: list[Target] = []

    def add(raw: str, *, delete: bool = False) -> None:
        if raw and raw not in _DEV:
            out.extend(Target(raw, p, write=True, delete=delete) for p in expand(raw, folder))

    for op, target in cmd.redirects:
        dup = op in (">&", "<&") and (target.isdigit() or target == "-")
        if ">" in op and not dup:
            add(target)
    if not cmd.argv:
        return out
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    if name in ("rm", "unlink", "shred", "rmdir", "trash"):
        for raw in _positionals(args, set())[0]:
            add(raw, delete=True)
    elif name == "truncate":
        for raw in _positionals(args, {"-s", "--size", "-r", "--reference"})[0]:
            add(raw)
    elif name == "tee":
        for raw in _positionals(args, set())[0]:
            add(raw)
    elif name in ("cp", "mv", "install", "ln", "rsync"):
        pos, values = _positionals(args, {"-t", "--target-directory", "-S", "--suffix", "-m", "-o", "-g", "-e"})
        dest = values.get("-t") or values.get("--target-directory")
        sources = pos if dest else pos[:-1]
        dest = dest or (pos[-1] if pos else "")
        if name == "mv":
            for raw in sources:
                add(raw, delete=True)
        if dest:
            add(dest)
            dest_path = lexical(dest, folder)
            if dest_path.is_dir():
                for raw in sources:
                    add(str(dest_path / Path(raw).name))
    elif name == "sed" and any(a == "--in-place" or a.startswith(("-i", "--in-place=")) for a in args):
        for raw in _positionals(args, {"-e", "-f", "--expression", "--file", "-l", "--line-length"})[0]:
            add(raw)  # the script too: a path that doesn't exist matches nothing that matters
    elif name.startswith("perl") and any(re.match(r"^-[a-zA-Z]*i", a) for a in args):
        for raw in _positionals(args, {"-e", "-E", "-I", "-M", "-m"})[0]:
            add(raw)
    elif name == "dd":
        for arg in args:
            if arg.startswith("of="):
                add(arg[3:])
    elif name in _DOWNLOADERS:
        keys = _DOWNLOADERS[name]
        values = _positionals(args, keys)[1]
        for key in keys:
            add(values.get(key, ""))
    elif name == "git":
        out.extend(_git_writes(cmd, folder))
    return out


def _git_writes(cmd: Command, folder: Path) -> list[Target]:
    """`git rm` deletes its paths; `git mv` deletes its sources and writes its destination."""
    try:
        call = parse_git(cmd.argv, folder)
    except Unparseable:
        return []  # R-GIT blocks a git call it can't read
    if call is None:
        return []
    out: list[Target] = []
    if call.subcommand == "rm":
        pos = _positionals(call.args, {"--pathspec-from-file"})[0]
        out.extend(Target(raw, p, write=True, delete=True) for raw in pos for p in expand(raw, call.cwd))
    elif call.subcommand == "mv":
        pos = _positionals(call.args, set())[0]
        for raw in pos[:-1]:
            out.extend(Target(raw, p, write=True, delete=True) for p in expand(raw, call.cwd))
        if pos:
            out.extend(Target(pos[-1], p, write=True) for p in expand(pos[-1], call.cwd))
    return out
