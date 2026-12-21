#!/usr/bin/env python3
"""The night run on this computer, for a repo where GitHub doesn't run it (section 10, R099).

    make nightly-on       the owner's: this computer's scheduler runs the night run every night at 02:23
    make nightly-off      the owner's: takes out exactly what nightly-on put in, and the night copy
    make nightly-status   on or off, the next run, and how the last one went (anyone may run it)
    schedule.py run --root <folder> [--weekly]    what the scheduler starts each night

On macOS the scheduler is launchd: a LaunchAgent in ~/Library/LaunchAgents, loaded for this user only. A computer
asleep at 02:23 runs it when it wakes; one switched off waits for the next night. On Linux it is the user's crontab:
one line, marked with a comment of its own, and no other line is touched; a missed night is skipped. Windows isn't
installed: it prints how to set the same run up in the Task Scheduler.

The run never happens in the owner's folder. It has a copy of its own, a git worktree at .rekha/nightly/<name>
(git ignores the folder), brought each night to `main` as GitHub holds it (as this computer holds it, with no
remote), with no branch of the owner's moved and nothing of their work touched. There it runs the setup (never the
git hooks: those are the owner's folder's), then `tools/health/nightly.py`, and on Mondays (or the next night, when
Monday's was missed) with `--weekly`. Docker that isn't running, or a setup that fails, is "couldn't run": neither a
pass nor a failure (R081). The output goes to .rekha/nightly/logs (the last 7 are kept) and the result to
.rekha/nightly/last.json, which `make nightly-status` and `make health` read.

The scheduler's entry holds paths and the command, nothing else: the absolute path of `uv` (its PATH is short),
found when the owner turns it on, and the PATH of that moment, so Docker and Node are found. No variable of the
owner's shell goes in, so no key or token does. An agent may not turn it on or off: a coding agent that started it is
refused (as `make db-reset` tells one), and `.claude/settings.json` denies it the commands.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PLATFORM = sys.platform
HOUR, MINUTE = 2, 23  # local time, as the GitHub workflow's 02:23
KEEP = 7  # logs kept
STALE_DAYS = 2  # a last run older than this: it stopped running
BROKE_OFF_HOURS = 6  # a run still "running" after this ended without a word (the computer slept or was switched off)
NIGHT = ".rekha/nightly"
MAIN = "main"
LABEL = "dev.rekha.nightly"
MARK = "# rekha-nightly"
AGENT_CHECK = "tools/db_reset.py"  # the one home of "did a coding agent start this?"
SETUP_S, NIGHTLY_S, GIT_S, DOCKER_S = 45 * 60, 3 * 3600, 300, 60
STEPS = ("nightly-verify", "nightly-audit", "weekly-health", "nightly-setup")
OWNERS = "run `make nightly-{what}` yourself in a terminal, in this folder"
WINDOWS = (
    "This computer runs Windows, where Rekha doesn't install the night run. To set it up by hand: in the Task "
    "Scheduler, make a task that runs every night at 02:23, in an up-to-date copy of this repo on main, "
    "`uv run python tools/health/nightly.py` (with `--weekly` on Mondays). It needs Docker running and `make setup` "
    "done in that copy."
)


class NightError(Exception):
    """Something to say in plain words: why it can't be done, and the fix."""


