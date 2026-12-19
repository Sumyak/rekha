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
from dataclasses import dataclass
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
# The instance key that names what a rule waits for (tools/rules.py's TARGETS, plan 08 T0). An active rule's
# instance whose target is still in its `waiting` list doesn't run yet.
TARGETS = {"rule-test": "module", "immutable-record": "table", "scoped-data": "models"}
# A decision id: four digits or more (the guard's grammar, tools/guard/decisions.py; plan 08 T0).
DECISION_ID = re.compile(r"[0-9]{4,}")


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


# --- Python source: logging calls ---------------------------------------------------------------------------
# What writes a log line, however it is spelled: `logger.error(...)`, `logging.error(...)`,
# `self.log.warning(...)`, `logging.getLogger(__name__).error(...)`, `from logging import error`,
# `logger.log(logging.ERROR, ...)`.

LOG_METHODS = {"debug": 10, "info": 20, "warning": 30, "warn": 30, "error": 40, "exception": 40, "critical": 50}
LOG_METHODS["fatal"] = 50
LEVEL_NAMES = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "WARN": 30, "ERROR": 40, "CRITICAL": 50, "FATAL": 50}
# A name that reads as a logger: log, logger, _log, LOGGER, audit_log, request_logger, log_sink.
LOGGERISH = re.compile(r"_*(?:log|logger|\w*_log|\w*logger|log_\w+)", re.IGNORECASE)
MAKERS = ("getLogger", "get_logger", "getChild")


@dataclass(frozen=True)
class LogCall:
    """A call that writes a log line. `method` is the level's name, or `log` for logger.log(level, ...);
    `level` is the number, None when a variable gives it. `in_except`: inside an `except` block."""

    node: ast.Call
    method: str
    level: int | None
    in_except: bool


def _final_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


class _LogFinder:
    def __init__(self, tree: ast.Module):
        self.modules: set[str] = set()  # names bound to the logging module
        self.functions: dict[str, str] = {}  # `from logging import error as report` -> {"report": "error"}
        self.levels: dict[str, int] = {}  # `from logging import ERROR`
        self.loggers: set[str] = set()  # names and attributes assigned a logger
        self.found: list[LogCall] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "logging":
                        self.modules.add(alias.asname or "logging")
            elif isinstance(node, ast.ImportFrom) and node.module == "logging" and node.level == 0:
                for alias in node.names:
                    local = alias.asname or alias.name
                    if alias.name in LOG_METHODS or alias.name == "log":
                        self.functions[local] = alias.name
                    elif alias.name in LEVEL_NAMES:
                        self.levels[local] = LEVEL_NAMES[alias.name]
                    elif alias.name in MAKERS:
                        self.functions[local] = alias.name
            elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None and self._makes(node.value):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if (name := _final_name(target)) is not None:
                        self.loggers.add(name)
        # A logger's method kept under another name: `report = logger.error`.
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute):
                method = node.value.attr
                if (method in LOG_METHODS or method == "log") and self.is_logger(node.value.value):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            self.functions[target.id] = method

    def _makes(self, node: ast.expr) -> bool:
        """`logging.getLogger(...)`, `getLogger(...)`, `structlog.get_logger()`, `logger.getChild(...)`."""
        if not isinstance(node, ast.Call):
            return False
        name = _final_name(node.func)
        return name in MAKERS or self.functions.get(name or "") in MAKERS

    def is_logger(self, node: ast.expr) -> bool:
        if isinstance(node, ast.Name) and node.id in self.modules:
            return True
        if self._makes(node):
            return True
        name = _final_name(node)
        return name is not None and (name in self.loggers or bool(LOGGERISH.fullmatch(name)))

    def level(self, method: str, call: ast.Call) -> int | None:
        if method != "log":
            return LOG_METHODS[method]
        first = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "level"), None)
        if isinstance(first, ast.Constant) and isinstance(first.value, int) and not isinstance(first.value, bool):
            return first.value
        if isinstance(first, ast.Attribute) and first.attr in LEVEL_NAMES:
            return LEVEL_NAMES[first.attr]
        if isinstance(first, ast.Name):
            return self.levels.get(first.id, LEVEL_NAMES.get(first.id))
        return None

    def visit(self, node: ast.AST, in_except: bool) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            in_except = False  # a function defined here runs later, outside the except block
        if isinstance(node, ast.Call):
            method: str | None = None
            func = node.func
            if isinstance(func, ast.Attribute) and (func.attr in LOG_METHODS or func.attr == "log"):
                if self.is_logger(func.value):
                    method = func.attr
            elif isinstance(func, ast.Name) and func.id in self.functions and self.functions[func.id] not in MAKERS:
                method = self.functions[func.id]
            if method is not None:
                self.found.append(LogCall(node, method, self.level(method, node), in_except))
        if isinstance(node, ast.ExceptHandler):
            for child in ast.iter_child_nodes(node):
                self.visit(child, child in node.body or in_except)
            return
        for child in ast.iter_child_nodes(node):
            self.visit(child, in_except)


