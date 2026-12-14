"""tools/guard/planted.py (plan 04 T9, section 05 "Every check must prove itself"): each hook rule in
force gets planted tool calls that the real hook must block (or ask about) with that rule's message.
Each test copies the guard into a small repo with a config, a test file, a migration on main and a
roles file. Standard library and pytest only (these tests also run inside every rendered repo)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, log_lines, stack_data, write_config

GUARD = Path(__file__).resolve().parents[1]
PLANTED_FILE = "backend/rekha_planted_r_done.py"
# The Stop command: fails, naming the planted file, while it exists.
STOP = [
    sys.executable,
    "-c",
    "import pathlib, sys; p = pathlib.Path('backend/rekha_planted_r_done.py'); "
    "print('Would reformat:', p) if p.exists() else None; sys.exit(1 if p.exists() else 0)",
]
ROLES = """schema_version = 1

[role.builder]
reads_untrusted = true
holds = ["dev_db"]
can = ["push_branch", "open_pr"]
tools = ["Edit(/**)"]
deny_read = [".env*"]
network = "sandbox-default"
task_source = "owner"
"""
ALL = [*HIGH_RULES, "R-ROLESPLIT"]
GUARD_GLOBS = ["tools/guard/**", ".claude/**", ".rekha/**"]


def make_repo(
    tmp_path: Path, *, rules: list[str] = ALL, level: str = "high", planted: bool = True, in_git: bool = True
) -> Path:
    root = init_repo(tmp_path / "repo") if in_git else tmp_path / "repo"
    shutil.copytree(GUARD, root / "tools" / "guard", ignore=shutil.ignore_patterns("__pycache__"))
    never = [{"rule": "R-NEVER-9", "globs": ["data/prices/**"]}]
    config = config_data(level=level, rules=[*rules, "R-NEVER-9"], generated={"never": never})
    config["ask"] = {**config["ask"], "paths": GUARD_GLOBS}
    stack = stack_data(stop={"command": STOP})
    if planted:
        stack["planted"] = {"failing_file": PLANTED_FILE, "failing_text": "x=1\n"}
    write_config(root, config, stack)
    files = {
        "backend/modules/orders/tests/test_total.py": "def test_total():\n    assert 1 + 1 == 2\n",
        "backend/modules/orders/migrations/0001_initial.py": "operations = []\n",
        "frontend/src/shared/api/types.gen.ts": "export type Order = { id: number };\n",
        "backend/config/settings/production.py": "DEBUG = False\n",
        "pyproject.toml": "[project]\nname = 'shop'\n",
        ".rekha/roles.toml": ROLES,
        ".gitignore": "__pycache__/\n.rekha/logs/\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    if in_git:
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "base")
    return root


def planted(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "tools" / "guard" / "planted.py"), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def test_every_rule_in_force_is_caught(tmp_path):
    root = make_repo(tmp_path)
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    for rule in [*ALL, "R-GUARDS", "R-NEVER-9"]:
        assert f"{rule} caught all " in done.stdout, rule
    assert "missed" not in done.stdout


def test_outside_git_it_plants_from_the_files_on_disk(tmp_path):
    """A rendered folder that isn't a git repo yet: the cases come from the files there; R-DONE (the
    Stop hook checks only a git repo's changes) and R-MIGR (nothing is on main) say they were skipped."""
    root = make_repo(tmp_path, in_git=False)
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    for rule in ("R-SECRETS", "R-GIT", "R-TESTS", "R-GEN", "R-ASK", "R-GUARDS", "R-DEPS", "R-ROLESPLIT"):
        assert f"{rule} caught all " in done.stdout, rule
    assert "skipped R-DONE: this folder isn't a git repo" in done.stdout
    assert "skipped R-MIGR: no file it protects is on main yet" in done.stdout
    assert not (root / PLANTED_FILE).exists()


def test_a_second_run_outside_git_skips_the_guards_own_log(tmp_path):
    """The first run leaves .rekha/logs; the guard keeps those files to itself, so no case aims at them."""
    root = make_repo(tmp_path, in_git=False)
    assert planted(root).returncode == 0
    assert (root / ".rekha/logs/hooks.jsonl").exists()
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert ".rekha/logs" not in done.stdout


def test_inside_git_r_done_is_never_skipped(tmp_path):
    root = make_repo(tmp_path)
    done = planted(root, "--rule", "R-DONE")
    assert done.returncode == 0 and "R-DONE caught all 1 planted cases" in done.stdout, done.stdout


