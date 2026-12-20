"""Reading a shell command the way the shell will run it, as data (never run, never eval'd).

`split_commands(text)` returns every simple command in a Bash tool call, in the order they run:
it splits on `;`, `&&`, `||`, `|`, `|&`, `&` and newlines outside quotes; removes quotes the way the
shell does; strips leading `VAR=value`; unwraps `env`, `command`, `builtin`, `exec`, `sudo`, `doas`,
`time`, `nohup`, `nice`, `timeout`, `stdbuf`, `xargs`; recurses into `sh|bash|zsh -c "<text>"`,
`eval`, `$(…)`, backticks and `<(…)`; and, for programs that run another program (`uv run`, `watch`,
`find -exec`, `flock`, …), also returns the inner program as its own command.

A redirect with no command of its own (`{ …; } > file`, `done < file`) and a bare assignment
(`F=x`) come back as commands with no words, and a `for` header as the command `for <name> in …`, so
their files and values are still seen. `env -u NAME` is recorded as NAME set to "", `env -i` as "*".

Anything it can't classify raises Unparseable: here-documents, `case`, function and alias
definitions, a program named by a variable, unbalanced quotes or brackets. The caller blocks an
unparseable command when `mentions()` finds a guarded program in its text. Text that a shell runs
unseen (a shell or an interpreter reading its input, `eval` or `sh -c` of a run-time value, `source`
of a substitution, xargs feeding a shell) may run any guarded program, so it is always blocked.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field, replace

MAX_TEXT = 200_000  # characters; longer commands aren't read
MAX_DEPTH = 8  # nested shells, evals and substitutions
MAX_COMMANDS = 2_000


class Unparseable(Exception):
    """`programs`: guarded programs it may run though its text doesn't name them (a wildcard)."""

    def __init__(self, reason: str, programs: frozenset[str] = frozenset()):
        super().__init__(reason)
        self.reason = reason
        self.programs = programs


@dataclass(frozen=True)
class Command:
    """One simple command. `cd` lists the `cd` targets in effect when it runs, in order (None: a
    folder known only at run time). `unknown` holds the argv indexes whose text is only known at run
    time ($VAR, $(…), …). `open_args`: more arguments arrive at run time (xargs). `argv` is empty for
    a bare assignment or a redirect with no command; `env` maps a name `env -u` unsets to "" and holds
    "*" when `env -i` clears the rest."""

    argv: list[str]
    env: dict[str, str] = field(default_factory=dict)
    cd: tuple[str | None, ...] = ()
    redirects: tuple[tuple[str, str], ...] = ()
    unknown: frozenset[int] = frozenset()
    open_args: bool = False


# --- tokens ------------------------------------------------------------------------------------


@dataclass
class Word:
    text: str = ""
    dynamic: bool = False  # holds an expansion whose value is known only at run time
    subs: list[str] = field(default_factory=list)  # command texts in $(…), `…`, <(…)
    assign: bool = False  # starts with an unquoted NAME=
    started: bool = False  # anything at all was read (an empty '' is still a word)
    quoted: bool = False  # some part was quoted
    pat: str = ""  # the text with quoted {},*?[]\\ escaped by a backslash: what brace expansion and globs see
    glob: bool = False  # has an unquoted * ? or [

    def add(self, s: str, *, literal: bool) -> None:
        """Append text; `literal` text (quoted, escaped, or an expansion) never brace-expands or globs."""
        self.text += s
        if literal:
            self.pat += "".join("\\" + ch if ch in _PAT_SPECIAL else ch for ch in s)
        else:
            self.pat += s
            self.glob = self.glob or any(ch in "*?[" for ch in s)


@dataclass(frozen=True)
class Op:
    op: str


@dataclass(frozen=True)
class Redir:
    op: str


Token = Word | Op | Redir

_PAT_SPECIAL = set("{},*?[]\\.")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")  # used with .match(), so anchored at the start
_SPECIAL_PARAMS = set("@*#?-$!0123456789")
_ANSI = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v"}


def _find_close(text: str, i: int, open_ch: str = "(", close_ch: str = ")") -> int:
    """Index of the `close_ch` matching an `open_ch` just before `i`, skipping quotes and escapes."""
    depth = 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise Unparseable("a quote that isn't closed")
            i = j + 1
            continue
        if c == '"':
            i = _skip_double(text, i + 1)
            continue
        if c == "`":
            j = _find_backtick(text, i + 1)
            i = j + 1
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise Unparseable(f"a {open_ch} that isn't closed")


