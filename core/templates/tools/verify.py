#!/usr/bin/env python3
"""The verify ladder: run the steps in tools/verify_steps.toml for one level, in order. A step
that fails stops the tests after it, not the quick steps: one run names everything they find.

    tools/verify.py --fast         changed files only; under a minute (hooks, pre-push)
    tools/verify.py                everything a PR needs (CI)
    tools/verify.py --full         verify plus browser and slow tests, tests in parallel shards
    tools/verify.py --full --without STEP   all of --full but one step
    tools/verify.py --only lint    one step or group by name, whatever the level
    tools/verify.py --tests A B    only these tests: files, folders or test ids (make test ONLY="A B";
                                   a browser test's file runs in the browser)
    tools/verify.py --fast --only lint --files A B   only these files (the pre-commit hook's staged files)
    tools/verify.py --evidence <test id> [<test id> ...]   run exactly these tests (tools/plan.py calls it)

Each step is a command (an argv list, never a shell string). Prints each step's time and appends
one line per run to .rekha/logs/verify.jsonl. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STEPS_FILE = ROOT / "tools" / "verify_steps.toml"
LOG_FILE = ROOT / ".rekha" / "logs" / "verify.jsonl"
MAX_SHARDS = 4
TESTS = {"unit", "e2e", "slow"}  # the groups that take long: not started once a step has failed

sys.path.append(str(Path(__file__).resolve().parent))
import stack  # noqa: E402
import worktree_env  # noqa: E402

# --- reading the steps ------------------------------------------------------------------------


def load_steps(path: Path = STEPS_FILE) -> list[dict[str, Any]]:
    steps = tomllib.loads(path.read_text(encoding="utf-8")).get("step", [])
    seen: set[str] = set()
    for step in steps:
        for key in ("id", "run", "levels", "paths"):
            if key not in step:
                raise SystemExit(f"{path}: a step has no `{key}`. Fix: add it.")
        if step["id"] in seen:
            raise SystemExit(f"{path}: step id {step['id']!r} is used twice. Fix: give each step its own id.")
        seen.add(step["id"])
    return steps


# --- which files changed ------------------------------------------------------------------------


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, errors="surrogateescape", capture_output=True, check=False)
    return done.stdout if done.returncode == 0 else ""


def changed_files(base: str | None = None) -> list[str]:
    """Files changed since the merge base with origin/main (or `base`), plus uncommitted and new files."""
    ref = base
    if ref is None:
        for candidate in ("origin/main", "main"):
            if _git("rev-parse", "--verify", "-q", candidate).strip():
                ref = _git("merge-base", "HEAD", candidate).strip() or candidate
                break
    # -z: without it git writes a name in another script (or with a quote in it) as numbers in quotes
    names = set(_git("diff", "--name-only", "-z", ref or "HEAD").split("\0"))
    names |= set(_git("ls-files", "-m", "-o", "--exclude-standard", "-z").split("\0"))
    return sorted(n for n in names if n and (ROOT / n).exists())


def changed_against_main() -> list[str] | None:
    """Every path that differs from main, for the steps `when_changed` holds back: files changed since the
    merge base with origin/main (or main), uncommitted and new ones too. Unlike `changed_files`, a deleted file
    counts, and a moved one counts under both names (git would show a rename under its new name only): taking
    a file away from what a step covers is a change to it. None when git can't say (no repository, no main to
    compare with, a git command failing): unknown is never "nothing changed"."""

    def git(*args: str) -> list[str] | None:
        try:
            done = subprocess.run(["git", *args], cwd=ROOT, errors="surrogateescape", capture_output=True, check=False)
        except OSError:
            return None
        return re.split(r"[\0\n]", done.stdout) if done.returncode == 0 else None

    ref = None
    for candidate in ("origin/main", "main"):
        if git("rev-parse", "--verify", "-q", f"{candidate}^{{commit}}"):
            base = git("merge-base", "HEAD", candidate)
            # no shared history (a shallow clone): compare with its tip
            ref = base[0] if base and base[0] else candidate
            break
    if ref is None:
        return None
    lists = [
        git("diff", "--name-only", "--no-renames", "-z", ref),  # committed, staged and unstaged, against main
        git("ls-files", "-o", "--exclude-standard", "-z"),  # new files git doesn't track yet
    ]
    if any(found is None for found in lists):
        return None
    return sorted({name for found in lists for name in found or [] if name})


def _glob_regex(pattern: str) -> re.Pattern[str]:
    """`**` crosses folders, `*` and `?` stay inside one; `**/` may match nothing."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def matches(path: str, patterns: list[str]) -> bool:
    return any(_glob_regex(p).match(path) for p in patterns)


