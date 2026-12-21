"""made_once: a repo built once and copied must be the same repo, and each copy a repo of its own. The
guard's tests take it on trust, so a copy that shared anything with another would let one test pass on another's
state."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from guard.tests.helpers import git, init_repo, made_once


def _shop(folder: Path, note: str) -> Path:
    """A repo on main with one commit, pushed to a bare repo beside it, and a worktree on task-1."""
    root = init_repo(folder / "shop")
    (root / "note.md").write_text(note)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "note")
    origin = folder / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    git(root, "remote", "add", "origin", str(origin))
    git(root, "push", "-q", "origin", "main")
    git(root, "worktree", "add", "-q", "-b", "task-1", str(folder / "wt"))
    return root


def test_each_copy_is_a_repo_of_its_own(tmp_path: Path):
    built: list[Path] = []

    def build(folder: Path) -> Path:
        built.append(folder)
        return _shop(folder, "one\n")

    first = made_once(tmp_path / "a", ("test_made_once", "one"), build)
    second = made_once(tmp_path / "b", ("test_made_once", "one"), build)
    assert len(built) == 1 and first == tmp_path / "a/shop" and second == tmp_path / "b/shop"
    for copy in (tmp_path / "a", tmp_path / "b"):
        root = copy / "shop"
        assert git(root, "remote", "get-url", "origin") == str(copy / "origin.git")
        assert git(root, "status", "--porcelain") == "" and (root / "note.md").read_text() == "one\n"
        assert git(root, "rev-parse", "HEAD") == git(copy / "origin.git", "rev-parse", "main")
        assert str(copy / "wt") in git(root, "worktree", "list")
        assert git(copy / "wt", "branch", "--show-current") == "task-1"
        assert git(copy / "wt", "rev-parse", "--show-toplevel") == str(copy / "wt")
    # what one copy does stays in it: a commit, a push, a branch in its worktree
    (first / "note.md").write_text("changed\n")
    git(first, "commit", "-q", "-am", "change")
    git(first, "push", "-q", "origin", "main")
    git(tmp_path / "a/wt", "switch", "-q", "-c", "task-2")
    third = made_once(tmp_path / "c", ("test_made_once", "one"), build)
    for root in (second, third):
        assert (root / "note.md").read_text() == "one\n"
        assert git(root, "rev-parse", "HEAD") == git(root.parent / "origin.git", "rev-parse", "main")
        assert git(root.parent / "wt", "branch", "--show-current") == "task-1"
    assert git(tmp_path / "a/origin.git", "rev-parse", "main") != git(tmp_path / "b/origin.git", "rev-parse", "main")


def test_another_key_is_built_again(tmp_path: Path):
    one = made_once(tmp_path / "a", ("test_made_once", "two"), lambda folder: _shop(folder, "two\n"))
    other = made_once(tmp_path / "b", ("test_made_once", "three"), lambda folder: _shop(folder, "three\n"))
    assert (one / "note.md").read_text() == "two\n" and (other / "note.md").read_text() == "three\n"


def test_a_folder_with_files_in_it_is_built_in_for_real(tmp_path: Path):
    calls: list[Path] = []

    def build(folder: Path) -> Path:
        calls.append(folder)
        return init_repo(folder / "repo")

    made_once(tmp_path / "a", ("test_made_once", "four"), build)
    (tmp_path / "b/repo").mkdir(parents=True)
    (tmp_path / "b/repo/mine.txt").write_text("mine\n")
    made_once(tmp_path / "b", ("test_made_once", "four"), build)
    assert calls[-1] == tmp_path / "b"  # nothing copied over what was there
    assert (tmp_path / "b/repo/mine.txt").read_text() == "mine\n"
    assert git(tmp_path / "b/repo", "status", "--porcelain") == "?? mine.txt"
    # beside: a build that only makes its own names may go next to other files, but never over one of them
    (tmp_path / "c").mkdir()
    (tmp_path / "c/other.txt").write_text("other\n")
    made_once(tmp_path / "c", ("test_made_once", "four"), build, beside=True)
    assert calls[-1] != tmp_path / "c" and (tmp_path / "c/repo/README.md").exists()
    (tmp_path / "d/repo").mkdir(parents=True)
    (tmp_path / "d/repo/mine.txt").write_text("mine\n")
    made_once(tmp_path / "d", ("test_made_once", "four"), build, beside=True)
    assert calls[-1] == tmp_path / "d"
    assert git(tmp_path / "d/repo", "status", "--porcelain") == "?? mine.txt"


def test_init_repo_in_a_folder_with_files_commits_only_its_readme(tmp_path: Path):
    """init_repo is copied into a folder that already has files (the guard's settings, often): the copy brings
    only .git and the README, as git init and the first commit did."""
    root = tmp_path / "repo"
    (root / "tools").mkdir(parents=True)
    (root / "tools/settings.toml").write_text("x = 1\n")
    init_repo(root)
    assert git(root, "ls-files") == "README.md"
    assert git(root, "status", "--porcelain") == "?? tools/"
    assert git(root, "config", "user.name") == "Agent"


def test_a_build_that_leaves_something_shared_fails_at_once(tmp_path: Path):
    """The review of the speed change: a value, a link or a git folder every copy would share is refused."""

    def as_list(root: Path) -> list[Path]:
        (root / "a").write_text("a\n")
        return [root / "a"]

    with pytest.raises(TypeError, match="list"):
        made_once(tmp_path / "one", ("as-list",), as_list)

    outside = tmp_path / "outside"
    outside.mkdir()

    def linked(root: Path) -> Path:
        (root / "link").symlink_to(outside)
        return root

    with pytest.raises(AssertionError, match="absolute path"):
        made_once(tmp_path / "two", ("linked",), linked)

    def remote_elsewhere(root: Path) -> Path:
        init_repo(root)
        git(outside, "init", "-q", "--bare")
        git(root, "remote", "add", "origin", str(outside))
        return root

    with pytest.raises(AssertionError, match="outside the build"):
        made_once(tmp_path / "three", ("remote-elsewhere",), remote_elsewhere)
