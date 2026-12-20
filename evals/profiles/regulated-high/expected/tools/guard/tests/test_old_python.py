"""2026-12-19, try 4: a Mac's own python3 is 3.9, and the guard needs 3.11 or newer, so `python3
tools/guard/wrappers/push.py` ended in an ImportError. A wrapper started by an older Python now runs itself
again in a newer one that uv already has, found as the hooks find theirs; the command's spelling, which the
hook judges, stays the same."""

from __future__ import annotations

import ast
import contextlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import guard
from guard import newer_python
from guard.tests.helpers import init_repo

GUARD = Path(guard.__file__).parent
SCRIPTS = sorted(p for p in (GUARD / "wrappers").glob("*.py") if not p.name.startswith("_"))
OLD = newer_python.OLDEST[0], newer_python.OLDEST[1] - 2


class Ran(Exception):
    pass


def start(
    monkeypatch,
    *,
    version=OLD,
    found: str | None = "/opt/py/bin/python3.13",
    env=None,
    argv=("push.py", "--branch", "x"),
):
    """What ensure() does under `version`, with `found` as uv's answer: the exec it would do."""
    calls: list[tuple[str, list[str], dict[str, str]]] = []

    def execve(path, args, environ):
        calls.append((path, args, dict(environ)))
        raise Ran

    environ = {"PATH": "/usr/bin", **(env or {})}
    monkeypatch.setattr(newer_python, "find", lambda root, environ: found)
    monkeypatch.setattr(sys, "argv", list(argv))
    with contextlib.suppress(Ran):
        newer_python.ensure("/repo/tools/guard/wrappers/push.py", version=version, environ=environ, execve=execve)
    return calls, environ


def test_an_older_python_runs_the_same_script_and_arguments_in_the_newer_one(monkeypatch):
    calls, _ = start(monkeypatch)
    ((path, args, environ),) = calls
    assert path == "/opt/py/bin/python3.13"
    assert args == [path, "-I", "/repo/tools/guard/wrappers/push.py", "--branch", "x"]
    assert environ == {"PATH": "/usr/bin", newer_python.AGAIN: "1"}


def test_a_new_enough_python_goes_on_and_leaves_no_mark(monkeypatch):
    for version in (newer_python.OLDEST, (3, 13), (4, 0)):
        calls, environ = start(monkeypatch, version=version, env={newer_python.AGAIN: "1"})
        assert calls == [] and newer_python.AGAIN not in environ, version


def test_with_no_newer_python_it_stops_and_says_what_to_install(monkeypatch):
    for found, env in ((None, {}), ("/opt/py/bin/python3.13", {newer_python.AGAIN: "1"})):  # never twice
        with pytest.raises(SystemExit) as stopped:
            start(monkeypatch, found=found, env=env)
        message = str(stopped.value.code)
        assert "Python 3.11 or newer" in message and "Fix: " in message and "make setup" in message, message


def test_uv_is_looked_for_only_outside_the_repo(tmp_path):
    root, good = tmp_path / "repo", tmp_path / "bin"
    for folder in (root / "bin", good):
        folder.mkdir(parents=True)
        (folder / "uv").write_text("#!/bin/sh\n")
        (folder / "uv").chmod(0o755)
    (tmp_path / "link").symlink_to(root / "bin")
    inside = os.pathsep.join(["", ".", "bin", str(root / "bin"), str(tmp_path / "link")])
    home = {"HOME": str(tmp_path / "home")}
    assert newer_python.find_uv(root, {"PATH": inside, **home}) not in (
        str(root / "bin/uv"),
        str(tmp_path / "link/uv"),
        "bin/uv",
    )
    assert newer_python.find_uv(root, {"PATH": f"{inside}{os.pathsep}{good}", **home}) == str(good.resolve() / "uv")