LogFinder = _LogFinder  # for a check that asks `is_logger(node)` of calls log_calls() doesn't list


def log_calls(tree: ast.Module) -> list[LogCall]:
    """Every call in the file that writes a log line, in source order."""
    finder = _LogFinder(tree)
    finder.visit(tree, False)
    return sorted(finder.found, key=lambda c: (c.node.lineno, c.node.col_offset))


def carries_traceback(call: ast.Call) -> bool:
    """`exc_info=` set to anything but False, None, 0 or "" (True, the exception, sys.exc_info()), or
    `**options` that may set it."""
    for keyword in call.keywords:
        if keyword.arg is None:
            return True
        if keyword.arg == "exc_info":
            value = keyword.value
            return not (isinstance(value, ast.Constant) and not value.value)
    return False


# --- data files, runners and the rule list -----------------------------------------------------------


def module_name(capability: str) -> str:
    """The runner's module name in tools/checks: `banned-api` -> `banned_api`."""
    return capability.replace("-", "_")


def data_path(capability: str) -> str:
    """`banned-api` -> `tools/checks/banned_api.toml` (`-` is written as `_`)."""
    return f"{CHECKS}/{module_name(capability)}.toml"


# Every capability is in exactly one of these lists (a test in Rekha's repo checks it against the pack's
# 30 capabilities, and the registry test fails for a rule that names one that is in neither).
# CHECKED: this repo checks it with a runner, tools/checks/<capability>.py, and proves it with a planted test
# for each rule that uses it. A missing runner fails the registry; it never goes unchecked without a word.
CHECKED = (
    "a11y",
    "ai-gate",
    "ask-gate",
    "banned-api",
    "boundary",
    "dep-audit",
    "dep-cooldown",
    "dep-lock",
    "design-tokens",
    "doc-fresh",
    "generated-path",
    "guard-owners",
    "immutable-path",
    "immutable-record",
    "log-shape",
    "nav-map",
    "pii-guard",
    "pr-shape",
    "rule-test",
    "sast",
    "scoped-data",
    "secret-scan",
    "ui-states",
)
# CHECKED capabilities that plan 04's hook enforces: their planted example is a tool call sent through
# the hook (harness.run_guard), and they read their rules from tools/guard/ (config.toml and stack.toml).
GUARDED_BY_HOOK = ("generated-path", "immutable-path", "ask-gate")
# ELSEWHERE: enforced and proved by plan 04's hook rules (tools/guard/planted.py) or plan 05's roles.
ELSEWHERE = ("deny-read", "dep-gate", "git-guard", "merge-guard", "role-split", "stop-check", "test-integrity")


class GuardMissing(Exception):
    """The guard's settings (tools/guard/config.toml, stack.toml) aren't in this repo, so a hook rule can't
    be planted. Every render writes them, so the planted test fails, saying how to restore them."""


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
    """The resolved rule list (tools/checks/rules.json): `[{"id", "slug", "text", "source", "state",
    "capabilities", "waiting", "fingerprint"}]` (plan 08 T0)."""
    path = root / RULES_JSON
    if not path.is_file():
        raise DataError(f"{RULES_JSON} is missing. Fix: restore it from git (Rekha's render writes it).")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise DataError(f"{RULES_JSON} isn't valid JSON ({e}). Fix: correct it, or restore it from git.") from None
    shape = '{"id": …, "slug": …, "text": …, "source": …, "state": …, "capabilities": […], "waiting": […], …}'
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
            and isinstance(rule.get("text"), str)
            and rule.get("source") in ("default", "never")
            and isinstance(rule.get("waiting"), list)
            and all(isinstance(w, str) for w in rule["waiting"])
        )
        if not ok:
            raise DataError(
                f"{RULES_JSON}: entry {n} isn't shaped {shape}, with state active, pending or prose-only. "
                "Fix: correct it."
            )
    return data


