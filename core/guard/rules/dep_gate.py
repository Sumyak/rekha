"""R-DEPS (section 05): agents add only real, established packages, through `make add-dep`, which checks
the name on the registry, its age, downloads and advisories. This hook blocks raw installs, removals,
upgrades and one-off package runs at every level, and hand edits to the dependency files. Locked
installs with no package name (`uv sync --locked`, `pnpm install --frozen-lockfile`) are fine. The
level only changes what `make add-dep` does with a doubtful package (overview, "Readings taken")."""

from __future__ import annotations

import re

from guard import paths
from guard.config import Config
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.common import UNREADABLE_FIX, WHERE
from guard.shell import Command, Unparseable, inline_code, may_run, program, split_commands

RULE = "R-DEPS"
FIX = "add or remove packages with make add-dep (it checks the name is real, old enough and widely used)"
FIX_RUN = "run tools the repo already has (uv run <tool>, pnpm exec <tool>); a new one goes in with make add-dep"
FIX_FILE = "don't edit dependency files by hand: use make add-dep, which updates them and the lock files"
PROGRAMS = frozenset(
    {
        "uv",
        "uvx",
        "pip",
        "pip3",
        "pipx",
        "poetry",
        "pdm",
        "pnpm",
        "pnpx",
        "npm",
        "npx",
        "yarn",
        "bun",
        "bunx",
        "easy_install",
    }
)
# Inline code (python -c, node -e) that runs a package manager: its name and a word that changes packages.
_CODE_INSTALL = re.compile(
    r"\b(?:pip3?|uv|uvx|pipx|poetry|pdm|pnpm|pnpx|npm|npx|yarn|bun|bunx|easy_install|ensurepip)\b"
    r"(?=[\s\S]*\b(?:install|add|remove|uninstall|upgrade|update|dlx|ensurepip|bootstrap|main)\b)"
)
# Options that take no value, so the word after them is the subcommand. After any other option the
# guard doesn't know, the next word may be its value: both readings are checked.
_FLAGS = frozenset(
    {
        "-q",
        "--quiet",
        "-v",
        "--verbose",
        "-s",
        "--silent",
        "-n",
        "--no-cache",
        "--offline",
        "--frozen",
        "--locked",
        "--no-progress",
        "--no-config",
        "--native-tls",
        "--system-certs",
        "--isolated",
        "--no-color",
        "-r",
        "--recursive",
        "-w",
        "--workspace-root",
        "--json",
        "-g",
        "--global",
        "-y",
        "--yes",
        "--no-input",
        "--disable-pip-version-check",
        "--no-sync",
        "--no-dev",
        "--dev",
        "--all-extras",
        "--all-groups",
        "--all-packages",
        "--no-project",
        "--exact",
        "--no-editable",
        "--refresh",
        "--no-env-file",
        "--no-build",
        "--no-binary",
        "--no-index",
        "--no-sources",
        "--active",
        "-m",
        "--module",
        "--script",
        "--gui-script",
    }
)

# Options that take a value before the subcommand (`pnpm -C frontend add x`, `uv --directory backend add x`).
_LEAD_VALUES = {
    "uv": {"--directory", "--project", "--cache-dir", "--config-file", "--color", "-p", "--python"},
    "pnpm": {"-C", "--dir", "--filter", "-F", "--workspace-dir", "--reporter", "--loglevel"},
    "npm": {"--prefix", "-w", "--workspace", "--registry", "--loglevel", "-C"},
    "yarn": {"--cwd"},
    "bun": {"--cwd", "-c", "--config"},
    "pip": {"--python", "--log", "--proxy", "--cache-dir", "-r", "--requirement"},
    "poetry": {"-C", "--directory", "-P", "--project"},
    "pdm": {"-p", "--project"},
    "pipx": set(),
}
_NPM_INSTALL = {
    "install",
    "i",
    "in",
    "ins",
    "inst",
    "insta",
    "instal",
    "isnt",
    "isnta",
    "isntal",
    "isntall",
    "add",
    "install-test",
    "it",
    "link",
    "ln",
}
_NPM_CHANGE = {
    "uninstall",
    "un",
    "unlink",
    "remove",
    "rm",
    "r",
    "update",
    "up",
    "upgrade",
    "udpate",
    "exec",
    "x",
    "dlx",
}
_UPGRADE = re.compile(r"^(--upgrade(-package)?(=.*)?|-U|-P.*)$")


