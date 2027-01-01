#!/usr/bin/env python3
"""The database name and ports for this worktree, from its folder name.

Prints KEY=value lines for the Makefile, which hands them to Docker Compose and the app as plain
variables (nothing is read from .env files). The same folder name always gives the same values. Where those are
taken on this computer, by another project's folder of the same name or by another program on the port,
tools/setup.py settles on others for this folder and keeps them in .rekha/logs/worktree.json, which git ignores.
Standard library only.

`--browser-tests` prints the browser tests' own database and web port instead: `make e2e` never uses the
database or the servers of `make dev`.

To change a port, set it in your shell: APP_DB_PORT=5600 make dev (or APP_WEB_PORT).

It also names the folders that go first on PATH (REKHA_TOOLS_PATH, for the Makefile and tools/verify.py): the
pinned pnpm `make setup` installs, once it has, and the right Node where a Claude Code cloud session keeps one
beside an older default.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sys
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import stack  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DB_PORTS = range(5500, 5900)
WEB_PORTS = range(8100, 8500)
SLUG_LIMIT = 40
# The browser tests' own database (in the same Postgres) and web port; the page is 1000 above each web port.
# The stack's `browser_database` command empties a database with this ending, and no other.
BROWSER_TESTS_ENDING = "_e2e"
BROWSER_TESTS_PORT_OFFSET = 2000
POSTGRES_NAME_LIMIT = 63  # bytes: Postgres cuts a longer name without an error


@dataclass(frozen=True)
class Env:
    db_name: str
    db_port: int
    web_port: int
    compose_project: str


def _slug(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")


def _free(ports: range, start: int, taken: set[int], variable: str) -> int:
    """`start`, or the next port after it (wrapping inside the range) that isn't taken."""
    for step in range(len(ports)):
        port = ports.start + (start - ports.start + step) % len(ports)
        if port not in taken:
            return port
    raise RuntimeError(
        f"Every port from {ports.start} to {ports.stop - 1} is taken. Fix: set {variable} to a free port."
    )


def derive(folder_name: str, taken_ports: set[int] | frozenset[int] = frozenset()) -> Env:
    """The values for a worktree folder. `taken_ports` are ports to avoid: the result moves to the next free one."""
    digest = hashlib.sha256(folder_name.encode("utf-8")).hexdigest()
    number = int(digest[:12], 16)
    name = _slug(folder_name)[:SLUG_LIMIT].strip("_") or "wt"
    db_name = f"app_{name}_{digest[:6]}"
    taken = set(taken_ports)
    db_port = _free(DB_PORTS, DB_PORTS.start + number % len(DB_PORTS), taken, "APP_DB_PORT")
    web_port = _free(WEB_PORTS, WEB_PORTS.start + number % len(WEB_PORTS), taken, "APP_WEB_PORT")
    return Env(db_name=db_name, db_port=db_port, web_port=web_port, compose_project=db_name.replace("_", "-"))


SETTLED = Path(".rekha") / "logs" / "worktree.json"


