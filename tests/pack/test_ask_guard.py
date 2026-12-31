"""tools/ask_guard.py: the guard's answer where Claude Code runs no hooks (a cloud thread), for a push to main and
`make merge`. Real git, the rendered guard; setup's part is in test_setup.py."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.adapter.test_settings_and_guard import with_answers


@pytest.fixture
def shop(tmp_path):
    """A repo that Rekha wrote, and the empty remote it pushes to."""

    def make(**answers) -> Path:
        repo = with_answers(tmp_path, **answers)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "remote")], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        subprocess.run(["git", "remote", "add", "origin", str(tmp_path / "remote")], cwd=repo, check=True)
        return repo

    return make


def push(repo: Path, *args: str, agent: bool = True) -> subprocess.CompletedProcess[str]:
    """`git push ARGS` with a hook that does what setup's does, by this Python."""
    code = "import sys, ask_guard, db_reset; {}raise SystemExit(ask_guard.push(sys.stdin.read()))"
    # A test may itself run under an agent: a person has none among the programs above them.
    code = code.format("" if agent else "db_reset.parents = lambda: []; ")
    hook = repo / ".git/hooks/pre-push"
    hook.write_text(f"#!/bin/sh\nPYTHONPATH='{repo / 'tools'}' exec '{sys.executable}' -c '{code}'\n")
    hook.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AI_AGENT", "GIT_"))}
    env |= {"CLAUDECODE": "1"} if agent else {}
    argv = ["git", "push", *args]
    return subprocess.run(argv, cwd=repo, env=env, text=True, capture_output=True, timeout=60)


def commit(repo: Path, message: str) -> None:
    who = ["-c", "user.name=x", "-c", "user.email=x@example.com"]
    subprocess.run(["git", *who, "commit", "-q", "--allow-empty", "-m", message], cwd=repo, check=True)


def test_an_agents_push_to_main_stops_once_main_is_there_and_a_persons_never(shop):
    repo = shop()
    commit(repo, "Initial setup")
    assert push(repo, "origin", "main").returncode == 0  # the first push: nothing there to change
    commit(repo, "More")
    for args in (["main"], ["HEAD:main"], ["--force", "HEAD:main"], ["--all"], ["--delete", "main"]):
        stopped = push(repo, "origin", *args)
        assert stopped.returncode == 1 and "protected branch main" in stopped.stderr, (args, stopped.stderr)
    assert push(repo, "origin", "HEAD:refs/heads/task-1").returncode == 0
    commit(repo, "Again")
    assert push(repo, "origin", "HEAD:task-1").returncode == 0
    assert push(repo, "origin", "--delete", "task-1").returncode == 0  # its own branch
    assert push(repo, "origin", "main", agent=False).returncode == 0


@pytest.mark.parametrize(("who", "stops"), [("person", True), ("agent", False)])
def test_make_merge_is_the_owners_when_the_owner_merges(shop, who, stops):
    repo = shop(C2=who)
    code = "import ask_guard; print(ask_guard.refusal('make merge PR=3'))"
    env = os.environ | {"PYTHONPATH": str(repo / "tools"), "CLAUDECODE": "1"}
    done = subprocess.run([sys.executable, "-c", code], cwd=repo, env=env, text=True, capture_output=True, timeout=60)
    assert ("the owner's to run" in done.stdout) is stops, done.stdout + done.stderr
    if stops:
        merge = [sys.executable, "tools/merge.py", "3"]
        done = subprocess.run(merge, cwd=repo, env=env, text=True, capture_output=True, timeout=60)
        assert done.returncode == 1 and "the owner's to run" in done.stderr  # before anything is asked of GitHub
