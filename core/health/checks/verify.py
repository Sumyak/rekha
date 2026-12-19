"""Level 2, Verified: `make verify` passes in this folder, inside its ten minutes, and nothing has it run less than it
should. And two trends that never change the level: verify getting slower, and hooks that are slow or stop too much.

The run is the one the owner would do by hand, once for every check that asks. Its exit code alone isn't taken for a
pass: the ladder logs each run, and a `make verify` that logged none ran something else. With --reuse-verify the
newest logged run that covers this commit can answer instead, when nothing has changed since.

A run that couldn't finish because Docker is off, or a folder that isn't set up, is `unknown`: nothing failed, and
nothing was shown to pass. Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Any

from health import gitread, proof, runlog
from health.model import Finding, Status
from health.registry import check
from health.repo import CantCheck, Completed, Repo, RepoFileError
from health.rulelist import CHECKLIB, decided, put_back

VERIFY_PASSES, BUDGET = "verify.passes", "verify.within-budget"
BUDGET_S = 600
LIMIT_S = 1800  # a run this long is stopped: three times what it may take
SHOWN = 3  # the slowest steps named

TREND, RUNS, SLOWER, NOISE_S = "speed.verify-trend", 10, 1.25, 5
COMMANDS = {"fast": "make verify-fast", "verify": "make verify", "full": "make verify-full"}

HOOK_SPEED, RECENT, ENOUGH, TOO_MANY = "speed.hooks", 200, 10, 0.20
# Section 05, "Where each rule runs": each hook's time, and when it runs in the owner's words.
HOOK_BUDGETS_MS = {
    "pre-tool-use": (1000, "before a command or an edit"),
    "post-tool-use": (2000, "after an edit"),
    "stop": (10000, "before the agent says it is done"),
}

# What tools/verify.py prints per step: `ok       unit-py  12.3s`, `FAILED   unit-py  12.3s  (exit 1). Stopped …`
_OK = re.compile(r"^ok\s+(\S+)\s+([\d.]+)s$")
_FAILED = re.compile(r"^FAILED\s+(\S+)\s+([\d.]+)s\s+\(exit (-?\d+)\)")
_RUNNING = re.compile(r"^running\s+(\S+): ")


def finding(id_: str, status: Status, what: str, where: str, fix: str, level: int | None = 2) -> Finding:
    return Finding(id_, id_.split(".")[0], level, status, what, where, fix)


def lasted(seconds: float) -> str:
    """`48 s`, `10 min 33 s`, and `1.5 s` under ten seconds."""
    if seconds < 10:
        return f"{seconds:.1f}".removesuffix(".0") + " s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{rest} s" if not minutes else f"{minutes} min" + (f" {rest} s" if rest else "")


# --- the run ---------------------------------------------------------------------------------------------------------


@dataclass
class Verify:
    """One verify run: what it was, how it ended, and what each step that passed took."""

    said: str  # "ran `make verify` …" or "reused the verify run of 14:02 at this commit"
    ok: bool
    seconds: float | None  # what the ladder logged for a `verify` run; None when it logged none
    steps: dict[str, float] = field(default_factory=dict)
    done: Completed | None = None  # None for a run read from the log


def _clean(repo: Repo) -> bool:
    """Nothing in the folder differs from the commit, by a git that hides nothing (`update-index --assume-unchanged`
    and --skip-worktree leave a changed file out of `git status`)."""
    status = gitread.git(repo, "status", "--porcelain", "--untracked-files=normal")
    listed = gitread.git(repo, "ls-files", "-v")
    if status is None or listed is None or status.strip():
        return False
    return all(entry.startswith("H ") for entry in listed.splitlines())


def reusable(repo: Repo) -> dict[str, Any] | None:
    """The newest logged run that covers `make verify` at this commit, if it passed on exactly these files. Only that
    one line is asked: an older pass never answers for a newer failure."""
    head = (gitread.git(repo, "rev-parse", "HEAD") or "").strip()
    covers = [x for x in runlog.lines(repo, runlog.VERIFY) if x.get("level") in ("verify", "full")]
    newest = next((x for x in reversed(covers) if head and x.get("head") == head), None)
    if newest is None or newest.get("ok") is not True or newest.get("dirty") is not False:
        return None
    return newest if _clean(repo) and not _hidden(repo) else None


def _hidden(repo: Repo) -> bool:
    """Whether a new file is left out of `git status` by anything but the repo's own .gitignore files (this computer's
    ignore list, `.git/info/exclude`): the logged run may not have had it."""
    others = gitread.git(repo, "ls-files", "--others", "--directory", "--exclude-per-directory=.gitignore")
    return others is None or bool(others.strip())


def _when(ts: object) -> str:
    try:
        at = datetime.fromisoformat(str(ts)).astimezone()
    except ValueError:
        return "an earlier time"
    return f"{at:%H:%M}" if at.date() == datetime.now().astimezone().date() else f"{at:%Y-%m-%d %H:%M}"


def _passed(repo: Repo, level: str) -> list[float]:
    """The seconds of each logged run of `level` that passed, oldest first. A run that failed stopped early."""
    timed = [x for x in runlog.lines(repo, runlog.VERIFY) if x.get("level") == level and x.get("ok") is True]
    return [s for x in timed if (s := runlog.number(x.get("seconds"))) is not None]


def verify(repo: Repo) -> Verify:
    def work() -> Verify:
        if repo.reuse_verify and (line := reusable(repo)):
            seconds = runlog.number(line.get("seconds")) if line["level"] == "verify" else None
            kind = "verify" if line["level"] == "verify" else "full verify"
            return Verify(f"reused the {kind} run of {_when(line.get('ts'))} at this commit", True, seconds)
        return _run(repo)

    return repo.once("verify", work)


def _run(repo: Repo) -> Verify:
    proof.python_of(repo)  # a folder that isn't set up can't be verified, and that is no failing test
    print("health: running `make verify`, which can take some minutes …", file=sys.stderr, flush=True)
    before = len(runlog.lines(repo, runlog.VERIFY))
    # health is itself started by make, whose flags (`-n`, `ONLY=…`) must not reach this one
    makes: dict[str, str | None] = {"MAKEFLAGS": None, "MFLAGS": None, "MAKELEVEL": None}
    makes |= {"GNUMAKEFLAGS": None, "MAKEFILES": None}  # more flags, and other makefiles read before the repo's
    done = repo.run(["make", "verify"], LIMIT_S, env=makes)
    if done.returncode == 127 and "make: not found" in done.stderr:
        raise CantCheck(
            "this computer",
            "`make` isn't installed here, so `make verify` couldn't be run",
            "install it (on a Mac, `xcode-select --install`), then run `make health` again",
        )
    said = done.stdout + "\n" + done.stderr
    if done.returncode != 0 and re.search(r"^NOT RUN  ", said, re.M):
        raise proof.database_off(said)
    logged = [x for x in runlog.lines(repo, runlog.VERIFY)[before:] if x.get("level") == "verify"]
    seconds = runlog.number(logged[-1].get("seconds")) if logged else None
    steps = {m.group(1): float(m.group(2)) for x in done.stdout.splitlines() if (m := _OK.match(x))}
    changed = "" if _clean(repo) else ", on this folder's files (some are not committed yet)"
    took = lasted(done.seconds if seconds is None else seconds)
    ok = done.returncode == 0 and not done.timed_out and bool(logged) and logged[-1].get("ok") is True
    return Verify(f"ran `make verify`: it passed in {took}{changed}", ok, seconds, steps, done)


@check(VERIFY_PASSES, "verify", 2)
def passes(repo: Repo) -> list[Finding]:
    run = verify(repo)
    if run.ok:
        return [finding(VERIFY_PASSES, "info", run.said, "make verify", "nothing to do")]
    assert run.done is not None  # only a run that passed is read from the log
    return [_why_failed(run.done)]


def _spoke(*said: list[str]) -> str:
    """ " (the last thing it said)", from the first of these that says something; make's own closing line is none."""
    for lines in said:
        spoken = [s for x in lines if (s := x.strip()) and not s.startswith("make: ***")]
        if spoken:
            return f" ({spoken[-1][:200]})"
    return ""


