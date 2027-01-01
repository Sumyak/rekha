"""What `make context` reads that is the same on every stack: the layer map, the modules, the rules, the exceptions and
the kinds of change. What a module's code says is the stack's: tools/context_stack.py. Written by Rekha; standard
library only, and it writes nothing."""

from __future__ import annotations

import fnmatch
import importlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.append(str(TOOLS))
import stack  # noqa: E402

code: Any = importlib.import_module("context_stack")  # the stack's own, which no type checker of Rekha's finds here

MODULES = stack.MODULES
LAYERS = "architecture/layers.toml"
FEATURES_UI = "frontend/src/features"
RULES_MD = "docs/rules.md"
RULES_JSON = "tools/checks/rules.json"


def _all_modules(root: Path) -> list[str]:
    folder = Path(root) / MODULES
    return (
        sorted(p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
        if folder.is_dir()
        else []
    )


def layers(root: Path) -> dict[str, object]:
    """`architecture/layers.toml`: {"layers": [[...], ...] top to bottom, "critical": [...]}; empty when it is
    missing or doesn't read."""

    try:
        data = tomllib.loads((Path(root) / LAYERS).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return {"layers": [], "critical": []}
    rows = [[str(m) for m in row] for row in data.get("layers", []) if isinstance(row, list)]
    return {"layers": rows, "critical": [str(m) for m in data.get("critical", [])]}


def modules(root: Path) -> list[str]:
    """Every module: the layer map's, top to bottom, then any folder of the modules it doesn't name."""
    named = [m for row in layers(root)["layers"] for m in row]  # type: ignore[union-attr]
    return named + [
        m for m in _all_modules(root) if m not in named and (Path(root) / MODULES / m / code.PUBLIC).exists()
    ]


def screens_of(root: Path, module: str) -> list[str]:
    """The frontend feature folders of the module's features (`frontend/src/features/<feature>`)."""
    root = Path(root)
    return [f"{FEATURES_UI}/{f}" for f in code.features(root, module) if (root / FEATURES_UI / f).is_dir()]


def module_of(root: Path, path: str) -> str | None:
    """The module a path belongs to: its own folder, or a frontend feature folder of one of its
    features."""
    parts = path.split("/")
    top = MODULES.count("/") + 1
    if path.startswith(f"{MODULES}/") and len(parts) > top + 1:
        return parts[top]
    if len(parts) > 3 and "/".join(parts[:3]) == FEATURES_UI:
        feature = parts[3]
        return next((m for m in modules(root) if feature in code.features(root, m)), None)
    return None


def _checks(name: str) -> Any:
    """A module of tools/checks/ (the registry parser and the rule checks), with that folder on the import path,
    as the checks import each other. By name, so a type checker needn't resolve the folder."""

    folder = str(TOOLS / "checks")
    if folder not in sys.path:
        sys.path.append(folder)
    return importlib.import_module(name)


def _named(value: object, module: str, feats: list[str]) -> bool:
    """Whether a rule's parameter names the module or a path in it."""
    if isinstance(value, list | tuple):
        return any(_named(v, module, feats) for v in value)
    if not isinstance(value, str):
        return False
    text = value.strip("`")
    prefixes = (f"{MODULES}/{module}/", f"{MODULES}/{module}/**", f"{module}.")
    ui = tuple(f"{FEATURES_UI}/{f}" for f in feats)
    return text == module or text.startswith(prefixes) or text == f"{MODULES}/{module}" or text.startswith(ui)


def rules(root: Path) -> dict[str, object]:
    """The repo's rules, each joined from `tools/checks/rules.json` (its text and state) and `docs/rules.md`
    (its capabilities, parameters and optional lines). {"rules": [...], "problem": None or why docs/rules.md
    didn't read}. Each rule: id, text, state, waiting, source, checks [(capability, params)], module (a
    behaviour rule's), entry_points, not_applicable, checked, no_boundary, anchor."""

    root = Path(root)
    try:
        listed = json.loads((root / RULES_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        listed = []
    problem = None
    entries: dict[str, object] = {}
    try:
        registry = _checks("registry")

        for entry in registry.parse((root / RULES_MD).read_text(encoding="utf-8")):
            entries[entry.id] = entry
    except OSError:
        problem = f"{RULES_MD} is missing"
    except Exception as error:  # registry.RegistryError, and anything a broken file raises  # noqa: BLE001
        problem = str(error)
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in listed if isinstance(listed, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        seen.add(row["id"])
        out.append(_rule(row, entries.get(row["id"])))
    for rule_id, entry in entries.items():  # in docs/rules.md and not in rules.json (make verify fails on it)
        if rule_id not in seen:
            out.append(_rule({"id": rule_id, "text": getattr(entry, "text", ""), "state": "active"}, entry))
    return {"rules": out, "problem": problem}


def _rule(row: dict, entry: object | None) -> dict[str, object]:
    checks = list(getattr(entry, "checks", []) or [])
    module = next((str(p.get("module")) for c, p in checks if c == "rule-test" and p.get("module")), None)
    return {
        "id": row["id"],
        "text": str(row.get("text") or getattr(entry, "text", "")),
        "state": str(row.get("state", "active")),
        "waiting": list(row.get("waiting") or []),
        "source": str(row.get("source", "")),
        "checks": checks,
        "module": module,
        "entry_points": getattr(entry, "entry_points", None),
        "not_applicable": dict(getattr(entry, "not_applicable", {}) or {}),
        "checked": list(getattr(entry, "checked", None) or []),
        "no_boundary": bool(getattr(entry, "no_boundary", False)),
        "planted": list(getattr(entry, "planted", []) or []),
        "anchor": f"{RULES_MD}#{row['id'].lower()}",
        "in_registry": entry is not None,
    }


def rules_for(root: Path, module: str, every: list[dict[str, object]]) -> list[dict[str, object]]:
    """The rules whose parameters name the module or a path in it, or whose waiting target is in it."""
    feats = code.features(root, module)
    found = []
    for rule in every:
        named = rule["module"] == module or any(_named(p, module, feats) for _, p in rule["checks"] for p in p.values())  # type: ignore[union-attr]
        waits = any(_named(w, module, feats) for w in rule["waiting"])  # type: ignore[union-attr]
        if named or waits:
            found.append(rule)
    return found


def rule_tests(root: Path) -> dict[str, object]:
    """What the rule check sees of the behaviour rules' tests: {"tables": {slug: [(path, problems)]}, "wired":
    [(rule, entry, case, path, problems)]}; empty when the check can't be loaded."""
    try:
        checklib = _checks("checklib")
        rule_test = _checks("rule_test")

        files = checklib.checked(checklib.all_files(Path(root)))
        tables = {
            slug: [(path, list(problems)) for path, _, problems in found]
            for slug, found in rule_test.table_tests(Path(root), files).items()
        }
        wired = [(w.rule, w.entry, w.case, w.path, list(w.problems)) for w in rule_test.wiring_tests(Path(root), files)]
    except Exception:  # noqa: BLE001  (a repo without the rule check: nothing to say about its tests)
        return {"tables": {}, "wired": []}
    return {"tables": tables, "wired": wired}


def exceptions(root: Path, today: object) -> list[dict[str, object]]:
    """The recorded exceptions (`.rekha/exceptions.toml`, as the checks read them), each with `expired` by
    `today` and `path` (the file its target names, for R-SAST and R-SECRETS)."""
    try:
        recorded = _checks("exceptions")

        entries = recorded.load(Path(root), today)
    except Exception:  # noqa: BLE001  (no exceptions file, or none that reads)
        return []
    out = []
    for e in entries:
        path = e.target.split(":", 1)[0] if ":" in e.target and "/" in e.target else None
        out.append(
            {
                "rule": e.rule,
                "target": e.target,
                "reason": e.reason,
                "expires": e.expires.isoformat(),
                "decision": e.decision,
                "expired": e.expires < today,  # type: ignore[operator]
                "path": path,
            }
        )
    return sorted(out, key=lambda x: (x["rule"], x["target"]))


def kinds(root: Path, present: set[str]) -> list[dict[str, object]]:
    """`tools/context_kinds.toml`'s kinds of change, each with only the rules this repo has (`present`); a kind
    left with no rule and no `nevers` is dropped."""

    try:
        data = tomllib.loads((TOOLS / "context_kinds.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    out = []
    for kind in data.get("kind", []):
        kept = [r for r in kind.get("rules", []) if r in present]
        if kept or kind.get("nevers"):
            out.append({**kind, "rules": kept})
    return out


def kind_seen(root: Path, kind: dict[str, object], path: str) -> bool:
    """Whether the file `path` shows the kind of change: its path matches one of the kind's globs, or (for a
    code file that is there) its text matches the kind's `content`."""

    if any(fnmatch.fnmatchcase(path, glob) for glob in kind.get("files", [])):  # type: ignore[union-attr]
        return True
    content = kind.get("content")
    if isinstance(content, str) and code.is_code(path) and "/tests/" not in path:
        try:
            text = (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return re.search(content, text, re.MULTILINE) is not None
    return False


def nevers_naming(rules_: list[dict[str, object]], path: str, root: Path) -> list[str]:
    """The owner's banned-api nevers whose parameters name the module `path` is in: a call allowed only there
    (the provider an adapter wraps)."""
    module = module_of(root, path)
    if module is None:
        return []
    feats = code.features(root, module)
    return [
        str(r["id"])
        for r in rules_
        if r["source"] == "never"
        and any(c == "banned-api" and any(_named(v, module, feats) for v in p.values()) for c, p in r["checks"])  # type: ignore[union-attr]
    ]


def generated(root: Path) -> list[str]:
    """R-GEN's globs: the generated files (tools/checks/generated_path.toml)."""

    try:
        data = tomllib.loads((Path(root) / "tools/checks/generated_path.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [str(g) for i in data.get("instance", []) if i.get("rule") == "R-GEN" for g in i.get("globs", [])]
