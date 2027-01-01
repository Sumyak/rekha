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

One night run for a repo, whichever of its folders turns it on: it lives in the repo's main folder (the first in
`git worktree list`). The run never happens in the owner's folder. It has a copy of its own, a git worktree at
.rekha/nightly/<name> (git ignores the folder), brought each night to `main` as GitHub holds it (as this computer holds
it, with no remote), with no branch of the owner's moved and nothing of their work touched. There it runs the setup
(never the git hooks: those are the owner's folder's), then `tools/health/nightly.py`, and on Mondays (or the next
night, when Monday's was missed) with `--weekly`. Docker that isn't running, or a setup that fails, is "couldn't run":
neither a pass nor a failure (R081). The output goes to .rekha/nightly/logs (the last 7 are kept) and the result to
.rekha/nightly/last.json, which `make nightly-status` and `make health` read.

Whatever reaches main, and whatever is written into the night copy, runs here each night, unattended, as the owner:
with their `gh` login and SSH keys, and outside the agent's deny rules, which only a Claude Code session reads. The
scheduler starts the copy's own copy of this script, which only then brings the copy back to main, and what git
ignores in the copy (.venv, node_modules) stays from one night to the next.

The scheduler's entry holds paths and the command, nothing else: the absolute path of `uv` (its PATH is short),
found when the owner turns it on, and the PATH of that moment less any folder of the repo's own, so Docker and Node
are found. No variable of the owner's shell goes in, so no key or token does. An agent may not turn it on or off: as
`make db-reset`, it needs a terminal, a coding agent that started it is refused (by the test in this script's own
repo, never one another folder holds), and `.claude/settings.json` denies it the commands.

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
TOOLS = ".rekha/tools.pyz"  # unpacks Rekha's tools where it is, then runs the one it is given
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


class NotTheOwner(NightError):
    """Only the owner, in a terminal, turns the night run on or off."""


class Stopped(BaseException):
    """The scheduler stopped the run (launchd's bootout, a logout): what it started is stopped with it."""


@dataclass(frozen=True)
class Place:
    """Where everything of the night run for one folder lives."""

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(os.path.abspath(self.root)).resolve())

    @classmethod
    def of(cls, folder: Path) -> Place:
        """The repo's one night run, whichever of its folders asks: its main folder's, the first `git worktree list`
        names. A folder git doesn't know is its own."""
        done = call(["git", "worktree", "list", "--porcelain"], cwd=folder)
        first = next((s.removeprefix("worktree ") for s in done.stdout.splitlines() if s.startswith("worktree ")), "")
        if done.returncode == 0 and first and (Path(first) / ".git").exists():
            return cls(Path(first))
        return cls(folder)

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
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 60,
    stdin: str | None = None,
    env: Mapping[str, str] | None = None,
    errors: str = "replace",
) -> subprocess.CompletedProcess[str]:
    """A short command; a program that is missing or runs too long is an exit code (127, 124), never an exception.
    Its environment is this one less the owner's folder's database and Docker project (`clean_env`). The output is
    read as it is, line ends included; `errors="surrogateescape"` keeps bytes that aren't UTF-8, to be written back
    unchanged."""
    try:
        done = subprocess.run(
            argv,
            cwd=cwd,
            input=None if stdin is None else stdin.encode("utf-8", errors),
            stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
            env={**(clean_env() if env is None else env), "GIT_TERMINAL_PROMPT": "0"},
        )
        out, err = done.stdout.decode("utf-8", errors), done.stderr.decode("utf-8", "replace")
        return subprocess.CompletedProcess(argv, done.returncode, out, err)
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"{argv[0]}: no answer in {timeout:.0f} s")
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 126, "", f"{argv[0]}: {exc}")


def git(cwd: Path, *args: str, timeout: float = GIT_S) -> subprocess.CompletedProcess[str]:
    return call(["git", *args], cwd=cwd, timeout=timeout)


