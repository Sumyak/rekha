"""The planted tests' shared harness (section 05, "Every check must prove itself").

Each rule has a planted test in backend/tests/rules/planted/<rule slug>.py. It is three lines, and
the add-check skill writes them exactly as the render does:

    from tests.rules import harness
    def test_r_never_5_is_caught():
        harness.expect_broken("banned-api", "R-NEVER-5", harness.planted_banned_api("R-NEVER-5"))

`planted_<capability>(rule_id)` asks the capability's runner (tools/checks/<capability>.py) for a
breaking example of each of the rule's instances in tools/checks/<capability>.toml. `expect_broken`
writes the examples at their real paths, runs the check on them and expects it to fail with this
rule's message for every one, then removes them, pass or fail. An example that changes a file already there
(the profile, for doc-fresh's render-fresh) is planted in a copy of the repo instead (`in_copy`), and the check
runs there: the working tree is never changed, and `plant` never overwrites a file in it.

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


def _guardlib() -> Any:
    """tools/checks/guardlib.py, which builds the hook rules' examples (and the environment to run git in)."""
    _checklib()
    return importlib.import_module("guardlib")


@contextmanager
def plant(files: dict[str, str]) -> Iterator[list[str]]:
    """Write each file (a repo-relative path and its text), yield the paths, and remove the files and
    any folder made for them on the way out, even when the body fails. A file that already exists is
    never overwritten: that would destroy real work, so it stops here instead."""
    made: list[Path] = []
    folders: list[Path] = []
    try:
        for rel, text in files.items():
            path = ROOT / rel
            if path.exists() or path.is_symlink():
                raise FileExistsError(
                    f"{rel} already exists, so the planted example can't be written there. "
                    "Fix: if it is left over from a stopped run, delete it; otherwise choose another path."
                )
            missing = [p for p in reversed(path.parents) if not p.exists()]
            for folder in missing:
                folder.mkdir()
                folders.append(folder)
            path.write_text(text, encoding="utf-8")
            made.append(path)
        yield list(files)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        for folder in reversed(folders):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()


# What a copy of the repo leaves out: installed packages, caches and Rekha's own environments and logs.
COPY_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
COPY_SKIP_PATHS = {
    ".rekha/venvs",
    ".rekha/logs",
    "frontend/dist",
    "frontend/playwright-report",
    "frontend/test-results",
}


