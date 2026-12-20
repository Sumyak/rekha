"""Run one sample repo from scratch: render a profile into a fresh folder, commit it, then run the repo's
own commands (`make setup`, `make verify`, `make e2e`, ...), and always remove what it started.

    run_sample(profile_path, work, *, steps=None) -> SampleResult     # steps=None: the whole run

- The run is a registry with a fixed order, `STEPS` (plan 07 T4): render, setup, verify, e2e, planted,
  plan08 (plan 08 T13), health, stubs. Each step is `fn(sample) -> exit code`. (Plan 09's `prodread`
  step is v0.1 with the rest of plan 09, R064.) The last four are in tests/samples/steps.py.
- `register(name, fn, after=...)` is how another plan adds its step; the integration owner makes the call
  here. A step that is registered and not built yet is `NotBuilt("plan NN T<n>")`: it prints "not built
  yet (plan NN T<n>)" and fails the run, so a gap can't pass quietly.
- `EXTRA_STEPS` are steps a test can name that the run never takes: plan 04's `guard-planted` (the
  `planted` step runs the guard's planted cases too) and two that break a sample on purpose.
- The steps after `e2e` try broken things. They do it in copies of the installed sample (`Sample.copy`): a run
  fails at a step of `LEAVE_ALONE` that changed a file of the sample itself.
- Each sample has its own Compose project name and database name, so samples (and a developer's own
  `make dev`) never touch each other. Containers and volumes are removed at the end, pass or fail.
- Nothing is reused from other runs: a new folder, a new git history, no `node_modules` or `.venv`.
- Everything the steps print goes to one log file, with a header line per step.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import rekha
from rekha.pack import load_pack
from rekha.render import render
from tests.samples import steps as later_steps

PROJECT_PREFIX = "rekha-sample-"
# One sample's Compose project: the prefix, the profile's name and eight hex digits. Clean-up only
# ever takes such a name, and matches it exactly, so it can't reach another run's sample (another
# branch may be running its own at the same time) or anything else on the machine.
ONE_SAMPLE = re.compile(re.escape(PROJECT_PREFIX) + r".+-[0-9a-f]{8}")
# When a command is given up, not how long it should take. `make verify` on the sample takes one to two minutes: its
# own `main` is there, so the guard's own tests (about 15 minutes) are left out, as for anyone whose change doesn't
# touch the guard. Half an hour lets them run should a step ever change the guard.
TIMEOUTS = {"setup": 1800, "verify": 1800, "e2e": 1800}
TAIL_LINES = 25
LEAVE_ALONE = ("planted", "plan08", "health", "stubs")  # these steps change no file of the installed sample
# What a copy of a sample doesn't take along: `make setup` installs it again in the copy.
NOT_COPIED = (".venv", "venvs", "node_modules", "__pycache__", "logs", "dist", "test-results", "playwright-report")
COMMIT_ENV = {
    "GIT_AUTHOR_NAME": "Rekha sample",
    "GIT_AUTHOR_EMAIL": "sample@example.invalid",
    "GIT_COMMITTER_NAME": "Rekha sample",
    "GIT_COMMITTER_EMAIL": "sample@example.invalid",
}


@dataclass
class Found:
    """What the steps learned, beside passing: the tests read it, and `python -m tests.samples.run_sample` prints it."""

    unproven: list[tuple[str, str, str]] = field(default_factory=list)  # (rule id, capability, proof type)
    proven: list[str] = field(default_factory=list)  # every proof asked for and shown: "<rule> <capability> <kind>"
    resting: list[str] = field(default_factory=list)  # the rules not in force
    health_level: int | None = None
    did: list[str] = field(default_factory=list)  # what plan08's step showed, in words
    medians: dict[str, float] = field(default_factory=dict)  # seconds, of three runs each


@dataclass
class SampleResult:
    ok: bool
    failed_step: str | None
    log_path: Path
    seconds: float
    seconds_by_step: dict[str, float] = field(default_factory=dict)
    project: str = ""
    detail: str = ""  # on a failure: the step and the last lines of its output
    found: Found = field(default_factory=Found)


OUTSIDE_ENV = frozenset({"VIRTUAL_ENV", "MAKELEVEL", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES"})


class Sample:
    """What a step gets: the repo folder, the environment for its commands, and a way to run one."""

    def __init__(self, profile_path: Path, work: Path, project: str, log: IO[str]):
        self.profile_path = Path(profile_path)
        self.work = work
        self.project = project
        self.repo = work / project
        self.log = log
        ports = free_ports()
        # Rekha's environment isn't the sample's: not its virtualenv, nor the `make` it may run under (`make verify`),
        # whose level and flags would make the sample's `make` speak as a sub-make ("make[1]: ...").
        base = {k: v for k, v in os.environ.items() if k not in OUTSIDE_ENV}
        self.env = {
            **base,
            **COMMIT_ENV,
            "COMPOSE_PROJECT_NAME": project,
            "APP_DB_NAME": "sample_" + project.removeprefix(PROJECT_PREFIX).replace("-", "_"),
            "APP_DB_PORT": str(ports[0]),
            "APP_WEB_PORT": str(ports[1]),
        }
        self.step = ""
        self.found = Found()

    def run(self, *argv: str, timeout: int = 900) -> int:
        """Run a command in the repo, its output going to the log. A timeout counts as a failure (exit 124)."""
        self.log.write(f"$ {' '.join(argv)}\n")
        self.log.flush()
        return self._go(argv, timeout, self.env, self.log, subprocess.STDOUT)

    def ask(
        self, *argv: str, timeout: int = 900, env: Mapping[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """The same, for a command whose answer is read: what it printed is returned, and is in the log too."""
        with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
            code = self._go(argv, timeout, {**self.env, **(env or {})}, out, err)
            for file in (out, err):
                file.seek(0)
            done = subprocess.CompletedProcess(argv, code, out.read(), err.read())
        self.log.write(f"$ {' '.join(argv)}\n{done.stdout}{done.stderr}(exit {code})\n")
        self.log.flush()
        return done

    def _go(self, argv: Sequence[str], timeout: int, env: Mapping[str, str], out: IO[str], err: IO[str] | int) -> int:
        """The command gets its own process group, and a timeout (or an interrupt) stops the whole group:
        `make e2e` starts servers of its own, which would otherwise stay behind on the sample's ports."""
        try:
            proc = subprocess.Popen(
                argv, cwd=self.repo, env=env, stdout=out, stderr=err, text=True, start_new_session=True
            )
        except FileNotFoundError:
            self.log.write(f"\nCan't run `{argv[0]}`: it isn't installed.\n")
            return 127
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_group(proc)
            self.log.write(f"\nTimed out after {timeout} s: {' '.join(argv)}\n")
            return 124
        except BaseException:  # an interrupt: don't leave the command running
            _stop_group(proc)
            raise

    def copy(self, name: str) -> Sample:
        """The installed sample as it is now, in a folder of its own, for a step that breaks things: its files and its
        git history, `make setup` run in it, and what that wrote committed on `main`. It uses the sample's own
        Postgres (every test run makes its own database there), so it needs no container or network of its own."""
        twin = copy.copy(self)
        twin.repo, twin.env = self.repo.with_name(f"{self.repo.name}-{name}"), dict(self.env)
        shutil.copytree(self.repo, twin.repo, symlinks=True, ignore=shutil.ignore_patterns(*NOT_COPIED))
        if twin.run("make", "setup", timeout=TIMEOUTS["setup"]) != 0:
            raise RuntimeError(f"`make setup` failed in the copy for `{name}`.")
        twin.commit_setup()
        return twin

    def commit_setup(self) -> None:
        """What `make setup` wrote (the lockfiles, the API client), committed on `main`, as the init skill does."""
        if self.run("git", "add", "-A") != 0:
            raise RuntimeError("git couldn't add what `make setup` wrote.")
        if self.run("git", "diff", "--cached", "--quiet") == 0:
            return
        if self.run("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Set up by Rekha") != 0:
            raise RuntimeError("git couldn't commit what `make setup` wrote.")

    def files(self) -> dict[str, str]:
        """Every file git would commit, by its content: what a step that leaves the sample alone never changes."""
        if not (self.repo / ".git").exists():
            return {}
        argv = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
        names = subprocess.run(argv, cwd=self.repo, capture_output=True, text=True, check=True).stdout.split("\0")
        paths = {n: self.repo / n for n in names if n}
        return {n: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "gone" for n, p in paths.items()}


