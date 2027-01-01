"""R086: a repository where GitHub's automatic checks don't run. The fact is `identities.github_checks: false` in
the profile; from it docs/facts.md names `make merge`, which checks a pull request on this computer and merges it.
Who may run it is C2's: where the owner merges, the guard leaves the command to them."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from rekha import ROOT
from tests.layers import templates
from tests.render.planned import planned, profile_data, text

UNCHECKED = {"repository": "github.com/example/shop", "github_checks": False}
GUARD = ".claude/guard/guard.json"
MERGE = ROOT / "core/templates/tools/merge.py"


def unchecked(name: str = "full-high", **answers: Any) -> dict[str, Any]:
    return planned(profile_data(name, **answers) | {"identities": dict(UNCHECKED)})


def test_only_the_facts_file_changes():
    data = profile_data("full-high") | {"identities": {"repository": UNCHECKED["repository"]}}
    before, after = planned(data), unchecked()
    assert set(before) == set(after)
    assert {dest for dest in before if before[dest].data != after[dest].data} == {"docs/facts.md"}
    assert after["docs/facts.md"].kind == "owned"  # so a repo that is already there gets it on its next render
    line = "`make merge PR=<n>` runs them on this computer and merges."
    assert line in text(after, "docs/facts.md") and line not in text(before, "docs/facts.md")


@pytest.mark.parametrize("c2", ["person", "agent", "agent-low-risk"])
def test_c2_says_who_merges(c2):
    files = unchecked(C2=c2)
    theirs = c2 != "person"
    assert json.loads(text(files, GUARD))["owner_merges"] is not theirs  # the guard then stops `make merge` too
    facts = text(files, "docs/facts.md")
    assert ("an agent never does" in facts) is not theirs
    assert ("- merging\n" in facts) is not theirs


# --- the command itself, on a real git remote and a stand-in `gh` -------------------------------------------------


def git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    cmd = ["git", "-c", "user.name=a", "-c", "user.email=a@example.test", *args]
    return subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """A repo whose remote has main and one pull request, made before main moved on. Its checks are a Makefile that
    says what it saw; `gh` and `uv` only write down what they are asked."""
    origin, repo = tmp_path / "origin.git", tmp_path / "shop"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(repo))
    git(repo, "switch", "-qC", "main")
    (repo / "tools").mkdir()
    for name in ("merge.py", "setup.py", "worktree_env.py", "ask_guard.py", "db_reset.py", "stack.py", "stack.toml"):
        (repo / "tools" / name).write_bytes((templates() / "tools" / name).read_bytes())
    (repo / "docker-compose.yml").write_text("services: {}\n")
    (repo / ".gitignore").write_text("__pycache__/\n")
    (repo / "Makefile").write_text(
        "setup verify-full:\n"
        '\t@echo "$@ `ls *.txt | xargs`" >> "$(LOG)"\n'
        '\t@env >> "$(LOG).env"\n'
        '\t@if [ -n "$(MOVE)" ]; then cd "$(MOVE)" && git commit -q --allow-empty -m more'
        " && git push -q origin main; fi\n"
        "\t@test ! -e red.txt\n"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "switch", "-qc", "work")
    (repo / "change.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "the change")
    git(repo, "push", "-q", "origin", "work:refs/pull/12/head")
    git(repo, "switch", "-q", "main")
    (repo / "later.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "main moved on")
    git(repo, "push", "-q", "origin", "main")
    return repo


def merge(
    repo: Path, *args: str, audit: int = 0, state: str = "open", more: dict[str, str] | None = None
) -> tuple[int, str, list[str]]:
    """`tools/merge.py ARGS`: its exit code, what it printed, and each command it ran, in order."""
    folder, log = repo.parent / "bin", repo.parent / "ran.log"
    folder.mkdir(exist_ok=True)
    pr = {"head": {"sha": git(repo, "rev-parse", "work")}, "base": {"ref": "main"}, "state": state, "title": "Totals"}
    fakes = {
        "gh": f'case "$*" in "api repos/{{owner}}/{{repo}}/pulls/12") echo \'{json.dumps(pr)}\' ;;\n'
        f'*) echo "gh $*" >> "{log}" ;; esac\n'
        f'cat >> "{log}.in"\n',
        "uv": f'echo "uv $*" >> "{log}"\nexit {audit}\n',
        "docker": f'echo "docker $*" >> "{log}.docker"\n',
    }
    for name, body in fakes.items():
        (folder / name).write_text("#!/bin/sh\n" + body)
        (folder / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"PATH": f"{folder}{os.pathsep}{env['PATH']}", "LOG": str(log)} | (more or {})
    cmd = [sys.executable, "tools/merge.py", *args]
    done = subprocess.run(cmd, cwd=repo, env=env, text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return done.returncode, done.stdout + done.stderr, log.read_text().splitlines() if log.exists() else []


def test_it_checks_the_change_together_with_todays_main_and_then_merges(shop):
    code, said, ran = merge(shop, "12")
    head = git(shop, "rev-parse", "work")
    assert code == 0 and "Merged pull request 12" in said, said
    assert ran == [
        "setup change.txt later.txt",
        "verify-full change.txt later.txt",
        "uv run python -P tools/checks/dep_audit.py",
        # GitHub refuses if the branch moved since
        f"gh api -X PUT repos/{{owner}}/{{repo}}/pulls/12/merge -f merge_method=merge -f sha={head}",
    ]
    assert not (shop / "change.txt").exists() and git(shop, "status", "--short") == ""  # checked in a copy
    assert len(git(shop, "worktree", "list").splitlines()) == 1


def test_only_checking_merges_nothing_and_says_what_was_checked(shop):
    code, said, ran = merge(shop, "12", "--check")
    assert code == 0 and "Nothing is merged" in said and git(shop, "rev-parse", "work")[:7] in said, said
    assert len(ran) == 3 and not [line for line in ran if line.startswith("gh ")]


def test_the_copy_has_a_database_of_its_own_and_takes_it_away(shop):
    """`make` hands this folder's database and Docker project to `make merge`: the copy must never use them. Its git
    hooks are its own too, since a hook that points into the copy stops every later commit here."""
    mine = {"APP_DB_NAME": "app_mine", "APP_DB_PORT": "5555", "COMPOSE_PROJECT_NAME": "app-mine", "GH_TOKEN": "secret"}
    (shop / "Makefile").write_text(
        (shop / "Makefile").read_text() + "\t@touch `git rev-parse --git-path hooks`/pre-commit\n"
    )
    git(shop, "add", "-A")
    git(shop, "commit", "-qm", "setup installs a hook")
    git(shop, "push", "-q", "origin", "main")
    code, said, _ = merge(shop, "12", more=mine)
    assert code == 0, said
    seen = (shop.parent / "ran.log.env").read_text()
    assert "CI=true" in seen and not re.search("app_mine|app-mine|5555|secret", seen)
    [down] = (shop.parent / "ran.log.docker").read_text().splitlines()
    assert re.fullmatch(r"docker compose -p app-merge-12-\w+-\w+ down --volumes --remove-orphans", down), down
    assert not (shop / ".git/hooks/pre-commit").exists()


def test_it_does_not_merge_when_main_moved_meanwhile(shop):
    code, said, ran = merge(shop, "12", more={"MOVE": str(shop)})
    assert code == 1 and "main moved while the checks ran" in said, said
    assert not [line for line in ran if line.startswith("gh ")]


@pytest.mark.parametrize("red", ["verify-full", "the audit"])
def test_a_red_check_merges_nothing(shop, red):
    if red == "verify-full":
        (shop / "red.txt").write_text("x\n")
        git(shop, "add", "-A")
        git(shop, "commit", "-qm", "main is red")
        git(shop, "push", "-q", "origin", "main")
    code, said, ran = merge(shop, "12", audit=1)
    assert code == 1 and "Not merged: `" in said, said
    assert not [line for line in ran if line.startswith("gh ")]
    assert len(git(shop, "worktree", "list").splitlines()) == 1  # and the copy is gone


def test_it_merges_only_an_open_pull_request_by_its_number(shop):
    for args, state, why in (
        (["12"], "closed", "isn't open into main"),
        (["work"], "open", "number"),
        ([], "open", ""),
    ):
        code, said, ran = merge(shop, *args, state=state)
        assert code == 1 and why in said and ran == [], (args, said)


def test_protecting_main_only_says_what_it_would_switch_on_until_told(shop):
    code, said, ran = merge(shop, "--protect")
    assert code == 0 and ran == [] and '"verify"' in said and '"e2e"' in said, said
    code, said, ran = merge(shop, "--protect", "--apply")
    assert code == 0 and ran == ["gh api -X PUT repos/{owner}/{repo}/branches/main/protection --input -"], said
    sent = json.loads((shop.parent / "ran.log.in").read_text())
    assert sent["required_status_checks"] == {"strict": True, "contexts": ["verify", "e2e"]}
    assert sent["allow_force_pushes"] is False and sent["allow_deletions"] is False


def test_it_runs_what_the_pull_request_workflow_runs():
    """So a repo without GitHub's checks isn't checked less: every command of the workflow is a step here, or part of
    `make verify-full`."""
    files = planned(profile_data("full-high"))
    asked = set(re.findall(r"^ +run: (.+)$", text(files, ".github/workflows/verify.yml"), re.M))
    in_full = {"make verify", "make e2e"}
    of_the_pull_request = {"uv run python -P tools/checks/pr_shape.py"}  # its text, which only GitHub has
    source = MERGE.read_text(encoding="utf-8")
    for command in asked - in_full - of_the_pull_request:
        assert ", ".join(f'"{word}"' for word in command.split()) in source, command