# What every check plants into the real tree (`plant` above, and the checks' own planted examples): a name that
# starts `_planted_`, `planted_` or `rekha_planted_`. Another test running at the same time may be creating or
# deleting one while a copy is made, and a copy never needs it: it writes its own files into the copy.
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
    replaced in the copy only), removed on the way out. For a planted example that has to change a file that
    exists: the check runs on the copy, and the working tree stays as it was."""
    with tempfile.TemporaryDirectory(prefix="rekha-planted-copy-") as tmp:
        copy = Path(tmp).resolve() / "repo"

        def skip(folder: str, names: list[str]) -> set[str]:
            rel = Path(folder).resolve().relative_to(ROOT.resolve()).as_posix()
            return {
                n
                for n in names
                if n in COPY_SKIP_DIRS
                or PLANTED_NAME.match(n)  # another planted example's file, there for a moment (verify-full's shards)
                or (n if rel == "." else f"{rel}/{n}") in COPY_SKIP_PATHS
            }

        copy_tree(copy, skip)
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
    """Plant `files`, run the capability's check, and expect exit 1 with every planted file reported
    as broken under `rule_id` (section 05's message: `<rule_id> broken in <path>...`). When an example changes
    a file that is there, all of them are planted in a copy of the repo and the check runs there."""
    assert files, f"{rule_id}: there is no planted example to write. Fix: give the rule an [[instance]]."
    if any((ROOT / rel).exists() or (ROOT / rel).is_symlink() for rel in files):
        with in_copy(files) as copy:
            paths = list(files)
            done = run_check(capability, rule_id, paths, copy)
    else:
        with plant(files) as paths:
            done = run_check(capability, rule_id, paths)
    shown = f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"
    assert done.returncode == 1, f"{rule_id}: the {capability} check should fail on the planted example.\n{shown}"
    assert done.stdout.startswith(f"{rule_id} broken in "), f"{rule_id}: the message isn't this rule's.\n{shown}"
    missed = [p for p in paths if not re.search(rf"^{re.escape(rule_id)} broken in {re.escape(p)}:", done.stdout, re.M)]
    assert not missed, f"{rule_id}: the check didn't catch {', '.join(missed)}.\n{shown}"


def planted(capability: str, rule_id: str) -> dict[str, Any]:
    """A breaking example for each of the rule's instances, built by the capability's runner from
    the instance's own data (so the example follows the rule when the rule changes). A file check's
    example is {path: text}; a hook rule's is {label: tool call}."""
    lib = _checklib()
    runner = lib.runner(capability)
    if hasattr(runner, "HOOK_ONLY"):
        try:
            instances = runner.instances(rule_id, ROOT)
        except lib.GuardMissing as e:
            raise AssertionError(f"{rule_id}: {e}") from None
        assert instances, (
            f"{rule_id} has nothing to plant for {capability}: it isn't in tools/guard/config.toml's rules, "
            "or the guard's settings list nothing for it. Fix: check the rule is active and its settings (the "
            "add-check skill says how)."
        )
    else:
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


# --- the rules plan 04's hook enforces -------------------------------------------------------------------------------

HOOK_TIMEOUT_S = 60
SESSION = "rekha-planted"  # `make health` leaves sessions with this name out of its counts


def _guard_is_here(root: Path) -> None:
    """Every render writes the guard (tools/guard/); without its hook the hook rules are neither enforced
    nor proved, so the planted test fails, never skips."""
    hook = root / "tools" / "guard" / "hook.py"
    assert hook.is_file(), (
        f"{hook.relative_to(root).as_posix()} is missing, so the guard's rules (R-GEN, R-MIGR, R-ASK and the "
        "owner's nevers) are neither enforced nor proved. Fix: restore it with `git checkout -- tools/guard`."
    )


@dataclass(frozen=True)
class Decision:
    """What the hook answered: `block` (exit 2, the message on stderr), `ask` (the owner is asked; the
    message is the reason) or `allow`. `rule` is the rule id the message starts with, if it does."""

    action: str
    rule: str | None
    message: str


def run_guard(tool_call: dict[str, Any], root: Path = ROOT) -> Decision:
    """Send a tool call (`{"tool_name": ..., "tool_input": {...}}`) through `tools/guard/hook.py pre-tool-use`
    as Claude Code would (a relative `file_path` is made absolute under `root`), and read the answer. The hook
    failing in any other way fails the test."""
    _guard_is_here(root)
    hook = root / "tools" / "guard" / "hook.py"
    tool_input = dict(tool_call.get("tool_input", {}))
    for key in ("file_path", "notebook_path"):
        if isinstance(tool_input.get(key), str) and not Path(tool_input[key]).is_absolute():
            tool_input[key] = str(root / tool_input[key])
    payload = {
        "hook_event_name": "PreToolUse",
        "session_id": SESSION,
        "cwd": str(root),
        **tool_call,
        "tool_input": tool_input,
    }
    done = subprocess.run(
        [sys.executable, str(hook), "pre-tool-use"],
        input=json.dumps(payload),
        cwd=root,
        env=_guardlib().git_free_env(),
        text=True,
        capture_output=True,
        timeout=HOOK_TIMEOUT_S,
        check=False,
    )
    shown = f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"

    def decision(action: str, message: str) -> Decision:
        found = _rule_id().match(message.strip())
        return Decision(action, found.group(0) if found else None, message.strip())

    if done.returncode == 2:
        return decision("block", done.stderr)
    assert done.returncode == 0, f"the guard's hook failed.\n{shown}"
    if not done.stdout.strip():
        return Decision("allow", None, "")
    try:
        answer = json.loads(done.stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        raise AssertionError(f"the guard's hook printed something that isn't an answer.\n{shown}") from None
    assert answer.get("permissionDecision") == "ask", f"the guard's hook answered something unexpected.\n{shown}"
    return decision("ask", str(answer.get("permissionDecisionReason", "")))


@contextmanager
def committed_scratch(paths: list[str]) -> Iterator[Path]:
    """A scratch repo outside this one with a copy of tools/guard/ and each of `paths` committed to the
    protected branch. The guard only refuses a change to a file that is already merged (R-MIGR), and this repo
    may have none, so the planted example is committed there. It holds no docs/decisions/: an ask-first item
    (R-ASK) planted there has no decision to grant it, whatever this branch's own decisions say."""
    _guard_is_here(ROOT)
    guard = ROOT / "tools" / "guard"
    config = tomllib.loads((guard / "config.toml").read_text(encoding="utf-8"))
    branch = (config.get("protected_branches") or ["main"])[0]
    with tempfile.TemporaryDirectory(prefix="rekha-planted-") as tmp:
        scratch = Path(tmp).resolve() / "repo"
        shutil.copytree(guard, scratch / "tools" / "guard", ignore=shutil.ignore_patterns("__pycache__"))
        for rel in paths:
            (scratch / rel).parent.mkdir(parents=True, exist_ok=True)
            (scratch / rel).write_text("a = 1\n", encoding="utf-8")
        env, settings = _guardlib().scratch_git(Path(tmp).resolve())
        for args in (["init", "-q", "-b", branch], ["add", "-A"], ["commit", "-qm", "planted"]):
            made = subprocess.run(
                ["git", *settings, *args], cwd=scratch, env=env, text=True, capture_output=True, check=False
            )
            assert made.returncode == 0, f"git {args[0]} failed in the scratch repo: {made.stderr}"
        yield scratch


def expect_guarded(capability: str, rule_id: str, calls: dict[str, Any]) -> None:
    """Send every planted call through the hook and expect `rule_id`'s block. Every call the hook let through
    (or another rule answered, or only asked about) is reported, not only the first.

    An `ask-gate` item waits for the owner's spoken yes (R034): without a decision that names it, the hook
    blocks it. The planted calls go to a scratch repo with no decisions, so an owner's real yes recorded on this
    branch (for the production settings, say) doesn't make the proof fail."""
    assert calls, f"{rule_id}: there is no planted example to send. Fix: check the guard's settings."
    want = "block"
    with ExitStack() as stack:
        root = ROOT
        if capability == "immutable-path":  # only a file already on the protected branch is refused
            root = stack.enter_context(committed_scratch(list(calls)))
        elif capability == "ask-gate":  # nothing grants it there
            root = stack.enter_context(committed_scratch([]))
        missed = []
        for label, call in calls.items():
            got = run_guard(call, root)
            if got.action != want or got.rule != rule_id:
                first = got.message.splitlines()[0] if got.message else ""
                by = f" by {got.rule}" if got.rule else ""
                missed.append(f"  {label}: expected a {want} by {rule_id}, got {got.action}{by}. {first}".rstrip())
    assert not missed, f"{rule_id}: the guard's hook didn't answer the planted call(s) as the rule says:\n" + "\n".join(
        missed
    )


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
