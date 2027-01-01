"""What the scaffolds share on this stack: the names that are taken, the files a module starts with and where it is
registered. What doesn't depend on the stack is scaffold_base.py's, and comes from here too.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import keyword
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import scaffold_base as base  # noqa: E402
from scaffold_base import (  # noqa: E402
    LAYERS_FILE,
    MODULES,
    NAME_MAX,
    NAME_RE,
    ROOT,
    SHAPES,
    ScaffoldError,
    camel,
    check_block,
    check_free,
    check_layers_line,
    edit_block,
    fail,
    fill,
    is_below,
    layer_of,
    layers_line,
    module_names,
    read_layers,
    say_pending_rules,
    shape_text,
    text_bytes,
    title,
    write_layers,
    write_new,
)

__all__ = [
    "ScaffoldError",
    "say_pending_rules",
    "title",
    "camel",
    "shape_text",
    "fill",
    "text_bytes",
    "check_free",
    "write_new",
    "read_layers",
    "layers_line",
    "check_layers_line",
    "write_layers",
    "module_names",
    "layer_of",
    "is_below",
    "check_block",
    "edit_block",
    "fail",
    "LAYERS_FILE",
    "MODULES",
    "NAME_MAX",
    "NAME_RE",
    "ROOT",
    "SHAPES",
]

BACKEND = Path("backend")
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
# What new_module.py asks: (shape, file) of each file a module starts with, and the list it is added to, in words.
MODULE_FILES = [
    ("__init__.py", "__init__.py"),
    ("api.py", "api.py"),
    ("models.py", "models.py"),
    ("adapters.py", "adapters.py"),
    ("AGENTS.md", "AGENTS.md"),
    ("CLAUDE.md", "CLAUDE.md"),
    ("migrations__init__.py", "migrations/__init__.py"),
    ("tests__init__.py", "tests/__init__.py"),
]
MODULE_JOBS_FILE = ("tasks.py", "tasks.py")
REGISTERED_IN = "INSTALLED_APPS"


def check_name(name: str, what: str, *, reserved: set[str]) -> str:
    base.check_name(name, what, reserved=reserved)
    if keyword.iskeyword(name):
        raise ScaffoldError(
            f"{name!r} is a Python keyword, so it can't be a {what} name. Fix: choose another name, "
            f"like `{name}_page`; the words people read can still be changed."
            if what == "screen"
            else f"{name!r} is a Python keyword, so it can't be a {what} name. Fix: choose another name."
        )
    return name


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


def check_register(root: Path) -> None:
    """Refuse, before anything is written, if a new module couldn't be registered."""
    check_block(root, SETTINGS_FILE, APPS_BEGIN, APPS_END)


def register(root: Path, name: str, below: str) -> None:
    """The module in INSTALLED_APPS, before the one that sits under it in the layer map."""

    def add(lines: list[str]) -> list[str]:
        entry = f'    "modules.{name}",'
        before = f'    "modules.{below}",'
        at = lines.index(before) if before in lines else len(lines)
        return [*lines[:at], entry, *lines[at:]]

    edit_block(root, SETTINGS_FILE, APPS_BEGIN, APPS_END, add)
