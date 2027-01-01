"""What the scaffolds share: names, shapes, files and the two lists they edit (layers.toml and INSTALLED_APPS).

Written by Rekha; standard library only. The shapes (tools/scaffold/shapes/) are the one source of
the module and feature shapes: the scaffolds copy them, and so did the first render.
"""

from __future__ import annotations

import ast
import importlib
import json
import keyword
import re
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHAPES = Path(__file__).resolve().parent / "shapes"
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")  # the same names as Rekha's interview takes
NAME_MAX = 40  # as Rekha's interview (profile.CODE_NAME_MAX): the files are laid out to pass the formatters up to here
BACKEND = Path("backend")
MODULES = BACKEND / "modules"
LAYERS_FILE = Path("architecture") / "layers.toml"
SETTINGS_FILE = BACKEND / "config" / "settings" / "base.py"
API_FILE = BACKEND / "config" / "api.py"
APPS_BEGIN, APPS_END = "# modules:begin", "# modules:end"
ROUTERS_BEGIN, ROUTERS_END = "# routers:begin", "# routers:end"
# Names that would clash with a Django app label, a package of the backend, or a module's own files.
# The same lists as Rekha's pack.toml (`reserved_modules`, `reserved_features`), which the interview checks.
RESERVED_MODULES = {
    "core", "accounts", "ai", "config", "tests", "modules", "conftest", "manage",
    "admin", "auth", "contenttypes", "sessions", "messages", "staticfiles", "sites", "humanize",
    "allauth", "account", "socialaccount", "headless", "mfa", "usersessions",
    "ninja", "procrastinate", "django",
}  # fmt: skip
RESERVED_FEATURES = {
    "tests", "migrations", "api", "models", "adapters", "tasks", "admin", "apps", "views", "urls", "index", "sign_in",
    "route", "lazy", "loader", "component",
}  # fmt: skip


class ScaffoldError(Exception):
    """Something to tell the person in plain words, with its fix. The scripts print it and exit 2."""


def say_pending_rules(root: Path, module: str, way: str, written: str) -> None:
    """After a new way in (a route, a job): the module's rules that wait to be switched on, which `make verify` would
    otherwise ask about at the end. `written`: how docs/rules.md names it."""
    checks = str(root / "tools" / "checks")
    if checks not in sys.path:
        sys.path.append(checks)
    try:
        checklib, registry, rule_test = (importlib.import_module(n) for n in ("checklib", "registry", "rule_test"))
    except ImportError:
        return
    try:
        rules = rule_test.pending_rules(root, module)
    except (OSError, checklib.DataError, registry.RegistryError):
        return  # `make verify` says what is wrong with the rule files
    for rule in rules:
        print(
            f"{rule} (docs/rules.md) isn't switched on yet. If it applies to {way}, write its test and run "
            f"`make rule-activate RULE={rule} TARGET={module}`; if not, add {written} to the `checked:` list "
            "on its `- Entry points:` line. `make verify` asks for one of the two."
        )


def check_name(name: str, what: str, *, reserved: set[str]) -> str:
    if not NAME_RE.fullmatch(name):
        raise ScaffoldError(
            f"{name!r} isn't a valid {what} name: use lower-case letters and digits, starting with a letter, "
            f"with one _ between words. Fix: choose a name like `order_items`."
        )
    if len(name) > NAME_MAX:
        raise ScaffoldError(
            f"{name!r} is {len(name)} characters; the most for a {what} name is {NAME_MAX}. Fix: choose a shorter name."
        )
    if keyword.iskeyword(name):
        raise ScaffoldError(
            f"{name!r} is a Python keyword, so it can't be a {what} name. Fix: choose another name, "
            f"like `{name}_page`; the words people read can still be changed."
            if what == "screen"
            else f"{name!r} is a Python keyword, so it can't be a {what} name. Fix: choose another name."
        )
    if name in reserved:
        raise ScaffoldError(
            f"{name!r} is already used by the framework or by Rekha's own modules. Fix: choose another name."
        )
    return name


def title(name: str) -> str:
    return name.replace("_", " ").capitalize()