def _why_failed(done: Completed) -> Finding:
    again = "then run `make health` again"
    lines = done.stdout.splitlines()
    started = [m.group(1) for x in lines if (m := _RUNNING.match(x))]
    if done.timed_out:
        at = f" in its `{started[-1]}` step" if started else ""
        return finding(
            VERIFY_PASSES,
            "fail",
            f"`make verify` was stopped after {lasted(LIMIT_S)}, still running{at}",
            "make verify",
            "run `make verify` and watch that step: something in it never ends. Ask the agent to find it, " + again,
        )
    for n, text in enumerate(lines):
        if m := _FAILED.match(text):
            step = m.group(1)
            since = max((i for i, x in enumerate(lines[:n]) if _RUNNING.match(x)), default=-1)
            spoke = _spoke(lines[since + 1 : n], done.stderr.splitlines())
            return finding(
                VERIFY_PASSES,
                "fail",
                f"`make verify` fails at its `{step}` step{spoke}; the steps after it didn't run",
                "make verify",
                f"ask the agent to run `make verify`, read what `{step}` says and fix that (not the check), {again}",
            )
    if done.returncode == 0:
        return finding(
            VERIFY_PASSES,
            "fail",
            "`make verify` ended without an error but logged no run, so it isn't Rekha's verify that ran",
            "Makefile",
            "have the agent compare the `verify` lines of the Makefile and tools/verify.py with the first commit and "
            "put them back, " + again,
        )
    return finding(
        VERIFY_PASSES,
        "fail",
        f"`make verify` ended with exit code {done.returncode} before any step failed"
        + _spoke(done.stderr.splitlines(), lines),
        "make verify",
        f"run `make verify` and do what its last lines say, {again}",
    )