def in_copy(place: Place, *args: str) -> subprocess.CompletedProcess[str]:
    """git in the night copy, and never above it: a copy that lost its .git file would otherwise be the owner's repo,
    found by walking up (GIT_CEILING_DIRECTORIES stops that walk at the night folder)."""
    env = {**clean_env(), "GIT_CEILING_DIRECTORIES": str(place.night)}
    return call(["git", *args], cwd=place.copy, timeout=GIT_S, env=env)


# The variables that tell git which repo, index, objects or settings to use instead of the folder it runs in: set in
# the owner's shell (or by a git hook that called `make`), they would point the copy's git at the owner's repo.
GIT_PLACES = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CEILING_DIRECTORIES",
        "GIT_DISCOVERY_ACROSS_FILESYSTEM",
        "GIT_PREFIX",
    }
)


def clean_env() -> dict[str, str]:
    """This environment less the owner's folder's database and Docker project, which `make` exports into every
    recipe, and less every variable that names a git repo, index or setting (GIT_PLACES): the copy's steps, its git
    and its database work out their own."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COMPOSE_", "APP_", "GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")) and k not in GIT_PLACES
    }


def plain_path(path: Path) -> Path:
    """A path a plist, a crontab line and a shell can all carry: no newline or other control character."""
    if any(ord(c) < 32 or ord(c) == 127 for c in str(path)):
        raise NightError(
            f"the folder's path has a control character in it (a newline, a tab), which a scheduler's entry can't "
            f"carry: {str(path)!r}. Fix: rename the folder"
        )
    return path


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


def load(path: Path, name: str) -> Any:
    """A module from a file, registered under `name` while it loads (a dataclass in it needs that). Raises
    ImportError when the file isn't there, and whatever the module raises."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None or not path.is_file():
        raise ImportError(f"{path.name} is missing")
    module = importlib.util.module_from_spec(spec)
    folder, quiet = str(path.parent), sys.dont_write_bytecode
    sys.path.append(folder)
    sys.modules[name] = module
    sys.dont_write_bytecode = True  # no __pycache__ left in the folder it was read from
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    finally:
        sys.dont_write_bytecode = quiet
        with contextlib.suppress(ValueError):
            sys.path.remove(folder)
    return module


def by_agent(here: Path) -> bool:
    """Whether a coding agent started this, by `make db-reset`'s test (its variables, the programs above this one),
    from this script's own repo. Raises when the test can't be loaded: the caller refuses then."""
    module = load(here / AGENT_CHECK, "_rekha_agent_check")
    return bool(module.run_by_an_agent(os.environ, module.parents()))


def find_uv() -> Path | None:
    """`uv`'s absolute path: the one running this (uv run says it in UV), or the one on PATH."""
    for found in (os.environ.get("UV"), shutil.which("uv")):
        if found and os.path.isabs(found) and os.access(found, os.X_OK):
            return Path(found)
    return None


def scheduler_path(place: Place) -> str:
    """This shell's PATH, for the scheduler's short one: only folders that are absolute and there, and none of the
    repo's own (an activated .venv, a direnv folder, any of its worktrees), of an activated environment, or the pinned
    pnpm's (the copy's Makefile puts its own first): the night run is tied to no folder of the owner's."""
    listed = git(place.root, "worktree", "list", "--porcelain").stdout.splitlines()
    mine = [place.root, *(Path(s.removeprefix("worktree ")).resolve() for s in listed if s.startswith("worktree "))]
    if os.environ.get("VIRTUAL_ENV"):
        mine.append(Path(os.environ["VIRTUAL_ENV"]).resolve())
    tools = os.environ.get("REKHA_TOOLS_PATH", "").split(os.pathsep)
    seen: list[str] = []
    for part in os.environ.get("PATH", "").split(os.pathsep):
        if not part or not os.path.isabs(part) or not os.path.isdir(part) or part in seen or part in tools:
            continue
        real = Path(part).resolve()
        if any(real == top or top in real.parents for top in mine):
            continue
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


def healthy(place: Place) -> bool:
    """The copy is a worktree of its own: a folder (never a link), where git, stopped from walking above it, finds it
    and no other."""
    if place.copy.is_symlink() or not (place.copy / ".git").is_file():
        return False
    done = in_copy(place, "rev-parse", "--show-toplevel")
    return done.returncode == 0 and Path(done.stdout.strip()).resolve() == place.copy


