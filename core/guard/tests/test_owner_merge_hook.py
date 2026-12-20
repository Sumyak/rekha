"""R086: where GitHub's automatic checks don't run, the owner merges with `make merge PR=<n>` in their own
terminal, and no agent does: the hook stops every spelling of it, and merge.py refuses at once. The command
itself is tested in test_owner_merge.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from guard import hook
from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, payload, write_config
from guard.wrappers import merge, protect, push
from guard.wrappers._common import Refused, config

NO_CHECKS = {"required_checks": ["verify", "e2e"], "github_checks": False}
AGENTS_MERGE = [r for r in HIGH_RULES if r != "R-MERGE"]  # C2 isn't "a person"
REPOSITORY = "github.com/example/shop"


def repo(tmp_path: Path, rules: list[str] = HIGH_RULES, merge_table: dict | None = None) -> Path:
    root = init_repo(tmp_path / "repo")
    table = NO_CHECKS if merge_table is None else merge_table
    write_config(root, config_data(rules=rules, merge=table, repository=REPOSITORY))
    (root / ".rekha").mkdir(exist_ok=True)
    one = {"owner_github_login": "shop-owner", "owner_github_id": 4242, "repository": REPOSITORY}
    (root / ".rekha/profile.json").write_text(json.dumps({"identities": one}))
    git(root, "switch", "-q", "-c", "task-1")
    return root


def bash(root: Path, capsys: pytest.CaptureFixture[str], command: str) -> tuple[int, str]:
    code = hook.main("pre-tool-use", payload("Bash", cwd=root, command=command), root)
    return code, capsys.readouterr().err


SPELLINGS = [
    "make merge PR=12",
    "make PR=12 merge",
    "PR=12 make merge",
    "gmake merge PR=12",
    "/usr/bin/make merge PR=12",
    "make -s merge PR=12",
    "make verify-fast merge PR=12",
    "make mer''ge PR=12",
    "make -- merge PR=12",
    "echo merge PR=12 | xargs make",
    "cd . && make merge PR=12",
    "T=merge; make $T PR=12",
    "git switch main && git pull --ff-only && make merge PR=12",
    "script -q /dev/null make merge PR=12",
    "nohup make merge PR=12 &",
    "echo yes | make merge PR=12",
    "env -u CLAUDECODE make merge PR=12",
    "env -i PATH=/usr/bin:/bin make merge PR=12",
    "bash -c 'make merge PR=12'",
    "expect -c 'spawn make merge PR=12; send yes'",
    "python3 tools/guard/wrappers/owner_merge.py 12",
    "uv run --no-project python -I tools/guard/wrappers/owner_merge.py 12",
    "./tools/guard/wrappers/owner_merge.py 12",
    "cd tools/guard/wrappers && python3 owner_merge.py 12",
    "cd tools/guard/wrappers && python3 owner_m*.py 12",
    "cd tools && python3 -m guard.wrappers.owner_merge 12",
    "script -q /dev/null python3 tools/guard/wrappers/owner_merge.py 12",
    "cp tools/guard/wrappers/owner_merge.py /tmp/m.py",
    "ln -s $PWD/tools/guard/wrappers/owner_merge.py /tmp/m.py",
    "python3 -c \"import subprocess; subprocess.run(['make', 'merge', 'PR=12'])\"",
    "python3 -c 'from guard.wrappers import owner_merge; owner_merge.main()'",
    "node -e \"require('child_process').execSync('make merge PR=12')\"",
    "make merge PR=12 <<EOF\nyes\nEOF",
    "make .DEFAULT_GOAL=merge PR=12",
    # a terminal of its own, detached: nothing above it says an agent opened it
    "screen -dmS x make merge PR=12",
    "screen -S m -X stuff 'env -u CLAUDECODE make merge PR=12\\n'",
    "T='make merge PR=12'; screen -S m -X stuff \"$T\"",
    "tmux new -d -s m 'make merge PR=12'",
    "/opt/homebrew/bin/tmux send-keys -t m 'make merge PR=12' Enter",
    "tmux new -d; tmux send-keys 'make mer' 'ge PR=12' Enter",
    "tmux send-keys 'python3 tools/guard/wrappers/owner_merge.py 12' Enter",
    "env -u CLAUDECODE tmux new -d make verify-fast merge PR=12",
    "at now <<< 'make merge PR=12'",
    "echo 'make merge PR=12' | at now",
    # git commands that run one
    "git bisect run make merge PR=12",
    "env -u CLAUDECODE git bisect run make merge PR=12",
    "git rebase --exec 'make merge PR=12' HEAD~1",
    "git rebase -x 'cd . && make -s merge PR=12' HEAD~1",
    "git submodule foreach 'make merge PR=12'",
    # text the guard doesn't read as a command
    "bash <<EOF\nmake merge PR=12\nEOF",
    "bash <<EOF\nPR=12 make merge\nEOF",
    "bash <<EOF\nmake \\\n  merge PR=12\nEOF",
    "bash <<EOF\nmake PR=12 merge\nEOF",
    "bash <<EOF\nmake verify-fast merge PR=12\nEOF",
    "bash <<EOF\nmake PR=12 verify-fast merge\nEOF",
    "bash <<EOF\nPR=12 /usr/bin/make -C . merge; echo\nEOF",
    "bash <<EOF\nPR=12 make .DEFAULT_GOAL=merge\nEOF",
    "bash <<EOF\nuv run python tools/guard/wrappers/owner_merge.py 12\nEOF",
    'python3 - <<EOF\nimport subprocess; subprocess.run(["make", "merge", "PR=12"])\nEOF',
    "sed -n '1e python3 tools/guard/wrappers/owner_merge.py 12' x",
    "awk 'BEGIN{system(\"make merge PR=12\")}'",
]


@pytest.mark.parametrize("rules", [HIGH_RULES, AGENTS_MERGE], ids=["a-person-merges", "an-agent-merges"])
@pytest.mark.parametrize("command", SPELLINGS)
def test_an_agent_never_runs_the_owners_merge(command, rules, tmp_path, capsys):
    code, err = bash(repo(tmp_path, rules), capsys, command)
    assert code == 2, command
    assert "Fix:" in err and ("owner" in err or err.startswith("R-GIT")), err  # R-GIT: make with words it can't read


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 12 --merge",
        "gh api --method PUT repos/example/shop/pulls/12/merge",
        "gh pr review 12 --approve",
        "gh api --method PUT repos/example/shop/actions/permissions -F enabled=true",
    ],
)
def test_the_other_ways_to_merge_stay_closed_whoever_merges_elsewhere(command, tmp_path, capsys):
    """C2 = agent has no R-MERGE; without GitHub's checks an agent still never merges."""
    code, err = bash(repo(tmp_path, AGENTS_MERGE), capsys, command)
    assert code == 2 and "make merge PR=" in err, err
    assert "docs/facts.md#merge" in err and "docs/rules.md#r-merge" not in err  # that rule isn't in its docs


