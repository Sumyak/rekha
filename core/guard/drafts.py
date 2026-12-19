"""Whether a test file is a draft: written in this working folder and never in any commit (R-TESTS,
2026-12-19, try 3). The agent may delete, move or overwrite a draft, never skip it; a test that was
ever committed stays protected. When git can't say, the file is not a draft.

A draft is a plain file (no link, and no second name on disk: writing through one writes the file it
shares) whose path is in no commit git still knows: HEAD, every branch and remote branch, every
worktree, the stash, and the reflog (a commit taken back with `git reset` still counts). And no
committed test may be missing from the working folder: the file could be that test under a new name.
The planted test of an owner's never, which `make rule-activate` writes, is no draft either.

History is read once for all the files of a call: each read walks every commit, and the hook's time is
short.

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
    committed test that is gone from the working folder, `taken` whether something else is at its path."""

    text: str = ""
    missing: str = ""
    taken: bool = False


COMMITTED = Why()


def _plain(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


@dataclass
class Drafts:
    """Answers for one call, remembered. `files`: the files the call may be about to ask about."""

    cfg: Config
    files: list[Path] = field(default_factory=list)
    known: dict[Path, Why | None] = field(default_factory=dict)
    missing: dict[Path, str | None] = field(default_factory=dict)
    never: dict[Path, set[str]] = field(default_factory=dict)  # per repo, paths read together: in no commit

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
        planted = self.cfg.planted_never
        if planted is not None:
            glob = planted.path.replace("{slug}", "*")
            if paths.matching_rel(rel, (glob,), ignore_case=paths.ignores_case(top)):
                return Why("`make rule-activate` wrote it: it proves one of the owner's nevers")
        if paths.in_ref(top, rel, "HEAD"):
            return COMMITTED
        missing = self._missing(top)
        if missing is not None:
            text = f"the committed test {missing} is missing, and this may be it under a new name"
            return Why(text, missing, os.path.lexists(top / missing))
        return COMMITTED if self._ever_committed(top, rel) else None

    def _ever_committed(self, top: Path, rel: str) -> bool:
        if top not in self.never:
            together = {rel}
            for file in self.files[:MAX_ASKED]:
                real = Path(os.path.realpath(file))
                if real.is_relative_to(top):
                    together.add(real.relative_to(top).as_posix())
            self.never[top] = set() if self._in_history(top, together) else together
            if len(together) == 1:
                return not self.never[top]
        return rel not in self.never[top] and self._in_history(top, {rel})

    def _in_history(self, top: Path, rels: set[str]) -> bool:
        """Whether any commit git still knows holds one of `rels`."""
        specs = [f":(top,icase,literal){rel}" for rel in sorted(rels)]
        seen = paths.run_git(top, "rev-list", "--all", "--reflog", "--full-history", "-1", "HEAD", "--", *specs)
        if seen.returncode != 0:
            raise paths.GitUnavailable("git can't read the history")
        return bool(seen.stdout.strip())

    def _missing(self, top: Path) -> str | None:
        """A test in HEAD that isn't a plain file in the working folder any more. (One only taken out of the
        index is still there.)"""
        if top not in self.missing:
            done = paths.run_git(top, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=DT", "HEAD", "--")
            if done.returncode != 0:  # no commit yet, so nothing tells a draft from any other test
                raise paths.GitUnavailable("git can't compare with the last commit")
            globs, icase = self.cfg.tests.globs, paths.ignores_case(top)
            names = (
                n
                for n in done.stdout.split("\0")
                if n and paths.matching_rel(n, globs, ignore_case=icase) and not _plain(top / n)
            )
            self.missing[top] = next(names, None)
        return self.missing[top]
