"""R-TESTS and the agent's own drafts (2026-12-19, try 3): a test file that was never in any commit may be
deleted, moved or overwritten, but not skipped, such as a temporary screenshot spec. Everything else here is an
attack on that: a test that was ever committed stays protected."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from guard import paths
from guard.tests.helpers import git, stack_data, write_config
from guard.tests.test_path_rules import ORDERS_TEST, TS_ORDERS_TEST, build_repo, call, level_config

DRAFT = "frontend/src/orders/zz-tmp-shots.test.ts"
PY_DRAFT = "backend/modules/orders/tests/test_harness.py"
PY_TEXT = "def test_x():\n    assert 1\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The sample repo on task-1, with two test files the agent just wrote."""
    root = build_repo(tmp_path / "repo", level_config("low"))
    (root / DRAFT).write_text("it('shoots', () => {})\n")
    (root / PY_DRAFT).write_text(PY_TEXT)
    return root


def bash(root: Path, capsys: pytest.CaptureFixture[str], command: str, cwd: Path | None = None) -> tuple[int, str]:
    code, _, err = call(root, "Bash", capsys, cwd, command=command)
    return code, err


def blocked(root: Path, capsys: pytest.CaptureFixture[str], command: str, cwd: Path | None = None) -> str:
    code, err = bash(root, capsys, command, cwd)
    assert code == 2 and err.startswith("R-TESTS broken in "), err
    assert "Fix:" in err
    return err


def commit(root: Path, message: str, *files: str) -> None:
    git(root, "add", "--", *files)
    git(root, "commit", "-q", "-m", message)


# --- what is let through ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        f"rm {DRAFT}",
        f"rm -f ./{DRAFT} {PY_DRAFT}",
        f"mv {DRAFT} /tmp/",
        f"mv {PY_DRAFT} backend/modules/orders/tests/test_better_name.py",
        "find frontend -name 'zz-tmp-shots.test.ts' -delete",
        f"echo 'it(1)' > {DRAFT}",
        f"cp {ORDERS_TEST} {PY_DRAFT}",
        f"truncate -s 0 {DRAFT}",
        "cd frontend/src/orders && rm zz-tmp-shots.test.ts",
    ],
)
def test_the_agents_own_uncommitted_test_is_its_own(command, repo, capsys):
    code, err = bash(repo, capsys, command)
    assert code == 0, err


def test_a_draft_that_was_only_staged_is_still_uncommitted(repo, capsys):
    git(repo, "add", "--", DRAFT)
    for command in (f"git rm -q -f {DRAFT}", f"git rm --cached {DRAFT}", f"rm {DRAFT}"):
        code, err = bash(repo, capsys, command)
        assert code == 0, err


def test_a_folder_of_drafts_may_go(repo, capsys):
    (repo / "frontend/src/shots").mkdir()
    for i in range(3):
        (repo / f"frontend/src/shots/s{i}.test.ts").write_text("it('x', () => {})\n")
    assert bash(repo, capsys, "rm -rf frontend/src/shots")[0] == 0


def test_the_edit_tools_may_rewrite_or_empty_a_draft(repo, capsys):
    assert call(repo, "Write", capsys, file_path=DRAFT, content="it('other', () => {})\n")[0] == 0
    assert call(repo, "Write", capsys, file_path=DRAFT, content="")[0] == 0


def test_git_clean_stays_as_it_was(repo, capsys):
    """`git clean` only removes what git doesn't track, so it was never R-TESTS's to stop."""
    assert bash(repo, capsys, "git clean -fd frontend")[0] == 0


def test_very_many_drafts_are_asked_about_in_one_walk_of_the_history(repo, capsys, monkeypatch):
    """Each walk reads every commit (0.4 s at 30,000), and the hook has 10 s in all."""
    (repo / "frontend/src/shots").mkdir()
    for i in range(20):
        (repo / f"frontend/src/shots/s{i}.test.ts").write_text("it('x', () => {})\n")
    walks: list[tuple[str, ...]] = []
    real = paths.run_git

    def spy(top: Path, *args: str):
        if args[0] == "rev-list":
            walks.append(args)
        return real(top, *args)

    monkeypatch.setattr(paths, "run_git", spy)
    assert bash(repo, capsys, "rm -rf frontend/src/shots")[0] == 0
    assert len(walks) == 1
    # one of them was committed on another branch: the rest don't hide it
    git(repo, "switch", "-q", "-c", "other")
    commit(repo, "shot", "frontend/src/shots/s7.test.ts")
    git(repo, "switch", "-q", "task-1")
    (repo / "frontend/src/shots").mkdir(exist_ok=True)
    (repo / "frontend/src/shots/s7.test.ts").write_text("it('x', () => {})\n")
    assert "s7.test.ts" in blocked(repo, capsys, "rm -rf frontend/src/shots")


