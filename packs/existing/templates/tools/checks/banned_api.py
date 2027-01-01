"""The banned-api check in an app that already existed: what the owner keeps to some places isn't used anywhere new.

Each [[instance]] in tools/checks/banned_api.toml has:
    pattern   the name: a function, a class, a package, a setting or a web address (uses.py finds it in any language)
    allowed   globs of the places that may use it
    message   what was found; fix: what to do instead

A use that is on main is not reported, and neither is one that only moved. Written by Rekha; standard library only."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import added
import against_main
import checklib
import uses
from report import Violation

CAPABILITY = "banned-api"
AGAINST_MAIN = True


def _name(instance: dict[str, Any]) -> tuple[str, list[str]]:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    name = instance.get("pattern")
    if not isinstance(name, str) or not name.strip():
        raise checklib.DataError(f'{where}: no `pattern`. Fix: add pattern = "the name it looks for".')
    return name.strip(), checklib.strings(instance.get("allowed"), f"{where}: allowed")


def _lines(path: str, data: bytes | None, name: str) -> list[tuple[int, str]]:
    text = added.text_of(data)
    if text is None:
        return []
    rows = text.splitlines()
    return [(n, rows[n - 1].strip() if n <= len(rows) else "") for n in uses.uses(path, text, name)]


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        name, allowed = _name(i)
        forms = [form for glob in allowed for form in against_main.spelled_out(glob)]

        def looked_at(path: str, forms: list[str] = forms) -> bool:
            return uses.is_code(path) and not checklib.matches(path, forms)

        here = [p for p in added.changed(change) if looked_at(p)]
        now = {p: _lines(p, change.now(p), name) for p in here}
        before = {p: _lines(p, added.was(change, p), name) for p in here}
        # What left another file of this change, from a place that wasn't allowed either, may turn up in this one.
        gone = Counter[str]()
        for path, kind in change.paths.items():
            if kind in "MD" and looked_at(path):
                gone += Counter(text for _, text in _lines(path, change.before(path), name))
                gone -= Counter(text for _, text in _lines(path, change.now(path), name))
        for path in here:
            more = len(now[path]) - len(before[path])
            if more <= 0:
                continue
            old = Counter(text for _, text in before[path])
            for line, text in now[path]:
                if old[text] > 0:
                    old[text] -= 1
                elif gone[text] > 0:
                    gone[text] -= 1
                    more -= 1
                elif more > 0:
                    more -= 1
                    found.append(Violation(i["rule"], path, line, i["message"], i["fix"]))
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return _name(instance)[1]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    """An old use, which stays silent, and a new one beside it."""
    name, _ = _name(instance)
    path = f"{against_main.tag(instance, n)}.ts"
    return {path: (f"{name}\n", f"{name}\nconst a = 1\n{name}\n")}


def never_problem(never: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    name = str(never["params"].get("pattern", "")).strip()
    if " " in name or not name:
        return (
            "the check looks for one name, and this is several words",
            "give the function, package or address to look for",
        )
    if uses.uses("planted.ts", f"{name.removesuffix('()')}()\n", name):
        return None
    return f"the check can't find `{name}` in code that uses it", "give the plain name, without quotes or wildcards"


def looks_for(never: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    allowed = checklib.strings(never["params"].get("allowed"), "allowed")
    where = f", allowed in {', '.join(allowed)}" if allowed else ""
    return f"looks in every change for a new use of `{never['params']['pattern']}`{where}"


def cant_see(never: dict[str, Any], same: list[dict[str, Any]]) -> str:
    return "a use that was there before, a name put together while the program runs, or the same thing done another way"
