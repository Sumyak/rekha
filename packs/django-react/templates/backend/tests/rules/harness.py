"""The planted tests' shared harness (section 05, "Every check must prove itself").

Each rule has a planted test in backend/tests/rules/planted/<rule slug>.py. It is three lines, and
the add-check skill writes them exactly as the render does:

    from tests.rules import harness
    def test_r_never_5_is_caught():
        harness.expect_broken("banned-api", "R-NEVER-5", harness.planted_banned_api("R-NEVER-5"))

`planted_<capability>(rule_id)` asks the capability's runner (tools/checks/<capability>.py) for a
breaking example of each of the rule's instances in tools/checks/<capability>.toml. `expect_broken`
writes the examples at their real paths in a copy of the repo (`in_copy`), runs the check there and expects it to
fail with this rule's message for every one. The working tree is never changed, so two test runs at once in one
folder, or a lint beside them, never meet each other's examples.

The rules plan 04's hook enforces (`generated-path`, `immutable-path`, `ask-gate`) are planted as tool calls, not
files: `planted_<capability>(rule_id)` returns {label: tool call}, `run_guard(tool_call)` sends one through
`tools/guard/hook.py pre-tool-use` and returns its Decision, and `expect_guarded` expects the rule's block for
every call and reports each one the hook let through. An `ask-gate` item is blocked too (R034): the owner's yes
is spoken and recorded as a decision that names it, so the planted calls go through the hook in a scratch repo
with no decisions, where nothing grants them.

`wired(rule, entry, case)` marks a behaviour rule's wiring test (plan 08 T9): at High, each way in the rule
applies to has one for the blocked case, the allowed case and the boundary. Written by Rekha.
"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CHECKS = ROOT / "tools" / "checks"
TIMEOUT_S = 600


def _checklib() -> Any:
    """tools/checks/checklib.py, which knows the data files and the runners."""
    if str(CHECKS) not in sys.path:
        sys.path.insert(0, str(CHECKS))
    return importlib.import_module("checklib")


def _rule_id() -> re.Pattern[str]:
    """A rule id: the one grammar, tools/checks/registry.py's `RULE_ID`."""
    _checklib()
    return importlib.import_module("registry").RULE_ID


# What a copy of the repo leaves out: installed packages, caches and Rekha's own environments and logs.
COPY_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
COPY_SKIP_PATHS = {
    ".rekha/venvs",
    ".rekha/logs",
    "frontend/dist",
    "frontend/playwright-report",
    "frontend/test-results",
}
# What is installed, which a check runs from: the copy points at the repo's own.
COPY_LINKS = ("node_modules", "frontend/node_modules", ".venv", ".rekha/venvs")


# An example's name starts `_planted_`, `planted_` or `rekha_planted_`. A copy leaves out any that is in the working
# tree (one left behind, or another program's, there for a moment): it writes its own.
PLANTED_NAME = re.compile(r"^(_|rekha_)?planted_")


def copy_tree(copy: Path, skip: Any, tries: int = 3) -> None:
    """Copy the repo to `copy`. A file another process deletes between listing and reading it makes the copy fail
    (`shutil.Error` holding FileNotFoundError): that alone is tried again, from an empty folder, a few times."""
    for attempt in range(tries):
        try:
            shutil.copytree(ROOT, copy, ignore=skip, symlinks=True)
            return
        except shutil.Error as e:
            vanished = all(isinstance(err[2], str) and "No such file" in err[2] for err in e.args[0])
            if not vanished or attempt == tries - 1:
                raise
            shutil.rmtree(copy, ignore_errors=True)


@contextmanager
def in_copy(files: dict[str, str]) -> Iterator[Path]:
    """A copy of the repo in a temporary folder, with each of `files` written into it (a file that is there is
    replaced in the copy only), removed on the way out: the working tree stays as it was. The installed packages
    are linked, not copied."""
    with tempfile.TemporaryDirectory(prefix="rekha-planted-copy-") as tmp:
        copy = Path(tmp).resolve() / "repo"

        def skip(folder: str, names: list[str]) -> set[str]:
            rel = Path(folder).resolve().relative_to(ROOT.resolve()).as_posix()
            return {
                n
                for n in names
                if n in COPY_SKIP_DIRS
                or PLANTED_NAME.match(n)  # not this copy's
                or (n if rel == "." else f"{rel}/{n}") in COPY_SKIP_PATHS
            }

        copy_tree(copy, skip)
        for rel in COPY_LINKS:
            if (ROOT / rel).is_dir():
                (copy / rel).parent.mkdir(parents=True, exist_ok=True)
                (copy / rel).symlink_to(ROOT / rel, target_is_directory=True)
        for rel, text in files.items():
            path = copy / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        yield copy


def run_check(capability: str, rule_id: str, paths: list[str], root: Path = ROOT) -> subprocess.CompletedProcess[str]:
    """`tools/checks/run.py <capability> --rule <rule_id> <paths>`, as the repo's own checks run it, in `root`."""
    return subprocess.run(
        [sys.executable, str(root / "tools" / "checks" / "run.py"), capability, "--rule", rule_id, *paths],
        cwd=root,
        text=True,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )


def expect_broken(capability: str, rule_id: str, files: dict[str, str]) -> None:
    """Plant `files` in a copy of the repo, run the capability's check there, and expect exit 1 with every planted
    file reported as broken under `rule_id` (section 05's message: `<rule_id> broken in <path>...`)."""
    assert files, f"{rule_id}: there is no planted example to write. Fix: give the rule an [[instance]]."
    paths = list(files)
    with in_copy(files) as copy:
        done = run_check(capability, rule_id, paths, copy)
    shown = f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"
    assert done.returncode == 1, f"{rule_id}: the {capability} check should fail on the planted example.\n{shown}"
    assert done.stdout.startswith(f"{rule_id} broken in "), f"{rule_id}: the message isn't this rule's.\n{shown}"
    missed = [p for p in paths if not re.search(rf"^{re.escape(rule_id)} broken in {re.escape(p)}:", done.stdout, re.M)]
    assert not missed, f"{rule_id}: the check didn't catch {', '.join(missed)}.\n{shown}"


