"""R-GIT and R-MERGE (plan 04 T3): the git and merge guards, against real repos and worktrees."""

from __future__ import annotations

import time
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from guard import branches, hook
from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, payload, write_config
from guard.wrappers import push
from guard.wrappers._common import Refused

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


@pytest.mark.parametrize("merge", [None, {"required_checks": ["verify"], "github_checks": False}])
@pytest.mark.parametrize("rules", [HIGH_RULES, [r for r in HIGH_RULES if r != "R-MERGE"]], ids=["person", "agent"])
def test_the_repository_itself_is_the_owners_whoever_merges(rules, merge, tmp_path, capsys):
    """R086: deleting, archiving, renaming, moving or publishing the repository is nobody's but the owner's, by
    hand, in every mode. Reading it stays open."""
    root = write_config(init_repo(tmp_path / "repo"), config_data(rules=rules, **({"merge": merge} if merge else {})))
    git(root, "switch", "-q", "-c", "task-1")
    for command in (
        "gh repo delete acme/shop --yes",
        "gh repo delete --yes",
        "gh repo archive acme/shop -y",
        "gh repo unarchive acme/shop -y",
        "gh repo rename new-shop --yes",
        "gh repo edit --visibility public --accept-visibility-change-consequences",
        "gh repo edit acme/shop --visibility=private",
        "gh repo edit $WHAT",
        "gh repo $WHAT acme/shop",
        "gh --hostname github.com repo delete acme/shop",
        "cd /tmp && gh repo delete acme/shop --yes",
        "echo acme/shop | xargs gh repo delete --yes",
        "bash -c 'gh repo delete acme/shop --yes'",
        "gh api -X DELETE repos/acme/shop",
        "gh api --method=delete /repos/acme/shop/",
        "gh api repos/acme/shop -XDELETE",
        "gh api https://api.github.com/repos/acme/shop -X DELETE",
        "gh api repos/{owner}/{repo} -X DELETE",
        "gh api repos/acme/%73hop -X DELETE",
        "gh api -X DELETE repositories/1234",
        "gh api -X $HOW repos/acme/shop",
        "gh api -X PATCH repos/acme/shop -F private=false",
        "gh api -X PATCH repos/acme/shop -f visibility=public",
        "gh api -X PATCH repos/acme/shop -f name=new-shop",
        "gh api -X PATCH repos/acme/shop -F archived=true",
        "gh api -X PATCH repos/acme/shop --input settings.json",
        "gh api repos/acme/shop/transfer -f new_owner=someone",
        "gh api graphql -f query='mutation { updateRepository(input: {repositoryId: \"x\"}) { clientMutationId } }'",
        "gh api graphql -f query='mutation { archiveRepository(input: {repositoryId: \"x\"}) { clientMutationId } }'",
        "gh alias set bye 'repo delete'",
    ):
        code, err = run_hook(root, command, root, capsys)
        assert code == 2 and "Fix:" in err, command
        if "$" not in command:
            assert "R-GIT" in err and "the owner's" in err and "by hand" in err, err
    for command in (
        "gh repo view",
        "gh repo view acme/shop --json visibility,name",
        "gh repo list acme",
        "gh repo clone acme/other ../other",
        "gh api repos/acme/shop",
        "gh api -X GET repos/acme/shop",
        "gh api --method HEAD repos/acme/shop",
        "gh api repos/acme/shop --jq .visibility",
        "gh api repos/acme/shop/issues -f title=x",
        "gh api repositories/1234",
        'gh api graphql -f query=\'query { repository(owner: "acme", name: "shop") { isArchived } }\'',
        "grep -rn 'gh repo delete' docs",
    ):
        assert run_hook(root, command, root, capsys) == (0, ""), command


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


# --- 04-review -------------------------------------------------------------------------------------


def _with_origin(tmp_path: Path) -> Path:
    """A repo on task-1 with a real remote that has main."""
    root = write_config(init_repo(tmp_path / "repo"))
    git(tmp_path, "init", "-q", "--bare", "origin.git")
    git(root, "remote", "add", "origin", str(tmp_path / "origin.git"))
    git(root, "push", "-q", "origin", "main:main")
    git(root, "switch", "-q", "-c", "task-1")
    return root


def test_plain_push_follows_push_default_from_the_repo(tmp_path, capsys):
    root = _with_origin(tmp_path)
    assert run_hook(root, "git push", root, capsys)[0] == 0
    git(root, "config", "push.default", "matching")
    code, err = run_hook(root, "git push", root, capsys)
    assert code == 2 and "every matching branch" in err
    assert run_hook(root, "git push origin task-1", root, capsys)[0] == 0  # named: nothing to guess
    git(root, "config", "push.default", "upstream")
    assert run_hook(root, "git push", root, capsys)[0] == 0  # no upstream: git itself refuses
    git(root, "branch", "-q", "-u", "origin/main")
    code, err = run_hook(root, "git push", root, capsys)
    assert code == 2 and "protected branch main" in err


