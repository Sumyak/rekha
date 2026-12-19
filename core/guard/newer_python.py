"""A wrapper started by an older Python runs itself again in a newer one (2026-12-19, try 4).

The guard needs Python 3.11 or newer, and `python3` on a Mac is often the system's 3.9. The hooks find their
Python through uv; a wrapper typed as `python3 tools/guard/wrappers/push.py` now does the same: ensure(),
called before anything else of the guard is loaded, asks uv (one outside the repo) for a Python it already
has, and replaces this process with it, on the same script with the same arguments, in the same folder. The
command that was typed doesn't change, so the hook, the settings and the deny rules judge it as before.

Nothing is downloaded, and no project code runs: uv looks from `/`, without any project, settings file or
virtual environment, and neither a uv nor a Python that lies in the repo, links followed, is ever started.
This file and guard/__init__.py must stay readable by Python 3.9, and so must the text of every wrapper.
Standard library only."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from pathlib import Path
from typing import Any

OLDEST = (3, 11)
AGAIN = "REKHA_NEWER_PYTHON"  # set for the second start, so there is never a third
TIMEOUT_S = 60
PROJECTS = ("VIRTUAL_ENV", "CONDA_PREFIX", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP")  # as the shims clear them
UV_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")  # beside ~/.local/bin, as the hook shims look


def _outside(root: Path, folders: Iterable[str]) -> list[str]:
    """The absolute paths among `folders` that aren't the repo or in it, links followed."""
    top = Path(os.path.realpath(root))
    real = [Path(os.path.realpath(folder)) for folder in folders if os.path.isabs(folder)]
    return [str(folder) for folder in real if not any(_same(up, top) for up in (folder, *folder.parents))]


def find_uv(root: Path, environ: Mapping[str, str]) -> str | None:
    """uv from PATH, or from where it is usually installed; never one in the repo."""
    home = environ.get("HOME")
    usual = [*([os.path.join(home, ".local", "bin")] if home else []), *UV_FOLDERS]
    for folder in _outside(root, [*environ.get("PATH", "").split(os.pathsep), *usual]):
        uv = os.path.join(folder, "uv")
        if os.path.isfile(uv) and os.access(uv, os.X_OK) and _outside(root, [uv]):
            return uv
    return None


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return a == b


def find(root: Path, environ: Mapping[str, str]) -> str | None:
    """The path of a Python new enough that uv already has; None when there is none."""
    uv = find_uv(root, environ)
    if uv is None:
        return None
    command = [uv, "python", "find", "--system", "--no-project", "--no-config", "--offline"]
    command += ["--no-python-downloads", ">={}.{}".format(*OLDEST)]
    env = {
        name: value
        for name, value in environ.items()
        if name not in PROJECTS
        # uv runs each Python it looks at: none from a folder of the repo that a variable names
        and not (name.startswith("UV_") and os.path.isabs(value) and not _outside(root, [value]))
    }
    env["PATH"] = os.pathsep.join(_outside(root, environ.get("PATH", "").split(os.pathsep)))
    try:
        done = subprocess.run(command, cwd="/", env=env, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    path = done.stdout.strip()
    usable = done.returncode == 0 and os.access(path, os.X_OK) and _outside(root, [path])  # absolute, not the repo's
    return path if usable else None


def ensure(
    script: str,
    *,
    version: tuple[int, ...] | None = None,
    environ: MutableMapping[str, str] | None = None,
    execve: Callable[[str, list[str], dict[str, str]], Any] = os.execve,
) -> None:
    """Return when this Python is new enough; else start `script` again in one that is, or stop and say so."""
    env = os.environ if environ is None else environ
    running = tuple(sys.version_info[:2]) if version is None else version
    if running >= OLDEST:
        env.pop(AGAIN, None)  # what this wrapper starts (git's hooks, claude) decides for itself
        return
    path = os.path.abspath(script)
    root = Path(os.path.realpath(path)).parents[3]  # <repo>/tools/guard/wrappers/<script>.py
    newer = None if env.get(AGAIN) else find(root, env)
    if newer is not None:
        sys.stdout.flush()
        execve(newer, [newer, "-I", path, *sys.argv[1:]], {**env, AGAIN: "1"})
    why, first = "uv has no newer one here", ""
    if find_uv(root, env) is None:
        why, first = "uv, which would find one, isn't installed", "install uv (https://docs.astral.sh/uv/), then "
    raise SystemExit(
        "{} needs Python {}.{} or newer; this is {}, and {}.\n"
        "Fix: {}run make setup in this folder (it installs one for uv), then run this again.".format(
            os.path.basename(path), *OLDEST, ".".join(str(n) for n in running), why, first
        )
    )