def test_it_leaves_nothing_behind(tmp_path):
    root = make_repo(tmp_path)
    assert planted(root, "--rule", "R-DONE").returncode == 0
    assert not (root / PLANTED_FILE).exists()
    assert not (root / "backend").joinpath("rekha_planted_r_done.py").exists()
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    states = list((root / ".rekha" / "logs").glob("stop-rekha-planted*"))
    assert states == []


def test_its_calls_are_logged_as_planted(tmp_path):
    root = make_repo(tmp_path)
    assert planted(root, "--rule", "R-SECRETS").returncode == 0
    sessions = {line["session"] for line in log_lines(root)}
    assert sessions and all(s.startswith("rekha-planted-") for s in sessions)


def test_a_guard_that_lets_everything_through_is_a_miss(tmp_path):
    """Through hook scripts that allow every call, every planted case is reported missed."""
    root = make_repo(tmp_path)
    hooks = root / "fake-hooks"
    hooks.mkdir()
    for name in ("pre-tool-use", "stop"):
        script = hooks / f"{name}.sh"
        script.write_text("#!/bin/sh\ncat >/dev/null\nexit 0\n")
        script.chmod(0o755)
    done = planted(root, "--via", "fake-hooks")
    assert done.returncode == 1
    for rule in ["R-SECRETS", "R-GIT", "R-TESTS", "R-DONE", "R-GUARDS"]:
        assert f"{rule} missed " in done.stdout, rule
    assert "caught all" not in done.stdout.replace("R-ROLESPLIT caught all", "")


def test_a_block_with_another_rules_message_is_a_miss(tmp_path):
    """A case counts only when the hook names the rule the case plants."""
    root = make_repo(tmp_path)
    hooks = root / "fake-hooks"
    hooks.mkdir()
    script = hooks / "pre-tool-use.sh"
    script.write_text("#!/bin/sh\ncat >/dev/null\necho 'R-GIT broken in x: no.' >&2\nexit 2\n")
    script.chmod(0o755)
    done = planted(root, "--via", "fake-hooks", "--rule", "R-SECRETS", "--rule", "R-GIT")
    assert done.returncode == 1
    assert "R-SECRETS missed " in done.stdout and "R-GIT caught all " in done.stdout


def test_through_the_rule_list(tmp_path):
    root = make_repo(tmp_path, rules=["R-SECRETS", "R-GIT"])
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "R-SECRETS caught all" in done.stdout and "R-GIT caught all" in done.stdout
    for rule in ("R-MERGE", "R-TESTS", "R-DEPS", "R-DONE", "R-ROLESPLIT"):
        assert rule not in done.stdout, rule


def test_a_migration_not_yet_on_main_is_skipped_and_said(tmp_path):
    root = init_repo(tmp_path / "repo")
    shutil.copytree(GUARD, root / "tools" / "guard", ignore=shutil.ignore_patterns("__pycache__"))
    write_config(root, config_data(rules=["R-MIGR"]), stack_data())
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "skipped R-MIGR: no file it protects is on main yet" in done.stdout


def test_r_done_needs_its_planted_table(tmp_path):
    root = make_repo(tmp_path, planted=False)
    done = planted(root, "--rule", "R-DONE")
    assert done.returncode == 2
    assert "[planted] failing_file" in done.stderr


def test_a_leftover_planted_file_is_not_overwritten(tmp_path):
    root = make_repo(tmp_path)
    (root / PLANTED_FILE).write_text("keep me\n")
    done = planted(root, "--rule", "R-DONE")
    assert done.returncode == 1 and "already exists" in done.stdout
    assert (root / PLANTED_FILE).read_text() == "keep me\n"


@pytest.mark.parametrize("args", [["--rule", "R-NOPE"], ["--rule", "R-PR"]])
def test_an_unknown_rule_cant_be_planted(tmp_path, args):
    root = make_repo(tmp_path)
    done = planted(root, *args)
    assert done.returncode == 2 and "isn't a hook rule" in done.stderr


def test_a_rule_not_in_force_says_so(tmp_path):
    root = make_repo(tmp_path, rules=["R-SECRETS"])
    done = planted(root, "--rule", "R-MERGE")
    assert done.returncode == 1 and "isn't in force here" in done.stderr


def test_a_missing_config_cant_be_planted(tmp_path):
    root = make_repo(tmp_path)
    (root / "tools/guard/config.toml").unlink()
    done = planted(root)
    assert done.returncode == 2 and "config.toml is missing" in done.stderr


def test_the_roles_case_names_its_role(tmp_path):
    root = make_repo(tmp_path)
    done = planted(root, "--rule", "R-ROLESPLIT")
    assert done.returncode == 0, done.stdout + done.stderr
    roles = (root / ".rekha/roles.toml").read_text()
    assert "rekha_planted" not in roles  # the case ran on a copy
