"""The proofs that the repo's rules are enforced, taken from real runs (section 05, "Every check must prove itself").

    guard_planted(repo)   the guard's planted cases (tools/guard/planted.py), sent through the repo's own hook
                          scripts in a throwaway copy of the repo, so the Stop hook's case never breaks a file here
    planted_tests(repo)   backend/tests/rules/planted, run by the repo's own pytest
    evidence(repo, ids)   the tests named, run with the repo's test database (tools/verify.py --evidence)

Each says what ran and how it ended: a file that is there, or a run that ended 0, proves nothing by itself.
Each is run once, however many checks ask. Written by Rekha; standard library only.
"""

from __future__ import annotations

import contextlib
import re
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from health.repo import CantCheck, Repo, RepoFileError

Outcome = str  # "passed" | "failed" | "skipped" | "no-tool" (what its check uses isn't installed: nothing failed)
Triple = tuple[str, str, str]  # (rule id, capability, proof type)

HARNESS = "backend/tests/rules/harness.py"
PLANTED_DIR = "backend/tests/rules/planted"
GUARD_PLANTED = "tools/guard/planted.py"
HOOKS = ".claude/hooks"
COPY_S, PLANTED_S, TESTS_S, EVIDENCE_S = 120, 300, 900, 900
RESTORE = "put it back with `git checkout -- {path}`, or re-render the repo (`rekha render`)"
SETUP = "run `make setup`, then `make health` again"


@dataclass
class Proof:
    """How one rule's planted cases ended, and what was said about it."""

    outcome: Outcome
    detail: str = ""


@dataclass
class GuardRun:
    rules: dict[str, Proof] = field(default_factory=dict)
    broken: str | None = None  # the run itself failed: no rule's result can be trusted


# --- the guard's planted cases ---------------------------------------------------------------------------------------

_CAUGHT = re.compile(r"(R-[A-Z0-9-]+) caught all \d+ planted cases")
_MISSED = re.compile(r"(R-[A-Z0-9-]+) missed (\d+ of \d+) planted cases:")
_BARE = re.compile(r"(R-[A-Z0-9-]+) is in force here but has no planted case")
_SKIPPED = re.compile(r"skipped (R-[A-Z0-9]+(?:-[A-Z0-9]+)*)('s)?:? ?(.*)")


def read_guard_run(text: str) -> dict[str, Proof]:
    """planted.py's lines, as a result for each rule. A rule with a missed case failed, whatever else is said of it."""
    found: dict[str, Proof] = {}
    missing: str | None = None
    for line in text.splitlines():
        if missing and line.startswith("  - "):
            proof = found[missing]
            proof.detail = f"{proof.detail}; {line[4:]}" if proof.detail else line[4:]
            continue
        missing = None
        if m := _CAUGHT.match(line):
            found.setdefault(m.group(1), Proof("passed"))
        elif m := _MISSED.match(line):
            found[m.group(1)] = Proof("failed")
            missing = m.group(1)
        elif m := _BARE.match(line):
            found[m.group(1)] = Proof("skipped", "it is in force, but the guard's settings give it nothing to stop")
        elif m := _SKIPPED.match(line):
            rule = m.group(1)
            if rule not in found or found[rule].outcome == "passed":
                found[rule] = Proof("skipped", line.removeprefix("skipped "))
    return found


@contextlib.contextmanager
def scratch(repo: Repo) -> Iterator[Path]:
    """A copy of the repo, as the planted tests make one (the installed packages linked), with one commit on main:
    what is in the working folder now counts as merged there."""
    harness = repo.tool(HARNESS)
    with harness.in_copy({}) as copy:
        # a git with no settings but these and an empty template, so nothing of this computer's runs in the copy
        env: dict[str, str | None] = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        env |= dict.fromkeys(
            ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")
        )
        settings = ["-c", "user.name=health", "-c", "user.email=health@example.com"]
        for args in (
            ["init", "-q", "--template=", "-b", _main(repo)],
            ["add", "-A"],
            ["commit", "-q", "-m", "a copy for health"],
        ):
            done = repo.run(["git", *settings, *args], COPY_S, env=env, cwd=copy)
            if done.returncode != 0:
                raise CantCheck(
                    "git",
                    f"git couldn't make the copy of the repo the guard is tried in ({_last(done.stderr)})",
                    "check that `git --version` works in this terminal, then run `make health` again",
                )
        yield copy


