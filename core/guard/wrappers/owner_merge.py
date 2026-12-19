#!/usr/bin/env python3
"""Check a pull request on the owner's computer and merge it: make merge PR=12 (R086).

For a repository where GitHub's automatic checks don't run (tools/guard/config.toml [merge] github_checks =
false, from identities.github_checks in .rekha/profile.json). It does what CI and the approvals check do
elsewhere, and only the owner runs it: their typed yes is the approval, so it refuses a coding agent and
anything that isn't a terminal.

It runs from main, so main's guard judges and never the pull request's copy:
1. This folder must be on main, exactly at GitHub's main, with nothing changed in the files that judge.
2. gh must be signed in as the owner. The pull request must be open, not a draft, into main, from this
   repository, with no conflicts, and its branch must hold main's latest commit: what is checked is then what
   main becomes.
3. Its exact commit goes into a throwaway copy in the computer's temporary folder: a clone that borrows this
   folder's git objects. Not a git worktree: `make setup` installs git hooks, and a worktree shares the hooks
   of the owner's own folder.
4. Before anything of the pull request's runs, main's ci.py reads the whole diff (decisions, guard files,
   tests, migrations) and main's pr_shape.py the description. A finding stops it there.
5. Then the stack's steps (stack.toml [[merge.step]]: setup, every check, the audit) run in the copy. Each
   step's exit code, read here, is the result; what it printed goes to .rekha/logs/merge-<n>.log.
   Where main's list says every changed path is the product's own, the lighter step leaves out the guard's tests.
6. The owner reads what the pull request is, each decision it adds with the words it quotes, and which of the
   files that decide how checks work it changes, and types yes. GitHub is asked again, and that commit and no
   other is merged (--match-head-commit).

The copy, its database, Docker network and volume and every program it started go away at the end: after a
failure, an answer that isn't yes and Ctrl-C too. What a killed run left goes at the start of the next one.

What it can't stop (spec 05, R086): the pull request's code runs here as the owner, as it does under `make dev`
on that branch, with no token handed to it. It can't change the checks made in step 4 or fake an exit code of
a program main starts, but the Makefile, the tests and the tools in step 5 are its own. So step 6 names
those it changes. Standard library only.
"""

from __future__ import annotations

import contextlib
import fcntl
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
import textwrap
import time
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

from guard import approvals, ci, log, paths, pins  # noqa: E402
from guard.config import Config, MergeStep  # noqa: E402
from guard.decisions import DECISION_FILE, DECISIONS  # noqa: E402
from guard.github import gh_api  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    FIX_RENDER,
    MANIFEST,
    MERGE_COMMAND,
    REKHA_IDENTITIES,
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
    owners_merge,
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
AGENT_CHECK = "tools/db_reset.py"  # the one home of "did a coding agent start this?", as `make db-reset` asks it
ENV_NAMES = "tools/worktree_env.py"  # a folder's own database, ports and Docker project
PORT_CHECK = "tools/setup.py"  # `make setup`'s own test of a port
BODY_CHECK = "tools/checks/pr_shape.py"
JUDGES = ("tools", ".rekha", ".github", "Makefile", "GNUmakefile", "makefile")  # what runs or is read from here
PROJECT_LABEL = "com.docker.compose.project"
OTHER_PORTS = (0, 1000, 2000, 3000)  # above the web port: the app's page, and the browser tests' two
# What the pull request's code gets of this terminal's variables, as a CI job would: no token under any name.
KEPT_ENV = re.compile(
    r"PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_[A-Z]+|TZ|(?:HTTPS?|NO|ALL)_PROXY|(?:https?|no|all)_proxy"
    r"|SSL_CERT_(?:FILE|DIR)|NODE_EXTRA_CA_CERTS|DOCKER_(?:HOST|CONTEXT|CONFIG)|XDG_(?:CACHE|DATA|CONFIG)_HOME"
    r"|REKHA_TOOLS_DIR|UV_(?:CACHE_DIR|PYTHON_INSTALL_DIR|NATIVE_TLS|SYSTEM_CERTS)|PNPM_HOME|PLAYWRIGHT_BROWSERS_PATH"
)
FIX_TERMINAL = f"open a terminal yourself, in this repo's folder, and run: {MERGE_COMMAND}"
FIX_AGENT = "paste this to your coding agent: "
FIX_GH = "check that gh works here (gh auth status) and the number is right, then run this again"
FIX_MAIN = "run this again from main as it is on GitHub: {command}"

