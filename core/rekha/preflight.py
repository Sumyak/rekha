"""`/rekha:init` step 1: is this folder ready, and are the tools there? (section 02)"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rekha.pack import Pack

CORE_REQUIRES = ["git"]
INSTALL = {
    "git": "install git: https://git-scm.com/downloads",
    "uv": "curl -LsSf https://astral.sh/uv/install.sh | sh (see https://docs.astral.sh/uv/)",
    "node": "install Node 24 LTS: https://nodejs.org/en/download",
    "docker": "install Docker: https://docs.docker.com/get-docker/",
    "gh": "install the GitHub CLI: https://cli.github.com/",
}
IGNORED = {".DS_Store"}
# A Claude Code cloud session keeps other Node majors beside its default (the rendered tools/worktree_env.py has the
# same line, and `make` puts the right one first).
NODES = "/opt/node{}/bin"
GH_TIMEOUT = 20  # seconds; `gh auth status` may reach the network
STATES = ("empty", "new-git", "has-profile", "unfinished-setup", "has-draft", "not-empty")
DRAFT_FILES = {"profile.draft.json", "profile.draft.backup.json"}  # every save writes both
AGENT_DIR, LOCAL_SETTINGS = ".claude", {"settings.local.json"}  # the person's own, never the repo's


@dataclass(frozen=True)
class PreflightReport:
    state: str  # one of STATES
    missing: list[tuple[str, str]]  # (tool, install command)
    gh_logged_in: bool
    cloud: bool = False  # a Claude Code cloud session: the skill's cloud part applies
    makes_repos: bool = False  # it has no repo to push to, and may ask GitHub for a new one

    @property
    def ok(self) -> bool:
        return self.state in ("empty", "new-git") and not self.missing and self.gh_logged_in


Which = Callable[[str], str | None]
Run = Callable[..., Any]


def in_cloud() -> bool:
    return os.environ.get("CLAUDE_CODE_REMOTE") == "true"


def has_commit(folder: Path, which: Which | None = None, run: Run | None = None) -> bool:
    """The folder is a git repo that holds a commit, on any branch (a remote's too), not only the one checked
    out. When git is there and can't say (a `.git` it can't read, a git that hangs) the answer is yes, so nothing
    is started or carried on over it. Without git installed the answer is no: preflight lists git as missing
    and runs again."""
    which = which or shutil.which
    run = run or subprocess.run
    if not (folder / ".git").exists() or which("git") is None:
        return False
    try:
        found = run(
            ["git", "-C", str(folder), "rev-list", "--max-count=1", "--all"],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return found.returncode != 0 or bool(found.stdout.strip())


def _names(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir()} - IGNORED


def _content(folder: Path) -> set[str]:
    """What the folder holds, without what isn't its content: a `.claude` folder with nothing in it but the
    person's own settings file, which the agent's app writes there when a permission prompt is answered "don't ask
    again" (during `/rekha:init` itself), and which the rendered .gitignore leaves out of the repo."""
    names = _names(folder)
    agent = folder / AGENT_DIR
    if AGENT_DIR in names and not agent.is_symlink() and agent.is_dir() and _names(agent) <= LOCAL_SETTINGS:
        names.discard(AGENT_DIR)
    return names


def _state(folder: Path, which: Which, run: Run) -> str:
    """A confirmed profile is a setup, finished once the repo has a commit. A draft counts only alone: the
    folder holds nothing but `.rekha` (the draft and its backup) and a git repo with no commit. A `.rekha`, a
    profile or a draft that is a link belongs to another folder, so this one is only not empty."""
    if not folder.exists():
        return "empty"
    rekha_dir = folder / ".rekha"
    profile, draft = rekha_dir / "profile.json", rekha_dir / "profile.draft.json"
    if rekha_dir.is_symlink() or profile.is_symlink() or draft.is_symlink():
        return "not-empty"
    if profile.exists():
        return "has-profile" if has_commit(folder, which, run) else "unfinished-setup"
    entries = _content(folder)
    if draft.exists():
        alone = entries <= {".rekha", ".git"} and _names(rekha_dir) <= DRAFT_FILES
        return "has-draft" if alone and not has_commit(folder, which, run) else "not-empty"
    if not entries:
        return "empty"
    if entries == {".git"}:
        return "not-empty" if has_commit(folder, which, run) else "new-git"
    return "not-empty"