# --- what a rule waits for (plan 08 T9) ------------------------------------------------------------------------
# A rule that names a model (immutable-record, scoped-data) waits for it until `make rule-activate` switches it
# on; once the model exists, the check says so at every level. A behaviour rule (rule-test) waits for its module's
# table test; rule_test.py asks about its module's ways in instead (no script can tell whether a route is one
# the rule applies to).
MODEL_TARGETS = ("immutable-record", "scoped-data")
MODULES = "backend/modules"


def model_at(label: str, root: Path = ROOT) -> tuple[str, int] | None:
    """Where `module.Model` is defined, (path, line): the first class of that name at the top of a file of its
    module, tests and migrations aside. None when it isn't written yet."""
    app, _, name = label.partition(".")
    folder = root / MODULES / app
    if not name or not folder.is_dir():
        return None
    for path in sorted(folder.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if matches(rel, ("**/migrations/**", "**/tests/**", "**/test_*.py", "**/conftest.py")):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if f"class {name}" not in text:
            continue
        tree = parse(text)
        for node in tree.body if tree else []:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return rel, node.lineno
    return None


def waiting_models(
    capabilities: list[str], root: Path = ROOT, rule: str | None = None
) -> list[tuple[str, str, str, int]]:
    """(rule, model, path, line) for each model a rule of these capabilities still waits for, and that now exists."""
    found = []
    for entry in load_rules(root):
        if rule is not None and entry["id"] != rule:
            continue
        if entry["state"] == "prose-only" or not set(entry["capabilities"]) & set(capabilities) & set(MODEL_TARGETS):
            continue
        for target in entry["waiting"]:
            if (where := model_at(target, root)) is not None:
                found.append((entry["id"], target, *where))
    return found


# Which yes an activation needs (R071.1), for the messages that name the command.
ACTIVATE_YES = "the owner's decision first; no DECISION for a never they gave in the interview, unchanged since"


def planted_test(capability: str, rule_id: str) -> tuple[str, str]:
    """A never's planted test, (path, text): the fixed three lines the render writes (planted/rule.py.j2) and
    `make rule-activate` writes when it switches the never on."""
    slug = rule_id.lower().replace("-", "_")
    text = (
        "from tests.rules import harness\n"
        f"def test_{slug}_is_caught():\n"
        f'    harness.expect_broken("{capability}", "{rule_id}", '
        f'harness.planted_{module_name(capability)}("{rule_id}"))\n'
    )
    return f"{PLANTED_DIR}/{slug}.py", text


def inactive_rules(root: Path = ROOT) -> set[str]:
    """Rules whose checks don't run: pending (waiting for code) or prose only."""
    return {r["id"] for r in load_rules(root) if r["state"] in INACTIVE}


def active_instances(capability: str, root: Path = ROOT, rule: str | None = None) -> list[dict[str, Any]]:
    """The instances whose checks run now (plan 08 T0): a pending or prose-only rule's are skipped, and so is
    an instance whose target is in its rule's `waiting` list; a list target (scoped-data's `models`) keeps the
    models that are written, and is skipped when none is. An instance whose rule rules.json doesn't list runs."""
    rules = {r["id"]: r for r in load_rules(root)}
    key = TARGETS.get(capability)
    out: list[dict[str, Any]] = []
    for instance in load_instances(capability, root):
        if rule is not None and instance["rule"] != rule:
            continue
        entry = rules.get(instance["rule"])
        if entry is None:  # not in the list (a hand-added never): it runs, as it did before T0
            out.append(instance)
            continue
        if entry["state"] in INACTIVE:
            continue
        waiting = set(entry["waiting"])
        value = instance.get(key) if key else None
        if isinstance(value, list):
            kept = [v for v in value if v not in waiting]
            if not kept:
                continue
            instance = {**instance, key: kept} if len(kept) != len(value) else instance
        elif isinstance(value, str) and value in waiting:
            continue
        out.append(instance)
    return out