def matched_files(files: list[str], patterns: list[str]) -> list[str]:
    return [f for f in files if matches(f, patterns)]


# --- tests, in parts --------------------------------------------------------------------------


def fast_test_targets(files: list[str]) -> list[str]:
    """The test folders a fast run needs of the side that holds the modules: the changed modules, or the whole side
    if its shared code changed."""
    side = f"{stack.MODULES.split('/')[0]}/"
    mine = [f for f in files if f.startswith(side)]
    if not mine:
        return []
    modules: list[str] = []
    for f in mine:
        m = re.match(rf"{re.escape(stack.MODULES)}/([^/]+)/", f)
        if not m:
            return [side.rstrip("/")]
        target = f"{stack.MODULES}/{m.group(1)}"
        if target not in modules:
            modules.append(target)
    return sorted(modules)


def split_shards(files: list[str], count: int) -> list[list[str]]:
    """Spread files over `count` parts, round robin, so a run's parts are about equal."""
    parts: list[list[str]] = [[] for _ in range(count)]
    for i, f in enumerate(sorted(files)):
        parts[i % count].append(f)
    return parts


def shard_env(folder: str, index: int) -> dict[str, str]:
    """The environment for shard `index`: its own database name, the worktree's one Postgres (on the
    port set in the shell, if one is)."""
    base = worktree_env.current(folder)
    own = worktree_env.derive(f"{folder}-shard-{index}")
    return {"APP_DB_NAME": own.db_name, "APP_DB_PORT": base["APP_DB_PORT"], "APP_WEB_PORT": base["APP_WEB_PORT"]}


def collected() -> list[str]:
    """What pytest calls a test file here, from its own setting: a list of our own would leave out, without a word,
    the files of somebody who added a pattern there."""
    try:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        project = {}
    names = project.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("python_files")
    if names is None:
        return ["test_*.py", "*_test.py"]  # pytest's default
    return names.split() if isinstance(names, str) else list(names)


def test_files(step: dict[str, Any]) -> list[str]:
    """The test files pytest collects in the step's folders, and the planted tests."""
    patterns = step.get("shard_files") or [
        *(f"{folder}**/{name}" for folder in step.get("tests", []) for name in collected()),
        f"{stack.RULE_TESTS}/planted/r_*.py",
    ]
    tops = {ROOT / folder for folder in step.get("tests", [])}
    found = {p.relative_to(ROOT).as_posix() for top in tops if top.is_dir() for p in top.rglob("*.py")}
    return sorted(matched_files(sorted(found), patterns))


# --- running ---------------------------------------------------------------------------------


def base_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(worktree_env.current())
    return worktree_env.with_tools(env)  # the pinned pnpm `make setup` installed, first on PATH