@pytest.mark.parametrize(
    "command",
    [
        "make verify-full",
        "make decision NAME=merge-orders MODULES=orders",
        "git merge origin/main",
        "git fetch origin && git merge origin/main && make verify-full",
        "git commit -m 'Explain make merge PR=12'",
        "grep -rn 'make merge' docs",
        "cat tools/guard/wrappers/owner_merge.py",
        "gh pr create --base main --body-file /tmp/body.md",
        "gh pr view 12 --json mergeable",
        "uv run pytest -q tools/guard/tests/test_owner_merge.py",
        "echo 'git switch main && make merge PR=12'",
        # prose in a here-document: the two words, not the command
        "cat > /tmp/b.md <<'EOF'\n## Tests\nmake verify-full passed, after taking in main (a merge).\nEOF",
        "cat > /tmp/b.md <<'EOF'\nmake verify-full passed on this commit; merge when ready.\nEOF",
        "cat >> docs/plan.md <<'EOF'\nWe make the two lists merge into one.\nEOF",
        "cat >> docs/plan.md <<'EOF'\nmake both and merge\nEOF",
        "python3 - <<'EOF'\n# make rows and merge them\nprint(1)\nEOF",
        "python3 -c \"print('make the merge clear')\"",
        # reading or checking the script
        "sed -n 1,40p tools/guard/wrappers/owner_merge.py",
        "awk 'NR<9' tools/guard/wrappers/owner_merge.py",
        "uv run ruff check tools/guard/wrappers/owner_merge.py",
        "ruff check tools/guard/wrappers/owner_merge.py",
        "uv run pyright tools/guard/wrappers/owner_merge.py",
        "git add tools/guard/wrappers/owner_merge.py",
        "git rebase origin/main",
        "git bisect run make verify-fast",
        "tmux new -d -s app 'make dev'",
        "tmux ls; git merge origin/main && make verify-fast",
    ],
)
def test_the_rest_stays_open(command, tmp_path, capsys):
    code, err = bash(repo(tmp_path), capsys, command)
    assert code == 0, err


def test_where_githubs_checks_run_nothing_changes(tmp_path, capsys):
    root = repo(tmp_path, AGENTS_MERGE, {"required_checks": ["verify", "e2e"]})
    for command in ("gh pr merge 12 --merge", "make merge PR=12"):
        assert bash(root, capsys, command)[0] == 0, command


def test_merge_py_refuses_at_once_and_names_the_owners_command(tmp_path):
    root = repo(tmp_path, AGENTS_MERGE)

    def never(*a, **k):
        raise AssertionError("it asked GitHub")

    with pytest.raises(Refused) as refused:
        merge.main(["12", "--decision", "0007"], root=root, run=never)
    said = str(refused.value)
    assert "make merge PR=12" in said and "make verify-full" in said and "don't run" in said


def test_protect_wont_require_checks_that_never_run(tmp_path, monkeypatch):
    """Requiring `verify` from GitHub Actions there would block every merge for good."""
    monkeypatch.delenv("REKHA_AGENT_LOGIN", raising=False)

    def never(*a, **k):
        raise AssertionError("it asked GitHub")

    with pytest.raises(Refused, match="checks don't run"):
        protect.main(["--apply"], root=repo(tmp_path), run=never)


def test_a_push_says_what_comes_next_there(tmp_path):
    said = push.next_step(config(repo(tmp_path)))
    assert "make verify-full" in said and "give the owner" in said and "make merge PR=<number>" in said