def camel(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def shape_text(kind: str, rel: str) -> str:
    return (SHAPES / kind / f"{rel}.tmpl").read_text(encoding="utf-8")


def fill(text: str, tokens: dict[str, str]) -> str:
    for key, value in tokens.items():
        text = text.replace(f"@{key}@", value)
    return text


def text_bytes(text: str) -> bytes:
    """LF line ends and exactly one trailing newline (an empty text stays empty), as the render writes files."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return (text.rstrip("\n") + "\n").encode("utf-8") if text.strip() else b""


def check_free(root: Path, rels: list[Path]) -> None:
    """Refuse, before anything is written, if one of these files is already there."""
    for rel in rels:
        if (root / rel).exists():
            raise ScaffoldError(
                f"{rel.as_posix()} already exists. Fix: choose another name, or edit that file by hand."
            )


def write_new(root: Path, rel: Path, text: str) -> Path:
    check_free(root, [rel])
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text_bytes(text))
    return path


def add_import(source: str, line: str) -> str:
    """`source` with `line` (an import) added right after the module docstring, unless it is there already."""
    if line in source:
        return source
    tree = ast.parse(source)
    first = tree.body[0] if tree.body else None
    docstring = (
        isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
    )
    after = (first.end_lineno or 0) if docstring and first is not None else 0
    lines = source.split("\n")
    return "\n".join([*lines[:after], "", line, *lines[after:]])


def has_jobs(root: Path) -> bool:
    return (root / MODULES / "core" / "jobs.py").exists()


# --- layers.toml ---------------------------------------------------------------------------------

_LAYERS_LINE = re.compile(r"^layers = .*$", re.M)


def read_layers(root: Path) -> list[list[str]]:
    path = root / LAYERS_FILE
    if not path.is_file():
        raise ScaffoldError(f"{LAYERS_FILE.as_posix()} is missing. Fix: restore it (it is the layer map).")
    return tomllib.loads(path.read_text(encoding="utf-8"))["layers"]


def layers_line(layers: list[list[str]]) -> str:
    return "layers = " + json.dumps(layers, ensure_ascii=False)


def check_layers_line(root: Path) -> str:
    text = (root / LAYERS_FILE).read_text(encoding="utf-8")
    if not _LAYERS_LINE.search(text):
        raise ScaffoldError(f"{LAYERS_FILE.as_posix()} has no `layers = [...]` line. Fix: restore it.")
    return text


def write_layers(root: Path, layers: list[list[str]]) -> None:
    text = check_layers_line(root)
    (root / LAYERS_FILE).write_text(_LAYERS_LINE.sub(lambda _: layers_line(layers), text, count=1), encoding="utf-8")


def module_names(root: Path) -> list[str]:
    return [name for layer in read_layers(root) for name in layer]


def layer_of(root: Path, module: str) -> int:
    """The module's row in the layer map, counted from the top (0); refuses a module the map doesn't name."""
    for index, layer in enumerate(read_layers(root)):
        if module in layer:
            return index
    raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")


def is_below(root: Path, lower: str, upper: str) -> bool:
    """Whether `lower` sits in a row under `upper`'s, so `upper` may call it. Peers (one row) are independent."""
    return layer_of(root, lower) > layer_of(root, upper)


# --- a marked block in a file (INSTALLED_APPS, the API's routers) ---------------------------------


def check_block(root: Path, rel: Path, begin: str, end: str) -> tuple[list[str], int, int]:
    """The file's lines and where the marked block starts and ends; refuses if the markers are gone."""
    path = root / rel
    if not path.is_file():
        raise ScaffoldError(f"{rel.as_posix()} is missing. Fix: restore it.")
    lines = path.read_text(encoding="utf-8").split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip().startswith(begin)), None)
    last = next((i for i, line in enumerate(lines) if line.strip().startswith(end)), None)
    if first is None or last is None or last < first:
        raise ScaffoldError(
            f"{rel.as_posix()} has no `{begin}` and `{end}` marker comments. Fix: put them back around the list."
        )
    return lines, first, last


def edit_block(root: Path, rel: Path, begin: str, end: str, edit: Callable[[list[str]], list[str]]) -> None:
    """Replace the lines between two marker comments with `edit(lines)`."""
    lines, first, last = check_block(root, rel, begin, end)
    lines[first + 1 : last] = edit(lines[first + 1 : last])
    (root / rel).write_text("\n".join(lines), encoding="utf-8")


def fail(error: ScaffoldError) -> int:
    print(f"{Path(sys.argv[0]).name}: {error}", file=sys.stderr)
    return 2
