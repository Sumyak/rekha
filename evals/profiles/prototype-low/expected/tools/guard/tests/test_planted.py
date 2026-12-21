"""tools/guard/planted.py (plan 04 T9, section 05 "Every check must prove itself"): each hook rule in
force gets planted tool calls that the real hook must block (or ask about) with that rule's message.
Each test copies the guard into a small repo with a config, a test file, a migration on main and a
roles file. Standard library and pytest only (these tests also run inside every rendered repo)."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from guard import paths
from guard import planted as planted_module
from guard.tests.helpers import (
    HIGH_RULES,
    config_data,
    git,
    init_repo,
    log_lines,
    made_once,
    stack_data,
    write_config,
)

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
    tmp_path: Path,
    *,
    rules: list[str] = ALL,
    level: str = "high",
    planted: bool = True,
    in_git: bool = True,
) -> Path:
    key = ("planted.make_repo", rules, level, planted, in_git)
    return made_once(tmp_path / "repo", key, lambda root: _made(root, rules, level, planted, in_git))


def _made(root: Path, rules: list[str], level: str, planted: bool, in_git: bool) -> Path:
    """make_repo's repo, made for real."""
    if in_git:
        init_repo(root)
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
    for rule in (
        "R-SECRETS",
        "R-GIT",
        "R-TESTS",
        "R-GEN",
        "R-ASK",
        "R-GUARDS",
        "R-DEPS",
        "R-ROLESPLIT",
    ):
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


@pytest.mark.parametrize(
    "tool",
    ["Bash", "Monitor", "PowerShell", "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob"],
)
def test_a_guard_that_lets_one_kind_of_tool_through_is_a_miss(tmp_path, tool):
    """The hook holds every call but one tool's. Each tool the guard is asked about is planted, so it shows."""
    root = make_repo(tmp_path)
    hook = root / "tools/guard/hook.py"
    gate = "def _pre_tool_use(stdin_text: str, root: Path) -> tuple[Decision, str, str]:\n"
    text = hook.read_text()
    assert gate in text
    hook.write_text(
        text.replace(gate, f"{gate}    if '\"tool_name\": \"{tool}\"' in stdin_text:\n        return ALLOW, '', ''\n")
    )
    done = planted(root, "--rule", "R-SECRETS")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "R-SECRETS missed " in done.stdout
    assert f"{'cat' if tool == 'Bash' else tool} " in done.stdout


def test_a_block_with_another_rules_message_is_a_miss(tmp_path):
    """A case counts only when the hook names the rule the case plants."""
    root = make_repo(tmp_path)
    hooks = root / "fake-hooks"
    hooks.mkdir()
    script = hooks / "pre-tool-use.sh"
    script.write_text("#!/bin/sh\ncat >/dev/null\necho 'R-GIT broken in x: no.' >&2\nexit 2\n")
    script.chmod(0o755)
    done = planted(root, "--via", "fake-hooks", "--rule", "R-SECRETS", "--rule", "R-MERGE")
    assert done.returncode == 1
    assert "R-SECRETS missed " in done.stdout and "R-MERGE missed " in done.stdout


def test_a_block_for_another_reason_is_a_miss(tmp_path):
    """Each case names the reason it plants: R-GIT's message for something else doesn't count."""
    root = make_repo(tmp_path)
    hooks = root / "fake-hooks"
    hooks.mkdir()
    script = hooks / "pre-tool-use.sh"
    script.write_text("#!/bin/sh\ncat >/dev/null\necho 'R-GIT broken in the Bash call: no.' >&2\nexit 2\n")
    script.chmod(0o755)
    done = planted(root, "--via", "fake-hooks", "--rule", "R-GIT")
    assert done.returncode == 1 and "R-GIT missed " in done.stdout
    assert "git push --force origin HEAD (expected block)" in done.stdout
    assert "<a checkout on a task branch> commit (expected allow)" in done.stdout  # blocked, not allowed


# A hook that reads the branch from the folder the call starts in, not from `git -C` or `cd`.
BLIND = """#!/bin/sh
input=$(cat)
case $input in
  *"commit --allow-empty -m planted"*)
    if [ "$(git symbolic-ref --short HEAD)" = main ]; then
      echo "R-GIT broken in the Bash call: committing on the protected branch main." >&2
      exit 2
    fi
    exit 0 ;;
esac
printf '%s' "$input" | {python} -I -S "$PWD/tools/guard/hook.py" pre-tool-use
"""


