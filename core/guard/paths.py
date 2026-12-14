"""Which files a tool call reads, writes or deletes, and whether a file matches the guard's globs.

Globs work like .gitignore: `**` spans folders, a glob with no `/` matches a file or folder name at any
depth and anywhere on disk (`.env*`), `~/` is the home folder, and a glob ending in `/**` also
matches the folder itself. Every path is tried as written (with `..` folded) and with its symlinks
followed, so a link to a protected file is the protected file."""

from __future__ import annotations

import fnmatch
import functools
import glob as globlib
import os
import re
import subprocess
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from guard import log
from guard.gitargs import GitCall, parse_git
from guard.model import ToolCall
from guard.shell import Command, Unparseable, brace_expand, inline_code, program, split_commands

MAX_GLOB = 1000  # files a wildcard in a command may stand for; more are not looked at
MAX_WALK = 5000  # files looked at inside a folder that a command deletes
# Folders a walk skips: git's own, and installed or cached files no rule protects (so a whole-repo
# walk reaches the files that matter within MAX_WALK).
WALK_SKIP = frozenset({".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"})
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
    """A file a call touches. `raw` is how the call wrote it; `path` is absolute, with `..` folded.

    `replace`: the whole file is replaced by content the guard can't see (`>`, cp, truncate).
    `guess`: the guard isn't sure the call touches it: a path-like word in text it can't parse (a
    here-document, inline code), or a file that matches what a pipeline feeds to `xargs rm`. The
    rules say "may" in their message.
    `unknown`: file names that arrive at run time (xargs); `path` means nothing. write_targets()
    turns these into guesses before any rule sees them.
    `only`: for a deleted folder, only files whose name matches this pattern count (find -name).
    `deep`: the files inside the folder are written too (find -exec sed -i).
    `tracked`: only files git tracks are written (git checkout, git restore), so a walk leaves out the
    guard's own git-ignored log folder."""

    raw: str
    path: Path
    write: bool = False
    delete: bool = False
    replace: bool = False
    guess: bool = False
    unknown: bool = False
    only: str = ""
    deep: bool = False
    tracked: bool = False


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
    for prefix in ("${PWD}", "$PWD"):  # the shell's own idea of the current folder
        if raw == prefix or raw.startswith(prefix + "/"):
            raw = str(cwd) + raw[len(prefix) :]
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


def forms(path: Path) -> list[Path]:
    """The path as given (`..` folded) and with symlinks followed."""
    return _forms(path)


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
    if run_git(top, "cat-file", "-e", f"{ref}:{rel}").returncode == 0:
        return True
    if not ignores_case(top):
        return False
    # on a disk that ignores case, `Migrations/0001.py` is the committed `migrations/0001.py`
    listed = run_git(top, "ls-tree", "-r", "--name-only", "-z", ref)
    want = _fold(rel)
    return any(_fold(name) == want for name in listed.stdout.split("\0") if name)


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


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
    """The files a target stands for: itself, and for a folder that is deleted (or written all
    through) the files in it (up to MAX_WALK; WALK_SKIP's folders are skipped)."""
    if target.unknown:
        return []
    top, rel = where(target.path, root)
    out = [Touched(target.path, top, rel)]
    if not (target.delete or target.deep) or not target.path.is_dir() or target.path.is_symlink():
        return out
    for folder, dirs, files in os.walk(target.path):
        dirs[:] = sorted(d for d in dirs if d not in WALK_SKIP)
        sub = Path(folder).relative_to(target.path).as_posix()
        for name in files:
            if target.only and not fnmatch.fnmatchcase(name, target.only):
                continue
            inner = name if sub == "." else f"{sub}/{name}"
            inside = inner if rel == "." else f"{rel.rstrip('/')}/{inner}"
            if target.tracked and (inside + "/").startswith(log.LOG_DIR.as_posix() + "/"):
                continue
            out.append(Touched(Path(folder) / name, top, inside, walked=True))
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
    elif call.tool not in FILE_FIELDS:
        out.extend(_loose_targets(call.input, call.cwd))
    return out


def _loose_targets(value: Any, cwd: Path, depth: int = 0) -> list[Target]:
    """For a tool the guard has no field list for (an MCP file tool, say): every short text value
    with no space in it, anywhere in its input, read as a path. Web addresses aren't paths."""
    if depth > 4:
        return []
    if isinstance(value, str):
        plain = value and len(value) < 4096 and "://" not in value and not any(ch.isspace() for ch in value)
        return [Target(value, lexical(value, cwd))] if plain else []
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [t for item in items for t in _loose_targets(item, cwd, depth + 1)]


