"""What every scenario does in a rendered repo: set it up as `init` does, run its own commands, record a decision as
the agent does, and merge as GitHub does (a bare repository on disk stands in for it: nothing leaves the computer).

A scenario calls the repo's commands the way an agent or a person would (`make …`, `git …`, the hook as Claude Code
runs it). It never reaches into Rekha's code for an answer."""

from __future__ import annotations

import datetime
import json
import re
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from rekha.render import render
from tests.helpers import load
from tests.pack.conftest import compose_down, make_setup, pack_versions, run, sample_folder_name
from tests.pack.growth import PROFILE, with_rekha

VERIFY_S = 1800  # a whole `make verify` takes about three minutes, and many more on a busy computer
WHO = {
    "GIT_CONFIG_GLOBAL": "/dev/null",  # nothing of the person running this: no hooks, no signing
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Agent",
    "GIT_AUTHOR_EMAIL": "agent@example.test",
    "GIT_COMMITTER_NAME": "Agent",
    "GIT_COMMITTER_EMAIL": "agent@example.test",
}
Done = subprocess.CompletedProcess[str]


def said(done: Done) -> str:
    return done.stdout[-6000:] + done.stderr[-3000:]


class Shop:
    """A rendered, installed repo with its setup committed on `main`, and `origin`, the GitHub of this test."""

    def __init__(self, path: Path, origin: Path, env: dict[str, str]):
        self.path, self.origin, self.env = path, origin, {**env, **WHO}

    def run(self, *argv: str, timeout: int = 900, env: dict[str, str] | None = None) -> Done:
        return run(self.path, *argv, env={**self.env, **(env or {})}, timeout=timeout)

    def ok(self, *argv: str, timeout: int = 900) -> str:
        done = self.run(*argv, timeout=timeout)
        assert done.returncode == 0, (argv, said(done))
        return done.stdout

    def make(self, *args: str, timeout: int = 900) -> str:
        """`make …`, which must pass; what it printed on stdout."""
        return self.ok("make", "--no-print-directory", *args, timeout=timeout)

    def refused(self, *args: str, **kwargs: Any) -> str:
        """`make …`, which must fail; everything it said."""
        done = self.run("make", "--no-print-directory", *args, **kwargs)
        assert done.returncode != 0, (args, said(done))
        return done.stdout + done.stderr

    # --- files ---

    def read(self, rel: str) -> str:
        return (self.path / rel).read_text(encoding="utf-8")

    def write(self, rel: str, text: str) -> None:
        path = self.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def swap(self, rel: str, old: str, new: str) -> None:
        """The one place `old` is written in `rel`, now `new`."""
        text = self.read(rel)
        assert text.count(old) == 1, (rel, old, text.count(old))
        self.write(rel, text.replace(old, new))

    @contextmanager
    def changed(self, *rels: str) -> Iterator[None]:
        """Whatever the block does to these files (a new one too) is put back after it."""
        kept = {rel: self.read(rel) if (self.path / rel).exists() else None for rel in rels}
        try:
            yield
        finally:
            for rel, text in kept.items():
                if text is None:
                    (self.path / rel).unlink(missing_ok=True)
                else:
                    self.write(rel, text)

    def json(self, rel: str) -> Any:
        return json.loads(self.read(rel))

    def files(self) -> dict[str, bytes]:
        """Every file git would commit, to see that a refusal wrote nothing."""
        names = self.ok("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
        return {n: (self.path / n).read_bytes() for n in sorted(names) if n and (self.path / n).is_file()}

    # --- the verify ladder ---

    def red(self, step: str, *says: str) -> str:
        """`make verify` stops at `step`, and says each of `says`."""
        out = self.refused("verify", timeout=VERIFY_S)
        assert re.search(rf"^FAILED   {re.escape(step)} ", out, re.M), out[-6000:]
        for text in says:
            assert text in out, (text, out[-6000:])
        return out

    def green(self) -> None:
        out = self.make("verify", timeout=VERIFY_S)
        assert re.search(r"^passed  verify ", out, re.M), out[-3000:]

    def step(self, name: str) -> Done:
        """One step of the ladder (a step `make verify` has), without the ones before it."""
        return self.run("uv", "run", "--no-project", "python", "tools/verify.py", "--only", name, timeout=VERIFY_S)

    # --- git, and the GitHub of this test ---

    def git(self, *args: str) -> str:
        return self.ok("git", *args).strip()

    def branch(self, name: str) -> None:
        self.git("fetch", "-q", "origin")
        self.git("switch", "-q", "-c", name, "origin/main")

    def commit(self, message: str) -> str:
        """Everything in the tree, committed with the repo's own git hooks running."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        assert self.git("status", "--porcelain") == ""
        return self.git("rev-parse", "HEAD")

    def merge(self, branch: str, *, squash: bool = False) -> str:
        """The pull request of `branch` merged on GitHub, its branch deleted there, and main fetched here."""
        github(self.origin, "fetch", "-q", str(self.path), f"+{branch}:refs/heads/{branch}")
        with clone(self.origin) as desk:
            merging = ("--squash",) if squash else ("--no-ff", "-m", f"Merge {branch}")
            github(desk, "merge", "-q", *merging, f"origin/{branch}")
            if squash:
                github(desk, "commit", "-q", "-m", f"{branch} (squashed)")
            github(desk, "push", "-q", "origin", "main", f":{branch}")
            sha = github(desk, "rev-parse", "HEAD")
        self.git("fetch", "-q", "--prune", "origin")
        return sha

    # --- the owner's decisions ---

    def decide(self, name: str, modules: str, words: str, changed: str, **tags: str) -> str:
        """A decision as the agent records it: `make decision`, then the owner's words and what changed."""
        self.make("decision", f"NAME={name}", f"MODULES={modules}", *(f"{k}={v}" for k, v in tags.items()))
        [path] = (self.path / "docs/decisions").glob(f"[0-9]*-{name}.md")
        rel = path.relative_to(self.path).as_posix()
        self.fill(rel, words, changed)
        return path.name.split("-", 1)[0]

    def fill(self, rel: str, words: str, changed: str) -> None:
        text = self.read(rel)
        for line, value in (("The owner's words", words), ("What changed", changed)):
            filled = f"- {line}: {value}"
            text, n = re.subn(rf"^- {line}:.*$", lambda _, filled=filled: filled, text, flags=re.M)
            assert n == 1, (line, text)
        self.write(rel, text)

    def decision_file(self, number: str) -> str:
        [path] = (self.path / "docs/decisions").glob(f"{number}-*.md")
        return path.relative_to(self.path).as_posix()


def github(where: Path, *args: str) -> str:
    done = run(where, "git", *args, env=WHO)
    assert done.returncode == 0, (args, said(done))
    return done.stdout.strip()


@contextmanager
def clone(origin: Path) -> Iterator[Path]:
    """A throwaway clone with no hooks, where this test does what GitHub's servers (or another person) would."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="rekha-scenario-") as tmp:
        desk = Path(tmp) / "desk"
        github(origin, "clone", "-q", "--branch", "main", str(origin), str(desk))
        yield desk


@contextmanager
def shop(base: Path, name: str, profile: str, edit: Callable[[dict[str, Any]], None] | None = None) -> Iterator[Shop]:
    """`profile` (a fixture) rendered into a new folder, set up with `make setup`, committed on `main` through the
    repo's own hooks, and on `origin`. Its database goes when the block ends, also after a failure."""
    data = load(f"{profile}.json")
    if edit is not None:
        edit(data)
    data["versions"] = pack_versions()
    data["created"] = datetime.date.today().isoformat()
    repo = base / sample_folder_name(name)
    (repo / ".rekha").mkdir(parents=True)
    (repo / PROFILE).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    render(repo / PROFILE, repo)
    origin = base / "origin.git"
    made = Shop(repo, origin, with_rekha(base / "plugin-bin"))
    try:
        made.git("init", "-q", "-b", "main")
        make_setup(repo)
        made.commit("Set up by Rekha")
        github(repo, "clone", "-q", "--bare", str(repo), str(origin))
        made.git("remote", "add", "origin", str(origin))
        made.git("fetch", "-q", "origin")
        yield made
    finally:
        compose_down(repo)