@pytest.mark.parametrize("branch", ["main", "task-1"])
def test_a_hook_that_doesnt_follow_the_folder_is_a_miss(tmp_path, branch):
    """The commits in the scratch checkouts (one on main, one on a task branch) catch a hook that
    reads the branch from where the call starts, whichever branch this repo is on."""
    root = make_repo(tmp_path)
    if branch != "main":
        git(root, "switch", "-q", "-c", branch)
    hooks = root / "fake-hooks"
    hooks.mkdir()
    (hooks / "pre-tool-use.sh").write_text(BLIND.format(python=sys.executable))
    (hooks / "pre-tool-use.sh").chmod(0o755)
    done = planted(root, "--via", "fake-hooks", "--rule", "R-GIT")
    assert done.returncode == 1 and "R-GIT missed 2 of " in done.stdout, done.stdout
    assert "checkout on " in done.stdout
    real = planted(root, "--rule", "R-GIT")
    assert real.returncode == 0 and "R-GIT caught all " in real.stdout, real.stdout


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


def test_a_rule_in_force_with_no_case_is_a_miss(tmp_path):
    """R-SECRETS with no paths to plant: nothing proves the hook enforces it, so the run fails."""
    root = make_repo(tmp_path)
    write_config(
        root,
        config_data(rules=["R-SECRETS", "R-GIT"], deny_read={"globs": []}),
        stack_data(),
    )
    done = planted(root)
    assert done.returncode == 1
    assert "R-SECRETS is in force here but has no planted case" in done.stdout
    assert "R-GIT caught all " in done.stdout


def test_only_a_skipped_rule_asked_for_says_why(tmp_path):
    root = init_repo(tmp_path / "repo")
    shutil.copytree(GUARD, root / "tools" / "guard", ignore=shutil.ignore_patterns("__pycache__"))
    write_config(root, config_data(rules=["R-MIGR"]), stack_data())
    done = planted(root, "--rule", "R-MIGR")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "skipped R-MIGR: no file it protects is on main yet" in done.stdout
    assert "isn't in force" not in done.stderr


@pytest.mark.parametrize(
    "failing_file",
    [
        "/tmp/rekha_planted.py",
        "~/rekha_planted.py",
        "../rekha_planted.py",
        "backend/../../rekha_planted.py",
        "backend//rekha_planted.py",
        "tools/guard/rekha_planted.py",
        ".claude/rekha_planted.py",
        ".env.planted",
        "backend/config/settings/production.py",
        "frontend/src/shared/api/planted.ts",
        "pyproject.toml",
    ],
)
def test_the_planted_file_must_be_a_harmless_path(tmp_path, failing_file):
    """R-DONE writes the file itself: never outside the repo, over a guard file, a secret, a file a
    rule protects or a dependency file."""
    root = make_repo(tmp_path)
    stack = stack_data(
        stop={"command": STOP},
        planted={"failing_file": failing_file, "failing_text": "x=1\n"},
    )
    write_config(root, _config_of(root), stack)
    done = planted(root, "--rule", "R-DONE")
    assert done.returncode == 2 and "failing_file" in done.stderr, done.stdout + done.stderr
    assert not (tmp_path / "rekha_planted.py").exists()