_TOKEN = re.compile(r"[\w.~$@{}/-]+")


def _text_targets(text: str, cwd: Path) -> list[Target]:
    """Path-like tokens in text the guard can't parse (inline code, unreadable commands)."""
    out: list[Target] = []
    for token in _TOKEN.findall(text):
        token = token.lstrip("@")
        if token and len(token) < 4096:
            out.append(Target(token, lexical(token, cwd)))
    return out


_VAR = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
_DECLARERS = frozenset({"export", "declare", "typeset", "local", "readonly"})
MAX_VALUES = 50  # values of one variable (the words of a `for`) that are tried


def _fill(word: str, values: dict[str, str]) -> str:
    return _VAR.sub(lambda m: values[m.group(1) or m.group(2)], word)


def bind(commands: list[Command]) -> list[Command]:
    """The commands with the variables this same call sets filled in: `F=a; rm $F` is `rm a`, and
    `for f in a b; do rm $f; done` is `rm a` and `rm b`. A variable set anywhere else stays as it is."""
    values: dict[str, list[str]] = {}
    out: list[Command] = []

    def fill(word: str) -> list[str]:
        names = [a or b for a, b in _VAR.findall(word)]
        if not names or any(n not in values for n in names):
            return [word]
        first = names[0]
        filled = []
        for value in values[first][:MAX_VALUES]:
            one = {**{n: values[n][0] for n in names}, first: value}
            filled.append(_fill(word, one))
        return filled

    for cmd in commands:
        name = program(cmd.argv[0]) if cmd.argv else ""
        if not cmd.argv:
            values.update({k: [v] for k, v in cmd.env.items()})
        elif name == "for" and len(cmd.argv) >= 3 and cmd.argv[2] == "in":
            values[cmd.argv[1]] = [w for word in cmd.argv[3:] for w in fill(word)] or [""]
        elif name in _DECLARERS:
            for word in cmd.argv[1:]:
                key, eq, value = word.partition("=")
                if eq and key.isidentifier():
                    values[key] = [value]
        elif name in ("read", "unset", "mapfile", "readarray"):
            for word in cmd.argv[1:]:
                values.pop(word, None)
        if values and cmd.argv and name != "for":
            argv = [cmd.argv[0], *(w for word in cmd.argv[1:] for w in fill(word))]
            redirects = tuple((op, w) for op, target in cmd.redirects for w in fill(target))
            if argv != cmd.argv or redirects != cmd.redirects:
                cmd = replace(cmd, argv=argv, redirects=redirects, unknown=frozenset())
        out.append(cmd)
    return out


def _left_out(cmd: Command) -> set[int]:
    """The argv indexes of names a command is told to leave out (`--exclude=.env*`, `-g '!.env*'`): naming
    a secrets file there keeps it closed, so it isn't a read of it."""
    if not cmd.argv:
        return set()
    name = program(cmd.argv[0])
    out: set[int] = set()
    argv = cmd.argv
    for i, a in enumerate(argv):
        if i == 0:
            continue
        if a.startswith(("--exclude=", "--exclude-dir=", "--glob=!", "-g!")):
            out.add(i)
        elif (
            (a in ("--exclude", "--exclude-dir") and i + 1 < len(argv))
            or (a in ("-g", "--glob") and i + 1 < len(argv) and argv[i + 1].startswith("!"))
            or (a == "-x" and name in ("zip", "tar", "7z") and i + 1 < len(argv))
        ):
            out.add(i + 1)
    return out


def bash_read_targets(call: ToolCall) -> list[Target]:
    text = call.input.get("command")
    if not isinstance(text, str):
        return []
    try:
        commands = bind(split_commands(text))
    except Unparseable:
        return _text_targets(text, call.cwd)
    out: list[Target] = []
    for cmd in commands:
        known = folder_of(call.cwd, cmd)
        # after a `cd` the guard can't follow, a relative word is tried here and in the home folder
        folders = [known] if known is not None else [call.cwd, Path.home()]
        code = inline_code(cmd)
        # every argument, redirect target and assigned value (`F=.env; cat $F`, `for f in .env`)
        left_out = _left_out(cmd)
        words = [
            *(w for i, w in enumerate(cmd.argv[1:], 1) if i not in left_out),
            *(target for _, target in cmd.redirects),
            *cmd.env.values(),
        ]
        for folder in folders:
            if code is not None:
                out.extend(_text_targets(code, folder))
            for word in words:
                # also `--opt=value`, `@file` and `<rev>:<path>` (git show HEAD:.env)
                after = word.partition("=")[2]  # `-F f=@.env` and `-F f=<.env` read the file
                for raw in {word, after, after.lstrip("@<"), word.rpartition(":")[2], word.lstrip("@")} - {""}:
                    out.extend(Target(raw, p) for p in expand(raw, folder))
    return out