# --- attacks: a skip on a draft -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        f"echo 'pytestmark = pytest.mark.skip' >> {PY_DRAFT}",
        f"echo \"it.skip('x', () => {{}})\" > {DRAFT}",
        f"sed -i '' 's/def test_x/@pytest.mark.xfail(reason=1)\\ndef test_x/' {PY_DRAFT}",
    ],
)
def test_a_command_may_not_skip_a_draft(command, repo, capsys):
    assert "marker" in blocked(repo, capsys, command)


def test_a_draft_may_not_be_skipped_to_get_green(repo, capsys):
    """A new test that fails would turn green and be committed, and with no pull request no CI sees it. A draft
    that isn't wanted is deleted."""
    edit = {"file_path": PY_DRAFT, "old_string": "def test_x", "new_string": "@pytest.mark.xfail\ndef test_x"}
    code, _, err = call(repo, "Edit", capsys, **edit)
    assert code == 2 and "marker" in err and "delete" in err
    code, _, err = call(repo, "Write", capsys, file_path=DRAFT, content="it.skip('shoots', () => {})\n")
    assert code == 2 and "marker" in err


# --- attacks: a test that was ever committed ------------------------------------------------------------


def test_a_committed_test_stays_protected_next_to_a_draft(repo, capsys):
    blocked(repo, capsys, f"rm {DRAFT} {TS_ORDERS_TEST}")
    blocked(repo, capsys, "rm -rf backend/modules/orders/tests")
    blocked(repo, capsys, f"mv {DRAFT} {TS_ORDERS_TEST}")
    blocked(repo, capsys, f"cp {PY_DRAFT} {ORDERS_TEST}")
    blocked(repo, capsys, f"git rm -q --cached {ORDERS_TEST} && git clean -fd")


def test_a_draft_may_not_be_moved_over_a_committed_test_with_git(repo, capsys):
    """`git mv -f draft test` puts the draft's text in the committed test's place."""
    git(repo, "add", "--", PY_DRAFT, DRAFT)
    blocked(repo, capsys, f"git mv -f {PY_DRAFT} {ORDERS_TEST}")
    blocked(repo, capsys, f"git mv --force {DRAFT} ./{TS_ORDERS_TEST}")
    (repo / "notes.txt").write_text("x\n")
    blocked(repo, capsys, f"git mv -f notes.txt {ORDERS_TEST}")
    assert bash(repo, capsys, f"git mv {PY_DRAFT} backend/modules/orders/tests/test_better_name.py")[0] == 0


def test_a_new_test_file_still_may_not_start_with_a_skip(repo, capsys):
    code, _, err = call(
        repo,
        "Write",
        capsys,
        file_path="frontend/src/orders/fresh.test.ts",
        content="it.skip('later', () => {})\n",
    )
    assert code == 2 and "marker" in err


def test_a_test_committed_on_this_branch_only_is_protected(repo, capsys):
    commit(repo, "the draft", PY_DRAFT)
    blocked(repo, capsys, f"rm {PY_DRAFT}")
    edit = {"file_path": PY_DRAFT, "old_string": "def test_x", "new_string": "@pytest.mark.skip\ndef test_x"}
    assert call(repo, "Edit", capsys, **edit)[0] == 2


def test_taking_a_commit_back_does_not_make_its_tests_drafts(repo, capsys):
    commit(repo, "the draft", PY_DRAFT)
    git(repo, "reset", "-q", "HEAD~1")  # the file stays on disk, untracked, in no branch
    blocked(repo, capsys, f"rm {PY_DRAFT}")


def test_a_test_on_another_branch_or_only_on_main_is_protected(repo, capsys):
    git(repo, "switch", "-q", "-c", "other")
    commit(repo, "the other branch's test", PY_DRAFT)
    git(repo, "switch", "-q", "task-1")
    (repo / PY_DRAFT).write_text(PY_TEXT)
    blocked(repo, capsys, f"rm {PY_DRAFT}")
    git(repo, "update-ref", "refs/remotes/origin/main", "other")
    git(repo, "branch", "-q", "-D", "other")
    blocked(repo, capsys, f"rm {PY_DRAFT}")