@contextmanager
def alone(what: str) -> Iterator[None]:
    """One run at a time in this folder: a second one waits here, and says so. The lock goes with the process, so
    a run that is stopped never leaves it behind."""
    path = LOG_FILE.parent / f"{what}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"waiting  {what}: another run in this folder is at it now; this one goes on after it.", flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def ensure_db() -> tuple[bool, str]:
    """Whether the database is up, and what the setup script said (shown as it came, and read for the reason)."""
    with alone("database"):
        done = subprocess.run(
            [sys.executable, "-P", str(ROOT / "tools" / "setup.py"), "--db-only"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    print(done.stdout, end="", flush=True)
    print(done.stderr, end="", file=sys.stderr, flush=True)
    return done.returncode == 0, done.stdout + done.stderr


def not_run_message(step_id: str, said: str, command: str) -> str:
    """Why a step that needs the database didn't run, in words that don't read as a failing test."""
    if "Docker isn't running" in said:
        return (
            f"NOT RUN  {step_id}: Docker isn't running, so the database can't start. This is not a failing test. "
            f"Fix: open Docker Desktop, wait until it says it is running, then run `{command}` again."
        )
    return (
        f"NOT RUN  {step_id}: the database didn't start, so its tests didn't run. This is not a failing test. "
        f"Fix: read the message above, then run `{command}` again."
    )


def _missing(tool: str) -> str:
    what = " (it installs the pinned pnpm, and says what's missing if it can't)" if tool == "pnpm" else ""
    return f"Can't run `{tool}`: it isn't installed. Fix: run `make setup`{what}, then try again.\n"


def run_command(argv: list[str], cwd: str, env: dict[str, str]) -> int:
    try:
        return subprocess.run(argv, cwd=ROOT / cwd, env=env, check=False).returncode
    except FileNotFoundError:
        print(_missing(argv[0]), end="", file=sys.stderr)
        return 127


_browsed: list[str] = []  # the folders in which this command has run Playwright


def run_browser(argv: list[str], cwd: str, env: dict[str, str]) -> int:
    """One run of Playwright, which empties test-results when it starts. What an earlier run of this same command left
    there, screenshots and traces, is put back beside what this one leaves."""
    results, again = ROOT / cwd / "test-results", cwd in _browsed
    _browsed.append(cwd)
    if not again or results.is_symlink() or not results.is_dir():
        return run_command(argv, cwd, env)
    logs = ROOT / ".rekha/logs"  # git ignores it: a run that is stopped leaves its files there
    logs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=logs, prefix="browser-") as kept:
        before = results.rename(Path(kept, "before"))
        try:
            return run_command(argv, cwd, env)
        finally:
            # A name that starts with a dot is Playwright's or the sign-ins', which ended with that run's database.
            for file in sorted(before.rglob("*")):
                inside = file.relative_to(before)
                if file.is_file() and not inside.parts[0].startswith(".") and not (results / inside).exists():
                    with suppress(OSError):  # where this run has a file, the other had a folder
                        (results / inside).parent.mkdir(parents=True, exist_ok=True)
                        file.rename(results / inside)


def at_once() -> int:
    """How many commands run side by side: one for each processor, with 4 GB of memory each, and four at most."""
    try:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (AttributeError, OSError, ValueError):
        memory = 8.0
    return max(1, min(MAX_SHARDS, os.cpu_count() or 1, round(memory / 4)))


Job = tuple[list[str], str, dict[str, str], bool]  # the command, its folder, its environment, whether it goes first


def side_by_side(jobs: list[Job], workers: int) -> Iterator[tuple[int, float, str]]:
    """Run the jobs, `workers` at a time, and give each one's exit code, seconds and output in the jobs' order, as
    soon as it and the ones before it are done. Each job's output is kept whole, so two failures never mix. Nobody
    would see a question one of them asks, so they have no keyboard: it fails at once."""
    started: list[subprocess.Popen[bytes]] = []

    def one(job: Job) -> tuple[int, float, str]:
        argv, cwd, env, _ = job
        began = time.monotonic()
        with tempfile.TemporaryFile() as out:
            try:
                process = subprocess.Popen(
                    argv, cwd=ROOT / cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out
                )
                started.append(process)
                code = process.wait()
            except FileNotFoundError:
                code = 127
                out.write(_missing(argv[0]).encode())
            out.seek(0)
            said = out.read().decode(errors="replace")
        return code, time.monotonic() - began, said

    pool = ThreadPoolExecutor(workers)
    try:
        order = sorted(range(len(jobs)), key=lambda i: not jobs[i][3])
        running = {i: pool.submit(one, jobs[i]) for i in order}
        for i in range(len(jobs)):
            yield running[i].result()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # stopped early: what hasn't started never does,
        for process in started:  # and what runs is stopped too
            if process.poll() is None:
                process.terminate()
        pool.shutdown()


def run_sharded(step: dict[str, Any], env: dict[str, str]) -> int:
    files = test_files(step)
    count = min(at_once(), len(files))
    if count <= 1:
        return run_command(step["run"], step.get("cwd", "."), env)
    jobs: list[Job] = [
        ([*step["run"], *part], step.get("cwd", "."), {**env, **shard_env(ROOT.name, i)}, False)
        for i, part in enumerate(split_shards(files, count))
    ]
    bad, why = 0, ""
    for i, (code, took, said) in enumerate(side_by_side(jobs, count), 1):
        print(f"part {i} of {count} of {step['id']}  {took:.1f}s\n{said.rstrip()}", flush=True)
        if code not in step.get("ok_codes", [0]) and not bad:
            bad, why = code, f"part {i} failed: {(said.strip().splitlines() or ['it said nothing'])[-1]}"
    if bad:  # last, since a part that passed may have come after it
        print(why, flush=True)
    return bad


def is_quick(step: dict[str, Any]) -> bool:
    """A step that only reads the code: no tests, no database, no servers of its own."""
    return step.get("group") not in TESTS and not step.get("db") and not step.get("alone")


def in_ci() -> bool:
    """A CI job (GitHub Actions sets CI=true): every step of the level runs, `when_changed` or not."""
    return os.environ.get("CI", "").lower() not in ("", "0", "false", "no")


def plan(
    steps: list[dict[str, Any]],
    level: str,
    only: str | None,
    files: list[str] | None,
    changed: list[str] | None = None,
) -> list[tuple[dict[str, Any], str | None]]:
    """(step, why it is skipped or None) for every step this run considers, in order. `changed` (the paths
    that differ from main) skips a step whose `when_changed` names this level when none of them is its; None
    (a CI job, or git can't say what changed) skips none."""
    out: list[tuple[dict[str, Any], str | None]] = []
    for step in steps:
        if only is not None:
            if only not in (step["id"], step.get("group")):
                continue
        elif level not in step["levels"]:
            continue
        missing = [n for n in step.get("needs", []) if not (ROOT / n).exists()]
        if missing:
            out.append((step, f"{', '.join(missing)} isn't there"))
        elif files is not None and not matched_files(files, step["paths"]):
            out.append((step, "no changed file matches"))
        elif (
            only is None
            and changed is not None
            and level in step.get("when_changed", [])
            and not matched_files(changed, step["paths"])
        ):
            out.append((step, "nothing it covers changed against main"))
        else:
            out.append((step, None))
    return out


def _relative_to(files: list[str], cwd: str) -> list[str]:
    """Paths as the command (run in `cwd`) sees them."""
    if cwd in ("", "."):
        return files
    return [f[len(cwd) + 1 :] or "." for f in files if f"{f}/".startswith(cwd + "/")]


def command_for(step: dict[str, Any], level: str, files: list[str] | None) -> list[str]:
    """The step's argv. A `per_file` step gets the changed files that match its paths in a fast run
    and its `targets` otherwise; a `scope = "modules"` step gets the changed modules' test folders."""
    argv = list(step["run"])
    cwd = step.get("cwd", ".")
    if step.get("per_file"):
        if level == "fast" and files is not None:
            argv += _relative_to(matched_files(files, step["paths"]), cwd)
        else:
            argv += step.get("targets", [])
    if level == "fast" and files is not None and step.get("scope") == "modules":
        argv += _relative_to(fast_test_targets(files), cwd)
    return argv


def head() -> str:
    return _git("rev-parse", "HEAD").strip()


def uncommitted() -> bool:
    """Whether the tree has changes git hasn't committed: changed, staged or new files (ignored ones aside).
    True too when git can't say (no repository, or `git status` fails): only a tree git calls clean is clean."""
    done = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return done.returncode != 0 or bool(done.stdout.strip())


def log_run(level: str, seconds: float, ok: bool, dirty: bool) -> None:
    """One line per run (plan 06 reads them). `dirty`: the tree had uncommitted changes when the run started
    or ended, so a pass says nothing about the commit alone (plan 08 T0)."""
    line = {
        "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": level,
        "seconds": round(seconds, 1),
        "ok": ok,
        "head": head(),
        "dirty": dirty,
    }
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError as e:  # a full disk: what the checks said still stands
        print(f"verify: this run isn't in {LOG_FILE.relative_to(ROOT)} ({e}).", file=sys.stderr)


# --- evidence: the tests a feature plan claims pass (plan 08 T10) -------------------------------------------


def _without_marker(argv: list[str]) -> list[str]:
    """The unit step's command without pytest's `-m <expression>`: evidence runs exactly the ids it is given.
    Only what comes after `pytest` is pytest's (`python -m pytest` keeps its own `-m`)."""
    start = next((i + 1 for i, arg in enumerate(argv) if Path(arg).name == "pytest"), 0)
    out, skip = argv[:start], False
    for arg in argv[start:]:
        if skip:
            skip = False
        elif arg == "-m":
            skip = True
        elif not (arg.startswith("-m") and not arg.startswith("--")):
            out.append(arg)
    return out


def _address(node_id: str) -> tuple[str, str]:
    """(classname, name) as pytest's JUnit file writes them for a test id."""
    path, bracket, params = node_id.partition("[")
    names = path.split("::")
    names[0] = re.sub(r"\.py$", "", names[0].replace("/", "."))
    names[-1] += bracket + params
    return ".".join(names[:-1]), names[-1]


def _results(junit: Path, ids: list[str]) -> dict[str, str]:
    """Each id: "passed" when every case it names ran and passed, "failed" when one failed or erred, and
    "not found" otherwise: not collected, not run, skipped (an expected failure is a skip too)."""
    cases: list[tuple[str, str, str]] = []
    try:
        tree = ElementTree.parse(junit)
    except (OSError, ElementTree.ParseError):
        tree = None
    for case in tree.iter("testcase") if tree is not None else []:
        tags = {child.tag for child in case}
        outcome = "failed" if tags & {"failure", "error"} else "not found" if "skipped" in tags else "passed"
        cases.append((case.get("classname", ""), case.get("name", ""), outcome))
    out: dict[str, str] = {}
    for node_id in ids:
        classname, name = _address(node_id)
        mine = [
            o for c, n, o in cases if c == classname and (n == name or ("[" not in name and n.startswith(name + "[")))
        ]
        if not mine or "not found" in mine and "failed" not in mine:
            out[node_id] = "not found"
        else:
            out[node_id] = "failed" if "failed" in mine else "passed"
    return out


def _named_results(junit: Path, ids: list[str]) -> dict[str, str]:
    """The same for a test named by its words, `a.test.ts::refuses a late order`, as Vitest and Node write them: with
    the words of its groups in front or without (`orders > refuses a late order`). A table's title as it is written,
    `late: %s`, stands for all its rows."""
    cases: list[tuple[str, str]] = []
    try:
        tree = ElementTree.parse(junit)
    except (OSError, ElementTree.ParseError):
        tree = None

    def read(node: ElementTree.Element, groups: list[str]) -> None:
        for child in node:
            if child.tag == "testcase":
                tags = {c.tag for c in child}
                outcome = "failed" if tags & {"failure", "error"} else "not found" if "skipped" in tags else "passed"
                cases.append((" > ".join([*groups, child.get("name", "")]), outcome))
            elif child.tag in ("testsuite", "testsuites"):
                name = child.get("name", "")
                read(child, [*groups, name] if name and not name.endswith(FILE_ENDINGS) else groups)

    if tree is not None:
        read(tree.getroot(), [])
    out: dict[str, str] = {}
    for node_id in ids:
        words = (".*" if PLACE.fullmatch(part) else re.escape(part) for part in PLACE.split(node_id.partition("::")[2]))
        wanted = re.compile(rf"(?:.* > )?{''.join(words)}", re.S)
        mine = [o for name, o in cases if wanted.fullmatch(name)]
        out[node_id] = "not found" if not mine or "not found" in mine and "failed" not in mine else min(mine)
    return out


PLACE = re.compile(r"(%[sdifjoOc#$]|\$\w[\w.]*)")  # where a table's title takes the values of a row
FILE_ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs")


def _junit_args(runner: str, junit: Path) -> list[str]:
    return {
        "pytest": [f"--junitxml={junit}"],
        "vitest": ["--reporter=junit", f"--outputFile={junit}"],
        "node": ["--test-reporter=junit", f"--test-reporter-destination={junit}"],
    }[runner]


def _run_ids(step: dict[str, Any], ids: list[str], env: dict[str, str]) -> tuple[int, dict[str, str], str]:
    """Run `ids`, all of this step's: pytest gets the ids, and the others one file, whose results are read by name."""
    runner, cwd = step.get("runner", "pytest"), step.get("cwd", ".")
    argv = _without_marker(list(step["run"])) if runner == "pytest" else list(step["run"])
    with tempfile.TemporaryDirectory(prefix="rekha-evidence-") as tmp:
        junit = Path(tmp) / "evidence.xml"
        asked = ids if runner == "pytest" else sorted({i.partition("::")[0] for i in ids})
        argv += [*_junit_args(runner, junit), *_relative_to(asked, cwd)]
        try:
            done = subprocess.run(argv, cwd=ROOT / cwd, env=env, text=True, capture_output=True, check=False)
        except FileNotFoundError:
            missing = f"Can't run `{argv[0]}`: it isn't installed. Fix: run `make setup`."
            return 127, dict.fromkeys(ids, "not found"), missing
        found = _results(junit, ids) if runner == "pytest" else _named_results(junit, ids)
        return done.returncode, found, done.stdout + done.stderr


def evidence(ids: list[str]) -> int:
    """Run exactly `ids` with their step's command, database and settings; print each as passed, failed or
    not found, and exit 0 only when every one passed. pytest's exit 5 (nothing collected) is no pass here."""
    steps = load_steps()
    unit = next((s for s in steps if s.get("group") == "unit"), None)
    if unit is None:
        print("tools/verify_steps.toml has no unit tests step. Fix: re-render the repo.", file=sys.stderr)
        return 2
    by_step: dict[str, list[str]] = {}
    for node_id in ids:
        by_step.setdefault(_side(node_id.partition("::")[0], steps) or unit["id"], []).append(node_id)
    env = base_env()
    found: dict[str, str] = {}
    said: list[str] = []
    for step in steps:
        mine = by_step.get(step["id"], [])
        if not mine:
            continue
        if step.get("runner", "pytest") == "playwright":
            found |= dict.fromkeys(mine, "not found")
            continue
        db_up, why = ensure_db() if step.get("db") else (True, "")
        if not db_up:
            print(f"evidence: {not_run_message(step['id'], why, 'the same command')}", file=sys.stderr)
            for node_id in ids:
                print(f"{'not found':<10} {node_id}")
            return 1
        if step.get("runner", "pytest") == "pytest":
            code, results, text = _run_ids(step, mine, env)
            # a usage error (an id pytest can't find) stops the whole run: run each id alone, so one can't hide the rest
            alone_ = [[i] for i in mine] if code == 4 and len(mine) > 1 else []
        else:  # a file at a time: two files may have a test of the same name
            results, text = {}, ""
            files = sorted({i.partition("::")[0] for i in mine})
            alone_ = [[i for i in mine if i.partition("::")[0] == f] for f in files]
        found |= results
        said.append(text)
        for part in alone_:
            _, results, text = _run_ids(step, part, env)
            found |= results
            said.append(text)
    for node_id in ids:
        print(f"{found[node_id]:<10} {node_id}")
    if any(v != "passed" for v in found.values()):
        tail = "\n".join(said).strip().splitlines()[-40:]
        print("\nthe tests said (the last lines):\n" + "\n".join(f"  {line}" for line in tail))
        return 1
    return 0


def _side(name: str, steps: list[dict[str, Any]]) -> str | None:
    """The step that runs this file's tests: of the steps with `tests`, the one whose folder is the closest."""
    found = [
        (len(folder), step["id"])
        for step in steps
        for folder in step.get("tests", [])
        if folder == "./" or f"{name}/".startswith(folder)
    ]
    return max(found)[1] if found else None


def _browser_filter(name: str) -> str:
    """Playwright reads a file's name as a pattern for the whole path, so `shop` runs every test in a repo whose
    folder is called shop. This names one file (`:40` after it is a line) or folder, from the start to the end."""
    path, line = _without_line(name)
    whole = f"^{re.escape(str(ROOT / path))}"
    return f"{whole}/" if (ROOT / path).is_dir() else f"{whole}${line}"


def _without_line(name: str) -> tuple[str, str]:
    """`x.spec.ts:40` -> ("x.spec.ts", ":40")."""
    found = re.fullmatch(r"(.+\.ts)(:\d+)", name)
    return (found[1], found[2]) if found else (name.rstrip("/"), "")


def only_tests(names: list[str]) -> int:
    """`make test ONLY=...` and `make e2e ONLY=...`: the tests in these files and folders, or with these pytest ids,
    run as the steps of the ladder run theirs (the same command, database and settings)."""
    steps = load_steps()
    missing = [n for n in names if not (ROOT / _without_line(n.split("::", 1)[0])[0]).exists()]
    strange = [n for n in names if n not in missing and _side(_without_line(n.split("::", 1)[0])[0], steps) is None]
    if missing or strange:
        folders = [folder for step in steps for folder in step.get("tests", [])]
        what = f"there is no {missing[0]}" if missing else f"{strange[0]} holds no tests"
        print(f"{what}. Fix: name files or folders in {' or '.join(folders)}, from the repo's root.", file=sys.stderr)
        return 2
    failed: list[str] = []
    ran, env = 0, base_env()
    for step in steps:
        wanted = [n for n in names if _side(_without_line(n.split("::", 1)[0])[0], steps) == step["id"]]
        if not wanted:
            continue
        if step.get("db"):
            db_up, said = ensure_db()
            if not db_up:
                print(not_run_message(step["id"], said, "the same command"), flush=True)
                return 1
        cwd = step.get("cwd", ".")
        by_id = any("::" in n for n in wanted)  # a test named by its id runs, also a slow one
        if step.get("runner") == "playwright":
            runs = [[*step["run"], *part] for part in _browser_parts(wanted, step.get("last"))]
        elif step.get("runner", "pytest") == "pytest":
            runs = [(_without_marker(step["run"]) if by_id else list(step["run"])) + _relative_to(wanted, cwd)]
        else:  # by file: Vitest and Node take no id, and run the whole file
            runs = [[*step["run"], *_relative_to(list(dict.fromkeys(n.split("::", 1)[0] for n in wanted)), cwd)]]
        with alone(step["id"]) if step.get("alone") else nullcontext():
            for argv in runs:
                print(f"running  {step['id']}: {' '.join(argv)}", flush=True)
                ran += 1
                browser = step.get("runner") == "playwright"
                # pytest's 5, nothing collected, is no pass here
                if run_browser(argv, cwd, env) if browser else run_command(argv, cwd, env):
                    failed.append(f"{step['id']}: {' '.join(argv)}")
    for what in failed if ran > 1 else []:  # last, since a run that passed may have come after it
        print(f"FAILED   {what}", flush=True)
    return 1 if failed else 0


def _browser_parts(names: list[str], last: str | None) -> list[list[str]]:
    """What Playwright is given, run by run. The tests in the step's `last` folder share each role's login and run
    several at once, so they come after the others: one of those signs a role out, and then they all failed.
    Otherwise Playwright would run every other test first (--no-deps stops that), however few are named."""
    late = [n for n in names if last and f"{n}/".startswith(last)]
    early = [n for n in names if n not in late]
    if last and any(last.startswith(f"{n.rstrip('/')}/") for n in early):  # a folder that holds them too: in order
        return [[*map(_browser_filter, names)]]
    return [["--no-deps", *map(_browser_filter, part)] for part in (early, late) if part]


def screen_tests(names: list[str]) -> tuple[dict[str, Any], list[str]] | None:
    """`make e2e SCREENS=orders,order`: the step, and the command for what every screen must hold (its links, its
    accessibility, who may open it), for these screens only. All of them take a quarter of an hour and more once an
    app has some hundreds. None, with the reason said, when a name is no screen's."""
    try:
        screens: Any = importlib.import_module("screens")  # a stack without screens has no such tool
    except ModuleNotFoundError:
        print("this app has no screen map, so --screens finds no tests. Fix: leave it out.", file=sys.stderr)
        return None
    try:
        rules, title = screens.browser_tests(names)
    except screens.ScreenMapError as e:
        print(str(e), file=sys.stderr)
        return None
    step = next((s for s in load_steps() if s["id"] == "e2e"), None)
    if step is None:
        print("tools/verify_steps.toml has no `e2e` step, so there are no browser tests to run.", file=sys.stderr)
        return None
    return step, [*step["run"], "--no-deps", _browser_filter(rules), "--grep", title]


def only_screens(step: dict[str, Any], argv: list[str]) -> int:
    if step.get("db"):
        db_up, said = ensure_db()
        if not db_up:
            print(not_run_message(step["id"], said, "the same command"), flush=True)
            return 1
    with alone(step["id"]) if step.get("alone") else nullcontext():
        print(f"running  {step['id']}: {' '.join(argv)}", flush=True)
        return 1 if run_browser(argv, step.get("cwd", "."), base_env()) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the verify ladder.")
    level = parser.add_mutually_exclusive_group()
    level.add_argument("--fast", action="store_true", help="changed files only")
    level.add_argument("--full", action="store_true", help="everything, plus browser and slow tests")
    parser.add_argument("--only", help="run one step id or group (lint, types, unit, e2e, ...) at any level")
    parser.add_argument("--without", metavar="STEP", help="with --full: leave this one step out, and say so")
    parser.add_argument("--base", help="compare against this ref instead of the merge base with origin/main")
    parser.add_argument(
        "--files",
        nargs="*",
        help="a fast run on only these files, not the changed ones (pre-commit passes the staged files)",
    )
    parser.add_argument(
        "--evidence",
        nargs="*",
        metavar="TEST_ID",
        help="run exactly these pytest ids with the unit tests' database; report each as passed, failed or not found",
    )
    parser.add_argument("--tests", nargs="+", metavar="PATH", help="run only these tests, and nothing else")
    parser.add_argument("--screens", metavar="IDS", help="run the browser tests of every screen for these only")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")  # a file's name, or what a step said, may hold any sign
    if args.without is not None and (args.screens is not None or args.tests or args.evidence is not None):
        print("--without goes with --full only. Fix: drop it.", file=sys.stderr)
        return 2
    if args.screens is not None:
        if args.fast or args.full or args.only or args.files is not None or args.base or args.evidence is not None:
            print("--screens goes with --tests only. Fix: drop the other options.", file=sys.stderr)
            return 2
        found = screen_tests([name for part in args.screens.split(",") if (name := part.strip())])
        if found is None:
            return 2
        named = only_tests(args.tests) if args.tests else 0  # first: one of them may sign a role out
        if named == 2:  # a file that isn't there: said before anything runs
            return 2
        worst = only_screens(*found)
        if named:  # last, since the screens' tests came after them
            print(f"FAILED   {' '.join(args.tests)}  (see above, before the tests of the screens)", flush=True)
        return worst or named
    if args.tests:
        if args.fast or args.full or args.only or args.files is not None or args.base or args.evidence is not None:
            print("--tests runs only the tests it is given. Fix: drop the other options.", file=sys.stderr)
            return 2
        return only_tests(args.tests)
    if args.evidence is not None:
        if args.fast or args.full or args.only or args.files is not None or args.base:
            print("--evidence runs only the test ids it is given. Fix: drop the other options.", file=sys.stderr)
            return 2
        if not args.evidence:
            print(
                "--evidence needs at least one test id, like backend/modules/orders/tests/test_x.py::test_y.",
                file=sys.stderr,
            )
            return 2
        return evidence(args.evidence)
    if args.files is not None and args.full:
        print("--files is a fast run on those files. Fix: drop --full.", file=sys.stderr)
        return 2
    name = "fast" if args.fast or args.files is not None else "full" if args.full else "verify"

    steps = load_steps()
    if args.without is not None and (not args.full or args.only or args.without not in {s["id"] for s in steps}):
        print("--without takes the id of one step, with --full only. Fix: --full --without <step id>.", file=sys.stderr)
        return 2
    if args.files is not None:
        files: list[str] | None = sorted({f.replace("\\", "/").removeprefix("./") for f in args.files})
    else:
        files = changed_files(args.base) if args.fast and args.only is None else None
    changed = None
    if args.only is None and not in_ci() and any(name in s.get("when_changed", []) for s in steps):
        changed = changed_against_main()  # always main: --base and --files narrow a fast run, never this
        if changed is None:
            print(
                "verify: git can't say what changed against main (no `main` or `origin/main` here), so the steps "
                "that run only when their files changed all run.",
                flush=True,
            )
    chosen = plan(steps, name, args.only, files, changed)
    chosen = [(s, "left out with --without" if s["id"] == args.without else why) for s, why in chosen]
    if args.only is not None and not chosen:
        known = sorted({s["id"] for s in steps} | {s.get("group", "") for s in steps} - {""})
        print(f"No step or group called `{args.only}`. Fix: use one of {', '.join(known)}.", file=sys.stderr)
        return 2

    env = base_env()
    dirty_at_start = uncommitted() if args.only is None else False
    started = time.monotonic()
    db_ready = False
    ok, ended, failed = True, "FAILED", []

    def ended_step(step: dict[str, Any], code: int, took: float) -> bool:
        if code in step.get("ok_codes", [0]):
            print(f"ok       {step['id']}  {took:.1f}s", flush=True)
            return True
        failed.append(step["id"])
        print(
            f"FAILED   {step['id']}  {took:.1f}s  (exit {code}). "
            f"Alone again: uv run --no-project python tools/verify.py --only {step['id']}",
            flush=True,
        )
        return False

    # The quick steps change nothing and need nothing of each other, so they run side by side.
    quick = [s for s, why in chosen if why is None and is_quick(s)]
    workers = at_once()
    if len(quick) > 1 and workers > 1:
        print(f"running  {len(quick)} steps, {workers} at a time: {', '.join(s['id'] for s in quick)}", flush=True)
        jobs: list[Job] = [(command_for(s, name, files), s.get("cwd", "."), env, bool(s.get("long"))) for s in quick]
        for step, (code, took, said) in zip(quick, side_by_side(jobs, workers), strict=True):
            print(said, end="" if said.endswith("\n") or not said else "\n")
            ok = ended_step(step, code, took) and ok
        done = {s["id"] for s in quick}
    else:
        done = set()
    for step, why in chosen:
        if step["id"] in done:
            continue
        if why is not None:
            print(f"skipped  {step['id']}  ({why})", flush=True)
            continue
        if not ok and step.get("group") in TESTS:
            print(f"not run  {step['id']}  (something before it failed)", flush=True)
            continue
        if step.get("db") and not db_ready:
            db_up, said = ensure_db()
            if not db_up:
                ok, ended = False, ended if failed else "NOT FINISHED"  # no test failed
                again = {"fast": "make verify-fast", "verify": "make verify", "full": "make verify-full"}[name]
                print(not_run_message(step["id"], said, again), flush=True)
                break
            db_ready = True
        cmd = command_for(step, name, files)
        with alone(step["id"]) if step.get("alone") else nullcontext():
            began = time.monotonic()
            print(f"running  {step['id']}: {' '.join(cmd)}", flush=True)
            if name in ("verify", "full") and step.get("shard"):
                code = run_sharded({**step, "run": cmd}, env)
            else:
                code = run_command(cmd, step.get("cwd", "."), env)
        took = time.monotonic() - began
        if ended_step(step, code, took):
            continue
        ok = False
        if step["id"] == "e2e":  # playwright.config.ts: the rule specs wait for the others
            print(
                'Where it says "did not run": `make e2e ONLY=frontend/e2e/rules` runs the rule specs alone.', flush=True
            )
    total = time.monotonic() - started
    what = name if args.without is None else f"{name} without {args.without}"
    print(f"{'passed' if ok else ended}  {what}  {total:.1f}s{': ' + ', '.join(failed) if failed else ''}", flush=True)
    if args.only is None and args.without is None:  # the log says what level ran, and this was less than it
        log_run(name, total, ok, dirty_at_start or uncommitted())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