_ORDINARY = ("a", "main.py", "index.ts", "page.tsx", "README.md", "data.json", "config.toml", "notes.txt")


def reaches(glob: str, deny: tuple[str, ...] | list[str], folder: Path) -> str | None:
    """A file name that a search pattern (Grep's `glob`, Glob's `pattern`) picks out and `deny`
    protects, if any: tried on the usual names of each name-only deny glob (`.env*` -> .env,
    .env.local, ...) and on the files in `folder`. A pattern that also picks out ordinary files (`*`,
    `**/*`) is a search of everything, not of the secrets file, and reaches nothing here."""
    last = glob.rsplit("/", 1)[-1].lower()
    for pat in brace_expand(last)[:64]:
        if not any(fnmatch.fnmatchcase(name.lower(), pat) for name in _ORDINARY):
            hit = _reaches(pat, deny, folder)
            if hit:
                return hit
    return None


def _reaches(pattern: str, deny: tuple[str, ...] | list[str], folder: Path) -> str | None:
    names: set[str] = set()
    for item in deny:
        if "/" not in item.rstrip("/"):
            names.update(item.replace("*", extra) for extra in ("", ".local", ".example", ".production"))
    try:
        listed = os.listdir(folder)[:2000]
    except OSError:
        listed = []
    names.update(n for n in listed if matches(folder / n, deny, folder, ignore_case=True))
    return next((n for n in sorted(names) if fnmatch.fnmatchcase(n.lower(), pattern)), None)


GUESS_FIX = (
    "if the command only names this file, run it as plain commands the guard can read (no "
    "here-document, no inline code, no xargs feeding rm)"
)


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
        commands = bind(split_commands(text))
    except Unparseable:
        # a here-document or the like: every path-like word may be the file it writes; the word
        # right after a `>` replaces that file
        return [
            replace(t, write=True, guess=True, replace=_redirected_to(text, t.raw))
            for t in _text_targets(text, call.cwd)
        ]
    out: list[Target] = []
    for cmd in commands:
        folder = folder_of(call.cwd, cmd) or call.cwd
        found = command_writes(cmd, folder)
        if any(t.unknown for t in found):
            # `… | xargs rm`: the files this call's words pick out may be the ones deleted
            fed = _fed_files(text, folder)
            found = [t for t in found if not t.unknown]
            found += [Target(str(f), f, write=True, delete=True, guess=True) for f in fed]
        out.extend(found)
        code = inline_code(cmd)
        if code is not None and _CODE_WRITES.search(code):
            delete = bool(_CODE_DELETES.search(code))
            out.extend(replace(t, write=True, delete=delete, guess=True) for t in _text_targets(code, folder))
    return out


def _redirected_to(text: str, raw: str) -> bool:
    return re.search(r"(?<![>&\d])\d?>\|?\s*[\"']?" + re.escape(raw) + r"(?![\w./-])", text) is not None


_WORD = re.compile(r"""[^\s'"|;&()<>]+""")
_SKIPPED = frozenset({".git", "node_modules", ".venv", "__pycache__"})


def _fed_files(text: str, folder: Path) -> list[Path]:
    """The files a pipeline may feed to `xargs rm`, read from the call's own words: the files under
    the folders it names (under `folder` when it names none) whose name or path matches one of its
    wildcard patterns (every file, when it has no pattern). Up to MAX_WALK files are looked at; a
    call that names neither a folder nor a pattern stands for no file the guard can tell."""
    words = [_home(w) for w in _WORD.findall(text)]
    named = {w for prev, w in zip(words, words[1:], strict=False) if prev in _FIND_NAMES}  # find -name tests
    patterns = [w.lower() for w in words if _WILD.search(w) or w in named]
    folders = [f for f in (lexical(w, folder) for w in words if not _WILD.search(w)) if f.is_dir()]
    if not patterns and not folders:
        return []
    out: list[Path] = []
    seen = 0
    for start in folders or [folder]:
        for here, dirs, files in os.walk(start):
            dirs[:] = [d for d in dirs if d not in _SKIPPED]
            for name in files:
                seen += 1
                if seen > MAX_WALK:
                    return out
                path = Path(here) / name
                rel = (_relative(path, folder) or str(path)).lower()
                # a pattern may name the file, its path, or a folder above it (find -name tests)
                if not patterns or any(
                    fnmatch.fnmatchcase(rel, pat.removeprefix("./"))
                    or any(fnmatch.fnmatchcase(part, pat) for part in rel.split("/"))
                    for pat in patterns
                ):
                    out.append(path)
    return out


