"""The repo health checks: where its root is, its files (each read once, when a check first asks), and
commands run in it.

    find_root(start) -> Path     walks up to the folder with .rekha/profile.json; in a git worktree, that
                                 worktree's own root. It stops at the first folder that is a git checkout.
    Repo(root)                   .profile, .manifest, .rules, .guard_config, .exceptions, .today,
                                 .run(argv, timeout) -> Completed, .tool(path) -> a module from the repo's tools/

A file that is missing or can't be read raises RepoFileError(where, what, fix); the runner reports it as
that check's failure, never as a crash.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import ModuleType
from typing import Any

PROFILE = ".rekha/profile.json"
RERENDER = "re-render the repo (`rekha render`), or restore the file from git (`git checkout -- {path}`)"


class NotARepo(Exception):
    """No folder above the start has .rekha/profile.json (before the first git checkout boundary)."""


class RepoFileError(Exception):
    """A file a check needs is missing or can't be read: what's wrong, where, and the fix."""

    def __init__(self, where: str, what: str, fix: str):
        super().__init__(f"{what} — {where}. Fix: {fix}")
        self.where = where
        self.what = what
        self.fix = fix


@dataclass(frozen=True)
class Completed:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False


def find_root(start: Path) -> Path:
    """The repo root above `start`: the first folder with .rekha/profile.json. A folder with its own `.git`
    (a checkout, or a worktree's `.git` file) ends the walk, so a worktree is its own root and a repo of
    its own nested inside a Rekha repo isn't taken for it."""
    start = Path(start).resolve()
    for folder in (start, *start.parents):
        if (folder / PROFILE).is_file():
            return folder
        if (folder / ".git").exists():
            break
    raise NotARepo(
        f"no {PROFILE} in {start} or the folders above it (up to its git checkout), so this isn't a repo Rekha "
        "set up. Fix: run it inside the repo, or set the repo up with Rekha first"
    )


def _read_json(root: Path, rel: str) -> Any:
    path = root / rel
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RepoFileError(rel, f"{rel} is missing", RERENDER.format(path=rel)) from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RepoFileError(rel, f"{rel} can't be read ({exc})", RERENDER.format(path=rel)) from None


def _read_toml(root: Path, rel: str, *, missing: dict[str, Any] | None = None) -> dict[str, Any]:
    path = root / rel
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if missing is not None:
            return missing
        raise RepoFileError(rel, f"{rel} is missing", RERENDER.format(path=rel)) from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RepoFileError(
            rel, f"{rel} can't be read ({exc})", f"correct it, or {RERENDER.format(path=rel)}"
        ) from None


class Repo:
    def __init__(
        self,
        root: Path,
        *,
        today: datetime.date | None = None,
        reuse_verify: bool = False,
        seen: bool = False,
    ):
        self.root = Path(root)
        self.today = today or datetime.date.today()
        self.reuse_verify = reuse_verify  # T4: may answer `verify.passes` from the verify log
        self.seen = seen  # T5: the owner marks the merged decisions listed as read

    @cached_property
    def profile(self) -> dict[str, Any]:
        data = _read_json(self.root, PROFILE)
        if not isinstance(data, dict):
            raise RepoFileError(PROFILE, f"{PROFILE} isn't a profile (not an object)", RERENDER.format(path=PROFILE))
        return data

    @cached_property
    def manifest(self) -> dict[str, Any]:
        return _read_json(self.root, ".rekha/manifest.json")

    @cached_property
    def guard_config(self) -> dict[str, Any]:
        return _read_toml(self.root, "tools/guard/config.toml")

    @cached_property
    def exceptions(self) -> dict[str, Any]:
        """.rekha/exceptions.toml; a repo without one has no exceptions."""
        return _read_toml(self.root, ".rekha/exceptions.toml", missing={})

    @cached_property
    def rules(self) -> list[Any]:
        """docs/rules.md, parsed by the checks' own parser (tools/checks/registry.py): one home for the format."""
        parser = self.tool("tools/checks/registry.py")
        rel = "docs/rules.md"
        try:
            text = (self.root / rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise RepoFileError(rel, f"{rel} is missing", RERENDER.format(path=rel)) from None
        try:
            return parser.parse(text)
        except parser.RegistryError as exc:
            what, _, fix = exc.message.partition(" Fix: ")
            fix = fix.rstrip(".") or "correct the entry, as the top of the file describes"
            raise RepoFileError(f"{rel}:{exc.line}", what.rstrip("."), fix) from None

    def tool(self, rel: str) -> ModuleType:
        """A module from the repo's own tools (say `tools/checks/registry.py`), so health uses the checks' code
        instead of repeating it. Its folder is on the path while it loads, as when the tool runs itself."""
        path = self.root / rel
        if not path.is_file():
            raise RepoFileError(rel, f"{rel} is missing", RERENDER.format(path=rel))
        name = "_repo_tool_" + "_".join(Path(rel).with_suffix("").parts)
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RepoFileError(rel, f"{rel} can't be loaded", RERENDER.format(path=rel))
        module = importlib.util.module_from_spec(spec)
        folder = str(path.parent)
        sys.path.insert(0, folder)
        try:
            sys.modules[name] = module
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(folder)
        return module

    def run(self, argv: list[str], timeout: float) -> Completed:
        """Run a command in the repo's root. A program that isn't there exits 127, and one that runs past
        `timeout` seconds is stopped and marked `timed_out`; neither raises."""
        started = time.monotonic()
        try:
            done = subprocess.run(
                argv, cwd=self.root, capture_output=True, text=True, timeout=timeout, env=os.environ.copy()
            )
        except FileNotFoundError:
            return Completed(argv, 127, "", f"{argv[0]}: not found", time.monotonic() - started)
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return Completed(argv, -1, out, err, time.monotonic() - started, timed_out=True)
        return Completed(argv, done.returncode, done.stdout, done.stderr, time.monotonic() - started)
