"""What the scaffolds share on this stack: the names that are taken, the files a module starts with and where it is
registered. What doesn't depend on the stack is scaffold_base.py's, and comes from here too.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
import shutil
import subprocess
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
APP_FILE = BACKEND / "config" / "app.ts"
ROUTES_BEGIN, ROUTES_END = "// routes:begin", "// routes:end"
# The pack's own modules, the backend's other folders, and the files a module has.
# The same lists as Rekha's pack.toml (`reserved_modules`, `reserved_features`), which the interview checks.
RESERVED_MODULES = {
    "core", "accounts", "ai", "config", "tests", "modules", "migrations", "module", "feature", "node_modules",
}  # fmt: skip
RESERVED_FEATURES = {
    "tests", "api", "tables", "adapters", "tasks", "handlers", "index", "sign_in",
    "route", "lazy", "loader", "component",
}  # fmt: skip
# Words JavaScript keeps for itself, which can't name the constant a module or a feature is imported as.
KEYWORDS = {
    "await", "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else", "enum",  # noqa: E501
    "export", "extends", "false", "finally", "for", "function", "if", "implements", "import", "in", "instanceof",
    "interface", "let", "new", "null", "package", "private", "protected", "public", "return", "static", "super", "switch",  # noqa: E501
    "this", "throw", "true", "try", "typeof", "var", "void", "while", "with", "yield", "arguments", "eval", "undefined",
}  # fmt: skip
# What new_module.py asks: (shape, file) of each file a module starts with, and the list it is added to, in words.
MODULE_FILES = [
    ("api.ts", "api.ts"),
    ("tables.ts", "tables.ts"),
    ("adapters.ts", "adapters.ts"),
    ("AGENTS.md", "AGENTS.md"),
    ("CLAUDE.md", "CLAUDE.md"),
]
MODULE_JOBS_FILE = ("tasks.ts", "tasks.ts")
REGISTERED_IN = "the backend (config/modules.ts finds it by its folder)"


def check_name(name: str, what: str, *, reserved: set[str]) -> str:
    base.check_name(name, what, reserved=reserved)
    if name in KEYWORDS:
        raise ScaffoldError(
            f"{name!r} is a JavaScript keyword, so it can't be a {what} name. Fix: choose another name."
        )
    return name


def const(name: str) -> str:
    """`place_order` as a constant or a function is called: `placeOrder`."""
    whole = camel(name)
    return whole[:1].lower() + whole[1:]


def has_jobs(root: Path) -> bool:
    return (root / MODULES / "core" / "jobs.ts").exists()


def check_register(root: Path) -> None:
    """Nothing to check: a module is found by where it is."""


def register(root: Path, name: str, below: str) -> None:
    """Nothing to write: a module is found by where it is."""


def add_to(source: str, text: str, names: list[str]) -> str:
    """`source` with `text` at its end and `names` imported from core's api.ts; the `export {};` of an empty file
    goes."""
    source = re.sub(r"(?m)^export \{\};\n?", "", source).rstrip("\n")
    found = re.search(r'import \{([^}]*)\} from "#modules/core/api\.ts";', source)
    have = [each.strip() for each in found[1].split(",") if each.strip()] if found else []
    wanted = sorted({*have, *names}, key=lambda each: each.removeprefix("type ").lower())
    line = f'import {{ {", ".join(wanted)} }} from "#modules/core/api.ts";'
    if found:
        source = source[: found.start()] + line + source[found.end() :]
    else:
        comment = re.match(r"/\*\*.*?\*/\n?", source, re.DOTALL)
        at = comment.end() if comment else 0
        rest = source[at:].lstrip("\n")
        joined = "\n" if rest.startswith("import ") else "\n\n"
        source = source[:at].rstrip("\n") + ("\n" if at else "") + line + (joined + rest if rest else "")
    return f"{source}\n{text}"


def tidy(root: Path, paths: list[Path]) -> None:
    """The files as the formatter writes them, where it is installed (`make setup`)."""
    backend = root / BACKEND
    ours = [str(path.resolve().relative_to(backend.resolve())) for path in paths if path.suffix == ".ts"]
    tool = root / "node_modules" / ".bin" / "prettier"
    if ours and tool.exists() and shutil.which("node"):
        subprocess.run([str(tool), "--log-level", "warn", "--write", *ours], cwd=backend, check=False)