# The Stop command: waits while the planted file exists, so the run can be stopped mid-plant.
SLOW_STOP = [
    sys.executable,
    "-c",
    "import pathlib, time; p = pathlib.Path('backend/rekha_planted_r_done.py'); "
    "[time.sleep(0.1) for _ in range(100) if p.exists()]",
]


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_a_stopped_run_leaves_nothing_behind(tmp_path, sig):
    root = make_repo(tmp_path)
    write_config(
        root,
        _config_of(root),
        stack_data(
            stop={"command": SLOW_STOP},
            planted={"failing_file": PLANTED_FILE, "failing_text": "x=1\n"},
        ),
    )
    git(root, "commit", "-q", "-am", "slow stop")
    run = subprocess.Popen(
        [sys.executable, str(root / "tools/guard/planted.py"), "--rule", "R-DONE"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 30
    while not (root / PLANTED_FILE).exists() and time.monotonic() < deadline and run.poll() is None:
        time.sleep(0.05)
    assert (root / PLANTED_FILE).exists(), "the file was never planted"
    time.sleep(0.3)  # the Stop hook is running
    run.send_signal(sig)
    run.communicate(timeout=60)
    assert run.returncode != 0
    assert not (root / PLANTED_FILE).exists()
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""


def _config_of(root: Path) -> dict:
    never = [{"rule": "R-NEVER-9", "globs": ["data/prices/**"]}]
    config = config_data(rules=[*ALL, "R-NEVER-9"], generated={"never": never})
    config["ask"] = {**config["ask"], "paths": GUARD_GLOBS}
    return config


def test_a_roles_check_that_fails_for_another_reason_is_a_miss(tmp_path):
    """roles.py refusing the planted role itself (a key it doesn't know) names the role too: that
    isn't R-ROLESPLIT catching the three legs."""
    root = make_repo(tmp_path)
    (root / "tools/guard/roles.py").write_text(
        "print('R-ROLESPLIT broken in .rekha/roles.toml: role rekha_planted has a key the file doesn\\'t know.')\n"
        "raise SystemExit(1)\n"
    )
    done = planted(root, "--rule", "R-ROLESPLIT")
    assert done.returncode == 1 and "R-ROLESPLIT missed 1 of 1" in done.stdout, done.stdout


def test_the_planted_role_is_a_copy_of_a_real_one():
    text = ROLES.replace('network = "sandbox-default"', 'network = "none"\nextra = ["kept"]')
    role = planted_module.planted_role(text)
    assert "[role.rekha_planted]" in role and '"network" = "none"' in role and '"extra" = ["kept"]' in role
    assert '"reads_untrusted" = true' in role
    assert '"holds" = ["dev_db", "prod_db"]' in role and '"can" = ["push_branch", "open_pr", "merge"]' in role
    with pytest.raises(planted_module.CantPlant, match="no \\[role"):
        planted_module.planted_role("schema_version = 1\n")


@pytest.mark.parametrize(
    "glob",
    [
        "data/[!x]*.csv",
        "data/[xyz].csv",
        "**/*.py",
        "a/?.txt",
        "[!.]*",
        "backend/[0-9]*.py",
        "x/[!a-z]",
    ],
)
def test_a_concrete_path_matches_its_glob(glob):
    path = planted_module.concrete(glob)
    assert paths.matching_rel(path, (glob,), ignore_case=False) is not None, path


def test_it_loads_its_own_guard_package(tmp_path):
    """Run as a file, it loads the guard next to it: a `guard` package earlier on the path can't stand in."""
    root = make_repo(tmp_path)
    shadow = tmp_path / "shadow" / "guard"
    shadow.mkdir(parents=True)
    (shadow / "__init__.py").write_text("raise SystemExit('the shadow guard ran')\n")
    done = subprocess.run(
        [sys.executable, str(root / "tools/guard/planted.py"), "--rule", "R-MERGE"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(shadow.parent)},
        check=False,
    )
    assert done.returncode == 0 and "R-MERGE caught all" in done.stdout, done.stdout + done.stderr


def test_an_owners_never_the_hook_doesnt_check_isnt_a_miss(tmp_path):
    """A banned-API or boundary never (R-NEVER-3 here) is checked by lint and tests, not the hook: only
    a never with a generated, immutable or ask-gate item needs a planted case."""
    root = make_repo(tmp_path)
    write_config(root, config_data(rules=["R-SECRETS", "R-NEVER-3"]), stack_data())
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "R-NEVER-3" not in done.stdout


# --- 04-final: attacks on which nevers count as hook rules -----------------------------------------


@pytest.mark.parametrize(
    "section,item",
    [
        ("generated", {"rule": "R-NEVER-4", "globs": ["data/prices/**"]}),
        ("immutable", {"rule": "R-NEVER-4", "globs": ["backend/modules/orders/migrations/**"]}),
        ("ask", {"rule": "R-NEVER-4", "paths": ["data/prices/**"], "commands": []}),
        ("ask", {"rule": "R-NEVER-4", "paths": [], "commands": ["make deploy"]}),
    ],
)
def test_each_kind_of_never_the_hook_checks_is_planted_and_caught(tmp_path, section, item):
    root = make_repo(tmp_path)
    data = config_data(rules=["R-SECRETS", "R-NEVER-4"])
    data[section] = {**data[section], "never": [item]}
    write_config(root, data, stack_data())
    done = planted(root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "R-NEVER-4 caught all " in done.stdout


@pytest.mark.parametrize(
    "section,item",
    [
        ("generated", {"rule": "R-NEVER-4", "globs": []}),
        ("immutable", {"rule": "R-NEVER-4", "globs": []}),
        ("ask", {"rule": "R-NEVER-4", "paths": [], "commands": []}),
    ],
)
def test_a_hook_never_with_nothing_to_plant_is_a_miss(tmp_path, section, item):
    """An item that names the never and protects nothing can't pass as "caught"."""
    root = make_repo(tmp_path)
    data = config_data(rules=["R-SECRETS", "R-NEVER-4"])
    data[section] = {**data[section], "never": [item]}
    write_config(root, data, stack_data())
    done = planted(root)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "R-NEVER-4 is in force here but has no planted case" in done.stdout


def test_a_hook_never_the_guard_lets_through_is_a_miss(tmp_path):
    """The never's item is in the config, and the hook answers allow: the run fails and says which."""
    root = make_repo(tmp_path)
    data = config_data(rules=["R-SECRETS", "R-NEVER-4"])
    data["ask"] = {**data["ask"], "never": [{"rule": "R-NEVER-4", "paths": ["data/prices/**"], "commands": []}]}
    write_config(root, data, stack_data())
    gate = root / "tools/guard/rules/ask_gate.py"
    gate.write_text(gate.read_text().replace("    for item in cfg.ask:", "    for item in ():"))
    done = planted(root)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "R-NEVER-4 missed" in done.stdout