def test_plain_push_after_the_upstream_changed_in_the_same_call(tmp_path, capsys):
    root = _with_origin(tmp_path)
    git(root, "config", "push.default", "upstream")
    code, err = run_hook(root, "git branch -u origin/main && git push", root, capsys)
    assert code == 2 and "where" in err
    code, err = run_hook(root, "git switch -c task-2 origin/main && git push", root, capsys)
    assert code == 2 and "where" in err
    assert run_hook(root, "git switch -c task-2 && git push -u origin task-2", root, capsys)[0] == 0


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Edit", {"file_path": ".git/config", "old_string": "[core]", "new_string": "[core]\n\thooksPath = /x"}),
        ("Write", {"file_path": ".git/hooks/pre-commit", "content": "#!/bin/sh\nexit 0\n"}),
        ("Write", {"file_path": ".git/refs/heads/main", "content": "0" * 40}),
        ("MultiEdit", {"file_path": ".GIT/config", "edits": []}),
    ],
)
def test_gits_own_files_are_not_written_by_file_tools(tool, tool_input, repo_on, capsys):
    root, cwd = repo_on("task-1", False)
    code = hook.main("pre-tool-use", payload(tool, cwd=cwd, **tool_input), root)
    err = capsys.readouterr().err
    assert code == 2 and err.startswith("R-GIT broken in ") and "only through git" in err
    assert hook.main("pre-tool-use", payload("Read", cwd=cwd, file_path=".git/config"), root) == 0
    assert hook.main("pre-tool-use", payload("Write", cwd=cwd, file_path=".gitignore", content="x"), root) == 0


def test_a_link_into_gits_folder_is_gits_folder(tmp_path, capsys):
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "switch", "-q", "-c", "task-1")
    (root / "hooks-link").symlink_to(".git/hooks")
    code = hook.main("pre-tool-use", payload("Write", cwd=root, file_path="hooks-link/pre-push", content="x"), root)
    assert code == 2 and "R-GIT" in capsys.readouterr().err


# --- R054: one protected-branch matcher, for push.py and git_guard.py --------------------------------

# (protected_branches, a branch name, protected?) The repo's own first branch is `base`, so each name can be
# made in it, `Main` too (on a Mac, `Main` and `main` are one file under .git/refs).
PROTECTED = [
    (["main"], "main", True),
    (["main"], "Main", True),
    (["main"], "main2", False),
    (["main"], "task/main", False),
    (["main", "release/*"], "release/1", True),
    (["main", "release/*"], "Release/2", True),
    (["main", "release/*"], "release", False),
    (["main", "release/*"], "releases/1", False),
    (["main", "release/*"], "task-1", False),
    (["main", "hotfix-?"], "hotfix-a", True),
    (["main", "hotfix-?"], "hotfix-ab", False),
]


@pytest.mark.parametrize(("patterns", "name", "protected"), PROTECTED, ids=[f"{p}:{n}" for p, n, _ in PROTECTED])
def test_push_and_git_guard_agree_on_protected_branches(patterns, name, protected, tmp_path, capsys):
    """R054: branches.is_protected is the one matcher, so a pattern such as `release/*` means the same to
    push.py (the agent's push) and to git_guard.py (the hook on a raw `git push`)."""
    assert branches.is_protected(name, patterns) is protected
    config = config_data(protected_branches=patterns, repository="github.com/example/shop")
    root = write_config(init_repo(tmp_path / "repo", branch="base"), config)

    git(root, "switch", "-q", "-c", "task-0")
    code, err = run_hook(root, f"git push origin {name}", root, capsys)
    assert (code == 2) is protected, err
    if protected:
        assert "protected branch" in err

    git(root, "switch", "-q", "-c", name)
    from guard.tests.test_wrappers import FakeRun

    fake = FakeRun(
        {
            ("git", "-C", str(root), "remote", "get-url"): (0, "https://github.com/example/shop.git\n"),
            ("git", "-C", str(root), "push"): (0, ""),
        }
    )
    if protected:
        with pytest.raises(Refused) as refused:
            push.main([], root=root, run=fake)
        assert "protected branch" in refused.value.message
        assert fake.ran("git", "-C", str(root), "push") == []
    else:
        assert push.main([], root=root, run=fake) == 0
        assert len(fake.ran("git", "-C", str(root), "push")) == 1


def test_one_matcher_is_used_by_both():
    """Neither caller keeps a matcher of its own."""
    from guard.rules import git_guard

    for module in (push, git_guard):
        text = Path(str(module.__file__)).read_text()
        assert "branches.is_protected" in text, module.__name__
        assert "casefold() in protected" not in text and "fnmatchcase(name, p)" not in text, module.__name__


def test_a_loop_over_make_is_refused_with_a_fix_that_says_how(repo_on, capsys):
    """2026-12-19, try 3: the loop stays refused (a variable's value isn't known from a flat list of
    commands), and the fix says what to write instead."""
    root, cwd = repo_on("task-1", False)
    loop = "for m in pathways followups; do make new-migration MODULE=$m DRY=1; done"
    for command in (loop, f"true | {loop}; make new-migration MODULE=$m", "make test MODULE=$m"):
        code, err = run_hook(root, command, cwd, capsys)
        assert code == 2 and "known only at run time" in err, command
        assert "one plain make line per value" in err
    unrolled = "make new-migration MODULE=pathways DRY=1; make new-migration MODULE=followups DRY=1"
    assert run_hook(root, unrolled, cwd, capsys)[0] == 0
