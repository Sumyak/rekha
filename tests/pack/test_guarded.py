"""tools/guarded.py: the guard's answer where Claude Code runs no hooks (a cloud thread), for a push to main and
`make merge`. Real git, the rendered guard; pre-commit's part is its variables."""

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
        return repo

    return make


def push(repo: Path, branch: str, agent: bool = True) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AI_AGENT", "GIT_"))}
    env |= {"PRE_COMMIT_REMOTE_BRANCH": f"refs/heads/{branch}", "PRE_COMMIT_REMOTE_URL": str(repo.parent / "remote")}
    code = "import guarded, db_reset; {}raise SystemExit(guarded.push())"
    # A test may itself run under an agent: a person has none among the programs above them.
    alone = "" if agent else "db_reset.parents = lambda: []; "
    argv = [sys.executable, "-c", code.format(alone)]
    env |= {"PYTHONPATH": str(repo / "tools")} | ({"CLAUDECODE": "1"} if agent else {})
    return subprocess.run(argv, cwd=repo, env=env, text=True, capture_output=True, timeout=60)


def commit_and_push_main(repo: Path) -> None:
    who = ["-c", "user.name=x", "-c", "user.email=x@example.com"]
    subprocess.run(["git", *who, "commit", "-q", "--allow-empty", "-m", "Initial setup"], cwd=repo, check=True)
    subprocess.run(["git", "push", "-q", str(repo.parent / "remote"), "main"], cwd=repo, check=True)


def test_an_agents_push_to_main_stops_once_main_is_there_and_a_persons_never(shop):
    repo = shop()
    assert push(repo, "main").returncode == 0  # the first push: nothing there to change
    commit_and_push_main(repo)
    stopped = push(repo, "main")
    assert stopped.returncode == 1 and "protected branch main" in stopped.stderr
    assert push(repo, "task-1").returncode == 0
    assert push(repo, "main", agent=False).returncode == 0


@pytest.mark.parametrize(("who", "stops"), [("person", True), ("agent", False)])
def test_make_merge_is_the_owners_when_the_owner_merges(shop, who, stops):
    repo = shop(C2=who)
    code = "import guarded; print(guarded.refusal('make merge PR=3'))"
    env = os.environ | {"PYTHONPATH": str(repo / "tools"), "CLAUDECODE": "1"}
    done = subprocess.run([sys.executable, "-c", code], cwd=repo, env=env, text=True, capture_output=True, timeout=60)
    assert ("the owner's to run" in done.stdout) is stops, done.stdout + done.stderr
    if stops:
        merge = [sys.executable, "tools/merge.py", "3"]
        done = subprocess.run(merge, cwd=repo, env=env, text=True, capture_output=True, timeout=60)
        assert done.returncode == 1 and "the owner's to run" in done.stderr  # before anything is asked of GitHub


def test_the_pre_push_hook_asks_before_the_slow_check(shop):
    config = (shop() / ".pre-commit-config.yaml").read_text()
    assert config.index("tools/guarded.py --push") < config.index("entry: make verify-fast")
