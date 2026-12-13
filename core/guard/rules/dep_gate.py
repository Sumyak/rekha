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
from guard.shell import Command, Unparseable, may_run, program, split_commands

RULE = "R-DEPS"
FIX = "add or remove packages with make add-dep (it checks the name is real, old enough and widely used)"
FIX_RUN = "run tools the repo already has (uv run <tool>, pnpm exec <tool>); a new one goes in with make add-dep"
FIX_FILE = "don't edit dependency files by hand: use make add-dep, which updates them and the lock files"
PROGRAMS = frozenset(
    {"uv", "uvx", "pip", "pip3", "pipx", "poetry", "pdm", "pnpm", "pnpx", "npm", "npx", "yarn", "bun", "bunx"}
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
_NPM_INSTALL = {"install", "i", "in", "ins", "inst", "insta", "instal", "isnt", "isnta", "isntal", "isntall", "add"}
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


def _split(cmd: Command) -> tuple[str, str | None, list[str], bool]:
    """The program, its subcommand (None when known only at run time), the words after it, and
    whether any of those is known only at run time."""
    name = program(cmd.argv[0])
    args = cmd.argv[1:]
    unknown = {i - 1 for i in cmd.unknown if i >= 1}
    if re.match(r"^python[0-9.]*$", name) and len(args) >= 2 and args[0] == "-m" and args[1] in ("pip", "pip3"):
        name, args, unknown = "pip", args[2:], {i - 2 for i in unknown if i >= 2}
    values = _LEAD_VALUES.get("pip" if name == "pip3" else name, set())
    i = 0
    while i < len(args) and args[i].startswith("-") and i not in unknown:
        i += 2 if args[i] in values else 1
    if i >= len(args):
        return name, "", [], False
    sub = None if i in unknown else args[i]
    rest = args[i + 1 :]
    return name, sub, rest, any(j > i for j in unknown)


def _names(rest: list[str], dynamic: bool) -> bool:
    """Whether package names (or words known only at run time) follow the subcommand."""
    return dynamic or any(not word.startswith("-") for word in rest)


def _reason(cmd: Command) -> tuple[str, str] | None:
    if not cmd.argv:
        return None
    name, sub, rest, dynamic = _split(cmd)
    shown = " ".join(cmd.argv[:3])
    if sub is None and name in PROGRAMS | {"pip"}:
        return f"`{program(cmd.argv[0])}` with a subcommand known only at run time", FIX
    if name in ("pip", "pip3"):
        if sub in ("install", "uninstall", "download", "wheel"):
            return f"`{shown}` changes packages outside the lock file", FIX
    elif name == "uv":
        if sub in ("add", "remove"):
            return f"`uv {sub}` changes the project's packages", FIX
        if sub == "pip" and rest[:1] and rest[0] in ("install", "uninstall", "sync"):
            return f"`uv pip {rest[0]}` changes packages outside the lock file", FIX
        if sub == "tool" and rest[:1] and rest[0] in ("install", "run", "upgrade"):
            return f"`uv tool {rest[0]}` fetches a package that isn't in the lock file", FIX_RUN
        if sub == "run" and any(w.startswith("--with") for w in rest):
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
            top, shown = paths.where(target.path, cfg.root)
            if paths.matches(target.path, cfg.dep.files, top, ignore_case=paths.ignores_case(top)):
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