Reading = tuple[str, str | None, list[str], bool]


def _splits(cmd: Command) -> list[Reading]:
    """How the command may be read: the program, its subcommand (None when known only at run time),
    the words after it, and whether any of those is known only at run time. `python -m pip` is pip.
    There are two readings when an option the guard doesn't know comes right before the subcommand:
    it may take the next word as its value (`uv --allow-insecure-host h add x`)."""
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    unknown = {i - 1 for i in cmd.unknown if i >= 1}
    if re.fullmatch(r"python[0-9.]*", name):
        for k, arg in enumerate(args[:6]):
            module = args[k + 1] if arg == "-m" and k + 1 < len(args) else arg[2:] if arg.startswith("-m") else ""
            if module and arg.startswith("-m"):
                skip = k + (2 if arg == "-m" else 1)
                name, args, unknown = module, args[skip:], {i - skip for i in unknown if i >= skip}
                break
            if not arg.startswith("-") and not (k and args[k - 1] in ("-W", "-X")):
                break
    if re.fullmatch(r"pip[0-9.]*", name):
        name = "pip"
    values = _LEAD_VALUES.get(name, set())
    i = 0
    last = ""
    while i < len(args) and args[i].startswith("-") and i not in unknown:
        last = args[i]
        i += 2 if args[i] in values else 1
    if i >= len(args):
        return [(name, "", [], False)]
    out: list[Reading] = [(name, None if i in unknown else args[i], args[i + 1 :], any(j > i for j in unknown))]
    takes_value = last and last not in values and last not in _FLAGS and "=" not in last
    if takes_value and i + 1 < len(args):
        k = i + 1
        while k < len(args) and args[k].startswith("-") and k not in unknown:
            k += 2 if args[k] in values else 1
        if k < len(args):
            out.append((name, None if k in unknown else args[k], args[k + 1 :], any(j > k for j in unknown)))
    return out


def _uv_run_with(rest: list[str]) -> bool:
    """`uv run --with x`, `-w x`, before the program uv runs (its own options come after it)."""
    may_be_value = False  # the word after an option the guard doesn't know may be its value
    for word in rest:
        if word.startswith("--with") or (word.startswith("-w") and not word.startswith("--")):
            return True
        if word == "--":
            return False
        if word.startswith("-"):
            may_be_value = "=" not in word and word not in _FLAGS
        elif may_be_value:
            may_be_value = False
        else:
            return False
    return False


def _names(rest: list[str], dynamic: bool) -> bool:
    """Whether package names (or words known only at run time) follow the subcommand."""
    return dynamic or any(not word.startswith("-") for word in rest)


def _reason(cmd: Command) -> tuple[str, str] | None:
    if not cmd.argv:
        return None
    for name, sub, rest, dynamic in _splits(cmd):
        found = _read(cmd, name, sub, rest, dynamic or cmd.open_args)  # xargs: names arrive at run time
        if found:
            return found
    code = inline_code(cmd)
    if code is not None and _CODE_INSTALL.search(code):
        return f"the code `{program(cmd.argv[0])}` runs names a package manager and may install packages", FIX
    return None


