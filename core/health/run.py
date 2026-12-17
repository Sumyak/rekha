#!/usr/bin/env python3
"""`make health`: is the setup still true? Prints the level, a score by area and the findings, worst first.

    tools/health/run.py [--json] [--only ID] [--min-level N] [--reuse-verify] [--seen]

    --only ID        run one check (its full id, or the part after the dot when only one check has it)
    --min-level N    exit 1 when the level is below N (1-3)
    --reuse-verify   the verify check may answer from the last verify run at this commit
    --seen           the owner marks the merged decisions listed as read

Exit 0; 1 when the level is below --min-level (with --only: when that check failed); 2 when a check crashed
or the command was used wrongly. No AI; it reads the repo and runs its own commands.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

if __package__ in (None, ""):  # run as a script: import the `health` package from the folder above
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from health.model import TOP_LEVEL, level_of  # noqa: E402
from health.output import as_json, as_text  # noqa: E402
from health.registry import REGISTRY, Registry, UsageError, load_checks, run_checks  # noqa: E402
from health.repo import NotARepo, Repo, find_root  # noqa: E402


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="make health", description="Is the setup still true?")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--only", metavar="ID", help="run one check")
    p.add_argument("--min-level", type=int, metavar="N", help="exit 1 when the level is below N")
    p.add_argument("--reuse-verify", action="store_true", help="answer the verify check from its log when it can")
    p.add_argument("--seen", action="store_true", help="mark the merged decisions listed as read (the owner)")
    return p


def main(
    argv: list[str] | None = None,
    *,
    registry: Registry | None = None,
    cwd: Path | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    stdout: TextIO = out or sys.stdout
    stderr: TextIO = err or sys.stderr
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:  # argparse has printed the usage
        return 2 if exc.code else 0
    if args.min_level is not None and args.min_level not in range(1, TOP_LEVEL + 1):
        print(f"make health: MIN_LEVEL is 1-{TOP_LEVEL}; level 4 is not checked in v0. Fix: MIN_LEVEL=3", file=stderr)
        return 2
    try:
        root = find_root(cwd or Path.cwd())
    except NotARepo as exc:
        print(f"make health: {exc}.", file=stderr)
        return 2
    if registry is None:
        registry = REGISTRY
        load_checks(registry)
    repo = Repo(root, reuse_verify=args.reuse_verify, seen=args.seen)
    try:
        report = run_checks(repo, only=args.only, registry=registry)
    except UsageError as exc:
        print(f"make health: {exc}.", file=stderr)
        return 2
    stdout.write(as_json(report) if args.json else as_text(report))
    if report.crashed_ids or report.load_failed:
        return 2
    if args.only is not None:
        return 1 if report.failed else 0
    if args.min_level is not None and level_of(report) < args.min_level:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