def _stop_group(proc: subprocess.Popen[str]) -> None:
    """Stop a command and everything it started: ask first, then kill what is still there."""
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue
        if sig == signal.SIGTERM:  # the command itself went; make sure nothing it started stays
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        break


def free_ports() -> tuple[int, int]:
    """A database port and a web port (with the frontend port, web + 1000, and the browser tests' own two, web +
    2000 and web + 3000, free too)."""

    def free(port: int) -> bool:
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) != 0

    picked: list[int] = []
    for start in (5900, 8500):
        while True:
            port = start + int(uuid.uuid4().int % 400)
            others = [] if start == 5900 else [port + 1000, port + 2000, port + 3000]
            if all(free(p) for p in [port, *others]) and port not in picked:
                picked.append(port)
                break
    return picked[0], picked[1]


# --- the steps -------------------------------------------------------------------------------


def _write_profile(sample: Sample) -> Path:
    """The fixture profile as `interview confirm` would write it: today's date, and the pack's exact pins copied in
    (SQ2)."""
    data = json.loads(sample.profile_path.read_text())
    data["created"] = datetime.date.today().isoformat()  # an older one is a repo whose docs go stale
    data["versions"] = dict(load_pack(rekha.ROOT, data.get("pack", "django-react")).versions)
    target = sample.repo / ".rekha" / "profile.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return target