# Inline code (python -c, node -e) that writes or deletes files: its path-like words are write targets.
_CODE_DELETES = re.compile(r"\b(?:unlink\w*|remove\w*|rmtree|rmSync|rmdir\w*|rename\w*)\b|shutil\.move|os\.replace")
_CODE_WRITES = re.compile(
    _CODE_DELETES.pattern
    + r"|\b(?:write\w*|writeFile\w*|appendFile\w*|truncate\w*|copyfile\w*|copy2|copytree|chmod)\b"
    + r"""|open\s*\([^)]*,\s*['"][wax]"""
    + r"""|\bopen\s*\(?\s*[\w$]*\s*,\s*['"]\s*\+?>"""  # perl: open F, ">file"
)
_DELETERS = frozenset({"rm", "unlink", "shred", "rmdir", "trash"})
_FIND_RUNS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
_FIND_WRITERS = frozenset({"sed", "perl", "ruby", "truncate", "tee", "cp", "dd", "chmod", "sh", "bash", "zsh"})
_FIND_NAMES = frozenset({"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename"})
_EDITORS = frozenset({"ed", "ex", "vi", "vim", "nvim", "nano", "emacs"})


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


def _index_only(call: GitCall) -> bool:
    """`git restore --staged` without --worktree changes the index only, not a file on disk."""
    staged = any(
        a in ("--staged", "-S") or (a.startswith("-") and not a.startswith("--") and "S" in a) for a in call.args
    )
    worktree = any(
        a in ("--worktree", "-W") or (a.startswith("-") and not a.startswith("--") and "W" in a) for a in call.args
    )
    return call.subcommand == "restore" and staged and not worktree


def command_writes(cmd: Command, folder: Path) -> list[Target]:
    out: list[Target] = []

    def add(raw: str, *, delete: bool = False, whole: bool = False, only: str = "", deep: bool = False) -> None:
        if raw and raw not in _DEV:
            out.extend(
                Target(raw, p, write=True, delete=delete, replace=whole, only=only, deep=deep)
                for p in expand(raw, folder)
            )

    for op, target in cmd.redirects:
        dup = op in (">&", "<&") and (target.isdigit() or target == "-")
        if ">" in op and op != "<>" and not dup:
            add(target, whole=">>" not in op)
    if not cmd.argv:
        return out
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    if cmd.open_args and (name in _DELETERS or name == "mv"):
        # `… | xargs rm`: the files are named at run time
        out.append(Target("the files xargs passes", Path("/"), write=True, delete=True, unknown=True))
    if name in _DELETERS:
        for raw in _positionals(args, set())[0]:
            add(raw, delete=True)
    elif name == "truncate":
        for raw in _positionals(args, {"-s", "--size", "-r", "--reference"})[0]:
            add(raw, whole=True)
    elif name in ("tee", "sponge"):
        appends = any(a in ("-a", "--append") for a in args)
        for raw in _positionals(args, set())[0]:
            add(raw, whole=not appends)
    elif name in ("chmod", "chown", "chgrp", "touch") or name in _EDITORS:
        for raw in _positionals(args, {"--reference", "-c", "-r", "-t", "-d"})[0]:
            add(raw)  # the mode or owner too: a path that doesn't exist matches nothing that matters
    elif name in ("awk", "gawk") and "inplace" in args:
        for raw in _positionals(args, {"-i", "-f", "-v", "-F"})[0]:
            add(raw)
    elif name == "find":
        deletes, writes, only, starts = _find_changes(args)
        if deletes or writes:
            for raw in starts or ["."]:
                add(raw, delete=deletes, only=only, deep=True)
    elif name in ("cp", "mv", "install", "ln", "rsync"):
        pos, values = _positionals(args, {"-t", "--target-directory", "-S", "--suffix", "-m", "-o", "-g", "-e"})
        dest = values.get("-t") or values.get("--target-directory")
        sources = pos if dest else pos[:-1]
        dest = dest or (pos[-1] if pos else "")
        if name == "mv":
            for raw in sources:
                add(raw, delete=True)
        if dest:
            add(dest, whole=True)
            dest_path = lexical(dest, folder)
            if dest_path.is_dir():
                for raw in sources:
                    add(str(dest_path / Path(raw).name), whole=True)
    elif name == "sed" and any(a.startswith("--in-place") or re.match(r"^-[a-zA-Z]*i", a) for a in args):
        for raw in _positionals(args, {"-e", "-f", "--expression", "--file", "-l", "--line-length"})[0]:
            add(raw)  # the script too: a path that doesn't exist matches nothing that matters
    elif name.startswith(("perl", "ruby")) and any(re.match(r"^-[a-zA-Z]*i", a) for a in args):
        for raw in _positionals(args, {"-e", "-E", "-I", "-M", "-m"})[0]:
            add(raw)
    elif name == "dd":
        for arg in args:
            if arg.startswith("of="):
                add(arg[3:], whole=True)
    elif name in _DOWNLOADERS:
        keys = _DOWNLOADERS[name]
        values = _positionals(args, keys)[1]
        for key in keys:
            add(values.get(key, ""), whole=True)
    elif name == "git":
        out.extend(_git_writes(cmd, folder))
    elif name == "patch":
        out.extend(_patch_writes(cmd, folder))
    return out


