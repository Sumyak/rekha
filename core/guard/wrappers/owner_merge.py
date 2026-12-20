#!/usr/bin/env python3
"""Check a pull request on this computer and merge it: make merge PR=12 (R086).

For a repository where GitHub's automatic checks don't run (tools/guard/config.toml [merge] github_checks =
false, from identities.github_checks in .rekha/profile.json). It does what CI and the approvals check do
elsewhere. The owner runs it in their terminal, and their typed yes is the approval. A coding agent, and anything
that isn't a terminal, is never asked for that yes: it is refused, or, where the owner chose that agents merge (C2,
[merge] agents), it merges what needs nobody and stops at the rest (guard/agent_merge.py says which is which).

It runs from main, so main's guard judges and never the pull request's copy:
1. This folder must be on main, exactly at GitHub's main, with nothing changed in the files that judge.
2. gh must be signed in as the owner (in an agent's run, or as the agent). The pull request must be open, not a
   draft, into main, from this repository, with no conflicts, and its branch must hold main's latest commit:
   what is checked is then what main becomes.
3. Its exact commit goes into a throwaway copy in the computer's temporary folder: a clone that borrows this
   folder's git objects. Not a git worktree: `make setup` installs git hooks, and a worktree shares the hooks
   of the owner's own folder.
4. Before anything of the pull request's runs, main's ci.py reads the whole diff (decisions, guard files,
   tests, migrations) and main's pr_shape.py the description. A finding stops it there.
5. Then the stack's steps (stack.toml [[merge.step]]: setup, every check, the audit) run in the copy. Each
   step's exit code, read here, is the result; what it printed goes to .rekha/logs/merge-<n>.log.
   For the checks, their own last line and a line for each of them must be there too (unsaid()).
   Where main's list says every changed path is the product's own, the lighter step leaves out the guard's tests.
6. The owner reads what the pull request is, each decision it adds with the words it quotes, and every file it
   changes that isn't plainly the product's code, tests or docs, and types yes. GitHub is asked again, and that
   commit and no other is merged (--match-head-commit).
   An agent's run asks nothing. What waits for the owner stops it after step 4, with the few lines to give them.

The copy, its database, Docker network and volume go away at the end, with every program a step was seen to
start: after a failure, an answer that isn't yes and Ctrl-C too. What a killed run left goes at the start of the
next one.

What it can't stop (spec 05, R086): the pull request's code runs here as the owner, as it does under `make dev`
on that branch, with no token handed to it. It can't change the checks made in step 4 or fake an exit code of
a program main starts, but the Makefile, the tests and the tools in step 5 are its own. So step 6 names
those it changes. A program that leaves its parent, its session and its variables behind at once isn't found: it can
outlive its step and write to this terminal. And an agent can open a terminal of its own, where nothing
shows that an agent did: that is a fence, not a wall. Where an agent merges, nobody reads step 6, so whatever may
decide how the checks work is the owner's; code that only lies in its own tests is for the reviews to catch.
Standard library only.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import functools
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import IO, Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

import tomllib  # noqa: E402 - 3.11's own, so after the check above

from guard import agent_merge, approvals, ci, log, paths, pins, registers  # noqa: E402
from guard.config import Config, MergeStep  # noqa: E402
from guard.decisions import DECISION_FILE, DECISIONS, MAX_BYTES  # noqa: E402
from guard.github import gh_api  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    FIX_RENDER,
    MANIFEST,
    MERGE_COMMAND,
    REKHA_NO_CHECKS,
    Parser,
    Refused,
    Runner,
    Use,
    call,
    clean_env,
    config,
    git,
    identities,
    json_out,
    next_merge,
    refuse,
    shorten,
)

PR = re.compile(r"[1-9][0-9]{0,9}")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MAIN = "main"
TIMEOUT_S = 60
FETCH_S = 600
STEP_S = 3600  # one step; longer than this is stuck
TICK_S = 60  # how often a running step says it is still running
SHOWN = 40  # files named one by one
LOOK_S = 1  # how often the programs a step starts are noted
AGENT_CHECK = "tools/db_reset.py"  # the one home of "did a coding agent start this?", as `make db-reset` asks it
ENV_NAMES = "tools/worktree_env.py"  # a folder's own database, ports and Docker project
PORT_CHECK = "tools/setup.py"  # `make setup`'s own test of a port
BODY_CHECK = "tools/checks/pr_shape.py"
FIX_DISK = "free some space on it, then run this again"
OFFLINE = re.compile(r"error connecting|internet connection|dial tcp|no such host|i/o timeout", re.IGNORECASE)
RENOVATE = "renovate/"  # the branches of the bot that updates packages
JUDGES = ("tools", ".rekha", ".github", "Makefile", "GNUmakefile", "makefile")  # what runs or is read from here
PROJECT_LABEL = "com.docker.compose.project"
OTHER_PORTS = (0, 1000, 2000, 3000)  # above the web port: the app's page, and the browser tests' two
# What the pull request's code gets of this terminal's variables, as a CI job would: no token under any name.
KEPT_ENV = re.compile(
    r"PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_[A-Z]+|TZ|(?:HTTPS?|NO|ALL)_PROXY|(?:https?|no|all)_proxy"
    r"|SSL_CERT_(?:FILE|DIR)|NODE_EXTRA_CA_CERTS|DOCKER_(?:HOST|CONTEXT|CONFIG)|XDG_(?:CACHE|DATA|CONFIG)_HOME"
    r"|REKHA_TOOLS_DIR|UV_(?:CACHE_DIR|PYTHON_INSTALL_DIR|NATIVE_TLS|SYSTEM_CERTS)|PNPM_HOME|PLAYWRIGHT_BROWSERS_PATH"
)
BLANK = "\u115f\u1160\u2800\u3164\uffa0"  # drawn as a space, though Unicode doesn't call them one
# Letters and marks nothing is drawn for (variation selectors and the like): shown as their number.
UNSEEN = re.compile("[\u034f\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
FIX_TERMINAL = f"open a terminal yourself, in this repo's folder, and run: {MERGE_COMMAND}"
FIX_AGENT = "paste this to your coding agent: "
FIX_GH = "check that gh works here (gh auth status) and the number is right, then run this again"
FIX_MAIN = "run this again from main as it is on GitHub: {command}"

PARSER = Parser("owner_merge.py", "Check a pull request on this computer and merge it, with the owner's typed yes.")
PARSER.add_argument("pr", help="the pull request number")
PARSER.add_argument("--decisions", default="", help="an agent's run: the decisions the owner said yes to in chat")
PARSER.add_argument("--commit", default="", help="an agent's run: the pull request's commit that holds them")


def say(text: str = "") -> None:
    print(text, flush=True)


def clean(text: str, limit: int = 600) -> str:
    """Text the pull request wrote, as it may be shown in the owner's terminal: one line a paragraph, never
    endless. Spaces of every kind are one plain space, and a control or invisible character (it could hide or
    rewrite what is above it) is its number: \\x1b."""

    def shown(ch: str) -> str:
        if ch.isspace() or ch in BLANK:
            return " "
        if unicodedata.category(ch)[0] != "C" and not UNSEEN.match(ch):
            return ch
        return ch.encode("unicode_escape", errors="backslashreplace").decode("ascii")

    lines = ["".join(map(shown, line[: limit + 1])).rstrip() for line in text.splitlines()]
    return "\n".join(line if len(line) <= limit else line[: limit - 1] + "…" for line in lines if line)


def columns() -> int:
    """How wide the owner's terminal is, without its last column, where some terminals already wrap."""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        wide = os.get_terminal_size(sys.stdout.fileno()).columns
        if wide > 0:
            return min(max(wide, 24), 100) - 1
    return 79


