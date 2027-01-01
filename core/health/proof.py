"""The proofs that the repo's rules are enforced, taken from real runs (section 05, "Every check must prove itself").

    planted_tests(repo)   the rules' planted tests, run by the repo's own pytest
    evidence(repo, ids)   the tests named, run with the repo's test database (tools/verify.py --evidence)

Each says what ran and how it ended: a file that is there, or a run that ended 0, proves nothing by itself.
Each is run once, however many checks ask. Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
import tempfile
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

from health.repo import CantCheck, Repo, RepoFileError

Outcome = str  # "passed" | "failed" | "skipped" | "no-tool" (what its check uses isn't installed: nothing failed)
Triple = tuple[str, str, str]  # (rule id, capability, proof type)

TESTS_S, EVIDENCE_S = 900, 900
RESTORE = "put it back with `git checkout -- {path}`, or re-render the repo (`rekha render`)"
SETUP = "run `make setup`, then `make health` again"


@dataclass
class Proof:
    """How one rule's planted cases ended, and what was said about it."""

    outcome: Outcome
    detail: str = ""


def planted_dir(repo: Repo) -> str:
    return f"{repo.stack.RULE_TESTS}/planted"


# --- the planted tests -----------------------------------------------------------------------------------------------


def python_of(repo: Repo) -> str:
    """The repo's own Python, in a folder `make setup` has finished with. The Python alone doesn't show that: the
    `uv run` that starts health makes one in a fresh clone, and the rules on TypeScript then fail for want of
    its packages, not because a check is broken."""
    path = repo.root / ".venv" / "bin" / "python"
    if not path.exists() or any(not (repo.root / f / "node_modules").is_dir() for f in repo.node_folders()):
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
        folder = planted_dir(repo)
        shapes = repo.tool(f"{repo.stack.RULE_TESTS}/test_registry.py")
        with tempfile.TemporaryDirectory(prefix="rekha-health-") as tmp:
            junit = Path(tmp) / "planted.xml"
            # -P: a pytest.py in this folder isn't run instead of the installed one
            argv = [python, "-P", "-m", "pytest", "-q", folder, f"--junitxml={junit}", "-p", "no:cacheprovider"]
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
                    folder,
                    f"the planted tests didn't run ({why})",
                    "run `make test` and follow what it says first; if that works, "
                    + RESTORE.format(path=repo.stack.RULE_TESTS),
                ) from None
        ran: dict[str, list[ElementTree.Element]] = {}
        for case in tree.iter("testcase"):
            ran.setdefault(case.get("classname", ""), []).append(case)
        found: dict[tuple[str, str], Proof] = {}
        for path in sorted((repo.root / folder).glob("r_*.py")):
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
