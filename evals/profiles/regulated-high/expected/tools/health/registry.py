"""Checks register themselves; the runner runs them.

    @check(id, area, level)          registers fn(repo) -> list[Finding]; [] means passed
    load_checks() -> [(file, error)] imports every file in checks/ (each registers its own checks)
    run_checks(repo, only=None) -> Report

One check that crashes is reported as failed ("check crashed", with the exception's last line) and every
other check still runs. A check that ends the program (a tool's `sys.exit()`) crashed too: nothing a check
does can end the run early, least of all with exit 0. A file a check couldn't read (RepoFileError) is that
check's failure, not a crash; what it couldn't check (CantCheck) is `unknown`. A failure always has a level: a
check with no level that returns a failure without one crashed, or `MIN_LEVEL=3` would pass with a failure on
the page.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from health.model import AREAS, RUNNER_AREA, CheckResult, Finding, Outcome, Report, check_level, worst_first
from health.repo import CantCheck, Repo, RepoFileError

CheckFn = Callable[[Repo], list[Finding]]


class UsageError(Exception):
    """The command was asked for something that isn't there (an unknown check, a level v0 doesn't check)."""


@dataclass(frozen=True)
class Check:
    id: str
    area: str
    level: int | None
    fn: CheckFn


@dataclass
class Registry:
    checks: dict[str, Check] = field(default_factory=dict)
    load_errors: list[tuple[str, str]] = field(default_factory=list)  # (file in checks/, the error's last line)

    def check(self, id: str, area: str, level: int | None) -> Callable[[CheckFn], CheckFn]:
        if area not in AREAS:
            raise ValueError(f"unknown area {area!r} for check {id!r}: one of {', '.join(AREAS)}")
        check_level(level)

        def register(fn: CheckFn) -> CheckFn:
            if id in self.checks:
                raise ValueError(f"two checks are registered as {id!r}")
            self.checks[id] = Check(id, area, level, fn)
            return fn

        return register

    def select(self, only: str | None) -> list[Check]:
        if only is None:
            return list(self.checks.values())
        if only in self.checks:
            return [self.checks[only]]
        short = [c for c in self.checks.values() if c.id.split(".", 1)[-1] == only]
        if len(short) == 1:
            return short
        if short:
            names = ", ".join(sorted(c.id for c in short))
            raise UsageError(f"`{only}` names more than one check: {names}. Fix: give the full name")
        names = ", ".join(sorted(self.checks)) or "none are built yet"
        broken = "".join(f"; tools/health/checks/{name}.py couldn't load ({why})" for name, why in self.load_errors)
        raise UsageError(f"there is no check named `{only}`{broken}. Fix: use one of: {names}")


REGISTRY = Registry()
check = REGISTRY.check


def load_checks(registry: Registry = REGISTRY) -> list[tuple[str, str]]:
    """Import every module in health/checks; each registers its checks on import. A file that fails to
    import is noted with its error and the others still load."""
    import health.checks as package

    for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda m: m.name):
        try:
            importlib.import_module(f"health.checks.{info.name}")
        except (Exception, SystemExit) as exc:  # a broken file is one finding; the rest still run
            registry.load_errors.append((info.name, _last_line(exc)))
    return registry.load_errors


def _last_line(exc: BaseException) -> str:
    """The exception's last line, as a traceback ends, with its type kept when the message has several lines."""
    lines = [s for s in "".join(traceback.format_exception_only(exc)).splitlines() if s.strip()]
    last = lines[-1].strip() if lines else type(exc).__name__
    name = type(exc).__name__
    return last if last.startswith(name) or name + ":" in last else f"{name}: {last}"


def _crashed(c: Check, why: str) -> Finding:
    return Finding(
        id=c.id,
        area=c.area,
        level=c.level,
        status="fail",
        what=f"check crashed: {why}",
        where=f"the health check {c.id}",
        fix=f"run `make health ONLY={c.id}` again; if it still crashes, restore tools/health from git "
        "(it is Rekha's), and if it crashes after that, report this line to Rekha",
    )


def _outcome(findings: list[Finding]) -> Outcome:
    if any(f.status == "fail" for f in findings):
        return "fail"
    if any(f.status == "unknown" for f in findings):
        return "unknown"
    if findings and all(f.status == "na" for f in findings):
        return "na"
    return "passed"


def run_checks(repo: Repo, only: str | None = None, *, registry: Registry = REGISTRY) -> Report:
    findings: list[Finding] = []
    results: list[CheckResult] = []
    if only is None:
        for name, why in registry.load_errors:
            findings.append(
                Finding(
                    id=f"health.load-{name}",
                    area=RUNNER_AREA,
                    level=1,
                    status="fail",
                    what=f"a health check file couldn't load: {why}",
                    where=f"tools/health/checks/{name}.py",
                    fix="restore tools/health from git (it is Rekha's) or re-render the repo (`rekha render`)",
                )
            )
    for c in registry.select(only):
        path = list(sys.path)
        try:
            got = c.fn(repo)
            if not isinstance(got, list) or not all(isinstance(f, Finding) for f in got):
                raise TypeError(f"returned {type(got).__name__}, not a list of findings")
            got = [f if f.level is not None or c.level is None else replace(f, level=c.level) for f in got]
            if any(f.status in ("fail", "unknown") and f.level is None for f in got):
                raise TypeError("a failure needs a level: the check has none and neither has its finding")
        except RepoFileError as exc:
            status = "unknown" if isinstance(exc, CantCheck) else "fail"
            got = [Finding(c.id, c.area, c.level, status, exc.what, exc.where, exc.fix)]
            if c.level is None:  # no level to count it at: the check crashed, with the file's own fix
                findings.append(Finding(c.id, c.area, None, "fail", f"check crashed: {exc.what}", exc.where, exc.fix))
                results.append(CheckResult(c.id, c.area, c.level, "crashed"))
                continue
        except (Exception, SystemExit) as exc:  # one check's crash, or its exit, never stops the others
            findings.append(_crashed(c, _last_line(exc)))
            results.append(CheckResult(c.id, c.area, c.level, "crashed"))
            continue
        finally:
            sys.path[:] = path  # a repo tool may have put its folder first, and the next check imports too
        findings.extend(got)
        results.append(CheckResult(c.id, c.area, c.level, _outcome(got)))
    return Report(
        findings=worst_first(findings),
        passed_ids={r.id for r in results if r.outcome == "passed"},
        crashed_ids={r.id for r in results if r.outcome == "crashed"},
        results=results,
        only=only,
        load_failed=only is None and bool(registry.load_errors),
    )