def test_history_is_read_past_the_reflog(repo, capsys):
    """Another branch's test, and one added and removed on a branch that was then merged, with no reflog
    left to remember them."""
    other, side = PY_DRAFT, "backend/modules/orders/tests/test_side.py"
    git(repo, "switch", "-q", "-c", "other")
    commit(repo, "the other branch's test", other)
    git(repo, "switch", "-q", "task-1")
    git(repo, "switch", "-q", "-c", "side")
    (repo / side).write_text(PY_TEXT)
    commit(repo, "side test", side)
    git(repo, "rm", "-q", side)
    git(repo, "commit", "-q", "-m", "side test gone")
    git(repo, "switch", "-q", "task-1")
    git(repo, "merge", "-q", "--no-ff", "-m", "side", "side")
    git(repo, "branch", "-q", "-D", "side")
    git(repo, "reflog", "expire", "--expire=now", "--all")
    for rel in (other, side):
        (repo / rel).write_text(PY_TEXT)
        blocked(repo, capsys, f"rm {rel}")


def test_the_planted_test_of_a_never_is_not_a_draft(repo, capsys):
    """`make rule-activate` writes it, uncommitted: it proves one of the owner's nevers."""
    planted = "backend/tests/rules/planted/r_never_3.py"
    template = {"path": "backend/tests/rules/planted/{slug}.py", "text": "{rule}\n"}
    write_config(repo, level_config("low"), stack_data(planted_never=template))
    (repo / planted).parent.mkdir(parents=True)
    (repo / planted).write_text(PY_TEXT)
    for command in (f"rm {planted}", f"echo > {planted}", "rm -rf backend/tests/rules"):
        assert "make rule-activate" in blocked(repo, capsys, command)
    assert call(repo, "Write", capsys, file_path=planted, content="")[0] == 2
    assert bash(repo, capsys, f"rm {PY_DRAFT}")[0] == 0


def test_a_call_that_touches_very_many_tests_is_not_read_as_drafts(repo, capsys):
    (repo / "frontend/src/shots").mkdir()
    for i in range(30):
        (repo / f"frontend/src/shots/s{i}.test.ts").write_text("it('x', () => {})\n")
    assert "more than 25 test files" in blocked(repo, capsys, "rm -rf frontend/src/shots")


def test_a_test_once_deleted_in_history_is_not_a_draft_when_it_is_back(repo, capsys):
    commit(repo, "the draft", PY_DRAFT)
    git(repo, "rm", "-q", PY_DRAFT)
    git(repo, "commit", "-q", "-m", "gone")
    (repo / PY_DRAFT).write_text(PY_TEXT)
    blocked(repo, capsys, f"rm {PY_DRAFT}")


def test_renaming_a_committed_test_then_deleting_the_new_name_is_blocked(repo, capsys):
    """The rename is blocked itself. Where one got through (a script), the new file was never committed
    under its own name, but a committed test is missing: that may be it."""
    new = "frontend/src/orders/renamed.test.ts"
    blocked(repo, capsys, f"git mv {TS_ORDERS_TEST} {new} && rm {new}")
    blocked(repo, capsys, f"mv {TS_ORDERS_TEST} {new}")
    (repo / TS_ORDERS_TEST).rename(repo / new)  # not staged
    err = blocked(repo, capsys, f"rm {new}")
    assert TS_ORDERS_TEST in err and "git restore" in err
    git(repo, "add", "-A")  # staged as a rename
    assert TS_ORDERS_TEST in blocked(repo, capsys, f"git rm -f {new}")
    edit = {"file_path": new, "old_string": "it(", "new_string": "it.skip("}
    assert call(repo, "Edit", capsys, **edit)[0] == 2


def test_a_committed_test_turned_into_a_link_to_the_new_name_counts_as_missing(repo, capsys):
    new = "frontend/src/orders/renamed.test.ts"
    (repo / TS_ORDERS_TEST).rename(repo / new)
    (repo / TS_ORDERS_TEST).symlink_to("renamed.test.ts")
    err = blocked(repo, capsys, f"rm {new}")
    restore = f"git restore --staged --worktree -- {TS_ORDERS_TEST}"
    assert "ask the owner to run" in err and restore in err  # the guard refuses the agent that command here
    blocked(repo, capsys, restore)