def _skip_double(text: str, i: int) -> int:
    """Index just past the `"` closing a double-quoted string that starts at `i`."""
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return i + 1
        if c == "$" and text.startswith("$(", i):
            i = _find_close(text, i + 2) + 1
            continue
        if c == "`":
            i = _find_backtick(text, i + 1) + 1
            continue
        i += 1
    raise Unparseable("a quote that isn't closed")


def _find_backtick(text: str, i: int) -> int:
    n = len(text)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i
        i += 1
    raise Unparseable("a backtick that isn't closed")


def _ansi_c(text: str, i: int) -> tuple[str, int]:
    """Decode $'…' starting after the opening quote; returns (value, index past the closing quote)."""
    out: list[str] = []
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            return "".join(out), i + 1
        if c == "\\" and i + 1 < n:
            d = text[i + 1]
            if d in _ANSI:
                out.append(_ANSI[d])
                i += 2
            elif d in "xuU":
                size = {"x": 2, "u": 4, "U": 8}[d]
                m = re.match(rf"[0-9A-Fa-f]{{1,{size}}}", text[i + 2 :])
                if not m:
                    out.append("\\" + d)
                    i += 2
                else:
                    out.append(chr(int(m.group(0), 16)))
                    i += 2 + len(m.group(0))
            elif d in "01234567":
                m = re.match(r"[0-7]{1,3}", text[i + 1 :])
                assert m
                out.append(chr(int(m.group(0), 8)))
                i += 1 + len(m.group(0))
            elif d == "c" and i + 2 < n:
                out.append(chr(ord(text[i + 2]) & 0x1F))
                i += 3
            else:
                out.append(d)
                i += 2
            continue
        out.append(c)
        i += 1
    raise Unparseable("a quote that isn't closed")