PARSER = Parser("owner_merge.py", "Check a pull request on this computer and merge it, with the owner's typed yes.")
PARSER.add_argument("pr", help="the pull request number")


def say(text: str = "") -> None:
    print(text, flush=True)


def clean(text: str, limit: int = 600) -> str:
    """Text the pull request wrote, as it may be shown in the owner's terminal: one line a paragraph, no
    control or invisible characters (they could hide or rewrite what is above them), never endless."""
    lines = [shorten_to(line, limit) for line in text.splitlines()]
    return "\n".join(line for line in lines if line.strip())


def shorten_to(text: str, limit: int) -> str:
    whole = "".join(shorten(text[i : i + 100]) for i in range(0, min(len(text), limit + 100), 100))
    return whole if len(whole) <= limit else whole[: limit - 1] + "…"


def quoted(text: str, indent: str) -> str:
    """Each line wrapped and behind a bar, so nothing in it can pass for this script's own words."""
    out: list[str] = []
    for line in clean(text.strip("\n ")).splitlines() or ["(nothing)"]:
        out += textwrap.wrap(line, 96, initial_indent=f"{indent}| ", subsequent_indent=f"{indent}| ")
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


def only_the_owner(root: Path, pr: str, tty: bool | None) -> None:
    agent = tool(root, AGENT_CHECK)
    if agent.run_by_an_agent(os.environ, agent.parents()):
        refuse(
            "only the owner merges here, with a yes they type themselves, and a coding agent started this",
            f"run make verify-full, put its summary in the pull request, and give the owner {owners_merge(pr)}",
        )
    if not ((sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty):
        refuse(
            "it asks you to type yes, so it needs a terminal, and this isn't one",
            FIX_TERMINAL.format(pr=pr),
        )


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
        return json_out(done.stdout) if done.returncode == 0 else None

    def main(self) -> str:
        data = self.api(f"git/ref/heads/{MAIN}")
        found = data.get("object") if isinstance(data, dict) else None
        sha = found.get("sha") if isinstance(found, dict) else None
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            refuse("GitHub didn't say where main is, so nothing was merged", FIX_GH)
        return sha


def signed_in_as_the_owner(repo: Repo) -> None:
    owner = identities(repo.root).get("owner_github_login")
    if not owner:
        refuse(".rekha/profile.json doesn't name the owner's GitHub login", f"run {REKHA_IDENTITIES}")
    user = repo.api("user")
    login = user.get("login") if isinstance(user, dict) else None
    if not isinstance(login, str):
        refuse("gh couldn't say who is signed in to GitHub here", "sign in with gh auth login, then run this again")
    if login.casefold() != owner.casefold():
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
    for side in ("base", "head"):
        if str(_at(data, side, "repo", "full_name")).casefold() != repo.name.casefold():
            refuse(
                f"pull request {number} comes from another repository, and checking it would run a stranger's code "
                "on this computer",
                "don't merge it this way; ask your coding agent to make the change on a branch of this repository",
            )
    if data.get("mergeable") is False:
        refuse(f"pull request {number} has conflicts with main", update_branch(number))
    head, ref = _at(data, "head", "sha"), _at(data, "head", "ref")
    if not isinstance(head, str) or not SHA.fullmatch(head) or not isinstance(ref, str):
        refuse(f"GitHub didn't say which commit pull request {number} is at", FIX_GH)
    body = data.get("body")
    title, author = str(data.get("title") or ""), str(_at(data, "user", "login") or "")
    return Change(number, title, author, ref, body if isinstance(body, str) else "", head, data)


def update_branch(number: str) -> str:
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
            update_branch(change.number),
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


def _children(pid: int) -> list[int]:
    """Every process below `pid`, also one that made a session of its own (a browser, a web server)."""
    try:
        table = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    below: dict[int, list[int]] = {}
    for line in table.stdout.splitlines():
        words = line.split()
        if len(words) == 2 and all(w.isdigit() for w in words):
            below.setdefault(int(words[1]), []).append(int(words[0]))
    found, todo = [], [pid]
    while todo:
        for child in below.get(todo.pop(), []):
            found.append(child)
            todo.append(child)
    return found


def stop(process: subprocess.Popen[bytes]) -> None:
    """End a step and everything it started: as Ctrl-C would, then harder. A step that ended by itself may have
    left programs running in its group: they go too."""
    if process.poll() is not None:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        return
    family = _children(process.pid)
    for sign, wait in ((signal.SIGINT, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        with contextlib.suppress(OSError):
            os.killpg(process.pid, sign)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(wait)
            break
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGKILL)
    for pid in family:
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
    started = time.monotonic()
    try:
        while True:
            try:
                return process.wait(TICK_S)
            except subprocess.TimeoutExpired:
                minutes = int(time.monotonic() - started) // 60
                if time.monotonic() - started > STEP_S:
                    out.write(b"stopped: it took over an hour\n")
                    return None
                say(f"      still running, {minutes} minute{'s' if minutes != 1 else ''} so far")
    finally:
        stop(process)  # also after it ended: what it left running goes with it


def _took(seconds: float) -> str:
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


Step = Callable[[MergeStep, Path, dict[str, str], IO[bytes]], int | None]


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
        refuse(f"the guard can't read this pull request's changes: {shorten(e.what)}", fix)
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

    decisions: tuple[tuple[str, str, str | None], ...]  # (id, what it changes, the owner's words it quotes)
    judges: tuple[str, ...]  # the files it changes that decide how checks work


def fitting(steps: Sequence[MergeStep], copy: Copy, tip: str) -> list[MergeStep]:
    """The steps for this change: a lighter one where the stack has it and every path the pull request changes,
    old name and new, is in its list. Main's git diff and main's list say so. In doubt it is the whole step: a diff
    that can't be read, no change at all, a name that isn't plain text."""
    try:
        changed = [p for c in ci.changes(ci.Git(copy.folder), tip) for p in (c.old, c.new) if p]
        plain = bool(changed) and all(p.isprintable() for p in changed)
    except (ci.CantCheck, OSError, ValueError, IndexError):
        plain, changed = False, []

    def fits(light: MergeStep) -> bool:
        return plain and all(paths.matching_rel(p, light.only, ignore_case=False) for p in changed)

    return [step.light if step.light and fits(step.light) else step for step in steps]


def asks(repo: Repo, copy: Copy, cfg: Config, tip: str) -> Asks:
    repo_git = ci.Git(copy.folder)
    before, after = repo_git.names(tip, DECISIONS), repo_git.names("HEAD", DECISIONS)
    decisions: list[tuple[str, str, str | None]] = []
    for name in sorted(set(after) - set(before)):
        m = DECISION_FILE.fullmatch(name)
        if m is None:
            continue
        text = (repo_git.blob("HEAD", f"{DECISIONS}/{name}") or b"").decode("utf-8", errors="replace")
        read = approvals.read(m.group(1), text)
        title = name.removesuffix(".md")
        decisions.append((m.group(1), read.changed if read else title, read.words if read else None))
    listed = json_out((repo.root / MANIFEST).read_text(encoding="utf-8"))
    files = listed.get("files") if isinstance(listed, dict) else None
    if not isinstance(files, dict):
        refuse(f"{MANIFEST} can't be read", "restore it from git, then run this again")
    changed: list[str] = []
    for rel in sorted({p for c in ci.changes(repo_git, tip) for p in (c.old, c.new) if p}):
        entry = files.get(rel)
        owned = isinstance(entry, dict) and entry.get("kind") == "owned"
        guarded = paths.matching_rel(rel, cfg.guard_files, ignore_case=True) is not None
        if rel == MANIFEST or rel.startswith(f"{DECISIONS}/") or not (owned or guarded):
            continue
        form = entry.get("hash") if isinstance(entry, dict) else None
        data = [repo_git.blob(rev, rel) for rev in (tip, "HEAD")]
        if form and None not in data and pins.digest(data[0] or b"", form) == pins.digest(data[1] or b"", form):
            continue  # only the version of a package already listed moved
        changed.append(rel)
    return Asks(tuple(decisions), tuple(changed))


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
        for number, what, words in found.decisions:
            say(f"  {number} changes:")
            say(quoted(what, "    "))
            if words:
                say("    and says you answered:")
                say(quoted(words, "    "))
            else:
                say("    and quotes no answer from you.")
    if found.judges:
        say()
        say('It changes files that decide how the checks work, so part of "passed" is those files\' own word.')
        say("Read them before you say yes, or ask someone who can:")
        for rel in found.judges[:20]:
            say(quoted(rel, "  "))
        if len(found.judges) > 20:
            say(f"  and {len(found.judges) - 20} more")
    say()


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
        say(f"note: Docker kept something of the throwaway copy ({copy.project}). The next make merge clears it.")
        return  # the folder stays too: its name is how the next run finds what to clear
    shutil.rmtree(copy.folder, ignore_errors=True)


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
    use: Use, repo: Repo, cfg: Config, number: str, run_one: Step, answer: Callable[[str], str], state: dict[str, bool]
) -> int:
    root, run = repo.root, repo.run
    signed_in_as_the_owner(repo)
    change, tip = read_pr(repo, number), repo.main()
    on_main(repo, tip)
    service = cfg.stop.service
    if service and call(run, list(service.probe), cwd=root, timeout=TIMEOUT_S).returncode != 0:
        refuse(f"{service.name} isn't running, and the checks need it", f"{service.fix}, then run this again")

    names = tool(root, ENV_NAMES)
    sweep(run, root, names)
    use.extra = {"commit": change.head}
    copy = new_copy(root, number, names)
    steps: Sequence[MergeStep] = cfg.merge.steps
    record = root / log.LOG_DIR / f"merge-{number}.log"
    try:
        total = len(steps) + 1
        say(f"Checking pull request {number} at {change.head[:12]}, in a throwaway copy. Keep this window open and the")
        say("computer awake. Ctrl-C stops it, and nothing is merged until you say yes.")
        say(f"[1/{total}] the guard's check of every changed file, and the description")
        fill(repo, copy, change, tip)
        count = judge(repo, copy, change, tip)
        found = asks(repo, copy, cfg, tip)
        steps = fitting(steps, copy, tip)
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
                code = run_one(step, copy.folder, env, out)
                if code != 0:
                    out.flush()
                    say()
                    say(quoted(tail(record), "    "))
                    say()
                    refuse(
                        f"not merged: {step.says} failed on pull request {number} (the end of it is above, all of "
                        f"it in {record.relative_to(root).as_posix()})",
                        f'{FIX_AGENT}"{" ".join(step.run)} fails on pull request {number} in make merge", with the '
                        "lines above. When it is fixed and pushed, run this again",
                    )
                say(f"      passed in {_took(time.monotonic() - began)}")
        show(change, count, steps, found, f"https://{repo.host}/{repo.name}/pull/{number}")
        if not agreed(number, answer):
            use.result = "declined"
            say("Not merged: you didn't type yes. The pull request is as it was.")
            return 1
        if read_pr(repo, number).head != change.head:
            refuse(f"pull request {number} changed while it was checked, so nothing was merged", "run this again")
        if repo.main() != tip:
            refuse("main changed while this was checked, so nothing was merged", update_branch(number))
        state["merging"] = True
        done = call(
            run,
            ["gh", "pr", "merge", number, "--merge", "--match-head-commit", change.head]
            + ["--repo", f"{repo.host}/{repo.name}"],
            cwd=root,
            timeout=TIMEOUT_S,
        )
        state["merging"] = False
        if done.returncode != 0:
            refuse(f"GitHub didn't merge pull request {number}: {shorten(done.stderr)}", FIX_GH)
        use.result = "merged"
        say(f"Merged pull request {number} into main, at {change.head[:12]}. Bring it here with: git pull --ff-only")
        return 0
    finally:
        with undisturbed():
            clear(run, root, copy)


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    run_one: Step = run_step,
    tty: bool | None = None,
    answer: Callable[[str], str] = input,
) -> int:
    state = {"merging": False}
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
                    "merge on the pull request's page. If the checks no longer run, record it: "
                    f"{REKHA_IDENTITIES}, with --no-github-checks",
                )
            only_the_owner(use.root, args.pr, tty)
            host, _, name = cfg.repository.partition("/")
            if not name or not cfg.merge.steps:
                refuse("tools/guard names no repository or no checks for this, so nothing was run", FIX_RENDER)
            repo = Repo(use.root, run, host, name.removesuffix(".git"), MERGE_COMMAND.format(pr=args.pr))
            with one_at_a_time(use.root):
                code = check_and_merge(use, repo, cfg, args.pr, run_one, answer, state)
    except KeyboardInterrupt:
        say()
        if state["merging"]:
            say("Stopped while GitHub was merging it: look at the pull request's page to see whether it is merged.")
        else:
            say("Stopped. Nothing was merged, and the throwaway copy is gone.")
        return 130
    return code


if __name__ == "__main__":
    raise SystemExit(main())