_DIFF_FILE = re.compile(
    r"^(?:\+\+\+|---) (?:[ab]/)?([^\t\n]+)|^diff --git (?:a/)?(\S+) (?:b/)?(\S+)|^rename to (.+)$", re.M
)
MAX_PATCH = 1_000_000


def _patch_files(text: str) -> list[str]:
    """The file names a unified diff's headers name (both sides, with and without an `a/` `b/` prefix)."""
    names: set[str] = set()
    for m in _DIFF_FILE.finditer(text):
        for raw in m.groups():
            if raw and raw != "/dev/null":
                names.add(raw.strip())
                names.add(raw.strip().split("/", 1)[-1])  # -p1
    return sorted(names)


def patch_targets(files: list[str], folder: Path) -> list[Target]:
    """Files a diff file changes: its headers are read when the file exists now."""
    out: list[Target] = []
    for raw in files:
        path = lexical(raw, folder)
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_PATCH:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            out.extend(Target(n, lexical(n, folder), write=True) for n in _patch_files(text))
    return out


def _patch_writes(cmd: Command, folder: Path) -> list[Target]:
    """`patch FILE [PATCHFILE]` writes FILE; `patch -i X` / `patch < X` writes the files X's headers
    name. A diff file the call writes itself isn't there yet to read."""
    args = cmd.argv[1:]
    pos, values = _positionals(
        args,
        {
            "-i",
            "--input",
            "-p",
            "--strip",
            "-d",
            "--directory",
            "-o",
            "--output",
            "-r",
            "--reject-file",
            "-B",
            "-V",
            "-z",
            "-F",
            "-D",
        },
    )
    out: list[Target] = []
    for raw in (values.get("-o"), values.get("--output")):
        if raw:
            out.append(Target(raw, lexical(raw, folder), write=True, replace=True))
    if pos:
        out.append(Target(pos[0], lexical(pos[0], folder), write=True))
    inputs = [v for k, v in values.items() if k in ("-i", "--input")]
    inputs += [t for op, t in cmd.redirects if op == "<"]
    inputs += pos[1:2]
    out.extend(patch_targets(inputs, folder))
    return out


def _find_changes(args: list[str]) -> tuple[bool, bool, str, list[str]]:
    """For `find`: whether it deletes what it finds (`-delete`, `-exec rm …`), whether it writes it
    (`-exec sed -i …`), its one `-name` pattern ("" when there is none, or more than one test), and
    the folders it starts from."""
    i = 0
    while i < len(args) and (args[i] in ("-H", "-L", "-P") or args[i].startswith("-O")):
        i += 1
    starts: list[str] = []
    while i < len(args) and not args[i].startswith(("-", "(", "!")):
        starts.append(args[i])
        i += 1
    tests = args[i:]
    deletes = "-delete" in tests
    writes = False
    names: list[str] = []
    for k, word in enumerate(tests):
        nxt = tests[k + 1] if k + 1 < len(tests) else ""
        if word in _FIND_RUNS and (program(nxt) in _DELETERS or program(nxt) == "mv"):
            deletes = True
        if word in _FIND_RUNS and program(nxt) in _FIND_WRITERS:
            in_place = any(re.match(r"^(-[a-zA-Z]*i|--in-place)", t) for t in tests[k + 2 :])
            writes = writes or in_place or program(nxt) not in ("sed", "perl", "ruby")
        if word == "-name" and nxt:
            names.append(nxt)
    simple = len(names) == 1 and not any(t in ("-o", "-or", "!", "-not", "(", ",") for t in tests)
    return deletes, writes, names[0] if simple else "", starts