# --- what verify runs ------------------------------------------------------------------------------------------------

OWN, STEPS_FILE = "verify.own-settings", "tools/verify_steps.toml"
MUST_RUN = {"checks": "the rule checks", "unit-py": "the backend's tests"}
# Settings files their tool reads before, or instead of, the ones Rekha wrote (pyproject.toml's sections,
# frontend/vitest.config.ts and the rest), whatever folder they are in.
INSTEAD = re.compile(
    r"\.?pytest\.(ini|toml)|\.?ruff\.toml|pyrightconfig\.json|uv\.toml|(vite|vitest|playwright|eslint)\.config\.\w+|"
    r"vitest\.workspace\.\w+"
)
# The same, only when the file has such a section.
SECTIONS = {
    "tox.ini": re.compile(r"^\[pytest\]", re.M),
    "setup.cfg": re.compile(r"^\[tool:pytest\]", re.M),
    "pyproject.toml": re.compile(r"^\[+tool\.(pytest|ruff|pyright|uv)\b", re.M),
}
# What in a conftest.py decides which tests run, or how one that ran is counted.
STEERS = re.compile(
    r"\b(collect_ignore(?:_glob)?|pytest_(?:ignore_collect|collection_modifyitems|collection|deselected|runtestloop|"
    r"runtest_(?:protocol|call|makereport)|pyfunc_call|report_teststatus|sessionfinish|cmdline_main))\b"
)


@check(OWN, "verify", 2)
def own_settings(repo: Repo) -> list[Finding]:
    """`make verify` can pass and mean little: a step taken out of it, or a file that has it run fewer tests. One the
    owner decided (a decision names it) is theirs; the two steps everything rests on stay, decided or not."""
    out = []
    try:
        steps = tomllib.loads((repo.root / STEPS_FILE).read_text(encoding="utf-8"))["step"]
        there = {s["id"] for s in steps if "verify" in s["levels"]}
    except (OSError, ValueError, KeyError, TypeError):
        raise RepoFileError(STEPS_FILE, "the list of steps can't be read", put_back(repo, STEPS_FILE)) from None
    for step, said in MUST_RUN.items():
        if step not in there:
            what = f"`make verify` no longer runs {said} (its `{step}` step), so a pass says little"
            out.append(finding(OWN, "fail", what, STEPS_FILE, put_back(repo, STEPS_FILE)))
    files = repo.manifest.get("files") or {}
    for rel in repo.tool(CHECKLIB).all_files(repo.root):
        if rel.startswith((".claude/", ".worktrees/")):
            continue
        why = _changes_the_run(repo, rel, files.get(rel))
        if why and not decided(repo, rel):
            fix = (
                "have the agent delete it or take that part out; if you want it, have your yes recorded in a decision "
            )
            fix += f"that names {rel}"
            out.append(finding(OWN, "fail", why, rel, fix))
    return out


def _changes_the_run(repo: Repo, rel: str, entry: dict[str, Any] | None) -> str:
    name = rel.rpartition("/")[2]
    if entry is not None and (entry.get("kind") == "owned" or name != "conftest.py"):
        return ""  # Rekha's own, which `guards.owned-unchanged` compares
    if INSTEAD.fullmatch(name):
        return "its tool reads this file instead of the settings Rekha wrote, so `make verify` may check less"
    if name not in SECTIONS and name != "conftest.py":
        return ""
    data = (repo.root / rel).read_bytes()
    text = data.decode("utf-8", errors="replace")
    if name in SECTIONS:
        if SECTIONS[name].search(text):
            return "it has settings that are read instead of the ones Rekha wrote, so `make verify` may check less"
        return ""
    if entry is not None and repo.tool("tools/guard/pins.py").digest(data, entry.get("hash")) == entry.get("sha256"):
        return ""
    if m := STEERS.search(text):
        return f"its `{m.group(1)}` can leave tests out or change how they end, so `make verify` may pass without them"
    return ""


