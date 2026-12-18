"""Whether a test file is a draft: written in this working folder and never in any commit (R-TESTS,
2026-12-19, try 3). The agent may delete, move, overwrite or skip a draft; a test that was ever
committed stays protected. When git can't say, the file is not a draft.

A draft is a plain file (no link, and no second name on disk: writing through one writes the file it
shares) whose path is in no commit git still knows: HEAD, every branch and remote branch, every
worktree, the stash, and the reflog (a commit taken back with `git reset` still counts). And no
committed test may be missing from the working folder: the file could be that test under a new name.

Who wrote a file isn't something git knows, so a test a person left uncommitted in the same folder
reads as a draft too."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from guard import paths
from guard.config import Config

MAX_ASKED = 25  # files one call may ask git about; past that they aren't read as drafts
NO_GIT = "the guard can't tell whether it was ever committed"


@dataclass(frozen=True)
class Why:
    """Why a file isn't a draft. `text` is "" for the plain case (it is committed); `missing` is the
    committed test that is gone from the working folder."""

    text: str = ""
    missing: str = ""


COMMITTED = Why()


@dataclass
class Drafts:
    """Answers for one call, remembered."""

    cfg: Config
    known: dict[Path, Why | None] = field(default_factory=dict)
    missing: dict[Path, str | None] = field(default_factory=dict)

    def why_not(self, path: Path) -> Why | None:
        """None when the file at `path` is a draft, else why it isn't."""
        if path not in self.known:
            if len(self.known) >= MAX_ASKED:
                return Why(f"{NO_GIT}: the command touches more than {MAX_ASKED} test files")
            try:
                self.known[path] = self._why_not(path)
            except paths.GitUnavailable as e:
                self.known[path] = Why(f"{NO_GIT}: {e}")
        return self.known[path]

    def _why_not(self, path: Path) -> Why | None:
        try:
            st = os.lstat(path)
        except OSError:
            return COMMITTED  # not there: nothing of the agent's to change
        if not stat.S_ISREG(st.st_mode):
            return COMMITTED
        if st.st_nlink != 1:
            return Why("it shares its text with another file, through a hard link")
        real = Path(os.path.realpath(path))
        top = paths.top_of(real, self.cfg.root)
        if top is None or paths.repo_top(real.parent) != top:
            return Why(NO_GIT)  # no repo, or a repo inside this one with a history of its own
        rel = real.relative_to(top).as_posix()
        if paths.in_ref(top, rel, "HEAD"):
            return COMMITTED
        missing = self._missing(top)
        if missing is not None:
            return Why(f"the committed test {missing} is missing, and this may be it under a new name", missing)
        seen = paths.run_git(
            top, "rev-list", "--all", "--reflog", "--full-history", "-1", "HEAD", "--", f":(top,icase,literal){rel}"
        )
        if seen.returncode != 0:
            return Why(NO_GIT)
        return COMMITTED if seen.stdout.strip() else None

    def _missing(self, top: Path) -> str | None:
        """A test in HEAD that isn't a plain file in the working folder (and the index) any more."""
        if top not in self.missing:
            done = paths.run_git(top, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=DT", "HEAD", "--")
            if done.returncode != 0:  # no commit yet, so nothing tells a draft from any other test
                raise paths.GitUnavailable("git can't compare with the last commit")
            globs, icase = self.cfg.tests.globs, paths.ignores_case(top)
            names = (n for n in done.stdout.split("\0") if n and paths.matching_rel(n, globs, ignore_case=icase))
            self.missing[top] = next(names, None)
        return self.missing[top]
