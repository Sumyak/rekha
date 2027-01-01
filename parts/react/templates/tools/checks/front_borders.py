"""The front end's half of the boundary check (section 05: R-LAYERS), for a pack's own tools/checks/boundary.py:

    frontend    the import rules in frontend/eslint.config.js (eslint-plugin-boundaries): shared -> features -> app,
                every file in src is in shared, lib, styles, a feature or app, and no import alias hides an import
    barrel      no barrel files (index.ts) in frontend/src; the generated API client is exempt

The rules are checked by the repo's own ESLint config, through eslint_boundaries.mjs. Written by Rekha; standard library
only, plus the tools it runs."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import checklib
from report import Violation

KINDS = ("frontend", "barrel")
FRONTEND_CODE = tuple(f"frontend/src/**/*.{ext}" for ext in ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"))
# Where an import alias is set up, and what setting one up looks like there. An aliased import
# (`@/features/orders/logic`) isn't a path the import rules can place, so it would pass unchecked.
ALIASES = (
    ("frontend/tsconfig*.json", re.compile(r'"(?:paths|baseUrl)"\s*:')),
    ("frontend/package.json", re.compile(r'"imports"\s*:')),
    ("frontend/vite.config.*", re.compile(r"\balias\s*:")),
    ("frontend/vitest.config.*", re.compile(r"\balias\s*:")),
)
# What the frontend's two "nothing outside the zones" rules found, said plainly.
UNKNOWN = {
    "boundaries/no-unknown-files": (
        "a file outside src/shared, src/lib, src/styles, src/features/<feature> and src/app, so no import rule "
        "covers it",
        "move it into one of those folders (code two features share goes in src/shared)",
    ),
    "boundaries/no-unknown-dependencies": (
        "an import of a file outside src/shared, src/lib, src/styles, src/features/<feature> and src/app",
        "move that file into one of those folders, and import it with a relative path",
    ),
}
BARRELS = tuple(f"frontend/src/**/index.{ext}" for ext in ("ts", "js", "mts", "mjs", "cts", "cjs"))


def targets(instance: dict[str, Any]) -> list[str]:
    return ["frontend/eslint.config.js", "frontend/src/**"] if instance["kind"] == "frontend" else ["frontend/src/**"]


def _barrels(instance: dict[str, Any], universe: list[str]) -> list[Violation]:
    return [
        Violation(instance["rule"], f, None, instance["message"], instance["fix"])
        for f in universe
        if checklib.matches(f, BARRELS)
    ]


def _eslint(instance: dict[str, Any], files: list[str], root: Path) -> list[Violation]:
    if not files:
        return []
    node = shutil.which("node")
    if node is None:
        raise checklib.DataError("Node isn't installed, so the frontend rules can't be checked. Fix: run `make setup`.")
    frontend = root / "frontend"
    helper = Path(__file__).resolve().parent / "eslint_boundaries.mjs"
    request = {"frontend": str(frontend), "files": [f.removeprefix("frontend/") for f in files]}
    done = subprocess.run(
        [node, str(helper)], input=json.dumps(request), cwd=frontend, text=True, capture_output=True, check=False
    )
    if done.returncode != 0:
        missing = re.search(r"Cannot find (?:module|package) '([^']+)'", done.stderr)
        if missing:
            raise checklib.DataError(
                f"The frontend's packages aren't installed ({missing.group(1)} is missing), so its rules can't be "
                "checked. Fix: run `make setup`."
            )
        raise checklib.DataError(f"ESLint couldn't check the frontend: {done.stderr.strip()[-800:]}")
    found = []
    for item in json.loads(done.stdout):
        if "error" in item:
            raise checklib.DataError(
                f"frontend/{item['file']} can't be read ({item['error']}). Fix: correct it; `make lint` shows where."
            )
        path = f"frontend/{item['file']}"
        if item.get("rule") in UNKNOWN:
            what, fix = UNKNOWN[item["rule"]]
            found.append(Violation(instance["rule"], path, item["line"], what, fix))
            continue
        detail = " ".join(item["message"].split())
        found.append(
            Violation(instance["rule"], path, item["line"], f"{instance['message']} ({detail})", instance["fix"])
        )
    return found


def aliases(instance: dict[str, Any], root: Path) -> list[Violation]:
    """An import alias in the frontend's settings. The import rules place a file by its relative
    path, so `@/features/orders/logic` would cross a line without anyone seeing it."""
    found = []
    for path in checklib.all_files(root):
        for glob, pattern in ALIASES:
            if not checklib.matches(path, (glob,)):
                continue
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            for m in pattern.finditer(text):
                found.append(
                    Violation(
                        instance["rule"],
                        path,
                        text.count("\n", 0, m.start()) + 1,
                        "an import alias is set up here, and the import rules can only follow relative imports",
                        "remove the alias and import with relative paths (../../shared/links), as the rest of src does",
                    )
                )
    return found


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path) -> list[Violation]:
    """What the instances of these kinds find in `files` (all of them, by default)."""
    mine = [i for i in instances if i["kind"] in KINDS]
    if not mine:
        return []
    if files is not None and "frontend/eslint.config.js" in files:  # the rules changed: every file again
        files = None
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    found: list[Violation] = []
    for instance in mine:
        if instance["kind"] == "barrel":
            found += _barrels(instance, universe)
        else:
            found += aliases(instance, root)
            found += _eslint(instance, [f for f in universe if checklib.matches(f, FRONTEND_CODE)], root)
    return found


def planted(instance: dict[str, Any], tag: str, root: Path) -> dict[str, str]:
    """A file that breaks the instance."""
    features = root / "frontend/src/features"
    if instance["kind"] == "barrel":
        return {f"frontend/src/features/{tag}/index.ts": "export {};\n"}
    others = sorted(
        (p.stem != "logic", p.parent.name, p.stem)  # another feature's logic.ts first
        for p in features.glob("*/*.ts")
        if not p.parent.name.startswith("_planted") and ".test" not in p.name
    )
    target = f"../{others[0][1]}/{others[0][2]}" if others else "../../app/nav"
    return {
        f"frontend/src/features/{tag}/planted.ts": f'import "{target}";\n',
        f"frontend/src/{tag}/planted.ts": "export {};\n",  # a folder outside shared, lib, features and app
    }
