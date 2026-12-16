"""R-SECRETS deny-read (section 05, 07): no agent reads, edits or names in a command a secrets file
(`.env*`, ~/.ssh, ~/.aws, ~/.config, the agent's own credentials). The permission deny rules in
.claude/settings.json are the other half; this hook also catches Bash, symlinks and other spellings."""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path

from guard import paths
from guard.config import Config
from guard.gitargs import parse_git
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.roles import HOSTING_LOGIN, PG_LOGIN, production_address
from guard.shell import Command, Unparseable, inline_code, program, split_commands

RULE = "R-SECRETS"
FIX = (
    "leave it closed: the app reads its settings from environment variables; if a value is missing, "
    "ask the owner to set it"
)


FIX_ENV = (
    "leave the environment alone: use the wrapper script for the job (make agent, tools/guard/wrappers/*) or ask "
    "the owner; a value you need goes into the app's own settings, not into a command"
)
FIX_TREE = (
    "search or copy only what you need: name the folder (src/), or exclude the secrets file "
    "(grep -r --exclude='.env*', tar --exclude='.env*'), or use the Grep tool, which skips it"
)
# a variable whose name says it holds a secret (a name ending in _FILE, _PATH or _DIR holds a path)
SECRET_NAME = re.compile(
    r"(?i)(token|secret|passw(?:or)?d|credential|api_?key|private_?key|access_?key|database_url|db_url|"
    r"_dsn$|session_?id|cookie|signing_?key|encryption_?key)"
)
PATH_SUFFIX = ("_FILE", "_PATH", "_DIR")
VAR = re.compile(r"\$(?:\{[!#]?(\w+)|(\w+))")
PROC_ENVIRON = re.compile(r"/proc/(?:self|thread-self|\d+|\*|\?+)/environ", re.IGNORECASE)
CODE_ENV = re.compile(r"environ|getenv|process\.env|\bENV\b|System\.getenv|os\.Getenv", re.IGNORECASE)
CODE_ENV_DUMP = re.compile(
    r"environ\s*(?:\)|\.items|\.copy|\.keys|\.values|$)|\(\s*(?:os\.)?environ\s*[,)]|process\.env\s*[,)]|"
    r"\bENV\s*(?:\)|\.(?:to_h|each|map|select|keys|values))|System\.getenv\(\s*\)",
    re.IGNORECASE,
)
KEYCHAIN = frozenset({"find-generic-password", "find-internet-password", "dump-keychain", "export", "find-key"})
GREPS = frozenset({"grep", "egrep", "fgrep", "zgrep", "ggrep", "pgrep"})
MAX_TREE = 5000
SKIPPED = frozenset({".git", "node_modules", ".venv", "__pycache__"})


def secret_name(name: str) -> bool:
    """A variable whose name says it holds a secret, a production database address (R057), or a database
    client's or hosting CLI's own login (R064): the names the launcher leaves out of an agent's session; in
    a session started without it, no command names one."""
    if name in PG_LOGIN or name in HOSTING_LOGIN:
        return True
    if name.upper().endswith(PATH_SUFFIX):
        return False
    return bool(SECRET_NAME.search(name)) or production_address(name, "")


def _blocked(raw: str, what: str, fix: str) -> Decision:
    return Decision("block", RULE, broken(RULE, raw, None, what, fix))


def _env_use(cmd: Command, text: str) -> str | None:
    """What a command does with the environment that R-SECRETS refuses: printing it, or naming a variable that
    holds a secret. Returns what it does, or None."""
    if not cmd.argv:
        return None
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    plain = [a for a in args if not a.startswith("-")]
    if name == "env" and not plain:
        return "prints the whole environment"
    if name == "printenv" and (not plain or any(secret_name(a) for a in plain)):
        return "prints the environment"
    if name in ("export", "declare", "typeset", "readonly") and any(a in ("-p", "-x", "-xp", "-px") for a in args):
        return "prints the exported variables"
    if name in ("export", "declare", "typeset", "readonly", "set", "compgen") and not [a for a in args if a != "--"]:
        return "prints every variable"
    if name == "compgen" and any(a in ("-e", "-v") for a in args):
        return "lists the variables"
    if name == "ps" and any(re.fullmatch(r"[a-zA-Z]*e[a-zA-Z]*", a) for a in args if not a.startswith("-")):
        return "prints other processes' environments"
    if name == "security" and any(a in KEYCHAIN for a in args):
        return "reads the keychain"
    words = [*args, *(t for _, t in cmd.redirects), *cmd.env.values()]
    if any(PROC_ENVIRON.search(w) for w in words):
        return "reads a process's environment"
    for w in words:
        for m in VAR.finditer(w):
            var = m.group(1) or m.group(2)
            if secret_name(var):
                return f"uses ${var}, which holds a secret"
    code = inline_code(cmd)
    if code is not None and CODE_ENV.search(code):
        if CODE_ENV_DUMP.search(code):
            return "prints the whole environment from code"
        for ident in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code):
            if secret_name(ident) and CODE_ENV.search(code):
                return f"reads {ident} from the environment in code"
    return None


