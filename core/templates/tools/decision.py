#!/usr/bin/env python3
"""Decision files: the next free id, and a check that no id is used twice.

    python tools/decision.py new <short-name> [--title "Payments stay inside"]
    python tools/decision.py check

`make decision NAME=short-name` runs `new`. The id counts the files in docs/decisions/ and, when the
ref exists, the ones on origin/main too, so two branches rarely take the same id. When they do,
`check` fails and the branch merged later renumbers its file. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable
from datetime import date
from pathlib import Path

FOLDER = "docs/decisions"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FILE = re.compile(r"^([0-9]{4,})-[a-z0-9][a-z0-9-]*\.md$")  # a decision id: the guard's grammar (plan 08 T0)
NAME_FIX = "Fix: use a short name like payments-stay-inside: lower-case letters, digits and dashes."


def decision_id(name: str) -> int | None:
    """The id in a decision file's name (`0003-x.md` -> 3), or None for any other file."""
    m = FILE.fullmatch(name.rsplit("/", 1)[-1])
    return int(m.group(1)) if m else None


def local_names(decisions_dir: Path) -> list[str]:
    if not decisions_dir.is_dir():
        return []
    return sorted(p.name for p in decisions_dir.iterdir() if p.is_file() and decision_id(p.name) is not None)


def origin_main_names(root: Path) -> list[str]:
    """Decision files on origin/main, or [] without git, outside a repo, or before the first push."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-tree", "--name-only", "origin/main", f"{FOLDER}/"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return [line.rsplit("/", 1)[-1] for line in result.stdout.splitlines() if decision_id(line) is not None]


def next_id(decisions_dir: Path, also: Iterable[str] = ()) -> int:
    """One more than the highest id in the folder or in `also`; gaps are never refilled."""
    ids = [i for name in [*local_names(decisions_dir), *also] if (i := decision_id(name)) is not None]
    return max(ids, default=0) + 1


def new_decision(root: Path, name: str, title: str | None, today: date) -> Path:
    """Write docs/decisions/NNNN-<name>.md from the template and return its path. Never overwrites."""
    if not NAME.fullmatch(name):
        raise ValueError(f"`{name}` isn't a short name. {NAME_FIX}")
    folder = root / FOLDER
    number = next_id(folder, also=origin_main_names(root))
    heading = " ".join((title or name.replace("-", " ").capitalize()).split())
    path = folder / f"{number:04d}-{name}.md"
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:  # "x": fails if the file exists
        f.write(f"# {number:04d} · {heading}\n- Date: {today.isoformat()}\n- The owner's words: \n- What changed: \n")
    return path


def duplicates(root: Path) -> dict[int, list[str]]:
    """Ids used by more than one file name, here or on origin/main."""
    names: dict[int, set[str]] = {}
    for name in [*local_names(root / FOLDER), *origin_main_names(root)]:
        number = decision_id(name)
        if number is not None:
            names.setdefault(number, set()).add(name)
    return {i: sorted(n) for i, n in sorted(names.items()) if len(n) > 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="decision.py", description="Decision files and their ids.")
    parser.add_argument("--root", type=Path, default=Path("."), help="the repo (default: this folder)")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="write the next decision file and print its path")
    new.add_argument("name", help="a short name, like payments-stay-inside")
    new.add_argument("--title", help="the heading (default: from the name)")
    new.add_argument("--root", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    check = sub.add_parser("check", help="fail if two decision files share an id")
    check.add_argument("--root", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root: Path = args.root

    if args.command == "new":
        try:
            path = new_decision(root, args.name, args.title, date.today())
        except ValueError as e:
            print(f"decision.py: {e}", file=sys.stderr)
            return 2
        except FileExistsError as e:
            print(
                f"decision.py: {e.filename} already exists, so nothing was written. Fix: run it again.",
                file=sys.stderr,
            )
            return 1
        print(path.relative_to(root).as_posix())
        return 0

    found = duplicates(root)
    if found:
        for number, files in found.items():
            print(f"decision.py: id {number:04d} is used by {', '.join(files)}.", file=sys.stderr)
        print(
            "Fix: the branch merged later renumbers its file: `python tools/decision.py new <short-name>`, "
            "move the text there, delete the old file, and update the places that cite the old id.",
            file=sys.stderr,
        )
        return 1
    count = len(local_names(root / FOLDER))
    print(f"{count} decisions, no id used twice.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