def planted(capability: str, rule_id: str) -> dict[str, Any]:
    """A breaking example for each of the rule's instances, built by the capability's runner from
    the instance's own data (so the example follows the rule when the rule changes): {path: text}, or for a check
    that compares with main {path: (text on main, text in the change)}."""
    lib = _checklib()
    runner = lib.runner(capability)
    # what the check runs (no waiting target), from this repo's own data files
    instances = lib.active_instances(capability, root=ROOT, rule=rule_id)
    assert instances, (
        f"{rule_id} has no [[instance]] in {lib.data_path(capability)}, so there is nothing to plant. "
        "Fix: add it (the add-check skill says how)."
    )
    found: dict[str, Any] = {}
    for n, instance in enumerate(instances, 1):
        for path, example in runner.planted(instance, n, ROOT).items():
            assert path not in found, f"{rule_id}: two instances plant the same file {path}."
            found[path] = example
    return found


# --- the checks that compare a change with main --------------------------------------------------------------------


@contextmanager
def changed_scratch(files: dict[str, tuple[str | None, str | None]]) -> Iterator[Path]:
    """A copy of the repo as a git repo of its own: main holds each file's first text (None: it isn't there yet), and
    the second is written over it, not committed. The copy has none of this branch's decisions, so an owner's real
    yes recorded here doesn't make the proof fail."""
    first = {path: before for path, (before, _) in files.items() if before is not None}
    with in_copy(first) as copy:
        shutil.rmtree(copy / "docs/decisions", ignore_errors=True)
        for path, (before, _) in files.items():
            if before is None:
                (copy / path).unlink(missing_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        who = ["-c", "user.name=planted", "-c", "user.email=planted@example.test"]
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qnm", "planted"]):
            made = subprocess.run(["git", *who, *args], cwd=copy, env=env, text=True, capture_output=True, check=False)
            assert made.returncode == 0, f"git {args[0]} failed in the scratch repo: {made.stderr}"
        for path, (_, after) in files.items():
            if after is None:
                (copy / path).unlink()
            else:
                (copy / path).parent.mkdir(parents=True, exist_ok=True)
                (copy / path).write_text(after, encoding="utf-8")
        yield copy


def expect_change_broken(capability: str, rule_id: str, files: dict[str, tuple[str | None, str | None]]) -> None:
    """Make the planted change in a scratch repo and expect the check to name every file of it."""
    assert files, f"{rule_id}: there is no planted example to write. Fix: give the rule an [[instance]]."
    with changed_scratch(files) as copy:
        done = run_check(capability, rule_id, [], copy)
    shown = f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"
    missed = [p for p in files if not re.search(rf"^{re.escape(rule_id)} broken in {re.escape(p)}:", done.stdout, re.M)]
    assert not missed, f"{rule_id}: the {capability} check didn't catch {', '.join(missed)}.\n{shown}"


# --- wiring tests at High (plan 08 T9) -------------------------------------------------------------------------------

WIRED_CASES = ("blocked", "allowed", "boundary", "retried")
WAY_IN = re.compile(r"(endpoint|job|later|event|command):\S.*")


def wired(rule: str, entry: str, case: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Marks a test as one of a behaviour rule's wiring tests: it goes through the real way in `entry` (a name
    tools/context_stack.py's ways_in gives: `job:reminders.send_due`, `endpoint:POST /api/reminders/{id}/send`)
    for one case of the rule, `blocked`, `allowed`, `boundary` (or `retried`). tools/checks/rule_test.py reads
    the mark, so at High every entry point has its three cases:

        @harness.wired("R-NEVER-9", entry="job:reminders.send_due", case="blocked")
        def test_r_never_9_wired_job_blocked(run_job, fake_sms, clock): ...

    The test itself runs as it is; the mark is `rekha_wired` on the function. The mark alone proves nothing, so
    rule_test.py reads the test too: it calls the way in it names, in its own body (`run_job("reminders.send_due")`,
    or the route's method on `client` / `client_as(role)` with the path written out), it has one mark, it asserts
    something, and nothing keeps pytest from running it."""
    if not _rule_id().fullmatch(rule):
        raise ValueError(f"`{rule}` isn't a rule id. Fix: name the rule as docs/rules.md does, like R-NEVER-9.")
    if not WAY_IN.fullmatch(entry):
        raise ValueError(
            f"`{entry}` isn't a way in. Fix: name it as `make context` lists it, like job:reminders.send_due or "
            "endpoint:POST /api/reminders/{id}/send."
        )
    if case not in WIRED_CASES:
        raise ValueError(f"`{case}` isn't a case. Fix: use one of {', '.join(WIRED_CASES)}.")

    def mark(test: Callable[..., Any]) -> Callable[..., Any]:
        test.rekha_wired = (rule, entry, case)  # type: ignore[attr-defined]
        return test

    return mark


def __getattr__(name: str) -> Callable[[str], dict[str, str]]:
    """`planted_banned_api(rule_id)` is `planted("banned-api", rule_id)`, for every capability."""
    if name.startswith("planted_") and re.fullmatch(r"[a-z][a-z0-9_]*", name):
        capability = name.removeprefix("planted_").replace("_", "-")
        return lambda rule_id: planted(capability, rule_id)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
