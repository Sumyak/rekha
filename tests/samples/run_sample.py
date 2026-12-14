"""Run one sample repo from scratch: render a profile into a fresh folder, commit it, then run the repo's
own commands (`make setup`, `make verify`, `make e2e`), and always remove what it started.

    run_sample(profile_path, work, steps=("render", "setup", "verify", "e2e")) -> SampleResult

- Each sample has its own Compose project name and database name, so samples (and a developer's own
  `make dev`) never touch each other. Containers and volumes are removed at the end, pass or fail.
- Steps are a registry: `STEPS[name] = fn(sample) -> exit code`. Plan 04 registers `guard-planted` (the
  hook rules' planted cases, through the Claude adapter's hook scripts); plan 07 registers `planted`
  and `health`.
- Nothing is reused from other runs: a new folder, a new git history, no `node_modules` or `.venv`.
- Everything the steps print goes to one log file, with a header line per step.
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import rekha
from rekha.pack import load_pack
from rekha.render import render

PROJECT_PREFIX = "rekha-sample-"
# One sample's Compose project: the prefix, the profile's name and eight hex digits. Clean-up only
# ever takes such a name, and matches it exactly, so it can't reach another run's sample (another
# branch may be running its own at the same time) or anything else on the machine.
ONE_SAMPLE = re.compile(re.escape(PROJECT_PREFIX) + r".+-[0-9a-f]{8}")
DEFAULT_STEPS = ("render", "setup", "verify", "e2e")
TIMEOUTS = {"setup": 1800, "verify": 1200, "e2e": 1800}
TAIL_LINES = 25
COMMIT_ENV = {
    "GIT_AUTHOR_NAME": "Rekha sample",
    "GIT_AUTHOR_EMAIL": "sample@example.invalid",
    "GIT_COMMITTER_NAME": "Rekha sample",
    "GIT_COMMITTER_EMAIL": "sample@example.invalid",
}


@dataclass
class SampleResult:
    ok: bool
    failed_step: str | None
    log_path: Path
    seconds: float
    seconds_by_step: dict[str, float] = field(default_factory=dict)
    project: str = ""
    detail: str = ""  # on a failure: the step and the last lines of its output


class Sample:
    """What a step gets: the repo folder, the environment for its commands, and a way to run one."""

    def __init__(self, profile_path: Path, work: Path, project: str, log: IO[str]):
        self.profile_path = Path(profile_path)
        self.work = work
        self.project = project
        self.repo = work / project
        self.log = log
        ports = free_ports()
        base = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # Rekha's environment isn't the sample's
        self.env = {
            **base,
            **COMMIT_ENV,
            "COMPOSE_PROJECT_NAME": project,
            "APP_DB_NAME": "sample_" + project.removeprefix(PROJECT_PREFIX).replace("-", "_"),
            "APP_DB_PORT": str(ports[0]),
            "APP_WEB_PORT": str(ports[1]),
        }
        self.step = ""

    def run(self, *argv: str, timeout: int = 900) -> int:
        """Run a command in the repo, its output going to the log. A timeout counts as a failure (exit 124).

        The command gets its own process group, and a timeout (or an interrupt) stops the whole group:
        `make e2e` starts servers of its own, which would otherwise stay behind on the sample's ports."""
        self.log.write(f"$ {' '.join(argv)}\n")
        self.log.flush()
        try:
            proc = subprocess.Popen(
                argv,
                cwd=self.repo,
                env=self.env,
                stdout=self.log,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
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
    """A database port and a web port (with the frontend port, web + 1000, free too)."""

    def free(port: int) -> bool:
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) != 0

    picked: list[int] = []
    for start in (5900, 8500):
        while True:
            port = start + int(uuid.uuid4().int % 400)
            if free(port) and (start == 5900 or free(port + 1000)) and port not in picked:
                picked.append(port)
                break
    return picked[0], picked[1]


# --- the steps -------------------------------------------------------------------------------


def _write_profile(sample: Sample) -> Path:
    """The fixture profile as `interview confirm` would write it: the pack's exact pins copied in (SQ2)."""
    data = json.loads(sample.profile_path.read_text())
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


STEPS: dict[str, Callable[[Sample], int]] = {
    "render": step_render,
    "setup": step_setup,
    "verify": step_verify,
    "e2e": step_e2e,
    "db-then-fail": step_db_then_fail,
    "break-a-pin": step_break_a_pin,
    "guard-planted": step_guard_planted,
}


# --- clean-up --------------------------------------------------------------------------------


def _docker(*argv: str) -> list[str]:
    done = subprocess.run(["docker", *argv], text=True, capture_output=True, check=False)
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
    subprocess.run(["docker", "network", "rm", f"{project}_default"], capture_output=True, check=False)


# --- the run ---------------------------------------------------------------------------------


def run_sample(
    profile_path: Path,
    work: Path,
    *,
    steps: Sequence[str] = DEFAULT_STEPS,
    registry: Mapping[str, Callable[[Sample], int]] | None = None,
) -> SampleResult:
    table = {**STEPS, **(registry or {})}
    unknown = [s for s in steps if s not in table]
    if unknown:
        raise ValueError(f"No sample step called {', '.join(unknown)}. Known steps: {', '.join(sorted(table))}.")
    project = f"{PROJECT_PREFIX}{Path(profile_path).stem}-{uuid.uuid4().hex[:8]}"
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
                    code = table[name](sample)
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
    )


if __name__ == "__main__":  # python -m tests.samples.run_sample <profile.json> <work folder> [step ...]
    result = run_sample(Path(sys.argv[1]), Path(sys.argv[2]), steps=tuple(sys.argv[3:]) or DEFAULT_STEPS)
    print(result.detail or f"ok in {result.seconds:.0f} s: {result.seconds_by_step}")
    raise SystemExit(0 if result.ok else 1)