GH_VARIABLES = re.compile(r"/variables(?:[/?]|$)")
FIX_VARIABLES = (
    "ask the owner for the one value you need; setting a variable (gh variable set) and listing secrets' names "
    "(gh secret list) still work"
)


def _gh_variables(cmd: Command) -> str | None:
    """`gh variable list` or `get`, or the same read through `gh api`: GitHub prints the repository's Actions
    variables with their values, and a variable can hold a production host or address (R064)."""
    if not cmd.argv or program(cmd.argv[0]) != "gh":
        return None
    plain = [a for a in cmd.argv[1:] if not a.startswith("-")]
    head = plain[:2]  # the command, or a `-R owner/repo` value and then the command
    if "variable" in head:
        verb = plain[head.index("variable") + 1 : head.index("variable") + 2]
        if verb and verb[0] in ("list", "ls", "get"):
            return f"gh variable {verb[0]}"
    if "api" in head and any(GH_VARIABLES.search(a) for a in plain):
        return "gh api …/variables"
    return None


def _excluded(args: list[str]) -> list[str]:
    """The name patterns a search or copy command is told to leave out (--exclude=P, -g '!P', -x P)."""
    out: list[str] = []
    for i, a in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if a.startswith(("--exclude=", "--exclude-dir=")):
            out.append(a.partition("=")[2])
        elif a in ("--exclude", "--exclude-dir", "-x", "--exclude-from") and nxt:
            out.append(nxt)
        elif a.startswith("--glob=!") or a.startswith("-g!"):
            out.append(a.split("!", 1)[1])
        elif a in ("-g", "--glob") and nxt.startswith("!"):
            out.append(nxt[1:])
    return out


def _tree_secret(roots: list[Path], cfg: Config, excluded: list[str], follow: bool) -> str | None:
    """A secrets file inside any of the folders (or the file itself), unless an exclusion names it."""
    seen = 0
    for root in roots:
        if root.is_file():
            if paths.matches(root, cfg.deny_read, cfg.root, ignore_case=True):
                return str(root)
            continue
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIPPED and not any(fnmatch.fnmatchcase(d, e) for e in excluded)]
            for name in files:
                seen += 1
                if seen > MAX_TREE:
                    return None
                if any(fnmatch.fnmatchcase(name, e) or fnmatch.fnmatchcase(name.lower(), e.lower()) for e in excluded):
                    continue
                path = Path(here) / name
                if path.is_symlink() and not follow:
                    continue  # a link is searched, copied and archived as a link unless the command follows links
                if paths.matches(path, cfg.deny_read, cfg.root, ignore_case=True):
                    return str(path)
    return None


