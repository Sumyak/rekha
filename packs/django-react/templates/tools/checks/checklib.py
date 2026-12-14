"""What every check runner shares: the repo's files, globs, the data files and the rule list.

Each capability `x-y` keeps its instances in tools/checks/x_y.toml (written by Rekha from
.rekha/profile.json; changed with the add-check skill) and its runner in tools/checks/x_y.py.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import importlib
import json
import re
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CHECKS = "tools/checks"
RULES_JSON = f"{CHECKS}/rules.json"
PLANTED_DIR = "backend/tests/rules/planted"
# Folders skipped wherever they are: installed packages and caches.
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".pyright",
}
# Folders skipped only at these places, where they are output or Rekha's own. Elsewhere a folder
# with such a name is code like any other (a feature named `build`), and is checked.
SKIP_PATHS = {
    ".rekha",
    "venv",
    "build",
    "dist",
    "frontend/build",
    "frontend/dist",
    "frontend/playwright-report",
    "frontend/test-results",
}
# Files no rule check reads: generated, or the planted tests themselves (they name the rules they prove).
NOT_CHECKED = (
    "**/migrations/**",
    "frontend/src/shared/api/**",
    "frontend/src/app/routeTree.gen.ts",
    "**/*.gen.*",
    f"{PLANTED_DIR}/**",
)
# Inactive rules: a pending rule waits for code that doesn't exist yet, a prose-only rule has no check.
INACTIVE = ("pending", "prose-only")


class DataError(Exception):
    """A check's data is missing or malformed. The message says what and how to fix it."""


# --- files and globs ------------------------------------------------------------------------------


def all_files(root: Path = ROOT) -> list[str]:
    """Every file in the repo as a `/` path relative to `root`, sorted; installed and temporary folders skipped."""
    found: list[str] = []
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in SKIP_DIRS and entry.relative_to(root).as_posix() not in SKIP_PATHS:
                    stack.append(entry)
            elif entry.is_file():
                found.append(entry.relative_to(root).as_posix())
    return sorted(found)


_GLOBS: dict[str, re.Pattern[str]] = {}


def glob_regex(pattern: str) -> re.Pattern[str]:
    """`**` crosses folders, `*` and `?` stay inside one; `**/` may match nothing. Everything else is literal."""
    if pattern not in _GLOBS:
        out, i = "", 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                out += "(?:.*/)?"
                i += 3
            elif pattern.startswith("**", i):
                out += ".*"
                i += 2
            elif pattern[i] == "*":
                out += "[^/]*"
                i += 1
            elif pattern[i] == "?":
                out += "[^/]"
                i += 1
            else:
                out += re.escape(pattern[i])
                i += 1
        _GLOBS[pattern] = re.compile(out + r"\Z")
    return _GLOBS[pattern]


def matches(path: str, patterns: list[str] | tuple[str, ...]) -> bool:
    return any(glob_regex(p).match(path) for p in patterns)


def checked(files: list[str]) -> list[str]:
    """`files` without the ones no rule check reads (generated files and the planted tests)."""
    return [f for f in files if not matches(f, NOT_CHECKED)]


def static_prefix(pattern: str) -> str:
    """The folder a glob starts from: `backend/modules/orders/**/logic.py` -> `backend/modules/orders`."""
    fixed: list[str] = []
    for part in pattern.split("/"):
        if any(c in part for c in "*?"):
            return "/".join(fixed)
        fixed.append(part)
    return "/".join(fixed[:-1])  # no wildcard: the folder holding the named file


def live(pattern: str, files: list[str]) -> bool:
    """Whether a rule's glob still names something. A glob without wildcards must name a file that
    exists; a glob with them must start from a folder that exists and holds a file. So a renamed
    folder fails, while a critical module with no `logic.py` yet doesn't."""
    if not any(c in pattern for c in "*?"):
        return pattern in files
    prefix = static_prefix(pattern)
    if not prefix:
        return bool(files)
    return any(f.startswith(prefix + "/") for f in files)


def rel_paths(files: list[str] | None, root: Path = ROOT) -> list[str] | None:
    """Paths given on a command line, as repo-relative `/` paths (None stays None: every file).
    A path that isn't a file here (deleted since, or outside the repo) is left out: there is
    nothing in it to check."""
    if files is None:
        return None
    out = []
    for f in files:
        p = Path(f)
        if p.is_absolute():
            try:
                p = p.resolve().relative_to(root.resolve())
            except ValueError:
                continue
        rel = p.as_posix().removeprefix("./")
        if (root / rel).is_file():
            out.append(rel)
    return out


# --- Python source: imports written as text ---------------------------------------------------------
# The linters follow `import` statements. These read what they can't: a module named in a string.

# Functions that import the module (or the object) their first argument names.
IMPORTERS = ("import_module", "__import__", "import_string")