def node_problem(pack: Pack, which: Which, run: Run) -> str | None:
    """Node is there but older than the pack's pin (`versions.node`, a major like "24"): what to do, in plain
    words. `make setup` checks the same later, after the whole interview; this says it before the first question.
    A node that can't be asked, or says nothing readable, is left to setup's own check."""
    match = re.match(r"\d+", pack.versions.get("node", ""))
    if match is None or which("node") is None:
        return None
    need = int(match.group())
    try:
        done = run(["node", "--version"], capture_output=True, text=True, timeout=GH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.match(r"v?(\d+)\.", done.stdout.strip()) if done.returncode == 0 else None
    if found is None or int(found.group(1)) >= need:
        return None
    if in_cloud() and os.path.isfile(NODES.format(need) + "/node"):
        return None
    return (
        f"Node {done.stdout.strip().removeprefix('v')} is too old: this needs Node {need} or newer. "
        f"Install Node {need} LTS from https://nodejs.org/en/download (on a Mac with Homebrew: `brew upgrade node`), "
        "then open a new terminal window and run /rekha:init again"
    )


def docker_problem(which: Which, run: Run) -> str | None:
    """Docker is installed but not running (`docker info` fails): what to do, in plain words. A docker that can't be
    asked at all is left to `make setup`, which says the same when it needs the database."""
    if which("docker") is None:
        return None
    if in_cloud() and which("dockerd"):  # installed there and stopped, always: `make setup` starts it
        return None
    try:
        done = run(["docker", "info"], capture_output=True, text=True, timeout=GH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return DOCKER_DOWN
    except (OSError, subprocess.SubprocessError):
        return None
    return DOCKER_DOWN if done.returncode != 0 else None


DOCKER_DOWN = (
    "Docker is installed but not running. Open Docker Desktop, wait until it says it is running, "
    "then run /rekha:init again"
)


A_REPO = "a GitHub repo"
NO_REPO = (
    "this session has no GitHub repo to push to, and a cloud session keeps only what is pushed. To make one by hand: "
    "create it at https://github.com/new, private, with nothing else ticked; open https://claude.ai/code (not an "
    "ordinary chat), start a session on that repo, and run /rekha:init there"
)
NO_PUSH = (
    "this session may not push to its GitHub repo, so the setup would be lost when the session ends. See at "
    "https://claude.ai/connect-github that Claude may write to that repo, start a new session on it at "
    "https://claude.ai/code, and run /rekha:init there"
)


def has_origin(folder: Path, run: Run) -> bool:
    ask = ["git", "-C", str(folder), "remote", "get-url", "origin"]
    try:
        return run(ask, capture_output=True, text=True, timeout=GH_TIMEOUT).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def may_make_repos(run: Run) -> bool:
    """A session may be held to the repos it was started with: then GitHub's list of the account's repos, where a new
    one is made too, is refused as well. Asked by reading it, which changes nothing."""
    try:
        asked = run(
            ["gh", "api", "user/repos?per_page=1", "--silent"], capture_output=True, text=True, timeout=GH_TIMEOUT
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return asked.returncode == 0


def may_push(folder: Path, run: Run) -> bool:
    """Whether GitHub would take a push from here, asked with a push that sends nothing (`--dry-run`) of an empty commit
    no branch holds. What the account may do (`permissions.push`) doesn't say what this session may."""

    def git(*args: str) -> str:
        done = run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=GH_TIMEOUT)
        if done.returncode != 0:
            raise OSError(done.stderr)
        return done.stdout.strip()

    try:
        empty = git("commit-tree", git("hash-object", "-w", "-t", "tree", os.devnull), "-m", "May this session push?")
        git("push", "--dry-run", "origin", f"{empty}:refs/heads/rekha-preflight")
    except (OSError, subprocess.SubprocessError):
        return False
    return True


NO_NAME = (
    "git doesn't know your name and email yet, and it writes both on every commit. In a terminal, with your own: "
    '`git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`, '
    "then run /rekha:init again"
)


def no_identity(folder: Path, run: Run) -> bool:
    """Git would refuse the first commit ("Author identity unknown"), after the whole interview. Asked of git itself,
    which also takes a name from the environment; where it can't be asked, the commit says it."""
    ask = ["git", "-C", str(folder if folder.is_dir() else Path.cwd()), "var", "GIT_AUTHOR_IDENT"]
    try:
        english = {**os.environ, "LC_ALL": "C"}
        done = run(ask, capture_output=True, text=True, timeout=GH_TIMEOUT, env=english)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode != 0 and "identity unknown" in (done.stderr or "").lower()


def gh_works(which: Which, run: Run) -> bool:
    """`gh` is signed in. A cloud session signs it in for GitHub's plain calls only, and `gh auth status` calls that
    invalid: there, a call that works is the answer."""
    ask = ["gh", "api", "user", "--silent"] if in_cloud() else ["gh", "auth", "status"]
    if which("gh") is None:
        return False
    try:
        return run(ask, capture_output=True, text=True, timeout=GH_TIMEOUT).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def preflight(folder: Path, pack: Pack, *, which: Which | None = None, run: Run | None = None) -> PreflightReport:
    which = which or shutil.which
    run = run or subprocess.run
    folder = Path(folder)
    tools = list(dict.fromkeys(CORE_REQUIRES + pack.requires))
    install = INSTALL | pack.install
    missing = [(tool, install.get(tool, f"install {tool}")) for tool in tools if which(tool) is None]
    if "node" in tools and (old := node_problem(pack, which, run)):
        missing.append(("node", old))
    if "docker" in tools and (down := docker_problem(which, run)):
        missing.append(("docker", down))
    state = _state(folder, which, run)
    nameless = which("git") is not None and no_identity(folder, run)
    if nameless:
        missing.append(("a name for git", NO_NAME))
    makes_repos = False
    if in_cloud() and which("git"):
        if not has_origin(folder, run):
            missing.append((A_REPO, NO_REPO))
            makes_repos = which("gh") is not None and may_make_repos(run)
        elif state in ("new-git", "has-draft") and not nameless and not may_push(folder, run):
            missing.append(("leave to push", NO_PUSH))
    return PreflightReport(state, missing, gh_works(which, run), in_cloud(), makes_repos)


def describe(report: PreflightReport) -> str:
    """The plain-words report: the folder, the missing tools with how to install each, gh."""
    lines = []
    if report.state == "has-profile":
        lines.append(
            "Folder: has-profile. This folder already has a Rekha setup (.rekha/profile.json). "
            "/rekha:health checks that its guards are still on and its checks still pass."
        )
    elif report.state == "unfinished-setup":
        lines.append(
            "Folder: unfinished-setup. A setup was confirmed here (.rekha/profile.json) but has no commit yet: "
            "it stopped half way. Offer to carry on from the render with /rekha:init; never interview again."
        )
    elif report.state == "has-draft":
        lines.append(
            "Folder: has-draft. An interview was started here (.rekha/profile.draft.json). "
            "Offer to resume it with /rekha:init."
        )
    elif report.state == "not-empty" and report.cloud and any(tool == A_REPO for tool, _ in report.missing):
        pass  # the session's own files: the setup goes into the clone of the repo, which isn't there yet
    elif report.state == "not-empty":
        lines.append(
            "Folder: not-empty. /rekha:init sets up an empty folder or a new git repo only. "
            "Fix: run it in an empty folder."
        )
    else:
        lines.append(f"Folder: {report.state}.")
    if report.missing:
        lines.append("Missing:" if report.cloud else "Tools to install or update:")
        lines += [f"- {tool}: {how}" for tool, how in report.missing]
    if not report.gh_logged_in:
        fix = "connect GitHub to Claude at https://claude.ai/connect-github" if report.cloud else "run `gh auth login`"
        lines.append(f"gh: not logged in. Fix: {fix}.")
    if report.ok:
        lines.append("Everything is ready for /rekha:init.")
    return "\n".join(lines)