def _settled(root: Path) -> dict:
    """What tools/setup.py settled on for this folder, also after the folder is moved. A copy of the folder brings
    the file along too: it isn't the copy's."""
    try:
        said = json.loads((root / SETTLED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    path = said.get("path") if isinstance(said, dict) else None
    return said if isinstance(path, str) and (path == str(root) or not Path(path).exists()) else {}


def owns_database(root: Path) -> bool:
    """Setup started the database under this name for this folder: its data stays this folder's, also once Docker
    has forgotten who made it (`docker compose down`)."""
    return _settled(root).get("project") == of(root).compose_project


def of(root: Path) -> Env:
    """The values of the worktree at `root`: its folder name's, or what was settled on for it."""
    said = _settled(root)
    name, port = said.get("name"), said.get("db_port")
    env = derive(name if isinstance(name, str) else root.name)
    return replace(env, db_port=port) if isinstance(port, int) and port in DB_PORTS else env


def settle(root: Path, **values: str | int) -> Env:
    """Keep `name`, `db_port` or `project` for the worktree at `root`, from now on."""
    path, said = root / SETTLED, _settled(root)
    new = {**said, "path": str(root), **values}
    if new != said:
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_name(f"{path.name}.{os.getpid()}")  # another command may be reading it
        half.write_text(json.dumps(new) + "\n", encoding="utf-8")
        half.replace(path)
    return of(root)


def _override(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    if not raw.isdigit() or not 1024 <= int(raw) <= 65535:
        raise ValueError(f"{name} is {raw!r}, which isn't a port number. Fix: set it to a number from 1024 to 65535.")
    return int(raw)


def current(folder_name: str | None = None) -> dict[str, str]:
    """The variables for this worktree (or `folder_name`); APP_DB_PORT and APP_WEB_PORT win if set in the shell."""
    env = of(ROOT) if folder_name in (None, ROOT.name) else derive(folder_name)
    return {
        "APP_DB_NAME": os.environ.get("APP_DB_NAME") or env.db_name,
        "APP_DB_PORT": str(_override("APP_DB_PORT", env.db_port)),
        "APP_WEB_PORT": str(_override("APP_WEB_PORT", env.web_port)),
        "COMPOSE_PROJECT_NAME": os.environ.get("COMPOSE_PROJECT_NAME") or env.compose_project,
    }


def browser_tests(values: Mapping[str, str]) -> dict[str, str]:
    """`values` (from `current`) for the browser tests: their own database, which every run empties, and their own
    ports, so a `make dev` that is running is left alone. The Postgres is the same one. The settings are always the
    local ones, whatever the shell says: they read this database and no DATABASE_URL."""
    name = values["APP_DB_NAME"]
    if len((name + BROWSER_TESTS_ENDING).encode("utf-8")) > POSTGRES_NAME_LIMIT:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
        name = f"{name.encode('utf-8')[:48].decode('utf-8', errors='ignore')}_{digest}"
    port = int(values["APP_WEB_PORT"]) + BROWSER_TESTS_PORT_OFFSET
    highest = 65535 - BROWSER_TESTS_PORT_OFFSET - 1000
    if port - BROWSER_TESTS_PORT_OFFSET > highest:
        raise ValueError(
            f"APP_WEB_PORT is {values['APP_WEB_PORT']}, and the browser tests use the ports {BROWSER_TESTS_PORT_OFFSET}"
            f" and {BROWSER_TESTS_PORT_OFFSET + 1000} above it, which don't exist. Fix: set it to {highest} or lower."
        )
    return {
        **values,
        "APP_DB_NAME": name + BROWSER_TESTS_ENDING,
        "APP_WEB_PORT": str(port),
        # A shell may be set up for another environment; the browser tests migrate and write, so they never follow it.
        **stack.STACK["browser_env"],
    }


def tools_home() -> Path:
    """Rekha's tool folder outside the repo, shared by its worktrees (tools/checks/scanners.py uses it too).
    Always an absolute path: a folder of it goes on PATH, and a relative PATH entry is read from whatever
    folder a step runs in."""
    if os.environ.get("REKHA_TOOLS_DIR"):
        return Path(os.path.abspath(Path(os.environ["REKHA_TOOLS_DIR"]).expanduser()))
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(os.path.abspath(Path(cache) / "rekha" / "tools"))


# What a folder that goes on PATH through the Makefile can't have in its path: make reads the line this file
# prints as make syntax (a space splits it, `#` cuts it, `$(…)` would run), and `:` splits PATH itself.
_UNCARRIED = re.compile(r"[\s$#:]")


def usable_tools_home() -> bool:
    """Whether the tool folder's path can go on PATH through the Makefile (see `_UNCARRIED`)."""
    return _UNCARRIED.search(str(tools_home())) is None


def package_json(root: Path = ROOT) -> dict:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def pinned_pnpm(root: Path = ROOT) -> str | None:
    """The pnpm version package.json pins (`"packageManager": "pnpm@12.27.0"`), or None."""
    pin = package_json(root).get("packageManager")
    if isinstance(pin, str) and pin.startswith("pnpm@"):
        version = pin.removeprefix("pnpm@").split("+", 1)[0]
        return version if re.fullmatch(r"\d+\.\d+\.\d+", version) else None
    return None


def pnpm_home(version: str) -> Path:
    """Where `make setup` installs pnpm `version` for this machine: one folder per version and platform."""
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine, machine)
    return tools_home() / f"pnpm-{version}-{sys.platform}-{arch}"


def node_needed(root: Path = ROOT) -> int | None:
    """The lowest Node major package.json's `engines` allows (`">=24"` -> 24), or None."""
    engines = package_json(root).get("engines")
    wanted = engines.get("node") if isinstance(engines, dict) else None
    match = re.search(r"\d+", wanted) if isinstance(wanted, str) else None
    return int(match.group()) if match else None


def in_cloud() -> bool:
    """A Claude Code cloud session (docs: "Configure cloud environments"): a fresh Linux machine for one session."""
    return os.environ.get("CLAUDE_CODE_REMOTE") == "true"


NODES = "/opt/node{}/bin"  # where a cloud session keeps the Node versions that aren't its default


def tools_path(root: Path = ROOT) -> str:
    """The folders that go first on PATH: the pinned pnpm's once setup has installed it, and the right Node's in a
    cloud session. Empty when there is neither."""
    found = []
    version = pinned_pnpm(root)
    # the same answer for make and for tools/verify.py: never on PATH for one only
    if version is not None and usable_tools_home() and (pnpm_home(version) / "bin" / "pnpm").exists():
        found.append(str(pnpm_home(version) / "bin"))
    node = NODES.format(node_needed(root))
    if in_cloud() and os.path.exists(f"{node}/node"):
        found.append(node)
    return os.pathsep.join(found)


def with_tools(env: dict[str, str], root: Path = ROOT) -> dict[str, str]:
    """`env` with those folders first on PATH."""
    extra = [p for p in tools_path(root).split(os.pathsep) if p]
    if not extra:
        return env
    rest = [p for p in env.get("PATH", "").split(os.pathsep) if p and p not in extra]
    return {**env, "PATH": os.pathsep.join([*extra, *rest])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print this worktree's database name and ports as KEY=value lines.")
    parser.add_argument("--folder", help="use this folder name instead of the repo's own")
    parser.add_argument("--browser-tests", action="store_true", help="the browser tests' own database and web port")
    args = parser.parse_args(argv)
    try:
        values = current(args.folder)
        if args.browser_tests:
            values = browser_tests(values)
    except (ValueError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    for key, value in values.items():
        print(f"{key}={value}")
    print(f"REKHA_TOOLS_PATH={tools_path()}")  # empty for a path make can't carry (`usable_tools_home`)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