def parse(text: str) -> ast.Module | None:
    """The file's syntax tree, or None if it doesn't parse (ruff reports that)."""
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


def named_calls(tree: ast.Module, names: tuple[str, ...]) -> list[tuple[int, str, list[str]]]:
    """(line, the function's name, its leading text arguments) for each call of one of `names` whose
    first argument is written out as text: `importlib.import_module("modules.orders.models")`."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
        if name not in names:
            continue
        args: list[str] = []
        for arg in node.args:
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                break
            args.append(arg.value)
        if args:
            found.append((node.lineno, name, args))
    return sorted(found)


def imported(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, dotted name) for everything an absolute import statement may bring in:
    `from google import genai` gives `google` and `google.genai`."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
            found += [(node.lineno, f"{node.module}.{alias.name}") for alias in node.names if alias.name != "*"]
    return sorted(set(found))


def is_or_under(name: str, package: str) -> bool:
    """Whether dotted `name` is `package` or something inside it."""
    return name == package or name.startswith(package + ".")


# --- data files, runners and the rule list -----------------------------------------------------------


def module_name(capability: str) -> str:
    """The runner's module name in tools/checks: `banned-api` -> `banned_api`."""
    return capability.replace("-", "_")


def data_path(capability: str) -> str:
    """`banned-api` -> `tools/checks/banned_api.toml` (`-` is written as `_`)."""
    return f"{CHECKS}/{module_name(capability)}.toml"


def has_runner(capability: str, root: Path = ROOT) -> bool:
    return (root / CHECKS / f"{module_name(capability)}.py").is_file()


def runner(capability: str) -> ModuleType:
    """The capability's runner, tools/checks/<capability>.py, which has `check`, `targets` and `planted`."""
    folder = Path(__file__).resolve().parent
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    if not (folder / f"{module_name(capability)}.py").is_file():
        raise DataError(
            f"There's no check for `{capability}` in {CHECKS} ({module_name(capability)}.py is missing). "
            "Fix: use a capability this repo checks, or restore the runner from git."
        )
    return importlib.import_module(module_name(capability))


def strings(value: Any, where: str) -> list[str]:
    """A data value that may be one text or a list of text, as a list."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise DataError(f"{where}: expected text or a list of text, found {value!r}. Fix: correct it.")


def load_instances(capability: str, root: Path = ROOT) -> list[dict[str, Any]]:
    """The `[[instance]]` tables of a capability's data file ([] if the file isn't there).
    Every instance names its `rule` and has a `message` (what was found) and a `fix`."""
    rel = data_path(capability)
    path = root / rel
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise DataError(f"{rel} isn't valid TOML ({e}). Fix: correct it, or restore it from git.") from None
    instances = data.get("instance", [])
    if not isinstance(instances, list) or not all(isinstance(i, dict) for i in instances):
        raise DataError(f"{rel}: `instance` must be a list of [[instance]] tables. Fix: write each as [[instance]].")
    for n, inst in enumerate(instances, 1):
        for key in ("rule", "message", "fix"):
            if not isinstance(inst.get(key), str) or not inst[key].strip():
                raise DataError(f'{rel}: instance {n} has no `{key}`. Fix: add {key} = "…" to it.')
    return instances


def load_rules(root: Path = ROOT) -> list[dict[str, Any]]:
    """The resolved rule list (tools/checks/rules.json): `[{"id", "slug", "state", "capabilities"}]`."""
    path = root / RULES_JSON
    if not path.is_file():
        raise DataError(f"{RULES_JSON} is missing. Fix: restore it from git (Rekha's render writes it).")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise DataError(f"{RULES_JSON} isn't valid JSON ({e}). Fix: correct it, or restore it from git.") from None
    shape = '{"id": …, "slug": …, "state": …, "capabilities": […]}'
    if not isinstance(data, list):
        raise DataError(f"{RULES_JSON} must be a list of entries shaped {shape}. Fix: correct it.")
    for n, rule in enumerate(data, 1):
        ok = (
            isinstance(rule, dict)
            and isinstance(rule.get("id"), str)
            and isinstance(rule.get("slug"), str)
            and rule.get("state") in ("active", *INACTIVE)
            and isinstance(rule.get("capabilities"), list)
            and all(isinstance(c, str) for c in rule["capabilities"])
        )
        if not ok:
            raise DataError(
                f"{RULES_JSON}: entry {n} isn't shaped {shape}, with state active, pending or prose-only. "
                "Fix: correct it."
            )
    return data


def inactive_rules(root: Path = ROOT) -> set[str]:
    """Rules whose checks don't run: pending (waiting for code) or prose only."""
    return {r["id"] for r in load_rules(root) if r["state"] in INACTIVE}