def forget_copy(place: Place) -> None:
    """The copy taken out by hand: its own entry in the repo's list of worktrees (the one whose gitdir is the copy's),
    and its folder. No other entry is touched: `git worktree prune` would take every missing one of the owner's."""
    common = git(place.root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    if common:
        for admin in sorted((Path(common) / "worktrees").glob("*")):
            try:
                pointed = Path((admin / "gitdir").read_text(encoding="utf-8").strip())
            except OSError:
                continue
            if pointed.name == ".git" and pointed.parent.resolve() == place.copy:
                shutil.rmtree(admin)
    if place.copy.is_symlink():  # a link is taken away itself, never followed
        place.copy.unlink()
    elif place.copy.exists() and place.night in place.copy.parents:
        shutil.rmtree(place.copy)


def bring_copy_to(place: Place, sha: str) -> None:
    """The copy, made or moved to `sha`: a detached checkout, with what the last run left behind cleaned away (what
    git ignores stays, so the installed packages do). Making it adds a worktree to the repo's list; moving and cleaning
    it run in the copy alone. The owner's folder, branches and changes are never touched."""
    place.made()
    if not healthy(place):
        forget_copy(place)
        done = git(place.root, "worktree", "add", "--quiet", "--detach", str(place.copy), sha)
        if done.returncode != 0 or not healthy(place):
            raise NightError(f"the night copy couldn't be made ({_last_line(done)})")
        _unpack_tools(place)
        return
    for args in (("checkout", "--quiet", "--detach", "--force", sha), ("clean", "-ffdq")):
        if not healthy(place):  # checked before each: never a git command that could reach the owner's folder
            raise NightError("the night copy stopped being a worktree of its own while it was brought to main")
        done = in_copy(place, *args)
        if done.returncode != 0:
            raise NightError(f"the night copy couldn't be brought to main ({_last_line(done)})")
    _unpack_tools(place)


def _unpack_tools(place: Place) -> None:
    """The copy runs the tools of the commit it is at, never those of the night before."""
    done = call([sys.executable, "-P", str(place.copy / TOOLS)], cwd=place.copy, timeout=GIT_S)
    if done.returncode != 0:
        raise NightError(f"Rekha's tools couldn't be unpacked in the night copy ({_last_line(done)})")


def remove_copy(place: Place) -> None:
    if healthy(place):
        git(place.root, "worktree", "remove", "--force", str(place.copy))
    forget_copy(place)


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    lines = [s.strip() for s in (done.stderr + done.stdout).splitlines() if s.strip()]
    return lines[-1][:200] if lines else f"exit code {done.returncode}"


# --- the scheduler ----------------------------------------------------------------------------------------------------


def runner_argv(uv: Path, python: str, place: Place) -> list[str]:
    return [
        str(uv),
        "run",
        "--no-project",
        "--python",
        python,
        "python",
        "-P",
        str(place.copy / TOOLS),
        "tools/health/schedule.py",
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
    """The user's crontab as it is, bytes that aren't UTF-8 kept. One that can't be read is never written over."""
    done = call(["crontab", "-l"], errors="surrogateescape")
    if done.returncode == 0:
        return done.stdout
    if "no crontab" in done.stderr.lower():
        return ""
    raise NightError(f"the crontab couldn't be read ({_last_line(done)}), so it was left as it is")


def lines_of(table: str) -> list[str]:
    """The crontab's lines, split at newlines only: a carriage return or a form feed inside a line stays in it."""
    lines = table.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def without_ours(table: str, label: str) -> list[str]:
    return [s for s in lines_of(table) if not s.rstrip().endswith(f"{MARK} {label}")]


def write_crontab(lines: list[str]) -> None:
    done = call(["crontab", "-"], stdin="".join(f"{s}\n" for s in lines), errors="surrogateescape")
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
    if kept != lines_of(table):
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
    return len(without_ours(table, place.label)) != len(lines_of(table))


# --- on, off ----------------------------------------------------------------------------------------------------------


def owner_only(here: Path, what: str, tty: bool) -> None:
    """As `make db-reset`: no coding agent (by the test in this script's own repo), and a terminal."""
    try:
        agent = by_agent(here)
    except Exception as exc:  # a test that can't be loaded or run tells nothing: refused
        why = f"it can't tell whether a coding agent started this ({exc}). Fix: {OWNERS.format(what=what)}"
        raise NotTheOwner(why) from None
    if agent:
        raise NotTheOwner(
            f"`make nightly-{what}` changes this computer's scheduler, so it is the owner's, and a coding agent "
            f"started this. Nothing was changed. Fix: ask the owner to {OWNERS.format(what=what)}"
        )
    if not tty:
        raise NotTheOwner(
            f"it changes this computer's scheduler, so it needs a person at a terminal, and this isn't one. Nothing "
            f"was changed. Fix: {OWNERS.format(what=what)}"
        )


def turn_on(place: Place, now: datetime.datetime) -> None:
    plain_path(place.copy)
    uv = find_uv()
    if uv is None:
        raise NightError("`uv` wasn't found, and the night run needs it. Fix: install uv, then run this again")
    sha, _ = main_tip(place, fetch=False)
    if git(place.root, "cat-file", "-e", f"{sha}:{TOOLS}").returncode != 0:
        raise NightError(
            f"`{MAIN}` doesn't have the night run yet ({TOOLS}). Fix: merge the change that adds it "
            f"into `{MAIN}`, then run this again"
        )
    bring_copy_to(place, sha)
    plain_path(uv)
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    argv, path = runner_argv(uv, python, place), scheduler_path(place)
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
    uninstall(place)
    left: list[str] = []
    if place.copy.is_symlink():
        left.append(
            f"{place.rel(place.copy)} was a link to {os.readlink(place.copy)}, not the night copy: the link was taken "
            "away, and nothing was read or run through it"
        )
    if place.copy.is_symlink() or place.copy.is_dir():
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
            argv,
            cwd=cwd,
            env=clean_env(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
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
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=10)
        raise


def copy_database(place: Place) -> dict[str, str]:
    """The copy's own database variables, as tools/worktree_env.py gives them for its folder: never from this
    environment, where `make` may have exported the owner's folder's. Raises NightError when they can't be read."""
    try:
        module = load(place.copy / "tools" / "worktree_env.py", "_rekha_night_env")
        own = module.of(place.copy) if hasattr(module, "of") else module.derive(place.copy.name)
    except Exception as exc:
        raise NightError(f"the copy's database settings couldn't be read ({type(exc).__name__}: {exc})") from None
    return {
        "APP_DB_NAME": own.db_name,
        "APP_DB_PORT": str(own.db_port),
        "APP_WEB_PORT": str(own.web_port),
        "COMPOSE_PROJECT_NAME": own.compose_project,
    }


def made_elsewhere(project: str, place: Place) -> str | None:
    """Why the Docker project isn't the copy's own to delete (as `make db-reset` asks), or None."""
    label = "com.docker.compose.project"
    done = call(
        [
            "docker",
            "ps",
            "--all",
            "--filter",
            f"label={label}={project}",
            "--format",
            f'{{{{.Label "{label}.working_dir"}}}}',
        ],
        env=clean_env(),
    )
    if done.returncode != 0:
        return "Docker didn't answer"
    for folder in filter(None, (s.strip() for s in done.stdout.splitlines())):
        if Path(folder).exists() and Path(folder).resolve() != place.copy:
            return f"Docker project {project} was made from another folder, {folder}, so it was left alone"
    return None


def stop_database(place: Place, *, remove: bool = False, log: Any = None) -> list[str]:
    """The copy's Postgres, stopped after a run (so it doesn't run all day); with `remove`, taken out with its data,
    only when Docker says the copy made it. Only the copy's own project is ever named. Returns what was left, in
    words; what went wrong goes in the log too. Nothing is read from a copy that isn't a worktree of its own (a link,
    or a folder git doesn't know): its files could be anyone's."""
    if place.copy.is_symlink() or not (place.copy / "docker-compose.yml").is_file():
        return []
    if not healthy(place):
        said = "the night copy isn't a worktree of its own, so its database was left as it is"
        if log is not None:
            log.write(f"\n{said}\n")
        return [said + ": `docker compose ls` lists what runs"] if remove else []
    try:
        values = copy_database(place)
    except NightError as exc:
        said = f"the night copy's database wasn't {'taken out' if remove else 'stopped'}: {exc}"
        if log is not None:
            log.write(f"\n{said}\n")
        return [said]
    project = values["COMPOSE_PROJECT_NAME"]
    compose = ["docker", "compose", "-p", project, "--project-directory", str(place.copy)]
    compose += ["-f", str(place.copy / "docker-compose.yml")]
    if remove and (why := made_elsewhere(project, place)):
        return [f"the night copy's database wasn't taken out: {why}"]
    argv = [*compose, "down", "--volumes"] if remove else [*compose, "stop"]
    done = call(argv, cwd=place.copy, env={**clean_env(), **values}, timeout=120)
    if log is not None:
        log.write(f"\n$ {shlex.join(argv)}: {'done' if done.returncode == 0 else _last_line(done)}\n")
    if done.returncode == 0 or not remove:
        return []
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
    with log_path.open("w", encoding="utf-8") as log, _stopped_by_the_scheduler():
        try:
            result, said, lines = _the_run(place, record, tool, uv, weekly, log)
        except NightError as exc:
            result, said, lines = "couldn't run", str(exc), []
        except Stopped:
            why = "it was stopped before it ended (the computer logged out, or the night run was turned off)"
            result, said, lines = "broke off", why, []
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


@contextlib.contextmanager
def _stopped_by_the_scheduler() -> Iterator[None]:
    """SIGTERM (launchd's bootout, a logout) raised as Stopped, so the step that runs is stopped with all it started
    and the result is written."""

    def stop(signum: int, frame: object) -> None:
        raise Stopped

    try:
        before = signal.signal(signal.SIGTERM, stop)
    except ValueError:  # not the main thread: the signal is left as it is
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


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
    code, late = step([*tool, TOOLS, "tools/setup.py", "--no-hooks"], place.copy, log, SETUP_S)
    if code != 0:
        step([*tool, TOOLS, "tools/health/nightly.py", "--not-started"], place.copy, log, GIT_S)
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


def finding(
    place: Place, today: datetime.date, needed: bool, clock: datetime.datetime | None = None
) -> tuple[str, str] | None:
    """What `make health` says of the night run (what, fix), or None. `needed`: nothing else runs it (GitHub's checks
    don't run on this repository, or it isn't on GitHub). `clock`: now, for a run that is going (the tests')."""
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
    noon = datetime.datetime.combine(today, datetime.time(12), tzinfo=local_now().tzinfo)
    if not (place.copy / TOOLS).is_file():
        return (
            f"the night run is on, but its copy ({place.rel(place.copy)}) is gone, so the scheduler has nothing to "
            "start: it doesn't run",
            "run `make nightly-on` yourself in a terminal again: it makes the copy",
        )
    since = when(setup.get("since"))
    started = when((last or {}).get("started"))
    moved = "" if os.access(str(setup.get("uv", "")), os.X_OK) else f"; and uv is no longer at {setup.get('uv')}"
    restart = "run `make nightly-status`. If the computer was on at night, run `make nightly-on` again"
    if last is None:
        if since and (today - since.date()).days > STALE_DAYS:
            what = f"the night run is on, but it stopped running: it hasn't run since it was turned on ({since.date()})"
            return what + moved, restart
        return f"the night run is on; it hasn't run yet (the first is at 02:23){moved}", "nothing to do"
    said = last_said(last, noon)
    days = (today - started.astimezone(noon.tzinfo).date()).days if started else 0
    if days > STALE_DAYS:
        what = f"the night run is on, but it stopped running: {said}, {days} days ago"
        return what + moved, restart
    if last.get("result") == "passed":
        return f"the night run is on: {said}{moved}", "nothing to do; `make nightly-status` says more"
    if last.get("result") == "running":
        said = last_said(last, clock or local_now())  # going now, or ended without a word: by the clock, not the day
        if said.startswith("a run is going now"):
            return (
                f"the night run is on: {said}{moved}",
                "nothing to do: `make nightly-status` says how it went once it ends",
            )
        return (
            f"the night run is on, but {said}{moved}",
            "nothing to do if the next run ends; `make nightly-status` says more",
        )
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
        if not (place.copy / TOOLS).is_file():
            out.append(
                "- Not right: the night copy is gone, so the scheduler has nothing to start. Fix: run "
                "`make nightly-on` again."
            )
    if last is not None:
        log = f" Its log: {last['log']}." if last.get("log") else ""
        out.append(f"- Last: {last_said(last, now)}.{log}")
    elif setup is not None:
        out.append("- Last: it hasn't run yet.")
    if setup is not None:
        out.append("- `make nightly-off` turns it off.")
    return out


# --- the command ------------------------------------------------------------------------------------------------------


def main(
    argv: list[str] | None = None,
    *,
    now: datetime.datetime | None = None,
    here: Path | None = None,
    tty: bool | None = None,
) -> int:
    """`here`: the repo this script is in (the tests' own); `tty`: whether a person is at a terminal (the tests')."""
    p = argparse.ArgumentParser(prog="schedule", description="The night run on this computer.", allow_abbrev=False)
    p.add_argument("command", choices=("on", "off", "status", "run"))
    p.add_argument("--root", type=Path, help="status and run: the repo's folder (on and off take this script's own)")
    p.add_argument("--weekly", action="store_true", help="run: the weekly part too, whatever the day")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    here = (here or Path(__file__).resolve().parents[2]).resolve()
    at = now or local_now()
    if args.command == "status":
        print("\n".join(status(Place.of(args.root or here), at)))
        return 0
    if args.command == "run":
        if args.root is None:
            print(
                "schedule: run needs --root, the repo's main folder (the scheduler's entry names it).", file=sys.stderr
            )
            return 2
        return run_night(Place(args.root), args.weekly, at)
    if kind() == "windows":
        print(WINDOWS, file=sys.stderr)
        return 2
    if args.root is not None:
        print(
            f"nightly-{args.command}: it works on the repo this script is in, and takes no --root. Fix: "
            f"{OWNERS.format(what=args.command)}.",
            file=sys.stderr,
        )
        return 2
    place, left = Place.of(here), []
    try:
        owner_only(here, args.command, (sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty)
        with locked(place) as mine:
            if not mine:
                raise NightError(
                    "a night run is going now. Fix: wait for it to end (`make nightly-status` says when it started), "
                    "then run this again"
                )
            if args.command == "on":
                turn_on(place, at)
            else:
                left = turn_off(place)
    except NotTheOwner as exc:
        print(f"nightly-{args.command}: {exc}.", file=sys.stderr)
        return 2
    except NightError as exc:
        print(f"nightly-{args.command}: {exc}.", file=sys.stderr)
        return 1
    except OSError as exc:  # a file or folder it couldn't write or take away: said plainly, never a traceback
        print(
            f"nightly-{args.command}: a file couldn't be changed ({exc}). Fix that, then run `make nightly-"
            f"{args.command}` again.",
            file=sys.stderr,
        )
        return 1
    if args.command == "on":
        wakes = (
            "If the computer is asleep then, it runs when it wakes; switched off, it waits for the next night."
            if kind() == "launchd"
            else "A night the computer is off or asleep is skipped."
        )
        print(
            "The night run is on. Every night at 02:23 this computer runs every check on main, in a copy of its own "
            f"({place.rel(place.copy)}), never in this folder; Mondays `make health` too. {wakes} It needs Docker "
            "open. Whatever reaches main runs then, unattended, as you. `make nightly-status` says how the last one "
            "went; `make nightly-off` turns it off."
        )
    else:
        print("The night run is off on this computer." + "".join(f" Left: {s}." for s in left))
    return 0


if __name__ == "__main__":
    sys.exit(main())
