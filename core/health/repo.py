"""The repo health checks: where its root is, its files (each read once, when a check first asks), and
commands run in it.

    find_root(start) -> Path     walks up to the folder with .rekha/profile.json; in a git worktree, that
                                 worktree's own root. It stops at the first folder that is a git checkout.
    Repo(root)                   .profile, .manifest, .rules, .exceptions, .today,
                                 .run(argv, timeout) -> Completed, .tool(path) -> a module from the repo's
                                 tools/, .once(key, work) -> work shared by two checks, done once,
                                 .script(path, *args, timeout=) -> one of the repo's own scripts, run

A command gets no input, runs in a session of its own, and is stopped with everything it started when its
time is up; a program that is missing or can't be run is an exit code (127, 126), never an exception.

A file that is missing or can't be read raises RepoFileError(where, what, fix); the runner reports it as
that check's failure, never as a crash. CantCheck, the same with `unknown`, is for what isn't available.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import contextlib
import datetime
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import ModuleType
from typing import Any

PROFILE = ".rekha/profile.json"
# Runs a script as `python script.py` does, with its folder last on the path instead of first: a file beside it
# named like a standard module (tools/json.py) is never loaded in that module's place.
RUN_SCRIPT = (
    "import os, runpy, sys; sys.argv = sys.argv[1:]; "
    "sys.path.append(os.path.dirname(os.path.abspath(sys.argv[0]))); "
    "runpy.run_path(sys.argv[0], run_name='__main__')"
)
# Health runs apart from these (`python -I`), and so does what it runs: the repo's checks are tried, not a module
# that a shell's PYTHONPATH puts before them.
PYTHONS_OWN = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTEST_ADDOPTS", "PYTEST_PLUGINS")
RERENDER = "re-render the repo (`rekha render`), or restore the file from git (`git checkout -- {path}`)"
TOOL_BACK = "run `make health` again, which puts Rekha's tools back; if that doesn't help, re-render the repo"


class NotARepo(Exception):
    """No folder above the start has .rekha/profile.json (before the first git checkout boundary)."""


class RepoFileError(Exception):
    """A file a check needs is missing or can't be read: what's wrong, where, and the fix."""

    def __init__(self, where: str, what: str, fix: str):
        super().__init__(f"{what} — {where}. Fix: {fix}")
        self.where = where
        self.what = what
        self.fix = fix


class CantCheck(RepoFileError):
    """Something a check needs isn't available (Docker is off, GitHub didn't answer), so it can't say whether the
    thing is right: the finding is `unknown`, never a failure and never a pass."""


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
        self.seen = seen  # T5: the owner marks the merged decisions and agents' picks listed as read
        self.listed: set[str] = set()  # which of the two this run listed to the end (health/since.py)
        self._tools: dict[str, ModuleType] = {}
        self._once: dict[str, Any] = {}

    def once(self, key: str, work: Callable[[], Any]) -> Any:
        """`work()`, done the first time a check asks for `key` and kept for the others (a run of the planted
        tests, GitHub's answer). What it raises is raised for each of them."""
        if key not in self._once:
            try:
                self._once[key] = (True, work())
            except (RepoFileError, OSError) as exc:
                self._once[key] = (False, exc)
        ok, value = self._once[key]
        if not ok:
            raise value
        return value

    def by_agent(self) -> bool:
        """Whether a coding agent started this run (tools/db_reset.py, the one home of how to tell)."""

        def work() -> bool:
            tool = self.tool("tools/db_reset.py")
            return tool.run_by_an_agent(os.environ, tool.parents())

        return self.once("by-agent", work)

    @cached_property
    def stack(self) -> ModuleType:
        """Where this repo's stack keeps things (tools/stack.py)."""
        return self.tool("tools/stack.py")

    def can_check(self, capability: str) -> bool:
        """Whether the repo's stack has this kind of check at all. One that a rule in force needs it has, whatever
        tools/stack.toml says: then a missing check is a failure, and not "nothing to do"."""
        from health import rulelist  # it imports this module

        rows: Any = rulelist.rows

        return capability in self.stack.STACK["capabilities"] or any(
            capability in r["capabilities"] for r in rows(self)
        )

    def node_folders(self) -> list[str]:
        """The folders of the app that have packages of Node's."""
        return [s["folder"] for s in self.stack.SIDES.values() if (self.root / s["folder"] / "package.json").is_file()]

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
        instead of repeating it. Its folder is on the path while it loads, as when the tool runs itself, and
        it is loaded once: every check that asks gets the same module, so the same error classes."""
        if rel in self._tools:
            return self._tools[rel]
        path = self.root / rel
        if not path.is_file():
            raise RepoFileError(rel, f"{rel} is missing", TOOL_BACK)
        name = "_repo_tool_" + "_".join(Path(rel).with_suffix("").parts)
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RepoFileError(rel, f"{rel} can't be loaded", TOOL_BACK)
        module = importlib.util.module_from_spec(spec)
        folder = str(path.parent)
        # after the standard library and before installed packages: a file there named like a standard module
        # never stands in for it, and its own neighbours win over a package of the same name
        at = next((n for n, p in enumerate(sys.path) if Path(p).name == "site-packages"), len(sys.path))
        sys.path.insert(at, folder)
        try:
            sys.modules[name] = module
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)  # never leave a half-loaded tool behind
            raise
        finally:
            with contextlib.suppress(ValueError):  # a tool may drop its own folder from the path itself
                sys.path.remove(folder)
        self._tools[rel] = module
        return module

    def script(
        self,
        rel: str,
        *args: str,
        timeout: float,
        env: Mapping[str, str | None] | None = None,
        cwd: Path | None = None,
    ) -> Completed:
        """Run one of the repo's own scripts (or, with `cwd`, a copy's) and say what it printed."""
        at = cwd or self.root
        if not (at / rel).is_file():
            raise RepoFileError(rel, f"{rel} is missing", TOOL_BACK)
        return self.run([sys.executable, "-I", "-c", RUN_SCRIPT, str(at / rel), *args], timeout, env=env, cwd=cwd)

    def run(
        self,
        argv: list[str],
        timeout: float,
        *,
        env: Mapping[str, str | None] | None = None,
        cwd: Path | None = None,
    ) -> Completed:
        """Run a command in the repo's root (or `cwd`), with no input and in a session of its own. `env` is
        added to health's own environment, less what would put another module in the way of the repo's; a name with
        None is taken out. A program that
        isn't there exits 127 and one that can't be run 126; one that runs past `timeout` seconds is stopped,
        with everything it started, and marked `timed_out`. None of these raises."""
        started = time.monotonic()
        full = {**os.environ, **dict.fromkeys(PYTHONS_OWN), **(env or {})}
        try:
            proc = subprocess.Popen(
                argv,
                cwd=cwd or self.root,
                stdin=subprocess.DEVNULL,  # a program that asks a question gets no answer, at once
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",  # output that isn't UTF-8 is still read
                env={k: v for k, v in full.items() if v is not None},
                start_new_session=True,  # so the whole group can be stopped, not only the first program
            )
        except FileNotFoundError:
            return Completed(argv, 127, "", f"{argv[0]}: not found", time.monotonic() - started)
        except OSError as exc:
            return Completed(argv, 126, "", f"{argv[0]}: can't be run ({exc})", time.monotonic() - started)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop(proc)
            out, err = _rest(proc)
            return Completed(argv, -1, out, err, time.monotonic() - started, timed_out=True)
        except BaseException:  # Ctrl-C: the command is in its own session, so it wouldn't hear it
            _stop(proc)
            raise
        return Completed(argv, proc.returncode, out, err, time.monotonic() - started)


def _stop(proc: subprocess.Popen[str]) -> None:
    """Kill the command and every program it started (they share its session's process group)."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):  # already gone, or no process groups here
        with contextlib.suppress(OSError):
            proc.kill()
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        proc.wait(timeout=5)


def _rest(proc: subprocess.Popen[str]) -> tuple[str, str]:
    """What the stopped command had printed. A program that left the group and still holds the output open
    isn't waited for: after a moment the output is closed and what was read so far is returned."""
    try:
        out, err = proc.communicate(timeout=2)
    except subprocess.TimeoutExpired as exc:
        out, err = exc.stdout, exc.stderr
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError, ValueError):
                    stream.close()
    except (OSError, ValueError):
        out, err = "", ""
    return _text(out), _text(err)


def _text(value: str | bytes | None) -> str:
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else (value or "")