def step_render(sample: Sample) -> int:
    render(_write_profile(sample), sample.repo)
    for argv in (
        ("git", "init", "-q", "-b", "main"),
        ("git", "add", "-A"),
        ("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Rendered by Rekha"),
    ):
        code = sample.run(*argv)
        if code != 0:
            return code
    return 0


def step_setup(sample: Sample) -> int:
    return sample.run("make", "setup", timeout=TIMEOUTS["setup"])


def step_verify(sample: Sample) -> int:
    return sample.run("make", "verify", timeout=TIMEOUTS["verify"])


def step_e2e(sample: Sample) -> int:
    return sample.run("make", "e2e", timeout=TIMEOUTS["e2e"])


def step_db_then_fail(sample: Sample) -> int:
    """For the clean-up test: start the sample's database, then fail."""
    sample.run("docker", "compose", "up", "-d", "--wait", "db")
    return 1


def step_break_a_pin(sample: Sample) -> int:
    """For the install-failure test: ask for a package that doesn't exist, so `make setup` fails on it."""
    pyproject = sample.repo / "pyproject.toml"
    text = pyproject.read_text()
    marker = "dependencies = ["
    assert marker in text, "the sample's pyproject.toml has no dependencies list"
    pyproject.write_text(text.replace(marker, marker + '\n    "rekha-no-such-package==9.9.9",', 1))
    return 0


def step_guard_planted(sample: Sample) -> int:
    """Plan 04 T9: every hook rule in force blocks its planted calls, sent through .claude/hooks the way
    Claude Code sends them (R-DONE's case runs the installed repo's fast check)."""
    return sample.run("uv", "run", "python", "tools/guard/planted.py", "--via", ".claude/hooks", timeout=600)


Step = Callable[[Sample], int]


@dataclass(frozen=True)
class NotBuilt:
    """A step that is registered but not built yet. It fails the run and names the task that builds it."""

    where: str  # "plan 08 T13"

    def __call__(self, sample: Sample) -> int:
        sample.log.write(f"not built yet ({self.where})\n")
        return 2


# --- the registry ----------------------------------------------------------------------------
# Only the integration owner edits this list (overview: one owner for shared files). A plan that builds
# its step hands the owner its function; the owner swaps the step's NotBuilt for it, in place.

STEPS: dict[str, Step] = {}  # the sample run, in order
EXTRA_STEPS: dict[str, Step] = {  # steps a test can name; the run never takes them
    "guard-planted": step_guard_planted,  # plan 04 T9; `planted` runs the guard's planted cases too
    "db-then-fail": step_db_then_fail,
    "break-a-pin": step_break_a_pin,
}


def register(name: str, fn: Step, *, after: str | None = None) -> None:
    """Add a step to the sample run: right after the step `after`, or at the end."""
    if name in STEPS or name in EXTRA_STEPS:
        raise ValueError(
            f"A sample step called {name} is already registered. "
            "Fix: change its own entry in tests/samples/run_sample.py instead of registering it again."
        )
    if after is None:
        STEPS[name] = fn
        return
    if after not in STEPS:
        raise ValueError(f"No sample step called {after} to put {name} after. Known steps: {', '.join(STEPS)}.")
    items = list(STEPS.items())
    items.insert([n for n, _ in items].index(after) + 1, (name, fn))
    STEPS.clear()
    STEPS.update(items)


register("render", step_render)
register("setup", step_setup)
register("verify", step_verify)
register("e2e", step_e2e)
register("planted", later_steps.step_planted)  # the rules' and the guard's planted violations, by rule id
register("plan08", later_steps.step_plan08)  # flows, the rule lifecycle, plans, `make context`
register("health", later_steps.step_health)  # `make health MIN_LEVEL=3`
register("stubs", later_steps.step_stubs)  # no Make target still says "not built yet"


# --- clean-up --------------------------------------------------------------------------------


def _docker(*argv: str) -> list[str]:
    """Docker's answer, one word per item. With no Docker installed there is nothing to list."""
    try:
        done = subprocess.run(["docker", *argv], text=True, capture_output=True, check=False)
    except FileNotFoundError:
        return []
    return done.stdout.split()