def _dollar(text: str, i: int, word: Word, in_double: bool) -> int:
    """Read an expansion at text[i] == '$'. Returns the index after it."""
    n = len(text)
    nxt = text[i + 1] if i + 1 < n else ""
    if nxt == "'" and not in_double:
        value, j = _ansi_c(text, i + 2)
        word.add(value, literal=True)
        word.quoted = True
        return j
    if nxt == '"' and not in_double:
        return i + 1  # $"…" is a double-quoted string
    if text.startswith("$((", i):
        end = _find_close(text, i + 3)
        if end + 1 >= n or text[end + 1] != ")":
            raise Unparseable("arithmetic that isn't closed")
        inner = text[i + 3 : end]
        if "$(" in inner or "`" in inner:
            raise Unparseable("a command inside arithmetic")
        word.add(text[i : end + 2], literal=True)
        word.dynamic = True
        return end + 2
    if nxt == "(":
        end = _find_close(text, i + 2)
        word.subs.append(text[i + 2 : end])
        word.add(text[i : end + 1], literal=True)
        word.dynamic = True
        return end + 1
    if nxt == "{":
        end = _find_close(text, i + 2, "{", "}")
        inner = text[i + 2 : end]
        if "$(" in inner or "`" in inner or "<(" in inner:
            raise Unparseable("a command inside ${…}")
        word.add(text[i : end + 1], literal=True)
        word.dynamic = True
        return end + 1
    m = _NAME.match(text, i + 1)
    if m:
        word.add(text[i : m.end()], literal=True)
        word.dynamic = True
        return m.end()
    if nxt and nxt in _SPECIAL_PARAMS:
        word.add(text[i : i + 2], literal=True)
        word.dynamic = True
        return i + 2
    word.add("$", literal=True)
    return i + 1


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    word = Word()
    i = 0
    n = len(text)

    def flush() -> None:
        nonlocal word
        if word.started:
            tokens.append(word)
        word = Word()

    def start() -> None:
        if not word.started:
            word.started = True

    while i < n:
        c = text[i]
        if c in " \t\r":
            flush()
            i += 1
        elif c == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2  # line continuation
                continue
            start()
            word.add(text[i + 1] if i + 1 < n else "", literal=True)
            word.quoted = True
            i += 2
        elif c == "\n":
            flush()
            tokens.append(Op("\n"))
            i += 1
        elif c == "#" and not word.started:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == "'":
            start()
            j = text.find("'", i + 1)
            if j < 0:
                raise Unparseable("a quote that isn't closed")
            word.add(text[i + 1 : j], literal=True)
            word.quoted = True
            i = j + 1
        elif c == '"':
            start()
            word.quoted = True
            i += 1
            while True:
                if i >= n:
                    raise Unparseable("a quote that isn't closed")
                d = text[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n and text[i + 1] in '"\\$`\n':
                    if text[i + 1] != "\n":
                        word.add(text[i + 1], literal=True)
                    i += 2
                elif d == "$":
                    i = _dollar(text, i, word, in_double=True)
                elif d == "`":
                    j = _find_backtick(text, i + 1)
                    word.subs.append(_unescape_backtick(text[i + 1 : j]))
                    word.add(text[i : j + 1], literal=True)
                    word.dynamic = True
                    i = j + 1
                else:
                    word.add(d, literal=True)
                    i += 1
        elif c == "$":
            start()
            i = _dollar(text, i, word, in_double=False)
        elif c == "`":
            start()
            j = _find_backtick(text, i + 1)
            word.subs.append(_unescape_backtick(text[i + 1 : j]))
            word.add(text[i : j + 1], literal=True)
            word.dynamic = True
            i = j + 1
        elif c in "<>" and text.startswith("(", i + 1):
            start()  # process substitution: <(…) or >(…)
            end = _find_close(text, i + 2)
            word.subs.append(text[i + 2 : end])
            word.add(text[i : end + 1], literal=True)
            word.dynamic = True
            i = end + 1
        elif c in ";&|()<>":
            fd_prefix = word.started and not word.quoted and word.text.isdigit() and c in "<>"
            if fd_prefix:
                word = Word()  # `2>file`: the digits name a file descriptor
            else:
                flush()
            i = _operator(text, i, tokens)
        else:
            start()
            if not word.text and not word.quoted and _ASSIGN.match(text, i):
                word.assign = True
            word.add(c, literal=False)
            i += 1
    flush()
    return tokens


def _unescape_backtick(inner: str) -> str:
    return re.sub(r"\\([\\`$])", r"\1", inner)


def _operator(text: str, i: int, tokens: list[Token]) -> int:
    c = text[i]
    two = text[i : i + 2]
    three = text[i : i + 3]
    if c == ";":
        if two == ";;" or two == ";&":
            raise Unparseable("a case statement")
        tokens.append(Op(";"))
        return i + 1
    if c == "&":
        if two == "&&":
            tokens.append(Op("&&"))
            return i + 2
        if three == "&>>":
            tokens.append(Redir("&>>"))
            return i + 3
        if two == "&>":
            tokens.append(Redir("&>"))
            return i + 2
        tokens.append(Op("&"))
        return i + 1
    if c == "|":
        if two in ("||", "|&"):
            tokens.append(Op(two))
            return i + 2
        tokens.append(Op("|"))
        return i + 1
    if c in "()":
        tokens.append(Op(c))
        return i + 1
    if c == "<":
        if three == "<<<":
            tokens.append(Redir("<<<"))
            return i + 3
        if two == "<<":
            raise Unparseable("a here-document")
        if two in ("<&", "<>"):
            tokens.append(Redir(two))
            return i + 2
        tokens.append(Redir("<"))
        return i + 1
    # c == ">"
    if two in (">>", ">&", ">|"):
        tokens.append(Redir(two))
        return i + 2
    tokens.append(Redir(">"))
    return i + 1


# --- brace expansion ------------------------------------------------------------------------------

MAX_BRACE_WORDS = 256
_SEQ = re.compile(r"(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.(-?\d+))?")


def _unescape(pat: str) -> str:
    return re.sub(r"\\(.)", r"\1", pat, flags=re.S)


def _seq(m: re.Match[str]) -> list[str] | None:
    a, b, step = m.group(1), m.group(2), int(m.group(3) or 1) or 1
    if a.lstrip("-").isdigit() and b.lstrip("-").isdigit():
        lo, hi = int(a), int(b)
        values = range(lo, hi + (1 if hi >= lo else -1), abs(step) if hi >= lo else -abs(step))
        if len(values) > MAX_BRACE_WORDS:
            raise Unparseable("a brace sequence too long to read")
        return [str(v) for v in values]
    if a.isalpha() and b.isalpha():
        lo, hi = ord(a), ord(b)
        return [chr(v) for v in range(lo, hi + (1 if hi >= lo else -1), abs(step) if hi >= lo else -abs(step))]
    return None


def brace_expand(pat: str) -> list[str]:
    """Bash's brace expansion of a word's pattern (`{a,b}`, `{1..3}`); escaped braces stay."""
    i, n = 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "\\":
            i += 2
            continue
        if c == "{" and not (i > 0 and pat[i - 1] == "$"):
            depth, j, commas = 0, i, []
            while j < n:
                d = pat[j]
                if d == "\\":
                    j += 2
                    continue
                if d == "{":
                    depth += 1
                elif d == "}":
                    depth -= 1
                    if depth == 0:
                        break
                elif d == "," and depth == 1:
                    commas.append(j)
                j += 1
            if j >= n:
                return [pat]
            inner = pat[i + 1 : j]
            if commas:
                bounds = [i, *commas, j]
                parts = [pat[bounds[k] + 1 : bounds[k + 1]] for k in range(len(bounds) - 1)]
            else:
                m = _SEQ.fullmatch(inner)
                parts = _seq(m) if m else None
                if parts is None:
                    i += 1
                    continue
            out: list[str] = []
            for part in parts:
                out += brace_expand(pat[:i] + part + pat[j + 1 :])
                if len(out) > MAX_BRACE_WORDS:
                    raise Unparseable("a brace expansion too big to read")
            return out
        i += 1
    return [pat]


def _expand_braces(tokens: list[Token]) -> list[Token]:
    out: list[Token] = []
    for k, tok in enumerate(tokens):
        after_redirect = k > 0 and isinstance(tokens[k - 1], Redir)
        if not isinstance(tok, Word) or tok.assign or after_redirect or "{" not in tok.pat:
            out.append(tok)
            continue
        expanded = brace_expand(tok.pat)
        if expanded == [tok.pat]:
            out.append(tok)
            continue
        for pat in expanded:
            if pat == "":
                continue  # an empty unquoted word disappears
            out.append(replace(tok, text=_unescape(pat), pat=pat, subs=list(tok.subs)))
    if sum(isinstance(t, Word) for t in out) > MAX_COMMANDS * 4:
        raise Unparseable("too many words")
    return out


# --- commands ------------------------------------------------------------------------------------

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish", "yash", "posh"}
# Programs that run the rest of their arguments as a command, after their own options.
RUNNERS = {
    "watch",
    "flock",
    "setsid",
    "ionice",
    "chrt",
    "taskset",
    "unbuffer",
    "caffeinate",
    "parallel",
    "find",
    "uv",
    "uvx",
    "poetry",
    "pipx",
    "pdm",
    "hatch",
    "pnpm",
    "npx",
    "npm",
    "yarn",
    "bunx",
    "bun",
    "direnv",
    "mise",
    "devbox",
    "nix-shell",
    "dotenv",
    "cross-env",
    "env-cmd",
    "su",
    "runuser",
    "script",
    "sg",
    "chroot",
    "firejail",
    "strace",
    "ltrace",
    "make",
    "just",
    "entr",
    "nodemon",
    "retry",
    "until",
}
# Runners whose argument may be a whole command line in one word (`watch 'git push'`).
TEXT_RUNNERS = {"watch", "su", "runuser", "script", "nix-shell", "parallel", "sg", "flock", "entr", "nodemon"}
INTERPRETERS = re.compile(
    r"^(python[0-9.]*|pypy[0-9.]*|node|nodejs|deno|bun|perl[0-9.]*|ruby|php|lua|tclsh|osascript)$"
)
GUARDED = {"git", "gh", "uv", "uvx", "pip", "pip3", "pipx", "poetry", "pnpm", "npm", "npx", "yarn", "bunx"}
_WRAPPERS = {
    "env",
    "command",
    "builtin",
    "exec",
    "sudo",
    "doas",
    "time",
    "nohup",
    "nice",
    "timeout",
    "stdbuf",
    "xargs",
    "noglob",
    "nocorrect",
    "arch",
    "busybox",
    "toybox",
    "genv",
    "gtimeout",
    "gnice",
    "gnohup",
    "gstdbuf",
    "gxargs",
    "gtime",
}
# GNU coreutils under their Homebrew names run the same way.
_GNU = {
    "genv": "env",
    "gtimeout": "timeout",
    "gnice": "nice",
    "gnohup": "nohup",
    "gstdbuf": "stdbuf",
    "gxargs": "xargs",
    "gtime": "time",
}
AWKS = {"awk", "gawk", "mawk", "nawk"}
_RESERVED_PREFIX = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time"}
_RESERVED_END = {"fi", "done", "}", "esac"}


def program(value: str) -> str:
    """The program a command word runs: its file name, lower-cased (a case-insensitive disk runs
    `GIT` as git)."""
    return os.path.basename(value).lower()


def _nestable(name: str) -> bool:
    return (
        name in GUARDED
        or name in SHELLS
        or name in _WRAPPERS
        or name in AWKS
        or bool(INTERPRETERS.match(name))
        or name in ("eval", "trap", "expect", "make", "gmake")
    )


def _unseen(reason: str) -> Unparseable:
    """Text a shell runs that the guard can't see: it may run any guarded program."""
    return Unparseable(reason, programs=frozenset(GUARDED))


@dataclass
class _Simple:
    words: list[Word] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    redirects: list[tuple[str, Word]] = field(default_factory=list)


class _Parser:
    def __init__(self, depth: int):
        self.depth = depth
        self.out: list[Command] = []

    def emit(self, cmd: Command) -> None:
        self.out.append(cmd)
        if len(self.out) > MAX_COMMANDS:
            raise Unparseable("too many commands")

    # A sub-text (sh -c, eval, $(…)) runs with the folder in effect where it appears.
    # `env` is what the outer command sets for it (`F=x sh -c '…'`): every command inside sees it.
    def sub(self, text: str, cd: tuple[str | None, ...], env: dict[str, str] | None = None) -> None:
        if self.depth + 1 > MAX_DEPTH:
            raise Unparseable("commands nested too deep")
        for cmd in _split(text, self.depth + 1, cd):
            self.emit(replace(cmd, env={**env, **cmd.env}) if env and cmd.argv else cmd)

    def run(self, text: str, cd: tuple[str | None, ...]) -> list[Command]:
        tokens = _expand_braces(tokenize(text))
        scopes: list[list[str | None]] = [list(cd)]
        simple = _Simple()
        at_start = True  # the next word is in command position
        in_pipe = False  # the current command is part of a pipeline
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if isinstance(tok, Op):
                if tok.op == "(":
                    if simple.words or simple.env or simple.redirects:
                        raise Unparseable("a function definition or `(` inside a command")
                    scopes.append(list(scopes[-1]))
                    i += 1
                    continue
                cd_effect = self.finish(simple, scopes[-1], tok.op, in_pipe)
                simple = _Simple()
                at_start = True
                if tok.op == ")":
                    if len(scopes) == 1:
                        raise Unparseable("a `)` with no `(`")
                    scopes.pop()
                elif cd_effect is not None:
                    scopes[-1].append(cd_effect[0])
                in_pipe = tok.op in ("|", "|&")
                i += 1
                continue
            if isinstance(tok, Redir):
                if i + 1 >= len(tokens) or not isinstance(tokens[i + 1], Word):
                    raise Unparseable("a redirect with no target")
                target = tokens[i + 1]
                assert isinstance(target, Word)
                simple.redirects.append((tok.op, target))
                i += 2
                continue
            # a word
            if at_start and not simple.words:
                if tok.assign:
                    name, _, value = tok.text.partition("=")
                    simple.env[name.rstrip("+")] = value
                    for s in tok.subs:
                        self.sub(s, tuple(scopes[-1]))
                    i += 1
                    continue
                if not tok.quoted and tok.text in _RESERVED_PREFIX:
                    i += 1
                    if tok.text == "time":
                        while i < len(tokens) and _word_text(tokens[i]) in ("-p", "--"):
                            i += 1
                    continue
                if not tok.quoted and tok.text in _RESERVED_END:
                    i += 1
                    continue
                if not tok.quoted and tok.text in ("case", "function", "select", "coproc"):
                    raise Unparseable(f"a `{tok.text}` statement")
                if not tok.quoted and tok.text == "for":
                    # `for x in a b; do …`: the header isn't a command; skip to its separator
                    # its words are kept as the command `for <name> in <words>`, so their files are seen
                    i += 1
                    header_words: list[Word] = []
                    while i < len(tokens) and _op_text(tokens[i]) not in (";", "\n"):
                        header = tokens[i]
                        if isinstance(header, Word):
                            for s in header.subs:
                                self.sub(s, tuple(scopes[-1]))
                            header_words.append(header)
                        i += 1
                    i += 1
                    unknown = frozenset(k + 1 for k, w in enumerate(header_words) if w.dynamic)
                    self.emit(Command(["for", *(w.text for w in header_words)], {}, tuple(scopes[-1]), (), unknown))
                    continue
            simple.words.append(tok)
            at_start = False
            i += 1
        self.finish(simple, scopes[-1], "", in_pipe)
        if len(scopes) != 1:
            raise Unparseable("a `(` that isn't closed")
        return self.out

    def finish(self, simple: _Simple, cd: list[str | None], sep: str, in_pipe: bool) -> tuple[str | None] | None:
        """Emit a finished simple command. Returns (target,) when it is a `cd` that changes the
        folder for the commands after it (not inside a pipe, not in the background)."""
        for _, target in simple.redirects:
            for s in target.subs:
                self.sub(s, tuple(cd))
        for w in simple.words:
            for s in w.subs:
                self.sub(s, tuple(cd))
        redirects = tuple((op, w.text) for op, w in simple.redirects)
        if not simple.words:
            if redirects or simple.env:  # `{ …; } > file`, `done < file`, `F=x`
                self.emit(Command([], dict(simple.env), tuple(cd), redirects))
            return None
        self.unwrap(simple.words, dict(simple.env), tuple(cd), redirects, open_args=False)
        name = program(simple.words[0].text) if not simple.words[0].dynamic else ""
        if name in ("cd", "pushd", "popd") and sep not in ("|", "|&", "&") and not in_pipe:
            return (_cd_target(simple.words),)
        return None

    def unwrap(
        self,
        words: list[Word],
        env: dict[str, str],
        cd: tuple[str | None, ...],
        redirects: tuple[tuple[str, str], ...],
        *,
        open_args: bool,
    ) -> None:
        while words:
            head = words[0]
            if head.dynamic:
                raise Unparseable("a program named by a variable or a substitution")
            if head.glob:
                base = head.pat.rsplit("/", 1)[-1]
                known = GUARDED | SHELLS | _WRAPPERS | {"eval", "python", "node"}
                hits = frozenset(p for p in known if fnmatch.fnmatchcase(p, base.lower()))
                if hits:
                    raise Unparseable("a program name with wildcards", programs=hits)
            name = program(head.text)
            name = _GNU.get(name, name)
            rest = words[1:]
            if name == "env":
                words, cd = self._env(rest, env, cd)
                split = any(w.text in ("-S", "--split-string") or w.text.startswith("--split-string=") for w in rest)
                if not words and not split:  # `env` with no program prints the environment
                    self.emit(Command(["env"], env, cd, redirects))
                    return
                continue
            if name == "arch":
                words, cd = _skip_options(rest, {"-e", "-d", "-arch"}, cd)
                continue
            if name in ("busybox", "toybox"):
                words = rest  # the applet and its arguments
                continue
            if name in ("command", "builtin"):
                if rest and rest[0].text in ("-v", "-V"):
                    break  # a lookup, not a run
                while rest and rest[0].text in ("-p", "--"):
                    rest = rest[1:]
                words = rest
                continue
            if name in ("sudo", "doas"):
                words, cd = _skip_options(
                    rest, {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "-R"}, cd, chdir="-D"
                )
                continue
            if name == "time":
                words = _skip_flags(rest, {"-p", "-v", "--verbose", "--portability"})
                continue
            if name in ("nohup", "noglob", "nocorrect"):
                words = rest[1:] if rest and rest[0].text == "--" else rest
                continue
            if name == "exec":
                words, cd = _skip_options(rest, {"-a"}, cd)
                continue
            if name == "nice":
                words, cd = _skip_options(rest, {"-n", "--adjustment"}, cd, numeric_flags=True)
                continue
            if name == "timeout":
                words, cd = _skip_options(rest, {"-s", "--signal", "-k", "--kill-after"}, cd)
                words = words[1:]  # the duration
                continue
            if name == "stdbuf":
                words, cd = _skip_options(rest, {"-i", "-o", "-e", "--input", "--output", "--error"}, cd)
                continue
            if name == "xargs":
                value_opts = {
                    "-a",
                    "-d",
                    "-E",
                    "-I",
                    "-L",
                    "-n",
                    "-P",
                    "-s",
                    "--arg-file",
                    "--delimiter",
                    "--eof",
                    "--replace",
                    "--max-lines",
                    "--max-args",
                    "--max-procs",
                    "--max-chars",
                    "--process-slot-var",
                }
                words, cd = _skip_options(rest, value_opts, cd, attached_ok=True)
                open_args = True
                continue
            if name in SHELLS:
                if open_args:
                    raise _unseen("a shell fed its commands by xargs")
                if redirects:  # `sh -c '…' > out`: the file still counts
                    self.emit(Command([], {}, cd, redirects))
                self._shell(words, cd, env)
                return
            if name == "eval":
                if open_args or any(w.dynamic for w in rest):
                    raise _unseen("eval of text known only at run time")
                if redirects:
                    self.emit(Command([], {}, cd, redirects))
                self.sub(" ".join(w.text for w in rest), cd, env)
                return
            if name == "trap":
                operands = [w for w in rest if w.text == "-" or not w.text.startswith("-")]
                if operands and operands[0].text not in ("", "-"):
                    if operands[0].dynamic or open_args:
                        raise _unseen("a trap running text known only at run time")
                    self.sub(operands[0].text, cd)
                break
            if name in ("source", ".") and rest and rest[0].subs:
                raise _unseen("source of text known only at run time")
            here_string = any(op == "<<<" for op, _ in redirects)  # inline_code() reads it
            if INTERPRETERS.match(name) and (not rest or rest[-1].text == "-") and not here_string:
                raise _unseen("an interpreter reading code from its input")
            if name == "alias":
                raise Unparseable("an alias definition")
            break
        if not words:
            if redirects:  # `exec > file`, `command > file`: the redirect still counts
                self.emit(Command([], env, cd, redirects))
            return
        argv = [w.text for w in words]
        unknown = frozenset(i for i, w in enumerate(words) if w.dynamic)
        self.emit(Command(argv, env, cd, redirects, unknown, open_args))
        name = program(words[0].text)
        if name in RUNNERS:
            self._runner(name, words, env, cd)

    def _env(
        self, rest: list[Word], env: dict[str, str], cd: tuple[str | None, ...]
    ) -> tuple[list[Word], tuple[str | None, ...]]:
        i = 0
        while i < len(rest):
            t = rest[i].text
            if t == "--":
                i += 1
                break
            if t in ("-u", "--unset"):
                if i + 1 < len(rest) and not rest[i + 1].dynamic:
                    env[rest[i + 1].text] = ""  # unset
                i += 2
            elif t.startswith("--unset="):
                env[t.split("=", 1)[1]] = ""
                i += 1
            elif t in ("-", "-i", "--ignore-environment"):
                env["*"] = ""  # everything else is cleared
                i += 1
            elif t in ("-P", "-a", "--argv0"):
                i += 2
            elif t in ("-C", "--chdir"):
                cd = cd + ((None if rest[i + 1].dynamic else rest[i + 1].text) if i + 1 < len(rest) else None,)
                i += 2
            elif t.startswith("--chdir="):
                cd = cd + (t.split("=", 1)[1],)
                i += 1
            elif t in ("-S", "--split-string") or t.startswith("--split-string="):
                text = t.split("=", 1)[1] if "=" in t else (rest[i + 1].text if i + 1 < len(rest) else "")
                skip = 1 if "=" in t else 2
                tail = " ".join(_quote(w.text) for w in rest[i + skip :])
                if any(w.dynamic for w in rest[i:]):
                    raise Unparseable("env -S with text known only at run time")
                self.sub(f"{text} {tail}".strip(), cd)
                return [], cd
            elif t.startswith("-") and not _ASSIGN.match(t):
                i += 1
            elif _ASSIGN.match(t):
                name, _, value = t.partition("=")
                env[name.rstrip("+")] = value
                i += 1
            else:
                break
        return rest[i:], cd

    def _shell(self, words: list[Word], cd: tuple[str | None, ...], env: dict[str, str]) -> None:
        args = words[1:]
        has_c = False
        i = 0
        while i < len(args):
            t = args[i].text
            if t in ("-", "--"):
                i += 1
                break
            if t in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
                i += 2
                continue
            if t.startswith("--"):
                i += 1
                continue
            if (t.startswith("-") or t.startswith("+")) and len(t) > 1:
                if "c" in t[1:]:
                    has_c = True
                i += 1
                continue
            break
        operands = args[i:]
        if has_c:
            if not operands:
                raise Unparseable("a shell -c with no command")
            if operands[0].dynamic:
                raise _unseen("a shell running text known only at run time")
            self.sub(operands[0].text, cd, env)
            return
        if operands and operands[0].subs:
            raise _unseen("a shell running the output of a substitution")
        if operands:
            argv = [w.text for w in words]
            self.emit(Command(argv, env, cd, (), frozenset(i for i, w in enumerate(words) if w.dynamic)))
            return
        raise _unseen("a shell reading commands from its input")

    def _runner(self, name: str, words: list[Word], env: dict[str, str], cd: tuple[str | None, ...]) -> None:
        for i in range(1, len(words)):
            w = words[i]
            if w.dynamic:
                continue
            if _nestable(program(w.text)) and not w.text.startswith("-"):
                self.unwrap(words[i:], dict(env), cd, (), open_args=False)
                return
            if name in TEXT_RUNNERS and (" " in w.text or "\n" in w.text):
                self.sub(w.text, cd)
                return


def _word_text(tok: Token) -> str | None:
    return tok.text if isinstance(tok, Word) else None


def _op_text(tok: Token) -> str | None:
    return tok.op if isinstance(tok, Op) else None


def _quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


_HOME_PATH = re.compile(r"(?:\$HOME|\$\{HOME\})(?:/[^$`]*)?")


def _cd_target(words: list[Word]) -> str | None:
    name = program(words[0].text)
    if name == "popd":
        return None
    args = [w for w in words[1:] if not (w.text.startswith("-") and len(w.text) > 1 and not w.dynamic)]
    if not args:
        return "~"
    if args[0].dynamic and _HOME_PATH.fullmatch(args[0].text):
        return args[0].text  # `cd $HOME/x`: the one variable the guard resolves
    if args[0].dynamic or args[0].text == "-":
        return None
    return args[0].text


def _skip_flags(words: list[Word], flags: set[str]) -> list[Word]:
    while words and words[0].text in flags:
        words = words[1:]
    if words and words[0].text == "--":
        words = words[1:]
    return words


def _skip_options(
    words: list[Word],
    with_value: set[str],
    cd: tuple[str | None, ...],
    *,
    chdir: str | None = None,
    numeric_flags: bool = False,
    attached_ok: bool = False,
) -> tuple[list[Word], tuple[str | None, ...]]:
    """Skip a wrapper's own options; `with_value` options take the next word (or `--opt=value`)."""
    i = 0
    while i < len(words):
        t = words[i].text
        if t == "--":
            i += 1
            break
        if not t.startswith("-") or t == "-":
            break
        if numeric_flags and re.fullmatch(r"-\d+", t):
            i += 1
            continue
        key = t.split("=", 1)[0]
        if key in with_value:
            if "=" in t:
                value = t.split("=", 1)[1]
                i += 1
            else:
                value = words[i + 1].text if i + 1 < len(words) else ""
                if chdir == key:
                    cd = cd + ((None if i + 1 < len(words) and words[i + 1].dynamic else value),)
                i += 2
            continue
        if attached_ok and len(t) > 2 and t[:2] in with_value:
            i += 1  # -I{} or -n1: the value is attached
            continue
        i += 1
    return words[i:], cd


def _split(text: str, depth: int, cd: tuple[str | None, ...]) -> list[Command]:
    if depth > MAX_DEPTH:
        raise Unparseable("commands nested too deep")
    return _Parser(depth).run(text, cd)


def split_commands(text: str) -> list[Command]:
    """Every simple command in `text`, in the order they run (substitutions first). Raises
    Unparseable for anything the guard can't read with confidence."""
    if len(text) > MAX_TEXT:
        raise Unparseable(f"the command is longer than {MAX_TEXT:,} characters")
    return _split(text, 0, ())


_MENTION = r"(?<![\w.\-/])(?:[\w./-]*/)?({names})(?![\w.\-])"


def may_run(text: str, err: Unparseable, programs: set[str] | frozenset[str]) -> bool:
    """For an unparseable command: whether it may run one of `programs` (its text names one, or a
    wildcard program name matches one). The caller blocks when this is true."""
    return mentions(text, programs) or bool(err.programs & set(programs))


def mentions(text: str, programs: set[str] | frozenset[str]) -> bool:
    """Whether `text` names one of `programs` as a word (also as a path like /usr/bin/git, or in
    quotes), ignoring case. `.git/HEAD`, `gitpython` and `github.com` don't count."""
    if not programs:
        return False
    names = "|".join(re.escape(p) for p in sorted(programs, key=len, reverse=True))
    return re.search(_MENTION.format(names=names), text, re.IGNORECASE) is not None


_JS = {"-e", "--eval", "-p", "--print"}
_INLINE = {
    "python": {"-c"},
    "pypy": {"-c"},
    "node": _JS,
    "nodejs": _JS,
    "bun": _JS,
    "deno": {"eval"},
    "perl": {"-e", "-E"},
    "ruby": {"-e"},
    "php": {"-r"},
    "lua": {"-e"},
    "osascript": {"-e"},
}


def _flag_code(cmd: Command, flags: set[str]) -> str | None:
    for i, arg in enumerate(cmd.argv[1:], start=1):
        if arg in flags and i + 1 < len(cmd.argv):
            return cmd.argv[i + 1]
        short = next((f for f in flags if len(f) == 2 and arg.startswith(f) and len(arg) > 2), None)
        if short:
            return arg[2:]  # -c'code'
        if arg == "-m" or not arg.startswith("-"):
            return None  # a module or a script file: the rest are its arguments
    return None


_AWK_RUNS = re.compile(r"\bsystem\b|\||\bgetline\b")


def _awk_code(cmd: Command) -> str | None:
    """An awk program that runs commands (`system()`, a pipe); a plain pattern runs nothing."""
    args = cmd.argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-f", "--file") or arg.startswith(("-f", "--file=")):
            return None  # the program is a file
        if arg in ("-F", "-v", "--field-separator", "--assign"):
            i += 2
            continue
        if arg.startswith("-") and arg != "-":
            i += 1
            continue
        return arg if _AWK_RUNS.search(arg) else None
    return None


def inline_code(cmd: Command) -> str | None:
    """The code an interpreter runs from its arguments (`python -c CODE`, `node -e CODE`, an awk
    program that runs commands, `expect -c`) or from a here-string (`python <<< CODE`), if any."""
    if not cmd.argv:
        return None
    name = program(cmd.argv[0])
    if name in AWKS:
        return _awk_code(cmd)
    if name == "expect":
        return _flag_code(cmd, {"-c"})
    if not INTERPRETERS.match(name):
        return None
    code = _flag_code(cmd, _INLINE.get(re.sub(r"[0-9.]+$", "", name), set()))
    here = [target for op, target in cmd.redirects if op == "<<<"]
    if code is None and not here:
        return None
    return "\n".join([*([code] if code is not None else []), *here])
