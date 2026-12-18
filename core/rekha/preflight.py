"""`/rekha:init` step 1: is this folder ready, and are the tools there? (section 02)"""

from __future__ import annotations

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
    "pnpm": "corepack enable pnpm (comes with Node)",
    "docker": "install Docker: https://docs.docker.com/get-docker/",
    "gh": "install the GitHub CLI: https://cli.github.com/",
}
IGNORED = {".DS_Store"}
GH_TIMEOUT = 20  # seconds; `gh auth status` may reach the network
STATES = ("empty", "new-git", "has-profile", "unfinished-setup", "has-draft", "not-empty")
DRAFT_FILES = {"profile.draft.json", "profile.draft.backup.json"}  # every save writes both


@dataclass(frozen=True)
class PreflightReport:
    state: str  # one of STATES
    missing: list[tuple[str, str]]  # (tool, install command)
    gh_logged_in: bool

    @property
    def ok(self) -> bool:
        return self.state in ("empty", "new-git") and not self.missing and self.gh_logged_in


Which = Callable[[str], str | None]
Run = Callable[..., Any]


def _has_commit(folder: Path, which: Which, run: Run) -> bool:
    """The folder is a git repo with a commit. Without git, or when git can't say, it has none."""
    if not (folder / ".git").exists() or which("git") is None:
        return False
    try:
        head = run(
            ["git", "-C", str(folder), "rev-parse", "--verify", "--quiet", "HEAD"],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return head.returncode == 0


def _names(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir()} - IGNORED


def _state(folder: Path, which: Which, run: Run) -> str:
    """A confirmed profile is a setup, finished once it has a commit. A draft counts only alone: the folder
    holds nothing but `.rekha` (the draft and its backup) and a git repo with no commit."""
    if not folder.exists():
        return "empty"
    rekha_dir = folder / ".rekha"
    if (rekha_dir / "profile.json").exists():
        return "has-profile" if _has_commit(folder, which, run) else "unfinished-setup"
    entries = _names(folder)
    if (rekha_dir / "profile.draft.json").exists():
        alone = entries <= {".rekha", ".git"} and _names(rekha_dir) <= DRAFT_FILES
        return "has-draft" if alone and not _has_commit(folder, which, run) else "not-empty"
    if not entries:
        return "empty"
    if entries == {".git"}:
        return "not-empty" if _has_commit(folder, which, run) else "new-git"
    return "not-empty"


def preflight(folder: Path, pack: Pack, *, which: Which | None = None, run: Run | None = None) -> PreflightReport:
    which = which or shutil.which
    run = run or subprocess.run
    folder = Path(folder)
    tools = list(dict.fromkeys(CORE_REQUIRES + pack.requires))
    install = INSTALL | pack.install
    missing = [(tool, install.get(tool, f"install {tool}")) for tool in tools if which(tool) is None]
    gh_logged_in = False
    if which("gh") is not None:
        try:
            gh_logged_in = (
                run(["gh", "auth", "status"], capture_output=True, text=True, timeout=GH_TIMEOUT).returncode == 0
            )
        except (OSError, subprocess.SubprocessError):
            gh_logged_in = False
    return PreflightReport(state=_state(folder, which, run), missing=missing, gh_logged_in=gh_logged_in)


def describe(report: PreflightReport) -> str:
    """The plain-words report: the folder, the missing tools with how to install each, gh."""
    lines = []
    if report.state == "has-profile":
        lines.append(
            "Folder: has-profile. This folder already has a Rekha setup (.rekha/profile.json). "
            "Run /rekha:health to check that it's still true."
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
    elif report.state == "not-empty":
        lines.append(
            "Folder: not-empty. /rekha:init sets up an empty folder or a new git repo only. "
            "Fix: run it in an empty folder."
        )
    else:
        lines.append(f"Folder: {report.state}.")
    if report.missing:
        lines.append("Missing tools:")
        lines += [f"- {tool}: {how}" for tool, how in report.missing]
    if not report.gh_logged_in:
        lines.append("gh: not logged in. Fix: run `gh auth login`.")
    if report.ok:
        lines.append("Everything is ready for /rekha:init.")
    return "\n".join(lines)