def _main(repo: Repo) -> str:
    branches = repo.guard_config.get("protected_branches")
    return str(branches[0]) if isinstance(branches, list) and branches else "main"


def guard_planted(repo: Repo) -> GuardRun:
    """What the guard answers to each planted tool call, through the hook scripts Claude Code runs."""

    def work() -> GuardRun:
        if not (repo.root / GUARD_PLANTED).is_file():
            raise RepoFileError(GUARD_PLANTED, f"{GUARD_PLANTED} is missing", RESTORE.format(path=GUARD_PLANTED))
        with scratch(repo) as copy:
            env = {"CLAUDE_PROJECT_DIR": None}
            done = repo.script(GUARD_PLANTED, "--via", HOOKS, timeout=PLANTED_S, cwd=copy, env=env)
        rules = read_guard_run(done.stdout)
        if done.timed_out:
            return GuardRun(rules, f"it didn't finish in {PLANTED_S // 60} minutes")
        unexplained = done.returncode not in (0, 1) or (
            done.returncode == 1 and all(p.outcome == "passed" for p in rules.values())
        )
        if unexplained or not rules:
            return GuardRun(rules, _last(done.stderr) or f"it ended with exit code {done.returncode}")
        return GuardRun(rules)

    return repo.once("guard-planted", work)


# --- the planted tests -----------------------------------------------------------------------------------------------


def python_of(repo: Repo) -> str:
    """The repo's own Python, in a folder `make setup` has finished with. The Python alone doesn't show that: the
    `uv run` that starts health makes one in a fresh clone, and the rules on the frontend then fail for want of
    its packages, not because a check is broken."""
    path = repo.root / ".venv" / "bin" / "python"
    frontend = repo.root / "frontend"
    if not path.exists() or (frontend / "package.json").is_file() and not (frontend / "node_modules").is_dir():
        raise CantCheck("this folder", "the repo's tools aren't all installed here, so its tests can't be run", SETUP)
    return str(path)


def test_env(repo: Repo) -> dict[str, str | None]:
    """The variables the Makefile hands the tests: the database's name and ports, and the pinned pnpm on PATH."""
    import os

    tool = repo.tool("tools/worktree_env.py")
    env: dict[str, str | None] = dict(tool.with_tools({**os.environ, **tool.current()}))
    return env


def case_outcome(case: ElementTree.Element) -> Outcome:
    tags = {child.tag for child in case}
    return "failed" if tags & {"failure", "error"} else "skipped" if "skipped" in tags else "passed"