def _git_outputs(call: GitCall) -> list[Target]:
    """Files git writes for its `--output` options (diff, log, show, format-patch, …; git takes any
    unambiguous start, like `--outp=x`), format-patch's output folder and `archive -o`: writes like any
    other, so the path rules see them."""
    out: list[Target] = []
    args = call.args
    for i, arg in enumerate(args):
        if arg == "--":
            break
        name, eq, value = arg.partition("=")
        folder = False
        short = arg.startswith("-") and not arg.startswith("--")
        if arg.startswith("--") and len(name) > 2 and "--output-directory".startswith(name):
            folder = name.startswith("--output-")
            value = value if eq else (args[i + 1] if i + 1 < len(args) else "")
        elif call.subcommand in ("format-patch", "archive") and short and "o" in arg[1:]:  # also `-ko`
            folder = call.subcommand == "format-patch"
            rest = arg[arg.index("o", 1) + 1 :]
            value = rest or (args[i + 1] if i + 1 < len(args) else "")
        else:
            continue
        if value:
            out.extend(Target(value, p, write=True, replace=not folder, deep=folder) for p in expand(value, call.cwd))
    return out


def _git_writes(cmd: Command, folder: Path) -> list[Target]:
    """`git rm` deletes its paths; `git mv` deletes its sources and writes its destination; `--output`
    options write their file."""
    try:
        call = parse_git(cmd.argv, folder)
    except Unparseable:
        return []  # R-GIT blocks a git call it can't read
    if call is None:
        return []
    out: list[Target] = _git_outputs(call)
    if call.subcommand == "rm":
        pos = _positionals(call.args, {"--pathspec-from-file"})[0]
        out.extend(Target(raw, p, write=True, delete=True) for raw in pos for p in expand(raw, call.cwd))
    elif call.subcommand == "apply":
        out.extend(
            patch_targets(_positionals(call.args, {"-p", "-C", "--directory", "--include", "--exclude"})[0], call.cwd)
        )
    elif call.subcommand in ("checkout", "restore") and not _index_only(call):
        # `git checkout <tree> -- <paths>`, `git checkout <tree> <paths>`, `git restore [--source=…] <paths>`:
        # the paths, and every file in a folder among them, are rewritten from history. A pathspec with
        # magic (`:/`, `:(top)…`) or read from a file may be any file in the repo. A lone
        # `git checkout <branch>` switches branches (not seen: the accepted limits in rules/path_rules.py).
        with_value = {"-b", "-B", "--orphan", "--conflict", "-s", "--source", "-U", "--pathspec-from-file"}
        pos, values = _positionals(call.args, with_value)
        if "--" in call.args:
            after = call.args[call.args.index("--") + 1 :]
            raws = [a for a in after if a]
        elif call.subcommand == "restore":
            raws = pos
        else:
            raws = pos[1:] + [p for p in pos[:1] if p.startswith(":") or lexical(p, call.cwd).exists()]
        whole = repo_top(call.cwd) or call.cwd
        for raw in raws:
            if raw.startswith(":"):
                out.append(Target(raw, whole, write=True, replace=True, guess=True, deep=True, tracked=True))
            else:
                out.extend(
                    Target(raw, p, write=True, replace=True, deep=True, tracked=True) for p in expand(raw, call.cwd)
                )
        if "--pathspec-from-file" in values:
            raw = f"--pathspec-from-file={values['--pathspec-from-file']}"
            out.append(Target(raw, whole, write=True, replace=True, guess=True, deep=True, tracked=True))
    elif call.subcommand == "bundle" and call.args[:1] == ["create"]:
        pos = _positionals(call.args[1:], set())[0]
        if pos:
            out.extend(Target(pos[0], p, write=True, replace=True) for p in expand(pos[0], call.cwd))
    elif call.subcommand == "mv":
        pos = _positionals(call.args, set())[0]
        for raw in pos[:-1]:
            out.extend(Target(raw, p, write=True, delete=True) for p in expand(raw, call.cwd))
        if pos:
            out.extend(Target(pos[-1], p, write=True) for p in expand(pos[-1], call.cwd))
    return out