def leftovers(project: str) -> list[str]:
    """Containers and volumes whose Compose project is exactly this name. Never a prefix: other runs'
    samples (another branch's, at the same time) are not this run's to count or to remove."""
    found: list[str] = []
    if not project:
        return found
    for line in _docker("ps", "-a", "--format", '{{.Label "com.docker.compose.project"}}|{{.Names}}'):
        label, _, name = line.partition("|")
        if label == project:
            found.append(f"container {name}")
    for line in _docker("volume", "ls", "--format", '{{.Label "com.docker.compose.project"}}|{{.Name}}'):
        label, _, name = line.partition("|")
        if label == project:
            found.append(f"volume {name}")
    return found


def tear_down(project: str) -> None:
    """Remove one sample's containers, volumes and network, by label so it works even if the repo was
    never rendered. Refuses any name that isn't one sample's own project."""
    if not ONE_SAMPLE.fullmatch(project):
        raise ValueError(
            f"{project!r} isn't the name of one sample, so nothing was removed. "
            f"Fix: pass the project of one run, like {PROJECT_PREFIX}min-low-0123abcd."
        )
    for line in leftovers(project):
        kind, _, name = line.partition(" ")
        if kind == "container":
            subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, check=False)
    for line in leftovers(project):
        kind, _, name = line.partition(" ")
        if kind == "volume":
            subprocess.run(["docker", "volume", "rm", "-f", name], capture_output=True, check=False)
    try:
        subprocess.run(["docker", "network", "rm", f"{project}_default"], capture_output=True, check=False)
    except FileNotFoundError:  # no Docker: nothing was started, so nothing is left
        pass


# --- the run ---------------------------------------------------------------------------------


def sample_name(profile_path: Path) -> str:
    """A short name for the run's project and log: the file's name, or for a sample's `profile.json`
    (evals/profiles/<name>/profile.json) the sample's folder. Only lowercase letters, digits and `-`."""
    name = profile_path.stem
    if name == "profile" and not profile_path.parent.name.startswith("."):
        name = profile_path.parent.name
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "sample"


def run_sample(
    profile_path: Path,
    work: Path,
    *,
    steps: Sequence[str] | None = None,
    registry: Mapping[str, Step] | None = None,
) -> SampleResult:
    """Run `steps` in order (default: every step of the sample run), stopping at the first that fails.
    `registry` stands in for named steps, for the harness's own tests."""
    table = {**EXTRA_STEPS, **STEPS, **(registry or {})}
    steps = tuple(STEPS) if steps is None else tuple(steps)
    unknown = [s for s in steps if s not in table]
    if unknown:
        raise ValueError(f"No sample step called {', '.join(unknown)}. Known steps: {', '.join(sorted(table))}.")
    project = f"{PROJECT_PREFIX}{sample_name(Path(profile_path))}-{uuid.uuid4().hex[:8]}"
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    log_path = work / f"{project}.log"
    seconds_by_step: dict[str, float] = {}
    failed: str | None = None
    detail = ""
    started = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log:
        sample = Sample(profile_path, work, project, log)
        try:
            for name in steps:
                sample.step = name
                log.write(f"\n===== step {name} =====\n")
                log.flush()
                began = time.monotonic()
                try:
                    before = sample.files() if name in LEAVE_ALONE else None
                    code = table[name](sample)
                    if before is not None and (moved := sorted(dict(before.items() ^ sample.files().items()))):
                        log.write(f"\nThe step `{name}` changed the installed sample: {', '.join(moved)}\n")
                        code = code or 1
                except Exception as e:  # a step that raises fails; the reason goes in the log
                    log.write(f"\n{type(e).__name__}: {e}\n")
                    code = 1
                seconds_by_step[name] = time.monotonic() - began
                if code != 0:
                    failed = name
                    break
        finally:
            log.write("\n===== clean-up =====\n")
            if (sample.repo / "docker-compose.yml").exists():
                sample.run("docker", "compose", "down", "-v", "--remove-orphans", timeout=300)
            tear_down(project)
            log.flush()
    if failed is not None:
        tail = log_path.read_text(errors="replace").split(f"===== step {failed} =====")[-1].splitlines()
        detail = f"step {failed} failed (log: {log_path}). Last lines:\n" + "\n".join(tail[-TAIL_LINES:])
    return SampleResult(
        ok=failed is None,
        failed_step=failed,
        log_path=log_path,
        seconds=time.monotonic() - started,
        seconds_by_step=seconds_by_step,
        project=project,
        detail=detail,
        found=sample.found,
    )


if __name__ == "__main__":  # python -m tests.samples.run_sample <profile.json> <work folder> [step ...]
    result = run_sample(Path(sys.argv[1]), Path(sys.argv[2]), steps=tuple(sys.argv[3:]) or None)
    print(result.detail or f"ok in {result.seconds:.0f} s: {result.seconds_by_step}")
    print(result.found)
    raise SystemExit(0 if result.ok else 1)