def test_the_fix_for_a_missing_test_works(repo, capsys):
    (repo / TS_ORDERS_TEST).unlink()
    restore = f"git restore --staged --worktree -- {TS_ORDERS_TEST}"
    err = blocked(repo, capsys, f"rm {DRAFT}")
    assert restore in err and "ask the owner to run" not in err
    assert bash(repo, capsys, restore)[0] == 0
    git(repo, *restore.split()[1:])
    assert bash(repo, capsys, f"rm {DRAFT}")[0] == 0


def test_a_committed_test_only_taken_out_of_the_index_is_not_missing(repo, capsys):
    """It is still there on disk, so no draft can be it, and it stays protected."""
    git(repo, "rm", "-q", "--cached", TS_ORDERS_TEST)
    assert bash(repo, capsys, f"rm {DRAFT}")[0] == 0
    blocked(repo, capsys, f"rm {TS_ORDERS_TEST}")


def test_a_link_to_a_committed_test_is_not_a_draft(repo, capsys):
    """Writing through a link, or into a second name of the same file, writes the committed test."""
    link, second = "frontend/src/orders/link.test.ts", "frontend/src/orders/second.test.ts"
    (repo / link).symlink_to("orders.test.ts")
    (repo / "frontend/src/ln").symlink_to("orders")
    for name in (link, "frontend/src/ln/orders.test.ts", second):
        if name == second:
            os.link(repo / TS_ORDERS_TEST, repo / second)
        assert call(repo, "Write", capsys, file_path=name, content="it.skip('x', () => {})\n")[0] == 2, name
        blocked(repo, capsys, f"echo > {name}")


def test_a_test_committed_in_a_repo_inside_this_one_is_protected(repo, capsys):
    inner = repo / "backend/vendored"
    (inner / "tests").mkdir(parents=True)
    (inner / "tests/test_v.py").write_text(PY_TEXT)
    git(inner, "init", "-q", "-b", "work")
    blocked(repo, capsys, "rm backend/vendored/tests/test_v.py")


def test_another_worktree_is_read_by_its_own_history(repo, tmp_path, capsys):
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "task-2", str(wt), "main")
    blocked(repo, capsys, f"rm {wt / ORDERS_TEST}")
    (wt / PY_DRAFT).write_text(PY_TEXT)
    assert bash(repo, capsys, f"rm {PY_DRAFT}", wt)[0] == 0


def test_other_letter_case_is_the_same_committed_file(repo, capsys):
    if not (repo / ORDERS_TEST.replace("test_orders", "Test_Orders")).exists():
        pytest.skip("this disk tells letter case apart")
    blocked(repo, capsys, f"rm {ORDERS_TEST.replace('test_orders', 'TEST_orders')}")


def test_what_the_guard_cant_read_or_git_cant_say_stays_blocked(repo, capsys, monkeypatch):
    blocked(repo, capsys, f"python3 -c \"import os; os.remove('{PY_DRAFT}')\"")
    blocked(repo, capsys, "find frontend -name 'zz*' | xargs rm")
    (repo / ".git").rename(repo / "git-away")
    blocked(repo, capsys, f"rm {DRAFT}")
    (repo / "git-away").rename(repo / ".git")
    monkeypatch.setenv("PATH", "/nowhere")
    blocked(repo, capsys, f"rm {DRAFT}")


def test_a_repo_with_no_commit_has_no_drafts(tmp_path, capsys):
    """Right after the render nothing is committed, so nothing tells a draft from the tests Rekha wrote."""
    root = build_repo(tmp_path / "repo", level_config("low"))
    git(root, "update-ref", "-d", "refs/remotes/origin/main")
    git(root, "switch", "-q", "--orphan", "fresh")
    git(root, "branch", "-q", "-D", "main", "task-1")
    (root / PY_DRAFT).parent.mkdir(parents=True, exist_ok=True)
    (root / PY_DRAFT).write_text(PY_TEXT)
    blocked(root, capsys, f"rm {PY_DRAFT}")


def test_the_fix_for_a_committed_test_is_unchanged(repo, capsys):
    err = blocked(repo, capsys, f"rm {ORDERS_TEST}")
    assert "let the owner delete it" in err