def planted_tests(repo: Repo) -> dict[tuple[str, str], Proof]:
    """(rule, capability) -> how its planted test ended, by what pytest says ran. A file whose test isn't the fixed
    three lines proves nothing, whatever it answers."""

    def work() -> dict[tuple[str, str], Proof]:
        python = python_of(repo)
        shapes = repo.tool("backend/tests/rules/test_registry.py")
        with tempfile.TemporaryDirectory(prefix="rekha-health-") as tmp:
            junit = Path(tmp) / "planted.xml"
            # -P: a pytest.py in this folder isn't run instead of the installed one
            argv = [python, "-P", "-m", "pytest", "-q", PLANTED_DIR, f"--junitxml={junit}", "-p", "no:cacheprovider"]
            done = repo.run(argv, TESTS_S, env=test_env(repo))
            try:
                tree = ElementTree.parse(junit)
            except (OSError, ElementTree.ParseError):
                why = (
                    f"it didn't finish in {TESTS_S // 60} minutes"
                    if done.timed_out
                    else _said(done.stdout, done.stderr)
                )
                raise RepoFileError(
                    PLANTED_DIR,
                    f"the planted tests didn't run ({why})",
                    "run `make test` and follow what it says first; if that works, "
                    + RESTORE.format(path="backend/tests/rules"),
                ) from None
        ran: dict[str, list[ElementTree.Element]] = {}
        for case in tree.iter("testcase"):
            ran.setdefault(case.get("classname", ""), []).append(case)
        found: dict[tuple[str, str], Proof] = {}
        for path in sorted((repo.root / PLANTED_DIR).glob("r_*.py")):
            rel = path.relative_to(repo.root).as_posix()
            try:
                capability, rule = shapes.three_lines(path, rel)
            except (AssertionError, SyntaxError):
                continue  # not a proof of anything: the rule it was for is reported as unproven
            cases = ran.get(rel.removesuffix(".py").replace("/", "."), [])
            outcomes = [case_outcome(c) for c in cases]
            if not cases:
                proof = Proof("skipped", f"{rel} was never run")
            elif "failed" in outcomes:
                missing = _not_installed(cases)
                proof = Proof("no-tool", missing) if missing else Proof("failed", _why(cases))
            elif "skipped" in outcomes:
                proof = Proof("skipped", _why(cases))
            else:
                proof = Proof("passed")
            found[rule, capability] = proof
        return found

    return repo.once("planted-tests", work)


def _not_installed(cases: list[ElementTree.Element]) -> str:
    """The check's own line when it stopped (exit 2, the data error) because a tool it uses isn't installed."""
    for case in cases:
        for child in case:
            said = (child.get("message") or "") + "\n" + (child.text or "")
            if re.search(r"\bexit 2\n", said) and (m := re.search(r"^.*isn't installed.*$", said, re.M)):
                return m.group().removeprefix("E ").strip()[:300]
    return ""


def _why(cases: list[ElementTree.Element]) -> str:
    for case in cases:
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                return _last((child.get("message") or "").split("\n")[0]) or child.tag
    return ""


# --- the tests a behaviour rule names --------------------------------------------------------------------------------

_LINE = re.compile(r"^(passed|failed|not found)\s+(\S.*)$")


def evidence(repo: Repo, ids: list[str]) -> dict[str, Outcome]:
    """Each test id: passed, failed or skipped (skipped, deselected or never collected), by a run of exactly those."""
    if not ids:
        return {}

    def work() -> dict[str, Outcome]:
        python_of(repo)
        done = repo.script("tools/verify.py", "--evidence", *ids, timeout=EVIDENCE_S)
        if "NOT RUN" in done.stderr or "NOT RUN" in done.stdout:
            raise database_off(done.stdout + done.stderr)
        found = dict.fromkeys(ids, "skipped")
        for line in done.stdout.splitlines():
            if (m := _LINE.match(line)) and m.group(2) in found:
                found[m.group(2)] = "skipped" if m.group(1) == "not found" else m.group(1)
        return found

    return repo.once("evidence:" + "\n".join(ids), work)


def database_off(said: str) -> CantCheck:
    """The tests' database didn't start: nothing failed, and nothing was shown to pass."""
    if "Docker isn't running" in said:
        return CantCheck(
            "Docker Desktop on this computer",
            "Docker isn't running, so the tests that need the database couldn't run (no test failed)",
            "open Docker Desktop, wait until it says it is running, then run `make health` again",
        )
    return CantCheck(
        "the test database on this computer",
        "the tests' database didn't start, so the tests that need it couldn't run (no test failed)",
        "run `make verify` to read why it didn't start, do what it says, then run `make health` again",
    )


def _last(text: str) -> str:
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    return lines[-1][:300] if lines else ""


def _said(*texts: str) -> str:
    return next((s for s in map(_last, reversed(texts)) if s), "it printed nothing")