def _tree_roots(cmd: Command, base: Path) -> tuple[list[Path], list[str]] | None:
    """The folders a command that reads whole trees looks through (or copies), and what it is told to
    leave out; None for a command that doesn't read trees."""
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    flags = [a for a in args if a.startswith("-") and not a.startswith("--")]
    longs = {a.partition("=")[0] for a in args if a.startswith("--")}
    cluster = "".join(f.lstrip("-") for f in flags)
    pos, _ = paths._positionals(args, {"-e", "-f", "-m", "-g", "--glob", "-t", "--type", "-A", "-B", "-C", "-j"})
    folder = paths.folder_of(base, cmd) or base
    roots: list[str] | None = None
    if name in GREPS and name != "pgrep":
        if not ("r" in cluster or "R" in cluster or longs & {"--recursive", "--dereference-recursive"}):
            return None
        has_pattern_flag = any(
            a in ("-e", "-f", "--regexp", "--file") or a.startswith(("-e", "--regexp=")) for a in args
        )
        roots = pos if has_pattern_flag else pos[1:]
        roots = roots or ["."]
    elif name == "rg":
        hidden = "--hidden" in longs or "." in cluster or cluster.count("u") >= 2 or "--unrestricted" in args
        if not hidden:
            return None
        roots = pos[1:] or ["."]
    elif name in ("ag", "ack"):
        if not ("--hidden" in longs or "u" in cluster.lower() and name == "ag"):
            return None
        roots = pos[1:] or ["."]
    elif name == "git":
        try:
            git = parse_git(cmd.argv, folder)
        except Unparseable:
            return None  # R-GIT blocks a git call it can't read
        if git is None:
            return None
        folder = git.cwd
        git_longs = {a.partition("=")[0] for a in git.args if a.startswith("--")}
        git_cluster = "".join(a.lstrip("-") for a in git.args if a.startswith("-") and not a.startswith("--"))
        if git.subcommand == "grep" and git_longs & {"--untracked", "--no-index"}:
            roots = ["."]
        elif git.subcommand == "diff" and "--no-index" in git.args:
            # compares any two files or folders, ignored ones (.env) and ones outside the repo too
            roots = paths._positionals(git.args, {"-O", "-S", "-G", "-l"})[0]
        elif git.subcommand == "add" and ("--force" in git_longs or "f" in git_cluster):
            # stages ignored files (.env), whose text git diff --cached then shows
            roots = paths._positionals(git.args, {"--pathspec-from-file", "--chmod"})[0] or ["."]
        else:
            return None
        return [paths.lexical(r, folder) for r in roots if r], _excluded(git.args)
    elif name == "tar":
        first = args[0] if args else ""
        creates = "--create" in longs or (first and re.match(r"^-?[a-zA-Z]*c", first) is not None) or "c" in cluster
        if not creates:
            return None
        roots = [p for p in pos[1:] if p not in ("-",)] if first and not first.startswith("-") else pos
        roots = [r for r in roots if not r.endswith((".tar", ".tgz", ".gz", ".zip"))] or roots
    elif name in ("zip", "7z", "7za", "ditto") and name != "ditto" or name == "ditto":
        roots = pos[1:] if name != "ditto" else pos[:1]
    elif name in ("cp", "rsync", "scp"):
        if not (cluster.count("r") or cluster.count("R") or cluster.count("a") or longs & {"--recursive", "--archive"}):
            return None
        roots = pos[:-1]
    elif name == "find":
        runs = [i for i, a in enumerate(args) if a in ("-exec", "-execdir", "-ok", "-okdir")]
        readers = {
            "cat",
            "head",
            "tail",
            "less",
            "more",
            "grep",
            "egrep",
            "base64",
            "xxd",
            "od",
            "strings",
            "awk",
            "cut",
            "sort",
            "nl",
            "tac",
            "rev",
            "cp",
            "tar",
            "zip",
            "curl",
            "wc",
            "diff",
            "cmp",
            "paste",
        }
        if not any(program(args[i + 1]) in readers for i in runs if i + 1 < len(args)):
            return None
        starts = []
        for a in args:
            if a.startswith(("-", "(", "!")):
                break
            starts.append(a)
        roots = starts or ["."]
        named = [args[i + 1] for i, a in enumerate(args) if a in ("-name", "-iname") and i + 1 < len(args)]
        if named and not any(a in ("-o", "-or", "!", "-not") for a in args):
            return None  # the name test is read by the file rules
    if roots is None:
        return None
    return [paths.lexical(r, folder) for r in roots if r], _excluded(args)


def _tree_read(cmd: Command, base: Path, cfg: Config) -> str | None:
    if not cmd.argv:
        return None
    found = _tree_roots(cmd, base)
    if found is None:
        return None
    roots, excluded = found
    args = cmd.argv[1:]
    cluster = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    follow = bool(re.search(r"[RLh]", cluster) or any(a.startswith(("--follow", "--dereference")) for a in args))
    return _tree_secret(roots, cfg, excluded, follow)


def check_commands(call: ToolCall, cfg: Config) -> Decision | None:
    """R-SECRETS for a Bash call: the environment, and commands that read whole trees."""
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str):
        return None
    try:
        commands = paths.bind(split_commands(text))
    except Unparseable:
        if PROC_ENVIRON.search(text):
            return _blocked(text[:80], "this reads a process's environment, which holds secrets", FIX_ENV)
        return None
    for cmd in commands:
        use = _env_use(cmd, text)
        if use:
            return _blocked(" ".join(cmd.argv)[:80], f"this {use}, and the environment holds secrets", FIX_ENV)
        listed = _gh_variables(cmd)
        if listed:
            what = f"`{listed}` prints the repository's Actions variables with their values, which can be production's"
            return _blocked(" ".join(cmd.argv)[:80], what, FIX_VARIABLES)
        if cfg.deny_read:
            hit = _tree_read(cmd, call.cwd, cfg)
            if hit:
                return _blocked(
                    " ".join(cmd.argv)[:80], f"this reads a whole folder, and {hit} holds secrets", FIX_TREE
                )
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if cfg.on(RULE):
        decision = check_commands(call, cfg)
        if decision:
            return decision
    return check_files(call, cfg)


def check_files(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.on(RULE) or not cfg.deny_read:
        return None
    for target in [*paths.read_targets(call), *paths.write_targets(call)]:
        if paths.matches(target.path, cfg.deny_read, cfg.root, ignore_case=True):
            what = "this file holds secrets; agents never read, edit or pass it to a command"
            return Decision("block", RULE, broken(RULE, target.raw, None, what, FIX))
    # a search pattern that picks the file out without naming it (Grep's glob `.e*`)
    key = {"Grep": "glob", "Glob": "pattern"}.get(call.tool)
    pattern = call.input.get(key) if key else None
    if isinstance(pattern, str) and pattern:
        base = call.input.get("path")
        folder = paths.lexical(base, call.cwd) if isinstance(base, str) and base else call.cwd
        hit = paths.reaches(pattern, cfg.deny_read, folder)
        if hit:
            what = f"the search pattern picks out {hit}, which holds secrets; agents never read it"
            return Decision("block", RULE, broken(RULE, pattern, None, what, FIX))
    return None