def test_nothing_an_agent_wrote_into_the_repo_is_ever_started(tmp_path):
    """Neither a uv linked into the repo from outside it, nor a Python in the repo that uv was told to answer."""
    root, out = tmp_path / "repo", tmp_path / "bin"
    for folder in (root / "bin", out):
        folder.mkdir(parents=True)
    planted = root / "bin/python3.13"
    planted.write_text("#!/bin/sh\n")
    planted.chmod(0o755)
    environ = {"PATH": str(out), "HOME": str(tmp_path / "home")}
    (root / "bin/uv").write_text("#!/bin/sh\n")
    (root / "bin/uv").chmod(0o755)
    (out / "uv").symlink_to(root / "bin/uv")
    assert newer_python.find_uv(root, environ) != str(out / "uv")
    (out / "uv").unlink()
    (tmp_path / "python3.13").symlink_to(planted)
    for answer in (planted, tmp_path / "python3.13"):
        (out / "uv").write_text(f"#!/bin/sh\necho {answer}\n")
        (out / "uv").chmod(0o755)
        assert newer_python.find(root, environ) is None, answer
    good = tmp_path / "good"
    good.write_text("#!/bin/sh\n")
    good.chmod(0o755)
    (out / "uv").write_text(f"#!/bin/sh\necho {good}\n")
    assert newer_python.find(root, environ) == str(good)
    # uv runs each Python it looks at, so a folder of the repo isn't one it is sent to by a variable either
    (out / "uv").write_text(f'#!/bin/sh\necho "$UV_PYTHON_INSTALL_DIR|$UV_CACHE_DIR" > {tmp_path}/said\necho {good}\n')
    pythons = {"UV_PYTHON_INSTALL_DIR": str(root / "bin"), "UV_CACHE_DIR": str(tmp_path / "cache")}
    assert newer_python.find(root, {**environ, **pythons}) == str(good)
    assert (tmp_path / "said").read_text() == f"|{tmp_path}/cache\n"


def test_the_repo_is_where_the_script_really_is(monkeypatch, tmp_path):
    """Started through a link elsewhere, the repo to stay out of is still the script's own."""
    script = tmp_path / "repo/tools/guard/wrappers/push.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    (tmp_path / "link.py").symlink_to(script)
    roots = []
    monkeypatch.setattr(newer_python, "find", lambda root, environ: roots.append(root))
    with pytest.raises(SystemExit):
        newer_python.ensure(str(tmp_path / "link.py"), version=OLD, environ={})
    assert roots == [(tmp_path / "repo").resolve()]


def test_without_uv_it_says_to_install_uv(monkeypatch):
    monkeypatch.setattr(newer_python, "find_uv", lambda root, environ: None)
    with pytest.raises(SystemExit) as stopped:
        newer_python.ensure("/repo/tools/guard/wrappers/push.py", version=OLD, environ={})
    assert "install uv" in str(stopped.value.code) and "make setup" in str(stopped.value.code)


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_every_wrapper_checks_its_python_before_it_loads_anything_of_the_guards(script):
    """And it can be read that far by the older Python: its whole text, and the two files that run before."""
    for path in (script, GUARD / "__init__.py", GUARD / "newer_python.py"):
        ast.parse(path.read_text(encoding="utf-8"), feature_version=OLD)
    text = script.read_text(encoding="utf-8")
    call = text.index("newer_python.ensure(__file__)")
    assert text.index("    from guard import newer_python") < call < text.index("\nfrom guard")
    std = {"__future__", *sys.stdlib_module_names} - {"tomllib"}
    for node in ast.parse(text).body:
        if isinstance(node, ast.If):
            break
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            assert {str(n).split(".")[0] for n in names} <= std, (script.name, names)
            assert not {a.name for a in node.names} & {"UTC", "StrEnum", "Self", "tomllib"}, script.name


def old_python() -> str | None:
    for name in ("/usr/bin/python3", "python3.9", "python3.10"):
        path = shutil.which(name)
        if path is None:
            continue
        said = subprocess.run([path, "-c", "import sys; print(sys.version_info < (3, 11))"], capture_output=True)
        if said.stdout.strip() == b"True":
            return path
    return None


@pytest.mark.skipif(old_python() is None, reason="no Python older than 3.11 here")
@pytest.mark.parametrize("flags", [[], ["-I"]])
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_a_real_older_python_runs_every_wrapper(script, flags, tmp_path):
    root = init_repo(tmp_path / "repo")
    (root / "tools").mkdir(exist_ok=True)
    shutil.rmtree(root / "tools/guard", ignore_errors=True)
    shutil.copytree(GUARD, root / "tools/guard", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    old = old_python()
    assert old is not None
    args = [old, *flags, f"tools/guard/wrappers/{script.name}", "--nonsense"]
    done = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "Fix: " in done.stderr, done.stderr  # the wrapper's own refusal
    assert "ImportError" not in done.stderr and "Traceback" not in done.stderr and "Python 3.11" not in done.stderr
