#!/usr/bin/env python3
"""`make cleanup`: what nothing uses any more, and what was to be gone by now. It removes nothing.

    tools/health/cleanup.py [--json]

Three lists: what an agent can take out, what somebody looks at first, and what is the owner's. The `cleanup` skill
takes a few of the first each week. Exit 0, also when there is something; 2 when it can't run.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import TextIO

if __package__ in (None, ""):  # run as a file: see run.py
    import importlib.util

    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in (_HERE, _HERE.parent)]
    _SPEC = importlib.util.spec_from_file_location(
        "health", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
    )
    if _SPEC is None or _SPEC.loader is None:
        raise SystemExit("make cleanup: can't load the health package beside it. Fix: re-render the repo.")
    _HEALTH = importlib.util.module_from_spec(_SPEC)
    sys.modules["health"] = _HEALTH
    _SPEC.loader.exec_module(_HEALTH)
    sys.path.append(str(_HERE.parent))

from health import leftovers  # noqa: E402
from health.output import plain  # noqa: E402
from health.repo import NotARepo, Repo, RepoFileError, find_root  # noqa: E402

HEADINGS = {
    "out": "An agent can take these out",
    "look": "Look at these first",
    "owner": "Only the owner removes these",
}


def main(argv: list[str] | None = None, *, cwd: Path | None = None, out: TextIO | None = None) -> int:
    stdout = out or sys.stdout
    parser = argparse.ArgumentParser(prog="make cleanup", description="What is left over?", allow_abbrev=False)
    parser.add_argument("--json", action="store_true", help="print the lists as JSON")
    args = parser.parse_args(argv)
    try:
        found = leftovers.everything(Repo(find_root(cwd or Path.cwd())))
    except (NotARepo, RepoFileError) as exc:
        print(plain(f"make cleanup: {exc}."), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([asdict(left) for left in found], indent=2), file=stdout)
        return 0
    if not found:
        print("Nothing is left over, as far as this can see.", file=stdout)
    for kind, heading in HEADINGS.items():
        mine = [left for left in found if left.kind == kind]
        if mine:
            print(f"{heading} ({len(mine)}):", file=stdout)
            for left in mine:
                print(plain(f"- {left.where}: {left.what}. {left.todo[0].upper()}{left.todo[1:]}."), file=stdout)
            print(file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