@dataclass(frozen=True)
class Place:
    """Where everything of the night run for one folder lives."""

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(os.path.abspath(self.root)).resolve())

    @property
    def tag(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", self.root.name.lower()).strip("-")[:40].strip("-") or "repo"
        return f"{slug}-{hashlib.sha256(str(self.root).encode()).hexdigest()[:8]}"

    @property
    def night(self) -> Path:
        return self.root / NIGHT

    @property
    def copy(self) -> Path:
        # Its folder name gives its own database and ports (tools/worktree_env.py): never the owner's.
        return self.night / f"{self.tag}-night"

    @property
    def label(self) -> str:
        return f"{LABEL}.{self.tag}"

    @property
    def plist(self) -> Path:
        return Path.home() / "Library" / "LaunchAgents" / f"{self.label}.plist"

    @property
    def installed(self) -> Path:
        return self.night / "installed.json"

    @property
    def last(self) -> Path:
        return self.night / "last.json"

    @property
    def logs(self) -> Path:
        return self.night / "logs"

    @property
    def scheduler_log(self) -> Path:
        return self.night / "scheduler.log"

    def made(self) -> Path:
        """The night folder, with a .gitignore of its own, so git never takes what is in it, even in a repo whose own
        .gitignore is older than the night run."""
        self.night.mkdir(parents=True, exist_ok=True)
        ignore = self.night / ".gitignore"
        if not ignore.exists():
            ignore.write_text("# The night run's own folder (tools/health/schedule.py): never committed.\n*\n")
        return self.night

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()


def kind() -> str:
    if PLATFORM == "darwin":
        return "launchd"
    if PLATFORM.startswith(("win", "cygwin", "msys")):
        return "windows"
    return "cron"


# --- small helpers ---------------------------------------------------------------------------------------------------


def call(
    argv: list[str], *, cwd: Path | None = None, timeout: float = 60, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    """A short command; a program that is missing or runs too long is an exit code (127, 124), never an exception."""
    try:
        return subprocess.run(
            argv,
            cwd=cwd,
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"{argv[0]}: no answer in {timeout:.0f} s")
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 126, "", f"{argv[0]}: {exc}")


def git(cwd: Path, *args: str, timeout: float = GIT_S) -> subprocess.CompletedProcess[str]:
    return call(["git", *args], cwd=cwd, timeout=timeout)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_json(path: Path, data: Mapping[str, Any]) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    part.replace(path)


def stamp(now: datetime.datetime) -> str:
    return now.isoformat(timespec="seconds")


def when(text: object) -> datetime.datetime | None:
    try:
        at = datetime.datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return at if at.tzinfo else None


def local_now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


def shown(at: datetime.datetime, now: datetime.datetime) -> str:
    return at.astimezone(now.tzinfo).strftime("%Y-%m-%d %H:%M")


def next_run(now: datetime.datetime) -> datetime.datetime:
    today = now.replace(hour=HOUR, minute=MINUTE, second=0, microsecond=0)
    return today if today > now else today + datetime.timedelta(days=1)


def by_agent(root: Path) -> bool:
    """Whether a coding agent started this, by `make db-reset`'s test (its variables, the programs above this one).
    Raises OSError or ImportError when the test can't be loaded: the caller refuses then."""
    path = root / AGENT_CHECK
    spec = importlib.util.spec_from_file_location("_rekha_agent_check", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise ImportError(f"{AGENT_CHECK} is missing")
    module = importlib.util.module_from_spec(spec)
    folder = str(path.parent)
    sys.path.append(folder)
    try:
        spec.loader.exec_module(module)
    finally:
        with contextlib.suppress(ValueError):
            sys.path.remove(folder)
    return bool(module.run_by_an_agent(os.environ, module.parents()))


def find_uv() -> Path | None:
    """`uv`'s absolute path: the one running this (uv run says it in UV), or the one on PATH."""
    for found in (os.environ.get("UV"), shutil.which("uv")):
        if found and os.path.isabs(found) and os.access(found, os.X_OK):
            return Path(found)
    return None


def scheduler_path() -> str:
    """This shell's PATH, for the scheduler's short one: only folders that are absolute and there."""
    seen: list[str] = []
    for part in os.environ.get("PATH", "").split(os.pathsep):
        if part and os.path.isabs(part) and os.path.isdir(part) and part not in seen:
            seen.append(part)
    return os.pathsep.join(seen)


# --- the copy ---------------------------------------------------------------------------------------------------------


def main_tip(place: Place, *, fetch: bool) -> tuple[str, str]:
    """The commit of `main` to run on, and a note when it may be older than GitHub's: with a remote named origin,
    its main, fetched now (only that remote-tracking branch moves); without one, this computer's main."""
    note = ""
    has_origin = "origin" in git(place.root, "remote").stdout.split()
    if has_origin and fetch:
        got = git(
            place.root,
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            "origin",
            f"+refs/heads/{MAIN}:refs/remotes/origin/{MAIN}",
        )
        if got.returncode != 0:
            note = "main couldn't be fetched from GitHub, so this ran on main as this computer last fetched it"
    refs = ([f"refs/remotes/origin/{MAIN}"] if has_origin else []) + [f"refs/heads/{MAIN}"]
    for ref in refs:
        done = git(place.root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip(), note
    raise NightError(f"there is no `{MAIN}` branch here yet. Fix: commit the setup on `{MAIN}` first")


def registered(place: Place) -> bool:
    listed = git(place.root, "worktree", "list", "--porcelain").stdout.splitlines()
    return any(Path(s.removeprefix("worktree ")).resolve() == place.copy for s in listed if s.startswith("worktree "))


def bring_copy_to(place: Place, sha: str) -> None:
    """The copy, made or moved to `sha`: a detached checkout, with what the last run left behind cleaned away (what
    git ignores stays, so the installed packages do). Making it adds a worktree to the repo's list; moving and cleaning
    it run in the copy alone. The owner's folder, branches and changes are never touched."""
    place.made()
    if not registered(place):
        git(place.root, "worktree", "prune")
        if place.copy.exists() and place.night in place.copy.parents:
            shutil.rmtree(place.copy)
        done = git(place.root, "worktree", "add", "--quiet", "--detach", str(place.copy), sha)
        if done.returncode != 0:
            raise NightError(f"the night copy couldn't be made ({_last_line(done)}). Fix: run `git worktree prune`")
        return
    for args in (("checkout", "--quiet", "--detach", "--force", sha), ("clean", "-ffdq")):
        done = git(place.copy, *args)
        if done.returncode != 0:
            raise NightError(f"the night copy couldn't be brought to main ({_last_line(done)})")


def remove_copy(place: Place) -> None:
    if registered(place):
        git(place.root, "worktree", "remove", "--force", str(place.copy))
    if place.copy.exists() and place.night in place.copy.parents:
        shutil.rmtree(place.copy)
    git(place.root, "worktree", "prune")


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    lines = [s.strip() for s in (done.stderr + done.stdout).splitlines() if s.strip()]
    return lines[-1][:200] if lines else f"exit code {done.returncode}"


# --- the scheduler ----------------------------------------------------------------------------------------------------


def runner_argv(uv: Path, python: str, place: Place) -> list[str]:
    runner = place.copy / "tools" / "health" / "schedule.py"
    return [
        str(uv),
        "run",
        "--no-project",
        "--python",
        python,
        "python",
        "-P",
        str(runner),
        "run",
        "--root",
        str(place.root),
    ]


def plist_of(argv: list[str], place: Place, path: str) -> bytes:
    return plistlib.dumps(
        {
            "Label": place.label,
            "ProgramArguments": argv,
            "WorkingDirectory": str(place.copy),
            "EnvironmentVariables": {"PATH": path},
            "StartCalendarInterval": {"Hour": HOUR, "Minute": MINUTE},
            "StandardOutPath": str(place.scheduler_log),
            "StandardErrorPath": str(place.scheduler_log),
            # macOS limits its CPU and disk use, gentle on a computer someone is using (launchd.plist(5) prefers this
            # to Nice)
            "ProcessType": "Background",
        }
    )


def cron_line(argv: list[str], cwd: Path, path: str, log: Path, label: str) -> str:
    command = (
        f"cd {shlex.quote(str(cwd))} && env PATH={shlex.quote(path)} nice -n 10 "
        f"{shlex.join(argv)} >> {shlex.quote(str(log))} 2>&1"
    )
    return f"{MINUTE} {HOUR} * * * {command.replace('%', chr(92) + '%')} {MARK} {label}"


def crontab_now() -> str:
    """The user's crontab as it is. One that can't be read is never written over."""
    done = call(["crontab", "-l"])
    if done.returncode == 0:
        return done.stdout
    if "no crontab" in done.stderr.lower():
        return ""
    raise NightError(f"the crontab couldn't be read ({_last_line(done)}), so it was left as it is")


def without_ours(table: str, label: str) -> list[str]:
    return [s for s in table.splitlines() if not s.rstrip().endswith(f"{MARK} {label}")]


def write_crontab(lines: list[str]) -> None:
    done = call(["crontab", "-"], stdin="".join(f"{s}\n" for s in lines))
    if done.returncode != 0:
        raise NightError(f"the crontab didn't take it ({_last_line(done)})")


def domain() -> str:
    return f"gui/{os.getuid()}"


def install(place: Place, argv: list[str], path: str) -> None:
    if kind() == "launchd":
        place.plist.parent.mkdir(parents=True, exist_ok=True)
        place.plist.write_bytes(plist_of(argv, place, path))
        call(["launchctl", "bootout", f"{domain()}/{place.label}"])  # a copy loaded before is replaced
        loaded = call(["launchctl", "bootstrap", domain(), str(place.plist)]).returncode == 0
        if not loaded and call(["launchctl", "load", "-w", str(place.plist)]).returncode != 0:
            place.plist.unlink(missing_ok=True)
            raise NightError("macOS's scheduler (launchd) didn't take it, so nothing was installed")
        return
    table = crontab_now()
    write_crontab(
        [*without_ours(table, place.label), cron_line(argv, place.copy, path, place.scheduler_log, place.label)]
    )


def uninstall(place: Place) -> None:
    if kind() == "launchd":
        if call(["launchctl", "bootout", f"{domain()}/{place.label}"]).returncode != 0 and place.plist.exists():
            call(["launchctl", "unload", str(place.plist)])
        place.plist.unlink(missing_ok=True)
        return
    table = crontab_now()
    kept = without_ours(table, place.label)
    if kept != table.splitlines():
        write_crontab(kept)


def scheduled(place: Place) -> bool | None:
    """Whether the scheduler really holds it now; None when it can't be asked."""
    if kind() == "launchd":
        done = call(["launchctl", "print", f"{domain()}/{place.label}"])
        return None if done.returncode in (124, 126, 127) else done.returncode == 0
    try:
        table = crontab_now()
    except NightError:
        return None
    return len(without_ours(table, place.label)) != len(table.splitlines())


# --- on, off ----------------------------------------------------------------------------------------------------------


def owner_only(place: Place, what: str) -> None:
    try:
        agent = by_agent(place.root)
    except (OSError, ImportError) as exc:
        why = f"it can't tell whether a coding agent started this ({exc}). Fix: {OWNERS.format(what=what)}"
        raise NightError(why) from None
    if agent:
        raise NightError(
            f"`make nightly-{what}` changes this computer's scheduler, so it is the owner's, and a coding agent "
            f"started this. Nothing was changed. Fix: ask the owner to {OWNERS.format(what=what)}"
        )


def turn_on(place: Place, now: datetime.datetime) -> None:
    owner_only(place, "on")
    uv = find_uv()
    if uv is None:
        raise NightError("`uv` wasn't found, and the night run needs it. Fix: install uv, then run this again")
    sha, _ = main_tip(place, fetch=False)
    if git(place.root, "cat-file", "-e", f"{sha}:tools/health/schedule.py").returncode != 0:
        raise NightError(
            f"`{MAIN}` doesn't have the night run yet (tools/health/schedule.py). Fix: merge the change that adds it "
            f"into `{MAIN}`, then run this again"
        )
    bring_copy_to(place, sha)
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    argv, path = runner_argv(uv, python, place), scheduler_path()
    try:
        install(place, argv, path)
    except NightError:
        remove_copy(place)  # nothing is left half made
        raise
    write_json(
        place.installed,
        {"scheduler": kind(), "label": place.label, "uv": str(uv), "python": python, "since": stamp(now)},
    )


def turn_off(place: Place) -> list[str]:
    owner_only(place, "off")
    uninstall(place)
    left: list[str] = []
    if place.copy.is_dir():
        left += stop_database(place, remove=True)
        remove_copy(place)
    place.installed.unlink(missing_ok=True)
    return left


# --- the run ----------------------------------------------------------------------------------------------------------


@contextlib.contextmanager
def locked(place: Place) -> Iterator[bool]:
    """One run at a time (a run the computer woke into, and one started by hand)."""
    import fcntl  # not on Windows, where nothing is installed

    with (place.made() / "run.lock").open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def step(argv: list[str], cwd: Path, log: Any, timeout: float) -> tuple[int, bool]:
    """A long step, its output into the log; (exit code, whether it was stopped by the clock)."""
    log.write(f"\n$ {shlex.join(argv)}\n")
    log.flush()
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    except OSError as exc:
        log.write(f"{argv[0]}: {exc}\n")
        return 127, False
    try:
        return proc.wait(timeout=timeout), False
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        return -1, True
    except BaseException:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        raise


def database_env(place: Place) -> dict[str, str] | None:
    """The copy's own database variables (tools/worktree_env.py), or None where it has none."""
    path = place.copy / "tools" / "worktree_env.py"
    spec = importlib.util.spec_from_file_location("_rekha_night_env", path)
    if spec is None or spec.loader is None or not path.is_file():
        return None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        return dict(module.current(place.copy.name))
    except Exception:  # an older copy, or one that can't be read: its database is left as it is
        return None


def stop_database(place: Place, *, remove: bool = False, log: Any = None) -> list[str]:
    """The copy's Postgres, stopped after a run (so it doesn't run all day); with `remove`, taken out with its data.
    It is the copy's own (its folder's Docker project), never the owner's. Returns what was left, in words."""
    values = database_env(place)
    if values is None or not (place.copy / "docker-compose.yml").is_file():
        return []
    argv = ["docker", "compose", "down", "--volumes"] if remove else ["docker", "compose", "stop"]
    try:
        done = subprocess.run(
            argv,
            cwd=place.copy,
            env={**os.environ, **values},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        ok = done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if log is not None:
        log.write(f"\n$ {shlex.join(argv)}: {'done' if ok else 'it failed'}\n")
    if ok or not remove:
        return []
    project = values.get("COMPOSE_PROJECT_NAME", "")
    return [f"the night copy's database stays in Docker: `docker compose -p {project} down --volumes` takes it out"]


def weekly_due(previous: dict[str, Any] | None, now: datetime.datetime) -> bool:
    """Mondays; and the next run when Monday's weekly part didn't run (or none has yet)."""
    if now.weekday() == 0:
        return True
    last = when((previous or {}).get("last_weekly"))
    return last is None or (now.date() - last.astimezone(now.tzinfo).date()).days >= 7


def run_night(place: Place, weekly_asked: bool, now: datetime.datetime) -> int:
    setup = read_json(place.installed)
    previous = read_json(place.last)
    record: dict[str, Any] = {"started": stamp(now), "last_weekly": (previous or {}).get("last_weekly")}
    if setup is None:
        record.update(result="couldn't run", said="the night run isn't set up here: run `make nightly-on`")
        record["ended"] = record["started"]
        place.made()
        write_json(place.last, record)
        return 1
    with locked(place) as mine:
        if not mine:
            print("nightly: another night run is going; this one left it alone", flush=True)
            return 0
        return _run_locked(place, setup, record, weekly_asked or weekly_due(previous, now), now)


def _run_locked(
    place: Place, setup: dict[str, Any], record: dict[str, Any], weekly: bool, now: datetime.datetime
) -> int:
    place.logs.mkdir(parents=True, exist_ok=True)
    log_path = place.logs / f"{now.strftime('%Y-%m-%d_%H%M%S')}.log"
    record.update(weekly=weekly, log=place.rel(log_path), result="running")
    write_json(place.last, record)
    uv, python = str(setup.get("uv", "")), str(setup.get("python", "3"))
    tool = [uv, "run", "--no-project", "--python", python, "python", "-P"]
    with log_path.open("w", encoding="utf-8") as log:
        try:
            result, said, lines = _the_run(place, record, tool, uv, weekly, log)
        except NightError as exc:
            result, said, lines = "couldn't run", str(exc), []
        except Exception as exc:  # a broken run is told as that, never left as "running"
            result, said, lines = "broke off", f"the night run broke off ({type(exc).__name__}: {exc})", []
        finally:
            if place.copy.is_dir():
                stop_database(place, log=log)
        log.write(f"\nnight run: {result}{': ' + said if said else ''}\n")
    record.update(result=result, said=said, lines=lines, ended=stamp(_ended(now)))
    if weekly and result in ("passed", "not right"):
        record["last_weekly"] = record["started"]
    write_json(place.last, record)
    for old in sorted(place.logs.glob("*.log"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return 0 if result == "passed" else 1


def _ended(started: datetime.datetime) -> datetime.datetime:
    real = local_now()
    return real if real >= started else started  # a test's clock can be ahead of the real one


def _the_run(
    place: Place, record: dict[str, Any], tool: list[str], uv: str, weekly: bool, log: Any
) -> tuple[str, str, list[str]]:
    if not os.access(uv, os.X_OK):
        raise NightError(f"uv is no longer at {uv}: run `make nightly-on` again")
    sha, note = main_tip(place, fetch=True)
    bring_copy_to(place, sha)
    record.update(commit=sha[:10], note=note)
    part = ", with the weekly part" if weekly else ""
    log.write(f"night run: main at {sha[:10]}{' (' + note + ')' if note else ''}{part}\n")
    if call(["docker", "info"], timeout=DOCKER_S).returncode != 0:
        raise NightError("Docker isn't running (or isn't installed): open Docker, and leave it open at night")
    code, late = step([*tool, "tools/setup.py", "--no-hooks"], place.copy, log, SETUP_S)
    if code != 0:
        step([*tool, "tools/health/nightly.py", "--not-started"], place.copy, log, GIT_S)
        how = "it took too long" if late else "see the log"
        raise NightError(f"its setup failed in the night copy ({how}), so nothing was checked")
    start = log.tell()
    code, late = step(
        [uv, "run", "python", "-P", "tools/health/nightly.py", *(["--weekly"] if weekly else [])],
        place.copy,
        log,
        NIGHTLY_S,
    )
    log.flush()
    with open(log.name, encoding="utf-8", errors="replace") as again:
        again.seek(start)
        lines = re.findall(rf"^nightly: ((?:{'|'.join(STEPS)}): .+)$", again.read(), re.MULTILINE)
    if late:
        return "broke off", f"it was stopped after {NIGHTLY_S // 3600} hours", lines
    if code == 0:
        return "passed", "", lines
    if code == 1:
        return "not right", "", [s for s in lines if not re.match(r"[a-z-]+: passed\b", s)]
    return "broke off", f"nightly.py ended with exit code {code}", lines


# --- what is said -----------------------------------------------------------------------------------------------------


def last_said(last: dict[str, Any], now: datetime.datetime) -> str:
    """The last run in words: when, on which commit, and how it went."""
    started = when(last.get("started"))
    at = shown(started, now) if started else "at a time that can't be read"
    on = f", on main at {last['commit']}" if last.get("commit") else ""
    result = str(last.get("result", ""))
    if result == "running":
        if started and now - started > datetime.timedelta(hours=BROKE_OFF_HOURS):
            return f"the run of {at}{on} ended without a result (the computer was switched off or slept)"
        return f"a run is going now, since {at}{on}"
    if result == "passed":
        return f"the last run, {at}{on}, passed"
    if result == "not right":
        found = "; ".join(str(s) for s in last.get("lines") or []) or "see its log"
        return f"the last run, {at}{on}, found something that isn't right: {found}"
    said = str(last.get("said") or "see its log")
    if result == "couldn't run":
        return f"the last run, {at}, couldn't run: {said}. That is neither a pass nor a failure"
    return f"the last run, {at}{on}, broke off: {said}"


def finding(place: Place, today: datetime.date, needed: bool) -> tuple[str, str] | None:
    """What `make health` says of the night run (what, fix), or None. `needed`: nothing else runs it (GitHub's checks
    don't run on this repository, or it isn't on GitHub)."""
    setup = read_json(place.installed)
    if setup is None:
        if not needed:
            return None
        return (
            "the night run is off on this computer, and nothing else runs every check on main at night",
            "run `make nightly-on` yourself in a terminal: this computer then runs every check on main each night, in "
            "a copy of its own, and `make health` on Mondays",
        )
    last = read_json(place.last)
    now = datetime.datetime.combine(today, datetime.time(12), tzinfo=local_now().tzinfo)
    since = when(setup.get("since"))
    started = when((last or {}).get("started"))
    moved = "" if os.access(str(setup.get("uv", "")), os.X_OK) else f"; and uv is no longer at {setup.get('uv')}"
    restart = "run `make nightly-status`. If the computer was on at night, run `make nightly-on` again"
    if last is None:
        if since and (today - since.date()).days > STALE_DAYS:
            what = f"the night run is on, but it stopped running: it hasn't run since it was turned on ({since.date()})"
            return what + moved, restart
        return f"the night run is on; it hasn't run yet (the first is at 02:23){moved}", "nothing to do"
    said = last_said(last, now)
    days = (today - started.astimezone(now.tzinfo).date()).days if started else 0
    if days > STALE_DAYS:
        what = f"the night run is on, but it stopped running: {said}, {days} days ago"
        return what + moved, restart
    if last.get("result") == "passed":
        return f"the night run is on: {said}{moved}", "nothing to do; `make nightly-status` says more"
    log = f" ({last['log']})" if last.get("log") else ""
    if last.get("result") == "couldn't run":
        return (
            f"the night run is on: {said}{moved}",
            f"fix what it says, or nothing if the next run passes; its log{log}",
        )
    return f"the night run is on: {said}{moved}", f"ask your agent to read its log{log} and put it right"


def status(place: Place, now: datetime.datetime) -> list[str]:
    setup = read_json(place.installed)
    last = read_json(place.last)
    out: list[str] = []
    if setup is None:
        out.append(
            "The night run is off on this computer. `make nightly-on`, run by you in a terminal, turns it on: every "
            "night at 02:23 this computer then runs every check on main, in a copy of its own."
        )
    else:
        out.append(f"The night run is on ({setup.get('scheduler', kind())}, this computer's own scheduler).")
        wakes = (
            "if the computer is asleep then, it runs when it wakes"
            if kind() == "launchd"
            else ("a night the computer is off or asleep is skipped")
        )
        out.append(f"- When: every night at 02:23 ({wakes}); Mondays also `make health`.")
        out.append(f"- Next: {shown(next_run(now), now)}.")
        uv = str(setup.get("uv", ""))
        if not os.access(uv, os.X_OK):
            out.append(f"- Not right: uv is no longer at {uv}, so it can't start. Fix: run `make nightly-on` again.")
        if scheduled(place) is False:
            out.append("- Not right: the scheduler isn't loaded with it any more. Fix: run `make nightly-on` again.")
        if not place.copy.is_dir():
            out.append("- The night copy isn't there: the next run makes it again.")
    if last is not None:
        log = f" Its log: {last['log']}." if last.get("log") else ""
        out.append(f"- Last: {last_said(last, now)}.{log}")
    elif setup is not None:
        out.append("- Last: it hasn't run yet.")
    if setup is not None:
        out.append("- `make nightly-off` turns it off.")
    return out


# --- the command ------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None, *, now: datetime.datetime | None = None) -> int:
    p = argparse.ArgumentParser(prog="schedule", description="The night run on this computer.", allow_abbrev=False)
    p.add_argument("command", choices=("on", "off", "status", "run"))
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2], help="the repo's folder")
    p.add_argument("--weekly", action="store_true", help="run: the weekly part too, whatever the day")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    place, at = Place(args.root), now or local_now()
    if args.command == "status":
        print("\n".join(status(place, at)))
        return 0
    if args.command == "run":
        return run_night(place, args.weekly, at)
    if kind() == "windows":
        print(WINDOWS, file=sys.stderr)
        return 2
    try:
        if args.command == "on":
            turn_on(place, at)
            wakes = (
                "If the computer is asleep then, it runs when it wakes; switched off, it waits for the next night."
                if kind() == "launchd"
                else "A night the computer is off or asleep is skipped."
            )
            print(
                "The night run is on. Every night at 02:23 this computer runs every check on main, in a copy of its "
                f"own ({place.rel(place.copy)}), never in this folder; Mondays `make health` too. {wakes} It needs "
                "Docker open. `make nightly-status` says how the last one went; `make nightly-off` turns it off."
            )
        else:
            left = turn_off(place)
            print("The night run is off on this computer." + "".join(f" Left: {s}." for s in left))
    except NightError as exc:
        print(f"nightly-{args.command}: {exc}.", file=sys.stderr)
        return 2 if "coding agent" in str(exc) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
