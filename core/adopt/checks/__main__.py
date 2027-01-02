"""Rekha's checks in an app that already existed (`sh .rekha/check`): what this branch changes, compared with the main
branch. What was there before is never reported.

    sh .rekha/check           look at this branch's change
    sh .rekha/check prove     show that each rule's check still catches an example that breaks it

Exit codes: 0 nothing broken; 1 a rule is broken, each printed with its fix; 2 it couldn't run (the message says the
fix). The rules are in .rekha/checks.json and, in words, in docs/facts.md. Written by Rekha; standard library only.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import against_main
import checklib
import decision_log
import prove
from report import Violation


def runner(check: str) -> ModuleType:
    try:
        return importlib.import_module(check.replace("-", "_"))
    except ImportError:
        raise checklib.DataError(
            f"There is no check `{check}`. Fix: restore {checklib.SETTINGS} and .rekha/checks.pyz from git."
        ) from None


def look(root: Path, checks: list[dict[str, Any]], main: str) -> list[Violation]:
    if against_main.of(root).base is None:
        raise checklib.DataError(
            f"This copy of the repo has no `{main}` to compare with. Fix: git fetch origin {main}:refs/remotes/origin/"
            f"{main} (with --unshallow in a shallow clone)."
        )
    return sorted({v for c in checks for v in runner(c["check"]).check([c], None, root)}, key=Violation.sort_key)


def shown(v: Violation) -> str:
    def sentence(text: str) -> str:
        text = " ".join(text.split())
        return text if text.endswith((".", "!", "?")) else text + "."

    path = v.path.encode("utf-8", "replace").decode()  # a name that isn't UTF-8 can't be printed as it is
    where = path if v.line is None else f"{path}:{v.line}"
    return f"{v.rule} in {where}: {sentence(v.what)}\nFix: {sentence(v.fix)}"


def main(argv: list[str], root: Path = checklib.ROOT) -> int:
    try:
        settings = checklib.settings(root)
        checks, branch = settings["checks"], settings["main"]
        against_main.MAIN = (f"origin/{branch}", branch)
        if log := settings.get("decisions"):
            against_main.ELSEWHERE = lambda change: decision_log.added(change, log["in"], log["who"])
        if argv == ["prove"]:
            return prove.main([(runner(c["check"]), c) for c in checks], branch)
        if argv:
            print("Fix: run `sh .rekha/check`, or `sh .rekha/check prove`.", file=sys.stderr)
            return 2
        found = look(root, checks, branch)
    except checklib.DataError as e:
        print(str(e), file=sys.stderr)
        return 2
    said, broken = [v for v in found if v.warn], [v for v in found if not v.warn]
    if said:
        print("Worth knowing, and not a failure:\n\n" + "\n\n".join(map(shown, said)) + "\n")
    if broken:
        print("\n\n".join(map(shown, broken)))
        return 1
    print("No rule broken.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