@check(BUDGET, "verify", 2)
def within_budget(repo: Repo) -> list[Finding]:
    run = verify(repo)
    if run.done is not None and run.done.timed_out:
        what = f"`make verify` takes more than {lasted(LIMIT_S)}; it should stay under {lasted(BUDGET_S)}"
        return [finding(BUDGET, "fail", what, "make verify", "fix the failure above first: the run never ended")]
    if not run.ok:
        what = "`make verify` didn't get to its end, so its time says nothing yet"
        return [finding(BUDGET, "na", what, "make verify", "fix the failing step first")]
    seconds = run.seconds
    if seconds is None:  # a full run answered: it does more, on several databases at once, so its time isn't verify's
        seconds = next(reversed(_passed(repo, "verify")), None)
    if seconds is None:
        what = "only a full verify run is logged here, so `make verify`'s own time isn't known"
        return [finding(BUDGET, "na", what, runlog.VERIFY, "run `make verify` once")]
    if seconds < BUDGET_S:
        return []
    slowest = sorted(run.steps.items(), key=lambda s: -s[1])[:SHOWN]
    named = ", ".join(f"{name} {lasted(s)}" for name, s in slowest)
    what = f"`make verify` took {lasted(seconds)}; it should stay under {lasted(BUDGET_S)}"
    what += f". Its slowest steps: {named}" if named else ""
    fix = "ask the agent to make the slowest step faster; a test that has to be slow gets `@pytest.mark.slow`, and "
    fix += "then runs only in `make verify-full`, not in `make verify` or CI"
    return [finding(BUDGET, "fail", what, "make verify", fix if named else "run `make verify` to see each step's time")]


# --- speed, as trends ------------------------------------------------------------------------------------------------


@check(TREND, "speed", None)
def verify_trend(repo: Repo) -> list[Finding]:
    out, compared = [], False
    for level, command in COMMANDS.items():
        times = _passed(repo, level)
        if len(times) < 2 * RUNS:
            continue
        compared = True
        was, now = median(times[-2 * RUNS : -RUNS]), median(times[-RUNS:])
        if now >= was * SLOWER and now - was >= NOISE_S:
            what = f"`{command}` got slower: {lasted(now)} in its last {RUNS} runs, {lasted(was)} in the {RUNS} before"
            fix = f"ask the agent to run `{command}` and say which step grew, and why"
            out.append(finding(TREND, "info", what, runlog.VERIFY, fix, None))
    if compared or out:
        return out
    what = f"too few verify runs are logged here to say whether they get slower (it takes {2 * RUNS})"
    return [finding(TREND, "na", what, runlog.VERIFY, "nothing to do: it shows once there are enough", None)]


@check(HOOK_SPEED, "speed", None)
def hooks(repo: Repo) -> list[Finding]:
    out, measured = [], False
    runs = runlog.from_sessions(repo)
    for hook, (budget, when) in HOOK_BUDGETS_MS.items():
        mine = [x for x in runs if x.get("hook") == hook and runlog.number(x.get("ms")) is not None][-RECENT:]
        if len(mine) < ENOUGH:
            continue
        measured = True
        ms = median(float(x["ms"]) for x in mine)
        if ms > budget:
            what = f"the check {when} takes {lasted(ms / 1000)} (it may take {lasted(budget / 1000)}), so agents wait"
            fix = "ask the agent to find what makes it slow; the hooks are Rekha's, so report it to Rekha as well"
            out.append(finding(HOOK_SPEED, "info", what, runlog.HOOKS, fix, None))
        blocked = [x for x in mine if x.get("decision") == "block"]
        if len(blocked) > len(mine) * TOO_MANY:
            rule, _ = Counter(str(x.get("rule") or "no rule named") for x in blocked).most_common(1)[0]
            what = (
                f"the check {when} stopped {len(blocked) / len(mine):.0%} of the last {len(mine)} (most often {rule})"
            )
            fix = "ask the agent why it keeps running into that rule; if the rule is right, a line in AGENTS.md that "
            fix += "says how to do it saves the tries"
            out.append(finding(HOOK_SPEED, "info", what, runlog.HOOKS, fix, None))
    if measured:
        return out
    what = "too few hook runs are logged here to say whether the hooks are slow"
    return [finding(HOOK_SPEED, "na", what, runlog.HOOKS, "nothing to do: it shows once agents have worked here", None)]
