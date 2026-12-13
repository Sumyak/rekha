"""R-GIT and R-MERGE (plan 04 T3): the git and merge guards, against real repos and worktrees."""

from __future__ import annotations

import time
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from guard import hook
from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, payload, write_config

TABLE = tomllib.loads((Path(__file__).parent / "tables" / "git.toml").read_text())
CASES = TABLE["case"]


def _id(case: dict[str, object]) -> str:
    return f"{case['expect']}:{str(case['command']).replace(chr(10), ' ')[:70]}"


@pytest.fixture(scope="module")
def repo_on(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, bool], tuple[Path, Path]]:
    """A repo with a guard config and one commit on main, with `branch` checked out where the call
    runs: in the main checkout, or in a worktree while the main checkout stays on main. The hook
    only reads the repos, so they are made once per (branch, in_worktree)."""
    made: dict[tuple[str, bool], tuple[Path, Path]] = {}

    def make(branch: str, in_worktree: bool) -> tuple[Path, Path]:
        if (branch, in_worktree) not in made:
            base = tmp_path_factory.mktemp("git")
            root = write_config(init_repo(base / "repo"))
            cwd = root
            if in_worktree:
                cwd = base / "wt"
                git(root, "worktree", "add", "-q", "-b", branch, str(cwd))
            elif branch != "main":
                git(root, "switch", "-q", "-c", branch)
            made[(branch, in_worktree)] = (root, cwd)
        return made[(branch, in_worktree)]

    return make