def wide(ch: str) -> int:
    """The most columns a terminal gives it: two for what some of them draw as two (CJK, symbols, emoji)."""
    return 2 if unicodedata.east_asian_width(ch) in "WFA" or unicodedata.category(ch) == "So" else 1


def quoted(text: str, indent: str) -> str:
    """Each line wrapped to the terminal and behind a bar, so nothing in it can pass for this script's own words."""
    out: list[str] = []
    room = columns() - len(indent) - 2
    for line in clean(text.strip()).splitlines() or ["(nothing)"]:
        while line:
            fits, used = 0, 0
            while fits < len(line) and used + wide(line[fits]) <= room:
                used += wide(line[fits])
                fits += 1
            space = line.rfind(" ", 0, fits + 1)
            cut = fits if fits == len(line) or not line[: max(space, 0)].strip() else space
            out.append(f"{indent}| {line[:cut].rstrip()}")
            line = line[cut:].lstrip()
    return "\n".join(out)


# --- who may run it, and from where ---------------------------------------------------------------------------


def tool(root: Path, rel: str) -> ModuleType:
    """One of main's own tools, loaded from this folder."""
    path = root / rel
    spec = importlib.util.spec_from_file_location(f"rekha_main_{path.stem}", path) if path.is_file() else None
    if spec is None or spec.loader is None:
        refuse(f"{rel} is missing, so this can't run safely", FIX_RENDER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks its own module up there
    spec.loader.exec_module(module)
    return module


def for_an_agent(root: Path, cfg: Config, pr: str, tty: bool | None) -> bool:
    """Whether this run is an agent's, which is never asked anything: a coding agent started it, or nobody can
    type here. Refused where only the owner merges (C2 = a person)."""
    check = tool(root, AGENT_CHECK)
    agent = check.run_by_an_agent(os.environ, check.parents())
    terminal = (sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty
    if cfg.merge.agents:
        return agent or not terminal
    if agent:
        refuse(
            "only the owner merges here, with a yes they type themselves, and a coding agent started this",
            next_merge("", pr),
        )
    if not terminal:
        refuse(
            "it asks you to type yes, so it needs a terminal, and this isn't one",
            FIX_TERMINAL.format(pr=pr),
        )
    return False


@dataclass(frozen=True)
class Repo:
    """What every question to GitHub needs: this folder, the repository, and how to run a command."""

    root: Path
    run: Runner
    host: str
    name: str  # <owner>/<name>
    command: str  # the owner's whole command, for a message

    def api(self, endpoint: str) -> Any:
        """`gh api` on this repository, by its full name: never by what this folder's origin says."""
        path = f"repos/{self.name}/{endpoint}" if endpoint != "user" else endpoint
        done = call(self.run, ["gh", "api", "--hostname", self.host, path], cwd=self.root, timeout=TIMEOUT_S)
        if done.returncode != 0 and OFFLINE.search(done.stderr or ""):
            refuse("this computer can't reach GitHub, so nothing was merged", "check the network, then run this again")
        return json_out(done.stdout) if done.returncode == 0 else None

    def main(self) -> str:
        data = self.api(f"git/ref/heads/{MAIN}")
        found = data.get("object") if isinstance(data, dict) else None
        sha = found.get("sha") if isinstance(found, dict) else None
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            refuse("GitHub didn't say where main is, so nothing was merged", FIX_GH)
        return sha


def signed_in(repo: Repo, agent: bool) -> None:
    """gh is the owner's here; in an agent's run it may be the agent's own account too."""
    known = identities(repo.root)
    owner, agents = known.get("owner_github_login"), known.get("agent_github_login") if agent else None
    if not owner:
        refuse(".rekha/profile.json doesn't name the owner's GitHub login", f"run {REKHA_NO_CHECKS}")
    user = repo.api("user")
    login = user.get("login") if isinstance(user, dict) else None
    if not isinstance(login, str):
        refuse("gh couldn't say who is signed in to GitHub here", "sign in with gh auth login, then run this again")
    if login.casefold() not in {owner.casefold(), str(agents or owner).casefold()}:
        if agents:
            refuse(
                f"gh is signed in as {shorten(login)}, and only {owner} or {agents} merges",
                f"run gh auth switch --user {agents}, then run this again",
            )
        refuse(
            f"gh is signed in as {shorten(login)}, and only the owner, {owner}, merges",
            f"run gh auth switch --user {owner}, then run this again",
        )


def on_main(repo: Repo, tip: str) -> None:
    """This folder is GitHub's main, and nothing that judges a pull request is changed in it."""
    fix = FIX_MAIN.format(command=repo.command)
    branch = git(repo.run, repo.root, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    if branch != MAIN:
        refuse(f"this folder is on {shorten(branch) or 'no branch'}, not main, and main's own checks must judge", fix)
    head = git(repo.run, repo.root, "rev-parse", "HEAD").stdout.strip()
    known = git(repo.run, repo.root, "cat-file", "-e", f"{tip}^{{commit}}").returncode == 0
    own = git(repo.run, repo.root, "rev-list", "--count", f"{tip if known else f'origin/{MAIN}'}..HEAD").stdout.strip()
    if own.isdigit() and int(own):
        refuse(
            f"main in this folder has {own} commit{'s' if own != '1' else ''} that GitHub's main doesn't have",
            f"{FIX_AGENT}\"main in my folder has commits that aren't on GitHub. Put them on a branch of their own, "
            'push it and open a pull request; then set main back to origin/main, losing nothing". Then run this again',
        )
    if head != tip:
        refuse(f"main in this folder isn't what main is on GitHub now ({tip[:12]})", fix)
    changed = git(repo.run, repo.root, "status", "--porcelain", "--untracked-files=all", "--", *JUDGES)
    if changed.returncode != 0 or changed.stdout.strip():
        files = ", ".join(shorten(line[3:]) for line in changed.stdout.splitlines()[:5]) or "git can't say which"
        refuse(
            f"files that check a pull request are changed in this folder and not merged ({files})",
            "commit them on a branch of their own or undo them (ask your coding agent), then run this again",
        )


# --- the pull request -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    """The pull request as GitHub describes it."""

    number: str
    title: str
    author: str
    branch: str
    body: str
    head: str
    raw: dict[str, Any] = field(repr=False)


def _at(data: Mapping[str, Any], *keys: str) -> Any:
    value: Any = data
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def read_pr(repo: Repo, number: str) -> Change:
    data = repo.api(f"pulls/{number}")
    if not isinstance(data, dict) or data.get("number") != int(number):
        refuse(f"GitHub didn't show pull request {number}, so nothing was merged", FIX_GH)
    if data.get("merged") is True:
        refuse(f"pull request {number} is already merged", "nothing to do; `git pull` brings it here")
    if data.get("state") != "open":
        refuse(f"pull request {number} isn't open", "merge only an open pull request")
    if data.get("draft") is not False:
        refuse(f"pull request {number} is a draft", "mark it ready for review on its page, then run this again")
    if _at(data, "base", "ref") != MAIN:
        refuse(f"pull request {number} doesn't go into main", "this merges only into main")
    known_as = str(_at(data, "base", "repo", "full_name") or repo.name)
    if known_as.casefold() != repo.name.casefold():
        refuse(
            f"this repository is {shorten(known_as)} on GitHub now, and the guard still calls it {repo.name}",
            f"record its new name: {REKHA_NO_CHECKS}, and merge that change on its page",
        )
    for side in ("base", "head"):
        if str(_at(data, side, "repo", "full_name")).casefold() != repo.name.casefold():
            refuse(
                f"pull request {number} comes from another repository, and checking it would run a stranger's code "
                "on this computer",
                "don't merge it this way; ask your coding agent to make the change on a branch of this repository",
            )
    head, ref = _at(data, "head", "sha"), _at(data, "head", "ref")
    if data.get("mergeable") is False:
        refuse(f"pull request {number} has conflicts with main", update_branch(number, ref))
    if not isinstance(head, str) or not SHA.fullmatch(head) or not isinstance(ref, str):
        refuse(f"GitHub didn't say which commit pull request {number} is at", FIX_GH)
    body = data.get("body")
    title, author = str(data.get("title") or ""), str(_at(data, "user", "login") or "")
    return Change(number, title, author, ref, body if isinstance(body, str) else "", head, data)


def update_branch(number: str, branch: object) -> str:
    if str(branch).startswith(RENOVATE):  # an agent's commit on it would end the standing yes for Renovate's own
        return (
            f"pull request {number} is Renovate's: on its page, tick the box in the description that asks Renovate to "
            "rebase it, wait until its new commit is there, then run this again"
        )
    return (
        f'{FIX_AGENT}"pull request {number} is behind main: merge origin/main into its branch, settle any conflict, '
        'run make verify-full and push it". Then run this again'
    )


# --- the throwaway copy ---------------------------------------------------------------------------------------


@dataclass
class Copy:
    folder: Path
    project: str  # its Docker Compose project
    started: bool = False  # whether a step ran, so that Docker may hold something of it


def prefix(root: Path) -> str:
    """The start of every copy's folder name for this repo, so that a leftover is known as this repo's own."""
    return f"rekha-merge-{hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:8]}-"


def temp_folder() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def new_copy(root: Path, number: str, names: ModuleType) -> Copy:
    """A folder name whose own database and web ports nobody uses now."""
    in_use = tool(root, PORT_CHECK).port_in_use
    for _ in range(100):
        folder = temp_folder() / f"{prefix(root)}pr{number}-{secrets.token_hex(3)}"
        own = names.derive(folder.name)
        if not folder.exists() and not any(map(in_use, (own.db_port, *(own.web_port + n for n in OTHER_PORTS)))):
            return Copy(folder, own.compose_project)
    refuse("no free ports on this computer for the copy's database", "close other running apps, then run this again")


def fill(repo: Repo, copy: Copy, change: Change, tip: str) -> None:
    """The pull request's commit, checked out in the copy. git checks an object against its name, so whatever
    server sent it, this is the commit GitHub named. No hook of anyone's runs."""
    fix = "check the network, then run this again"
    got = call(
        repo.run,
        ["git", "-C", str(repo.root), "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{change.number}/head"],
        cwd=repo.root,
        timeout=FETCH_S,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if got.returncode != 0 or git(repo.run, repo.root, "cat-file", "-e", f"{change.head}^{{commit}}").returncode != 0:
        refuse(f"git couldn't fetch pull request {change.number}: {shorten(got.stderr)}", fix)
    holds = git(repo.run, repo.root, "merge-base", "--is-ancestor", tip, change.head)
    if holds.returncode != 0:
        refuse(
            f"pull request {change.number} doesn't hold main's latest changes, so checking it wouldn't check what main "
            "becomes",
            update_branch(change.number, change.branch),
        )
    quiet = ["-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false"]
    for args in (
        ["clone", "--quiet", "--shared", "--no-checkout", "--no-tags", "--single-branch", "--branch", MAIN]
        + ["--template=", str(repo.root), str(copy.folder)],
        ["-C", str(copy.folder), "remote", "set-url", "origin", f"https://{repo.host}/{repo.name}.git"],
        ["-C", str(copy.folder), "checkout", "--quiet", "--detach", change.head],
    ):
        done = call(repo.run, ["git", *quiet, *args], cwd=repo.root, timeout=FETCH_S)
        if done.returncode != 0:
            refuse(f"git couldn't make the throwaway copy: {shorten(done.stderr)}", "run this again; if it stays, ask")


def step_env(root: Path, copy: Copy, env: Mapping[str, str]) -> dict[str, str]:
    """What the pull request's code sees: a CI job's variables (CI=true: locked installs only), no token, a gh
    with no login, and programs only from absolute folders outside this repo, so none is picked up from the
    checked code by its name."""
    kept = {k: v for k, v in env.items() if KEPT_ENV.fullmatch(k)}
    inside = str(root.resolve())
    folders = [p for p in kept.get("PATH", "").split(os.pathsep) if os.path.isabs(p)]
    kept["PATH"] = os.pathsep.join(p for p in folders if not (os.path.realpath(p) + os.sep).startswith(inside + os.sep))
    return kept | {
        "CI": "true",
        "NO_COLOR": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GH_PROMPT_DISABLED": "1",
        "GH_CONFIG_DIR": str(copy.folder / ".git" / "no-gh-login"),
    }


# --- running the steps ----------------------------------------------------------------------------------------


Family = dict[int, str]  # a process the step started: when it started, so that a number used again isn't it


def _running() -> dict[int, tuple[int, int, str]]:
    """Every process of this computer now: its parent, its group, when it started."""
    try:
        table = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,pgid=,lstart="], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    rows = (line.split(None, 3) for line in table.stdout.splitlines())
    return {int(r[0]): (int(r[1]), int(r[2]), r[3]) for r in rows if len(r) == 4 and "".join(r[:3]).isdigit()}


def look(step: int, seen: Family) -> None:
    """Add every process below the step, or below or in a group of one seen before, to `seen`: also one that made
    a session of its own (a browser, a web server) and whose parent has gone since."""
    now = _running()
    own = {pid for pid, when in seen.items() if pid in now and now[pid][2] == when} | {step}
    groups = {now[pid][1] for pid in own if pid in now} | {step}
    while new := {p for p, (above, group, _) in now.items() if p not in own and (above in own or group in groups)}:
        own |= new
        groups |= {now[pid][1] for pid in new}
    seen.update({pid: now[pid][2] for pid in own if pid in now and pid != step})


def of_the_copy(folder: Path) -> Family:
    """Programs whose command line or variables name the copy's folder: every step gets it in a variable, so this
    finds one that left its parent and its group before anyone looked."""
    every = ["ps", "-axEww" if sys.platform == "darwin" else "axeww", "-o", "pid=,command="]
    try:
        table = subprocess.run(every, capture_output=True, timeout=10, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    name, now = os.fsencode(folder.name), _running()
    pids = {int(line.split(None, 1)[0]) for line in table.splitlines() if name in line}
    above = os.getpid()
    while above in now and above > 1:  # never this script or what started it
        pids.discard(above)
        above = now[above][0]
    return {pid: now[pid][2] for pid in pids if pid in now}


def stop(process: subprocess.Popen[bytes], folder: Path, seen: Family) -> None:
    """End a step and everything it was seen to start: as Ctrl-C would, then harder. A step that ended by itself
    may have left programs running: they go too."""
    look(process.pid, seen)
    for sign, wait in ((signal.SIGINT, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        with contextlib.suppress(OSError):
            os.killpg(process.pid, sign)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(wait)
            break
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGKILL)
    seen |= of_the_copy(folder)
    now = _running()
    for pid, when in seen.items():
        if pid in now and now[pid][2] == when:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


def run_step(step: MergeStep, folder: Path, env: dict[str, str], out: IO[bytes]) -> int | None:
    """The step's exit code; None when it took too long or couldn't start."""
    try:
        process = subprocess.Popen(
            step.run, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True
        )
    except OSError as e:
        out.write(f"{step.run[0]} couldn't start: {e}\n".encode())
        return None
    started = said = time.monotonic()
    seen: Family = {}
    try:
        while True:
            look(process.pid, seen)
            try:
                return process.wait(LOOK_S)
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if now - started > STEP_S:
                    out.write(b"stopped: it took over an hour\n")
                    return None
                if now - said >= TICK_S:
                    said = now
                    minutes = int(now - started) // 60
                    say(f"      still running, {minutes} minute{'s' if minutes != 1 else ''} so far")
    finally:
        with undisturbed():  # nor does a second Ctrl-C leave it running
            stop(process, folder, seen)  # also after it ended: what it left running goes with it


def _took(seconds: float) -> str:
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


Step = Callable[[MergeStep, Path, dict[str, str], IO[bytes]], int | None]


def printed(path: Path, start: int) -> str:
    with path.open("rb") as f:
        f.seek(start)
        return f.read().decode("utf-8", errors="replace")


def tail(path: Path, lines: int = 25) -> str:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 20_000))
        text = f.read().decode("utf-8", errors="replace")
    return "\n".join(clean(text, 300).splitlines()[-lines:])


# --- judging --------------------------------------------------------------------------------------------------


def judge(repo: Repo, copy: Copy, change: Change, tip: str) -> int:
    """Main's guard on the whole diff, and main's check of the description. Nothing of the pull request's has
    run. Returns how many files it changes."""
    fix = f'{FIX_AGENT}"make merge PR={change.number} refused", with the lines above. Then run this again'
    try:
        findings, count = ci.run(copy.folder, tip, change.body[: ci.MAX_BODY], change.raw, gh_api(clean_env()))
    except ci.CantCheck as e:
        say(quoted(e.what, "    "))
        refuse("the guard can't read this pull request's changes (above)", fix)
    with tempfile.TemporaryDirectory(prefix="rekha-merge-event-") as folder:
        event = Path(folder) / "event.json"
        event.write_text(json.dumps({"pull_request": change.raw}), encoding="utf-8")
        if not (repo.root / BODY_CHECK).is_file():
            refuse(f"{BODY_CHECK} is missing, so the description can't be checked", FIX_RENDER)
        shape = call(
            repo.run,
            [sys.executable, "-I", str(repo.root / BODY_CHECK)],
            cwd=repo.root,
            timeout=TIMEOUT_S,
            env={**os.environ, "GITHUB_EVENT_PATH": str(event)},
        )
    if shape.returncode != 0:
        findings = [*findings, shape.stdout.strip() or shape.stderr.strip()]
    if findings:
        say()
        for finding in findings:
            say(quoted(finding, "    "))
            say()
        many = "problem" if len(findings) == 1 else "problems"
        refuse(f"not merged: the guard found {len(findings)} {many} in pull request {change.number} (above)", fix)
    return count


@dataclass(frozen=True)
class Asks:
    """What the owner's yes covers besides the code."""

    decisions: tuple[agent_merge.Added, ...]
    files: tuple[str, ...]  # every file it changes that isn't plainly the product's own, new ones first
    unknown: frozenset[str] = frozenset()  # those of them that are of no kind Rekha knows and can't change a check


def touched(repo_git: ci.Git, tip: str) -> list[str]:
    """Every path the pull request changes, old name and new."""
    return sorted({p for c in ci.changes(repo_git, tip) for p in (c.old, c.new) if p})


def ordinary(cfg: Config, repo_git: ci.Git, rels: Sequence[str], globs: Sequence[str], tip: str) -> set[str]:
    """Those that are plainly the product's own code, tests or docs: listed, and not a hidden file, a setting of
    the test runs, what agents follow as instructions (but as main's scaffold writes it), a link or another
    repository. Anything not thought of isn't in it, so it is shown."""
    tree = (line.partition("\t") for line in repo_git.text("ls-tree", "-r", "-z", "HEAD").split("\0"))
    odd = {name for meta, _, name in tree if meta and not meta.startswith("100")}
    deep = tuple(glob for glob in globs if "/" in glob)  # one without a folder is that file at the top, no other

    def told(rel: str) -> bool:
        if paths.matching_rel(rel, cfg.merge.instructions, ignore_case=True) is None:
            return False
        shape = functools.partial(repo_git.blob, tip)
        return not registers.as_shaped(cfg.merge.shapes, rel, shape, repo_git.blob("HEAD", rel))

    return {
        rel
        for rel in rels
        if rel.isprintable()
        and rel not in odd
        and not any(part.startswith(".") for part in rel.split("/"))
        and (rel in globs or paths.matching_rel(rel, deep, ignore_case=False) is not None)
        and paths.matching_rel(rel, cfg.tests.config, ignore_case=True) is None
        and not told(rel)
    }


def fitting(steps: Sequence[MergeStep], copy: Copy, cfg: Config, tip: str) -> list[MergeStep]:
    """The steps for this change: a lighter one where the stack has it and every path the pull request changes is
    plainly one its list takes. Main's git diff and main's list say so. In doubt it is the whole step: a diff that
    can't be read, no change at all, a name that isn't plain text."""
    repo_git = ci.Git(copy.folder)

    def fits(light: MergeStep) -> bool:
        try:
            changed = touched(repo_git, tip)
            return bool(changed) and ordinary(cfg, repo_git, changed, light.only, tip) == set(changed)
        except (ci.CantCheck, OSError, ValueError, IndexError):
            return False

    return [step.light if step.light and fits(step.light) else step for step in steps]


def unsaid(step: MergeStep, root: Path, folder: Path, printed: str) -> str | None:
    """Why a step's exit code 0 is no pass: it didn't print its last line, or a check that main's list and the
    pull request's both have is missing. A step that never ran its checks ends 0 too."""
    if not step.ends:
        return None
    lines = printed.splitlines()
    if not any(re.fullmatch(re.escape(step.ends) + r" +[\d.]+s\s*", line) for line in lines[-5:]):
        return f"it never printed `{step.ends}`"
    try:
        mains, its = (tomllib.loads((top / step.ladder).read_text("utf-8"))["step"] for top in (root, folder))
        expected = [s["id"] for s in mains if "full" in s["levels"] and s["id"] in {i["id"] for i in its}]
    except (OSError, ValueError, KeyError, TypeError):
        return f"{step.ladder} can't be read"
    done = {words[1] for line in lines if len(words := line.split()) > 1 and words[0] in ("ok", "skipped")}
    missing = [name for name in expected if name not in done]
    return f"it says nothing of {', '.join(missing[:5])}" if missing or not expected else None


def asks(repo: Repo, copy: Copy, cfg: Config, tip: str) -> Asks:
    repo_git = ci.Git(copy.folder)
    before, after = repo_git.names(tip, DECISIONS), repo_git.names("HEAD", DECISIONS)
    decisions: list[agent_merge.Added] = []
    quoted_here = set()
    for name in sorted(set(after) - set(before)):
        m = DECISION_FILE.fullmatch(name)
        if m is None:
            continue
        text = (repo_git.blob("HEAD", f"{DECISIONS}/{name}") or b"")[:MAX_BYTES].decode("utf-8", errors="replace")
        read = approvals.read(m.group(1), text)
        what, words = (read.changed, read.words) if read else (name.removesuffix(".md"), None)
        decisions.append(agent_merge.Added(m.group(1), what, words))
        quoted_here.add(f"{DECISIONS}/{name}")
    listed = json_out((repo.root / MANIFEST).read_text(encoding="utf-8"))
    files = listed.get("files") if isinstance(listed, dict) else None
    if not isinstance(files, dict):
        refuse(f"{MANIFEST} can't be read", "restore it from git, then run this again")
    changed = touched(repo_git, tip)
    plain = ordinary(cfg, repo_git, changed, cfg.merge.ordinary, tip)
    harmless = ordinary(cfg, repo_git, changed, ["**/*"], tip)
    named: list[tuple[bool, str]] = []
    unknown: set[str] = set()
    for rel in changed:
        entry = files.get(rel)
        owned = isinstance(entry, dict) and entry.get("kind") == "owned"
        guarded = paths.matching_rel(rel, cfg.guard_files, ignore_case=True) is not None
        lists = next((r for r in cfg.merge.registers if r.path.casefold() == rel.casefold()), None)
        if rel in quoted_here or (rel in plain and not owned and not guarded and not lists):
            continue
        form = entry.get("hash") if isinstance(entry, dict) else None
        data = [repo_git.blob(rev, rel) for rev in (tip, "HEAD")]
        if lists and not owned and not guarded and registers.only_adds(lists, data[0], data[1]):
            continue  # a new module's own line, the ways in of a rule
        if form and None not in data and pins.digest(data[0] or b"", form) == pins.digest(data[1] or b"", form):
            continue  # only the version of a package already listed moved
        named.append((data[0] is not None, rel))
        if rel in harmless and entry is None and not guarded and not lists and not agent_merge.can_tell_a_tool(rel):
            unknown.add(rel)
    return Asks(tuple(decisions), tuple(rel for _, rel in sorted(named)), frozenset(unknown))


def some(files: Sequence[str]) -> None:
    for rel in files[:SHOWN]:
        say(quoted(rel, "  "))
    if len(files) > SHOWN:
        say(f"  and {len(files) - SHOWN} more: see them on its page")


def show(change: Change, count: int, steps: Sequence[MergeStep], found: Asks, url: str) -> None:
    say()
    say(f"Pull request {change.number}, by {shorten(change.author)}, {count} file{'s' if count != 1 else ''} changed:")
    say(quoted(change.title, "  "))
    say(f"  Read it: {url}")
    say()
    say("Passed on this computer, on exactly that commit:")
    say("  - the guard's check of every changed file, and the description")
    for step in steps:
        say(f"  - {step.says}")
        if step.skips:
            say(f"    ({step.skips})")
    if found.decisions:
        many = "a decision" if len(found.decisions) == 1 else f"{len(found.decisions)} decisions"
        say()
        say(f"It adds {many}. Your yes here is your yes to {'it' if len(found.decisions) == 1 else 'each of them'}:")
        for one in found.decisions:
            say(f"  {one.id} changes:")
            say(quoted(one.changed, "    "))
            if one.words:
                say("    and says you answered:")
                say(quoted(one.words, "    "))
            else:
                say("    and quotes no answer from you.")
    telling = [rel for rel in found.files if rel not in found.unknown]
    if telling:
        say()
        say("It also changes these files, which aren't plainly the product's code, its tests or its docs. Any of")
        say('them may decide how the checks work, and then part of "passed" is its own word. Read them before you say')
        say("yes, or ask someone who can:")
        some(telling)
    if found.unknown:
        say()
        say("It also changes these. Rekha doesn't know this kind of file, so have a look at them on its page:")
        some([rel for rel in found.files if rel in found.unknown])
    say()


@dataclass(frozen=True)
class Given:
    """What an agent's command says the owner agreed to in chat. The hook read the owner's yes in the session before
    it let the command run, for these decisions as this commit has them (rules/merge_guard.py)."""

    decisions: frozenset[str] = frozenset()
    commit: str = ""


def needs_nobody(cfg: Config, change: Change, found: Asks, given: Given) -> None:
    """An agent's run goes on only when nothing waits for the owner, or their yes in chat covers all of it."""
    waiting = agent_merge.waits(cfg, found.decisions, found.files, found.unknown)
    if waiting.nothing:
        return
    ids = sorted(d.id for d in waiting.decisions)
    if not waiting.chat:
        say()
        say("Not merged. Give the owner these lines, as they are:")
        say()
        say(quoted(agent_merge.for_the_owner(change.number, change.title, waiting), "  "))
        say()
        say("To let it in, they open their own terminal in this project's folder and paste this line. It checks")
        say("everything again and asks them to type yes:")
        say()
        say(MERGE_COMMAND.format(pr=change.number))
        say()
        fix = "give the owner the lines above"
        if waiting.others and not waiting.guard and cfg.merge.agents != agent_merge.SMALL:
            files = ", ".join(shorten(rel) for rel in waiting.others[: agent_merge.NAMED])
            fix += (
                f"; or ask them in chat: a decision that names {files} "
                "(make decision NAME=<short-name> MODULES=repo) and their plain yes to it let you merge this yourself"
            )
        refuse(f"pull request {change.number} waits for the owner, so nothing was merged", fix)
    if given.commit != change.head or given.decisions != frozenset(ids):
        yes = f"{MERGE_COMMAND.format(pr=change.number)} DECISIONS={','.join(ids)} COMMIT={change.head}"
        many = "decision" if len(ids) == 1 else "decisions"
        refuse(
            f"pull request {change.number} goes in on the owner's yes in chat to {many} {', '.join(ids)}, so nothing "
            "was merged yet",
            f"if they typed that yes in this session, run: {yes}. If not, switch to the pull request's branch, ask "
            f"them with the lines make decision-ask ID={ids[0]} prints, quote their whole reply in the decision, push, "
            f"and run make merge PR={change.number} on main again",
        )
    say(f"      the owner said yes in chat to {', '.join(ids)}")


def agreed(number: str, answer: Callable[[str], str]) -> bool:
    with contextlib.suppress(Exception):  # what was typed while it ran is no answer to this question
        import termios

        termios.tcflush(sys.stdin, termios.TCIFLUSH)
    try:
        typed = answer(f"Type yes to merge pull request {number} into main (anything else stops): ")
    except EOFError:
        typed = ""
    return typed.strip().casefold() == "yes"


# --- leaving nothing behind -----------------------------------------------------------------------------------


def docker_leftovers(run: Runner, root: Path, project: str) -> bool:
    """Remove the containers, networks and volumes of one Compose project; whether all of it went."""
    own = f"label={PROJECT_LABEL}={project}"
    good = True
    for find, remove in (
        (["docker", "ps", "--all", "--quiet", "--filter", own], ["docker", "rm", "--force", "--volumes"]),
        (["docker", "network", "ls", "--quiet", "--filter", own], ["docker", "network", "rm"]),
        (["docker", "volume", "ls", "--quiet", "--filter", own], ["docker", "volume", "rm", "--force"]),
    ):
        try:
            found = call(run, find, cwd=root, timeout=TIMEOUT_S)
            ids = found.stdout.split()
            if found.returncode != 0 or (ids and call(run, [*remove, *ids], cwd=root, timeout=120).returncode != 0):
                good = False
        except Refused:
            good = False
    return good


def clear(run: Runner, root: Path, copy: Copy) -> None:
    if copy.started and not docker_leftovers(run, root, copy.project):
        say(f"note: Docker kept something of the throwaway copy, so it is still there: {copy.folder}")
        say("The next make merge clears both, once Docker runs.")
        return  # the folder stays too: its name is how the next run finds what to clear
    shutil.rmtree(copy.folder, ignore_errors=True)
    if copy.folder.exists():
        say(f"note: the throwaway copy couldn't be removed. Delete this folder yourself: {copy.folder}")


def sweep(run: Runner, root: Path, names: ModuleType) -> None:
    """What a run that was killed outright left behind (this repo's only: nobody else holds the lock)."""
    for folder in sorted(temp_folder().glob(f"{prefix(root)}*")):
        if folder.is_dir() and not folder.is_symlink():
            clear(run, root, Copy(folder, names.derive(folder.name).compose_project, started=True))


@contextlib.contextmanager
def one_at_a_time(root: Path) -> Iterator[None]:
    folder = root / log.LOG_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "merge.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            refuse("another make merge is running for this repo", "wait until it ends, then run this again")
        yield


@contextlib.contextmanager
def stops_like_ctrl_c() -> Iterator[None]:
    """A closed terminal or a `kill` ends this as Ctrl-C does, so that it clears up. Ctrl-C itself too: a
    program that started this may have left it ignored."""

    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    before = {s: signal.signal(s, interrupt) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, handler in before.items():
            signal.signal(s, handler)


@contextlib.contextmanager
def undisturbed() -> Iterator[None]:
    """Clearing up isn't cut short by a second Ctrl-C."""
    before = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, handler in before.items():
            signal.signal(s, handler)


# --- the command ----------------------------------------------------------------------------------------------


def check_and_merge(
    use: Use,
    repo: Repo,
    cfg: Config,
    number: str,
    run_one: Step,
    answer: Callable[[str], str] | None,
    given: Given,
    state: dict[str, bool],
) -> int:
    """`answer` asks the owner; None in an agent's run, where nobody is asked."""
    root, run = repo.root, repo.run
    signed_in(repo, answer is None)
    change, tip = read_pr(repo, number), repo.main()
    on_main(repo, tip)
    service = cfg.stop.service
    if service and call(run, list(service.probe), cwd=root, timeout=TIMEOUT_S).returncode != 0:
        refuse(f"{service.name} isn't running, and the checks need it", f"{service.fix}, then run this again")

    names = tool(root, ENV_NAMES)
    sweep(run, root, names)
    use.extra = {"commit": change.head} | ({"by": "agent"} if answer is None else {})
    copy = new_copy(root, number, names)
    steps: Sequence[MergeStep] = cfg.merge.steps
    record = root / log.LOG_DIR / f"merge-{number}.log"
    url = f"https://{repo.host}/{repo.name}/pull/{number}"
    try:
        total = len(steps) + 1
        at = f"Checking pull request {number} at {change.head[:12]}, in a throwaway copy."
        if answer is None:
            say(f"{at} It asks nothing:")
            say("it merges when everything passes, or says what waits for the owner.")
        else:
            say(f"{at} Keep this window open and the")
            say("computer awake. Ctrl-C stops it, and nothing is merged until you say yes.")
        say(f"[1/{total}] the guard's check of every changed file, and the description")
        fill(repo, copy, change, tip)
        count = judge(repo, copy, change, tip)
        found = asks(repo, copy, cfg, tip)
        if answer is None:
            needs_nobody(cfg, change, found, given)
        steps = fitting(steps, copy, cfg, tip)
        for takes in (step.takes for step in steps if step.takes):
            say(f"      passed. The rest usually takes {takes}.")
        env = step_env(root, copy, os.environ)
        with record.open("wb") as out:
            for i, step in enumerate(steps, start=2):
                say(f"[{i}/{total}] {step.says}")
                if step.skips:
                    say(f"      {step.skips}")
                out.write(f"\n=== {' '.join(step.run)}\n".encode())
                out.flush()
                copy.started = True
                began = time.monotonic()
                start = out.tell()
                code = run_one(step, copy.folder, env, out)
                out.flush()
                if code == 0 and (why := unsaid(step, root, copy.folder, printed(record, start))):
                    say()
                    say(quoted(tail(record), "    "))
                    say()
                    refuse(
                        f"not merged: {step.says} ended without a word of complaint, but {why}, so nothing shows "
                        f"that the checks ran (all of it in {record.relative_to(root).as_posix()})",
                        "read the files it changes with someone who can: one of them may switch the checks off",
                    )
                if code != 0:
                    say()
                    say(quoted(tail(record), "    "))
                    say()
                    if "No space left on device" in tail(record):
                        refuse("not merged: this computer's disk is full, so the checks couldn't finish", FIX_DISK)
                    refuse(
                        f"not merged: {step.says} failed on pull request {number} (the end of it is above, all of "
                        f"it in {record.relative_to(root).as_posix()})",
                        f'{FIX_AGENT}"{" ".join(step.run)} fails on pull request {number} in make merge", with the '
                        "lines above. When it is fixed and pushed, run this again",
                    )
                say(f"      passed in {_took(time.monotonic() - began)}")
        if answer is not None:
            show(change, count, steps, found, url)
        if answer is not None and not agreed(number, answer):
            use.result = "declined"
            say("Not merged: you didn't type yes. The pull request is as it was.")
            return 1
        if read_pr(repo, number).head != change.head:
            refuse(f"pull request {number} changed while it was checked, so nothing was merged", "run this again")
        if repo.main() != tip:
            refuse("main changed while this was checked, so nothing was merged", update_branch(number, change.branch))
        state["merging"] = True
        try:
            done = call(
                run,
                ["gh", "pr", "merge", number, "--merge", "--match-head-commit", change.head]
                + ["--repo", f"{repo.host}/{repo.name}"],
                cwd=root,
                timeout=TIMEOUT_S,
            )
        except Refused:
            refuse(
                f"GitHub didn't answer in time, so pull request {number} may already be merged",
                f"look at its page first ({url}); run this again only if it is still open",
            )
        state["merging"] = False
        if done.returncode != 0 and "merge commits are not allowed" in done.stderr.lower():
            refuse(
                "merge commits are switched off on GitHub, and this merges with one",
                f"on https://{repo.host}/{repo.name}/settings tick Allow merge commits, then run this again",
            )
        if done.returncode != 0:
            refuse(f"GitHub didn't merge pull request {number}: {shorten(done.stderr)}", FIX_GH)
        use.result = "merged"
        say(f"Merged pull request {number} into main, at {change.head[:12]}. Bring it here with: git pull --ff-only")
        return 0
    finally:
        with undisturbed():
            clear(run, root, copy)
            state["left"] = copy.folder.exists()


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    run_one: Step = run_step,
    tty: bool | None = None,
    answer: Callable[[str], str] = input,
) -> int:
    state = {"merging": False, "left": False}
    code = 1
    try:
        with Use("owner_merge", argv, root) as use, stops_like_ctrl_c():
            args = PARSER.parse_args(use.argv)
            if not PR.fullmatch(args.pr):
                refuse(f"`{shorten(args.pr)}` isn't a pull request number", "pass the number only: make merge PR=12")
            for name in set(os.environ) - set(clean_env()):  # what aims git or gh at another repo or host
                del os.environ[name]
            cfg = config(use.root)
            if cfg.merge.github_checks:
                refuse(
                    "GitHub's automatic checks run on this repository, so it merges there, once they pass",
                    "merge on the pull request's page. If the checks no longer run, record it once: "
                    f"{REKHA_NO_CHECKS}; merge that one change on its page (this command can't check it yet)",
                )
            agent = for_an_agent(use.root, cfg, args.pr, tty)
            given = Given(frozenset(filter(None, args.decisions.split(","))), args.commit)
            host, _, name = cfg.repository.partition("/")
            if not name or not cfg.merge.steps:
                refuse("tools/guard names no repository or no checks for this, so nothing was run", FIX_RENDER)
            repo = Repo(use.root, run, host, name.removesuffix(".git"), MERGE_COMMAND.format(pr=args.pr))
            with one_at_a_time(use.root):
                try:
                    asked = None if agent else answer
                    code = check_and_merge(use, repo, cfg, args.pr, run_one, asked, given, state)
                except OSError as e:
                    if e.errno not in (errno.ENOSPC, errno.EDQUOT):
                        raise
                    refuse("this computer's disk is full, so nothing was merged", FIX_DISK)
    except KeyboardInterrupt:
        say()
        if state["merging"]:
            say("Stopped while GitHub was merging it: look at the pull request's page to see whether it is merged.")
        else:
            say("Stopped. Nothing was merged." + ("" if state["left"] else " The throwaway copy is gone."))
        return 130
    return code


if __name__ == "__main__":
    raise SystemExit(main())