def _read(cmd: Command, name: str, sub: str | None, rest: list[str], dynamic: bool) -> tuple[str, str] | None:
    shown = " ".join(cmd.argv[:3])
    if sub is None and name in PROGRAMS | {"pip"}:
        return f"`{program(cmd.argv[0])}` with a subcommand known only at run time", FIX
    if name in ("pip", "pip3"):
        if sub in ("install", "uninstall", "download", "wheel"):
            return f"`{shown}` changes packages outside the lock file", FIX
    elif name == "easy_install":
        return "`easy_install` installs a package outside the lock file", FIX
    elif name == "uv":
        if sub in ("add", "remove"):
            return f"`uv {sub}` changes the project's packages", FIX
        if sub == "pip" and rest[:1] and rest[0] in ("install", "uninstall", "sync"):
            return f"`uv pip {rest[0]}` changes packages outside the lock file", FIX
        if sub == "tool" and rest[:1] and rest[0] in ("install", "run", "upgrade"):
            return f"`uv tool {rest[0]}` fetches a package that isn't in the lock file", FIX_RUN
        if sub == "run" and _uv_run_with(rest):
            return "`uv run --with` adds a package for one run", FIX_RUN
        if sub in ("lock", "sync") and any(_UPGRADE.match(w) for w in rest):
            return f"`uv {sub} --upgrade` moves packages to new versions", FIX
    elif name in ("uvx", "npx", "pnpx", "bunx"):
        if rest or sub:
            return f"`{name}` fetches and runs a package that may not be in the lock file", FIX_RUN
    elif name == "pipx":
        if sub in ("install", "run", "inject", "upgrade", "reinstall"):
            return f"`pipx {sub}` fetches a package that isn't in the lock file", FIX_RUN
    elif name in ("poetry", "pdm"):
        if sub in ("add", "remove", "update", "up"):
            return f"`{name} {sub}` changes the project's packages", FIX
    elif name == "pnpm":
        if sub in ("add", "remove", "rm", "uninstall", "un", "update", "up", "upgrade", "dlx", "create"):
            return f"`pnpm {sub}` changes or fetches packages", FIX
        if sub in ("install", "i") and _names(rest, dynamic):
            return "`pnpm install <name>` adds a package", FIX
    elif name == "npm":
        if sub in _NPM_CHANGE or (sub == "init" and _names(rest, dynamic)):
            return f"`npm {sub}` changes or fetches packages", FIX
        if sub in _NPM_INSTALL and (_names(rest, dynamic) or any(w in ("-g", "--global") for w in rest)):
            return f"`npm {sub} <name>` adds a package", FIX
        if sub == "pkg" and rest[:1] and rest[0] in ("set", "delete", "fix"):
            return f"`npm pkg {rest[0]}` edits package.json by hand", FIX
        if sub == "audit" and "fix" in rest:
            return "`npm audit fix` moves packages to new versions", FIX
    elif name == "yarn":
        if sub in ("add", "remove", "up", "upgrade", "dlx", "create", "global"):
            return f"`yarn {sub}` changes or fetches packages", FIX
    elif name == "bun":
        if sub in ("add", "a", "remove", "rm", "update", "x", "create", "link"):
            return f"`bun {sub}` changes or fetches packages", FIX
        if sub in ("install", "i") and _names(rest, dynamic):
            return "`bun install <name>` adds a package", FIX
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.dep.enabled:
        return None
    if cfg.dep.files:
        for target in paths.write_targets(call):
            # also the files inside a folder the call restores from history, copies over or rewrites
            files = paths.touched(target, cfg.root)
            shown = next((f.rel for f in files if paths.hit_inside(target, f, cfg.dep.files)), None)
            if shown is not None:
                if target.guess:
                    what = "the command may change a dependency file (the guard can't read all of the command)"
                    return Decision("block", RULE, broken(RULE, shown, None, what, f"{FIX_FILE}; {paths.GUESS_FIX}"))
                what = "a dependency file is changed by hand"
                return Decision("block", RULE, broken(RULE, shown, None, what, FIX_FILE))
    text = call.input.get("command")
    if call.tool != "Bash" or not isinstance(text, str):
        return None
    try:
        commands = split_commands(text)
    except Unparseable as e:
        if may_run(text, e, PROGRAMS):
            what = f"the command can't be read with confidence ({e.reason}) and it may install packages"
            return Decision("block", RULE, broken(RULE, WHERE, None, what, f"{UNREADABLE_FIX}; {FIX}"))
        return None
    for cmd in commands:
        found = _reason(cmd)
        if found:
            what, fix = found
            if cmd.open_args:
                what += " (with more arguments at run time)"
            return Decision("block", RULE, broken(RULE, WHERE, None, what, fix))
    return None