def run_hook(root: Path, command: str, cwd: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = hook.main("pre-tool-use", payload(command=command, cwd=cwd), root)
    return code, capsys.readouterr().err


@pytest.mark.parametrize("case", CASES, ids=[_id(c) for c in CASES])
def test_git_table(case, repo_on, capsys):
    root, cwd = repo_on(case["branch"], case.get("in_worktree", False))
    code, err = run_hook(root, case["command"], cwd, capsys)
    if case["expect"] == "block":
        assert code == 2, f"allowed: {case['command']!r}"
        assert "Fix:" in err
        if case.get("rule"):
            assert err.startswith(f"{case['rule']} broken in "), err
            assert f"Why: docs/rules.md#{case['rule'].lower()}" in err
    else:
        assert code == 0, f"blocked: {case['command']!r}\n{err}"
        assert err == ""


def test_block_messages_say_what_and_how_to_fix(repo_on, capsys):
    root, cwd = repo_on("main", False)
    _, err = run_hook(root, "git commit -m x", cwd, capsys)
    assert err.startswith("R-GIT broken in the Bash call: committing on the protected branch main.")
    assert "Fix: make a branch: git switch -c <task-id>" in err
    _, err = run_hook(root, "git push --force", cwd, capsys)
    assert "force" in err.splitlines()[0]
    _, err = run_hook(root, "cat <<EOF\ngit push\nEOF", cwd, capsys)
    assert "here-document" in err and "git commit -F <file>" in err


def test_first_commit_on_unborn_main(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo", commit=False))
    code, err = run_hook(root, "git commit -m first", root, capsys)
    assert code == 0, err  # init's one local commit on main, in a repo with no commits
    code, _ = run_hook(root, "git commit -m first && git commit -m second", root, capsys)
    assert code == 2  # the second one in the same call lands on a main that has a commit
    (root / "README.md").write_text("readme\n")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "first")
    code, err = run_hook(root, "git commit -m second", root, capsys)
    assert code == 2 and "protected branch main" in err


def test_worktree_branch_is_read_from_the_worktree_not_the_main_checkout(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo"))
    wt = tmp_path / "wt"
    git(root, "worktree", "add", "-q", "-b", "task-1", str(wt))
    assert run_hook(root, "git commit -m x", wt, capsys)[0] == 0  # the worktree is on task-1
    assert run_hook(root, "git commit -m x", root, capsys)[0] == 2  # the main checkout is on main
    assert run_hook(root, f"cd {wt} && git commit -m x", root, capsys)[0] == 0
    assert run_hook(root, f"git -C {wt} commit -m x", root, capsys)[0] == 0
    assert run_hook(root, f"cd {root} && git commit -m x", wt, capsys)[0] == 2
    (wt / "sub").mkdir()
    assert run_hook(root, "git commit -m x", wt / "sub", capsys)[0] == 0  # a subfolder of the worktree


def test_git_minus_c_checks_the_other_folders_branch(tmp_path, capsys):
    here = write_config(init_repo(tmp_path / "here"))
    git(here, "switch", "-q", "-c", "task-1")
    other = init_repo(tmp_path / "other")  # on main
    assert run_hook(here, "git commit -m x", here, capsys)[0] == 0
    code, err = run_hook(here, "git -C ../other commit -m x", here, capsys)
    assert code == 2 and "protected branch main" in err
    assert run_hook(here, "git -C ../other status", here, capsys)[0] == 0
    assert run_hook(here, "cd ../other && git commit -m x", here, capsys)[0] == 2
    assert run_hook(here, "git -C .. -C other commit -m x", here, capsys)[0] == 2  # -C adds up
    git(other, "switch", "-q", "-c", "task-2")
    assert run_hook(here, "git -C ../other commit -m x", here, capsys)[0] == 0


def test_a_folder_that_isnt_a_repo_has_no_branch_to_protect(tmp_path, capsys):
    root = write_config(tmp_path / "plain")
    assert run_hook(root, "git commit -m x", root, capsys)[0] == 0
    assert run_hook(root, "git push --force", root, capsys)[0] == 2  # flags are checked anyway


def test_detached_head_is_not_a_protected_branch(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "switch", "-q", "--detach")
    assert run_hook(root, "git commit -m x", root, capsys)[0] == 0


def test_aliases_are_read(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "switch", "-q", "-c", "task-1")
    git(root, "config", "alias.pf", "push --force")
    git(root, "config", "alias.st", "status")
    git(root, "config", "alias.ship", "!git push -f origin HEAD")
    git(root, "config", "alias.ci", "commit")
    assert run_hook(root, "git pf", root, capsys)[0] == 2
    assert run_hook(root, "git ship", root, capsys)[0] == 2
    assert run_hook(root, "git st", root, capsys)[0] == 0
    assert run_hook(root, "git ci -m x", root, capsys)[0] == 0
    assert run_hook(root, "git ci -n -m x", root, capsys)[0] == 2
    git(root, "switch", "-q", "main")
    assert run_hook(root, "git ci -m x", root, capsys)[0] == 2


def test_merge_guard_off_when_agents_may_merge(tmp_path, capsys):
    rules = [r for r in HIGH_RULES if r != "R-MERGE"]
    root = write_config(init_repo(tmp_path / "repo"), config_data(rules=rules))
    git(root, "switch", "-q", "-c", "task-1")
    assert run_hook(root, "gh pr merge 12 --squash", root, capsys)[0] == 0
    assert run_hook(root, "gh pr review 12 --approve", root, capsys)[0] == 0
    assert run_hook(root, "gh api -X PUT repos/acme/shop/pulls/12/merge", root, capsys)[0] == 0
    assert run_hook(root, "git push --force", root, capsys)[0] == 2  # R-GIT still holds


def test_git_guard_off_when_the_rule_isnt_in_force(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo"), config_data(rules=["R-SECRETS"]))
    assert run_hook(root, "git push --force", root, capsys)[0] == 0


def test_git_missing_from_path_blocks_with_a_clear_message(tmp_path, monkeypatch, capsys):
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "switch", "-q", "-c", "task-1")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    code, err = run_hook(root, "git commit -m x", root, capsys)
    assert code == 2 and "git isn't on PATH" in err and "Fix:" in err
    assert run_hook(root, "ls", root, capsys)[0] == 0  # nothing to check
    assert run_hook(root, "git status", root, capsys)[0] == 0  # no branch needed


def test_other_tools_are_not_read(repo_on, capsys):
    root, cwd = repo_on("main", False)
    code = hook.main("pre-tool-use", payload("Write", cwd=cwd, file_path="a.txt", content="git push -f"), root)
    assert code == 0


def test_a_bash_call_with_no_command_text_blocks(repo_on, capsys):
    root, cwd = repo_on("main", False)
    assert hook.main("pre-tool-use", payload(cwd=cwd, description="x"), root) == 2
    assert "no command" in capsys.readouterr().err


def test_a_branch_check_stays_inside_the_budget(repo_on, capsys):
    root, cwd = repo_on("task-1", True)
    started = time.monotonic()
    code, _ = run_hook(root, "git switch -c task-2 && git commit -m x && git push -u origin HEAD", cwd, capsys)
    assert code == 0
    assert time.monotonic() - started < 1.0  # PreToolUse budget (section 05)
