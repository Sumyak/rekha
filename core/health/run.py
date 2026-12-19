#!/usr/bin/env python3
"""`make health`: is the setup still true? Prints the level, a score by area and the findings, worst first.

    tools/health/run.py [--json] [--only ID] [--min-level N] [--reuse-verify] [--seen]

    --only ID        run one check (its full id, or the part after the dot when only one check has it)
    --min-level N    exit 1 when the level is below N (1-3)
    --reuse-verify   the verify check may answer from the last verify run at this commit
    --seen           the owner marks the merged decisions and agents' picks this run lists as read (an agent is
                     refused, and so is --only beside it: the mark covers all that a whole report lists)

Exit 0; 1 when the level is below --min-level (with --only: when that check failed); 2 when a check crashed
or the command was used wrongly (--only gives no level, so --only with --min-level is refused). No AI; it
reads the repo and runs its own commands. Only the report goes to standard output: anything a check or a
tool prints goes to standard error, so the JSON is always whole.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path
from typing import TextIO

if __package__ in (None, ""):
    # Run as a file: load `health` from this very folder, by location, as the guard's scripts do. This
    # folder leaves the path and tools/ goes on its end (a repo tool may import `guard`), so no file beside
    # these can stand in for a standard module, and no installed package called `health` for this one.
    import importlib.util

    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in (_HERE, _HERE.parent)]
    _SPEC = importlib.util.spec_from_file_location(
        "health", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
    )
    if _SPEC is None or _SPEC.loader is None:
        raise SystemExit("make health: can't load the health package beside run.py. Fix: re-render the repo.")
    _HEALTH = importlib.util.module_from_spec(_SPEC)
    sys.modules["health"] = _HEALTH
    _SPEC.loader.exec_module(_HEALTH)
    sys.path.append(str(_HERE.parent))

from health import since  # noqa: E402
from health.model import TOP_LEVEL, level_of  # noqa: E402
from health.output import as_json, as_text, plain  # noqa: E402
from health.registry import REGISTRY, Registry, UsageError, load_checks, run_checks  # noqa: E402
from health.repo import NotARepo, Repo, RepoFileError, find_root  # noqa: E402


def parser() -> argparse.ArgumentParser:
    # No short forms: `--see` is not `--seen` (the owner's mark is denied to agents by the command's form).
    p = argparse.ArgumentParser(prog="make health", description="Is the setup still true?", allow_abbrev=False)
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--only", metavar="ID", help="run one check")
    p.add_argument("--min-level", type=int, metavar="N", help="exit 1 when the level is below N")
    p.add_argument("--reuse-verify", action="store_true", help="answer the verify check from its log when it can")
    p.add_argument("--seen", action="store_true", help="mark the merged decisions and picks listed as read (the owner)")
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
    if args.only is not None and args.min_level is not None:
        print(
            "make health: ONLY runs one check and gives no level, so MIN_LEVEL can't be met beside it. "
            "Fix: give one of the two",
            file=stderr,
        )
        return 2
    try:
        root = find_root(cwd or Path.cwd())
    except NotARepo as exc:
        print(plain(f"make health: {exc}."), file=stderr)
        return 2
    repo = Repo(root, reuse_verify=args.reuse_verify, seen=args.seen)
    if args.seen and (why := _not_the_owner(repo, args.only)):
        print(plain(f"make health: {why}"), file=stderr)
        return 2
    try:
        with contextlib.redirect_stdout(stderr):  # what a check or a tool prints never lands in the report
            if registry is None:
                registry = REGISTRY
                load_checks(registry)
            report = run_checks(repo, only=args.only, registry=registry)
    except UsageError as exc:
        print(plain(f"make health: {exc}."), file=stderr)
        return 2
    stdout.write(as_json(report) if args.json else as_text(report))
    if args.seen:
        print(plain(f"make health: {_marked(repo)}"), file=stderr)
    if report.crashed_ids or report.load_failed:
        return 2
    if args.only is not None:
        return 1 if report.failed else 0
    if args.min_level is not None and level_of(report) < args.min_level:
        return 1
    return 0


def _not_the_owner(repo: Repo, only: str | None) -> str:
    """Why this run may not move the owner's mark, or nothing."""
    if only is not None:
        return (
            "SEEN=1 marks the decisions and the agents' picks a whole report lists, and ONLY runs one check. "
            "Fix: run `make health SEEN=1` on its own."
        )
    try:
        agent = repo.by_agent()
    except (RepoFileError, OSError, ImportError) as exc:
        return f"it can't tell whether a coding agent started this ({exc}), so nothing was marked as read."
    if agent:
        return (
            "only the owner says what they have read, and a coding agent started this. Nothing ran and nothing was "
            "marked. Fix: ask the owner to run `make health SEEN=1` themselves in a terminal, in this folder."
        )
    return ""


def _marked(repo: Repo) -> str:
    try:
        tip = since.mark(repo)
    except OSError as exc:
        return f"your mark couldn't be written ({exc}), so the same ones are listed next time."
    if tip is None:
        return "nothing was marked as read: this run couldn't list both the merged decisions and the agents' picks."
    return f"marked as read, up to commit {tip[:10]}. The next run lists only what is merged after it."


def _stopped(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    # A command health runs is in a session of its own, so a signal to health doesn't reach it. Being asked
    # to stop ends the way Ctrl-C does: the command running is stopped with it, and no check can catch it.
    import signal

    for _name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, _name):
            signal.signal(getattr(signal, _name), _stopped)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("make health: stopped before it finished, so there is no report.", file=sys.stderr)
        sys.exit(130)
