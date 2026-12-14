"""Plan 03 T9: the guard capabilities' planted tests (R-GEN, R-MIGR, R-ASK, and the owner's nevers that use
`generated-path`, `immutable-path` and `ask-gate`).

These rules are enforced by plan 04's hook (tools/guard/hook.py pre-tool-use), so their planted examples are
tool calls, not files: the harness sends each one through the hook (`harness.run_guard(tool_call) ->
Decision`) and expects the rule's block (or, for `ask-gate`, its ask). The runners in tools/checks read
what the guard reads (tools/guard/config.toml and stack.toml), so the example follows the rule when it changes.

The tests that need the real hook skip until plan 04 is merged. The others use a stand-in hook that only
answers the way the real one does (exit 2 and a message to block, the `ask` JSON on stdout to ask)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import rekha
from tests.checks.helpers import copy_of, edit_json, pytest_in, registry, run_checks
from tests.checks.test_harness import load_from

NO_HOOK = "plan 04's guard hook isn't on this branch"
HARNESS = "backend/tests/rules/harness.py"

STACK = """schema_version = 1

[generated]
globs = ["frontend/src/shared/api/**", "frontend/src/app/routeTree.gen.ts"]
fix = "change what it is made from, then run make api"

[migrations]
globs = ["backend/modules/*/migrations/[0-9]*.py"]
fix = "add a new migration instead"

[production]
paths = ["backend/config/settings/production.py"]
"""


def config(rules: list[str], *, ask: str = "", generated: str = "", immutable: str = "") -> str:
    listed = ", ".join(f'"{r}"' for r in rules)
    return (
        f'schema_version = 1\nlevel = "high"\nrules = [{listed}]\nprotected_branches = ["main"]\n\n'
        f"[generated]\n{generated}\n[immutable]\n{immutable}\n[ask]\n"
        f'new_migrations = true\nproduction_settings = true\ncommands = ["make add-dep"]\n{ask}\n'
    )


# What the stand-in hook does, chosen by FAKE_GUARD ("allow", "block:R-X", "ask:R-X", "crash"); it logs
# the tool calls it was sent to FAKE_GUARD_LOG.
FAKE_HOOK = """import json, os, subprocess, sys

data = json.load(sys.stdin)
here = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=data["cwd"], text=True, capture_output=True)
with open(os.environ["FAKE_GUARD_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"event": sys.argv[1], "committed": here.stdout.split(), **data}) + "\\n")
mode = os.environ.get("FAKE_GUARD", "allow")
if mode == "crash":
    sys.exit(1)
if mode.startswith("block:"):
    print(f"{mode[6:]} broken in somewhere: it is blocked.\\nFix: do not. Why: docs/rules.md#x", file=sys.stderr)
    sys.exit(2)
if mode.startswith("ask:"):
    reason = f"{mode[4:]}: this is on the ask-first list, so it waits for your yes."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                             "permissionDecisionReason": reason}}))
sys.exit(0)
"""


def guarded(tmp_path: Path, rendered, profile: str = "full-high", rules=None, **parts: str) -> Path:
    """A copy of a rendered repo with the guard's settings and a stand-in hook, as plan 04 will write them."""
    repo = copy_of(rendered(profile), tmp_path)
    (repo / "tools/guard").mkdir(parents=True, exist_ok=True)
    (repo / "tools/guard/stack.toml").write_text(STACK)
    (repo / "tools/guard/config.toml").write_text(config(rules or ["R-GEN", "R-MIGR", "R-ASK"], **parts))
    (repo / "tools/guard/hook.py").write_text(FAKE_HOOK)
    return repo


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=True,
    )


@pytest.fixture
def fake(monkeypatch, tmp_path):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_GUARD_LOG", str(log))

    def mode(value: str) -> Path:
        monkeypatch.setenv("FAKE_GUARD", value)
        return log

    return mode


def calls(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()]


# --- harness.run_guard ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "action", "rule"),
    [("allow", "allow", None), ("block:R-GEN", "block", "R-GEN"), ("ask:R-ASK", "ask", "R-ASK")],
)
def test_run_guard_reads_the_hooks_answer(tmp_path, rendered, fake, mode, action, rule):
    repo = guarded(tmp_path, rendered)
    log = fake(mode)
    harness = load_from(repo, HARNESS)
    call = {"tool_name": "Write", "tool_input": {"file_path": str(repo / "x.txt"), "content": "x"}}
    decision = harness.run_guard(call)
    assert (decision.action, decision.rule) == (action, rule)
    assert (decision.message != "") == (action != "allow")
    [sent] = calls(log)
    assert sent["event"] == "pre-tool-use" and sent["tool_name"] == "Write"
    assert sent["tool_input"] == call["tool_input"] and sent["cwd"] == str(repo)
    assert sent["session_id"].startswith("rekha-planted")  # `make health` leaves these sessions out


def test_run_guard_fails_loudly_when_the_hook_crashes(tmp_path, rendered, fake):
    repo = guarded(tmp_path, rendered)
    fake("crash")
    harness = load_from(repo, HARNESS)
    with pytest.raises(AssertionError, match="exit 1"):
        harness.run_guard({"tool_name": "Write", "tool_input": {"file_path": "x", "content": "x"}})


def test_run_guard_without_a_hook_skips_instead_of_failing(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    (repo / "tools/guard/hook.py").unlink()
    harness = load_from(repo, HARNESS)
    with pytest.raises(pytest.skip.Exception, match="guard"):
        harness.run_guard({"tool_name": "Write", "tool_input": {}})


# --- the runners' examples -------------------------------------------------------------------------------------


def test_generated_path_plants_a_write_to_each_generated_glob(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    planted = harness.planted_generated_path("R-GEN")
    assert len(planted) == 2, planted
    paths = {call["tool_input"]["file_path"] for call in planted.values()}  # relative: the harness makes them absolute
    assert "frontend/src/app/routeTree.gen.ts" in paths
    [api] = [p for p in paths if p.startswith("frontend/src/shared/api/")]
    assert re.fullmatch(r"frontend/src/shared/api/_planted_r_gen_1/planted\.txt", api), api
    assert all(call["tool_name"] in ("Write", "Edit") for call in planted.values())
    assert not (repo / "frontend/src/shared/api/_planted_r_gen_1").exists()  # nothing is written


def test_a_never_plants_its_own_globs_and_a_rule_not_in_force_has_nothing_to_plant(tmp_path, rendered):
    repo = guarded(
        tmp_path,
        rendered,
        rules=["R-GEN", "R-NEVER-1"],
        generated='\n[[generated.never]]\nrule = "R-NEVER-1"\nglobs = ["data/prices/**"]\n',
    )
    harness = load_from(repo, HARNESS)
    [(label, call)] = harness.planted_generated_path("R-NEVER-1").items()
    assert call["tool_input"]["file_path"] == label and label.startswith("data/prices/")
    with pytest.raises(AssertionError, match="R-NEVER-2"):
        harness.planted_generated_path("R-NEVER-2")


def test_immutable_path_plants_an_edit_to_a_path_the_glob_matches_whatever_git_holds(tmp_path, rendered):
    repo = guarded(tmp_path, rendered, rules=["R-MIGR"])
    harness = load_from(repo, HARNESS)
    [(label, call)] = harness.planted_immutable_path("R-MIGR").items()  # this is not even a git repo
    assert re.fullmatch(r"backend/modules/\w+/migrations/0\w*\.py", label) and call["tool_name"] == "Edit"
    assert call["tool_input"]["file_path"] == label and not (repo / label).exists()


def test_immutable_path_is_sent_in_a_scratch_repo_where_the_file_is_committed(tmp_path, rendered, fake):
    """The guard refuses a change only to a file already merged, and a fresh repo has none: the planted test
    commits the example to a scratch repo with a copy of the guard, and leaves this repo as it was."""
    repo = guarded(tmp_path, rendered, rules=["R-MIGR"])
    log = fake("block:R-MIGR")
    harness = load_from(repo, HARNESS)
    planted = harness.planted_immutable_path("R-MIGR")
    harness.expect_guarded("immutable-path", "R-MIGR", planted)
    [sent] = calls(log)
    [label] = planted
    assert sent["cwd"] != str(repo) and sent["committed"] == [
        label,
        "tools/guard/config.toml",
        "tools/guard/hook.py",
        "tools/guard/stack.toml",
    ]
    assert sent["tool_input"]["file_path"] == f"{sent['cwd']}/{label}"
    assert not Path(sent["cwd"]).exists()  # removed afterwards
    assert not (repo / ".git").exists()  # and this repo was not made one


@pytest.mark.parametrize("hook_env", [("GIT_DIR",), ("GIT_DIR", "GIT_INDEX_FILE")])
def test_the_scratch_repo_never_touches_the_repo_a_git_hook_runs_in(tmp_path, rendered, fake, monkeypatch, hook_env):
    """In a linked worktree git exports GIT_DIR to its hooks (and GIT_INDEX_FILE to pre-commit), and pre-push
    runs `make verify-fast`, which runs the planted tests when shared backend code changed. Left in, those
    variables would make the scratch repo's `git add -A` and `git commit` work on this repo's branch instead."""
    repo = guarded(tmp_path, rendered, rules=["R-MIGR"])
    outer = tmp_path / "outer"
    outer.mkdir()
    git(outer, "init", "-q", "-b", "task")
    (outer / "keep.txt").write_text("the team's work\n")
    git(outer, "add", "keep.txt")
    git(outer, "commit", "-qm", "the team's work")
    head = git(outer, "rev-parse", "HEAD").stdout
    values = {"GIT_DIR": str(outer / ".git"), "GIT_INDEX_FILE": str(outer / ".git" / "index")}
    for name in hook_env:
        monkeypatch.setenv(name, values[name])
    log = fake("block:R-MIGR")
    harness = load_from(repo, HARNESS)
    planted = harness.planted_immutable_path("R-MIGR")
    try:
        harness.expect_guarded("immutable-path", "R-MIGR", planted)
    finally:
        for name in hook_env:
            monkeypatch.delenv(name)
        assert git(outer, "rev-parse", "HEAD").stdout == head, git(outer, "log", "--stat", "-2").stdout
        assert git(outer, "status", "--porcelain").stdout == ""
        assert git(outer, "ls-files").stdout.split() == ["keep.txt"]
    [sent] = calls(log)
    [label] = planted
    assert label in sent["committed"] and "keep.txt" not in sent["committed"]  # the hook judged the scratch repo


def test_the_scratch_repo_ignores_the_persons_own_git_settings(tmp_path, rendered, fake, monkeypatch):
    """A global setting that signs every commit (or runs the person's own hooks) must not break the
    planted test or ask for a passphrase."""
    repo = guarded(tmp_path, rendered, rules=["R-MIGR"])
    home = tmp_path / "home"
    (home / "hooks").mkdir(parents=True)
    (home / "hooks/pre-commit").write_text("#!/bin/sh\nexit 1\n")
    (home / "hooks/pre-commit").chmod(0o755)
    (home / ".gitconfig").write_text(
        f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n[core]\n\thooksPath = {home / 'hooks'}\n"
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    fake("block:R-MIGR")
    harness = load_from(repo, HARNESS)
    harness.expect_guarded("immutable-path", "R-MIGR", harness.planted_immutable_path("R-MIGR"))


def test_ask_gate_plants_every_ask_the_rule_has(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    planted = harness.planted_ask_gate("R-ASK")
    by_tool = sorted(c["tool_name"] for c in planted.values())
    assert by_tool == ["Bash", "Write", "Write"], planted
    bash = next(c for c in planted.values() if c["tool_name"] == "Bash")
    assert bash["tool_input"]["command"].startswith("make add-dep")
    files = {c["tool_input"]["file_path"] for c in planted.values() if "file_path" in c["tool_input"]}
    assert "backend/config/settings/production.py" in files
    [new] = [f for f in files if "migrations" in f]
    assert re.fullmatch(r"backend/modules/[a-z_0-9]+/migrations/[0-9][^/]*\.py", new) and not (repo / new).exists()


def test_ask_gate_never_plants_its_paths_and_commands_and_leaves_out_what_is_off(tmp_path, rendered):
    repo = guarded(
        tmp_path,
        rendered,
        rules=["R-NEVER-2"],
        ask='\n[[ask.never]]\nrule = "R-NEVER-2"\npaths = ["config/prices.toml"]\ncommands = ["make reprice"]\n',
    )
    harness = load_from(repo, HARNESS)
    planted = harness.planted_ask_gate("R-NEVER-2")
    assert sorted(c["tool_name"] for c in planted.values()) == ["Bash", "Write"]
    assert any(c["tool_input"].get("command", "").startswith("make reprice") for c in planted.values())


def test_a_guard_capability_without_the_guards_settings_skips(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    (repo / "tools/guard/config.toml").unlink()
    harness = load_from(repo, HARNESS)
    with pytest.raises(pytest.skip.Exception, match="guard"):
        harness.planted_generated_path("R-GEN")


# --- expect_guarded -----------------------------------------------------------------------------------------------


def test_expect_guarded_passes_when_every_example_is_blocked(tmp_path, rendered, fake):
    repo = guarded(tmp_path, rendered)
    fake("block:R-GEN")
    harness = load_from(repo, HARNESS)
    harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))


def test_expect_guarded_reports_every_example_the_guard_let_through(tmp_path, rendered, fake):
    repo = guarded(tmp_path, rendered)
    fake("allow")
    harness = load_from(repo, HARNESS)
    with pytest.raises(AssertionError) as caught:
        harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))
    text = str(caught.value)
    assert "routeTree.gen.ts" in text and "frontend/src/shared/api/" in text and "R-GEN" in text


def test_expect_guarded_wants_this_rules_block_not_another(tmp_path, rendered, fake):
    repo = guarded(tmp_path, rendered)
    fake("block:R-TESTS")
    harness = load_from(repo, HARNESS)
    with pytest.raises(AssertionError, match="R-TESTS"):
        harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))


def test_expect_guarded_wants_an_ask_for_ask_gate_and_a_block_for_the_others(tmp_path, rendered, fake):
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    fake("ask:R-ASK")
    harness.expect_guarded("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))
    with pytest.raises(AssertionError, match="ask"):
        harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))
    fake("block:R-ASK")  # a block where the owner should be asked is not what the rule says
    with pytest.raises(AssertionError, match="block"):
        harness.expect_guarded("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))


def test_expect_guarded_with_nothing_to_plant_fails(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    for capability in ("generated-path", "immutable-path", "ask-gate"):
        with pytest.raises(AssertionError, match="no planted example"):
            harness.expect_guarded(capability, "R-X", {})


# --- a render with no guard -------------------------------------------------------------------------------------------


def test_a_planted_hook_test_skips_when_the_render_has_no_guard_and_any_other_skip_fails(tmp_path, rendered):
    """Before plan 04 (and in a repo that never had the guard) the hook rules can't be planted: those tests skip,
    which conftest.py lets through. The registry test fails when the render wrote the guard and it has gone."""
    repo = copy_of(rendered("full-high"), tmp_path)
    shutil.rmtree(repo / "tools/guard", ignore_errors=True)  # a render from before plan 04 (none after it)
    edit_json(
        repo / ".rekha/manifest.json",
        lambda m: [m["files"].pop(k) for k in list(m["files"]) if k.startswith("tools/guard/")],
    )
    assert registry(repo).returncode == 0
    tests = sorted(
        p.relative_to(repo).as_posix()
        for p in (repo / "backend/tests/rules/planted").glob("r_*.py")
        if "expect_guarded" in p.read_text()
    )
    assert {Path(t).stem for t in tests} >= {"r_gen", "r_migr"}  # full-high: R-GEN, R-MIGR (and R-ASK) are active
    done = pytest_in(repo, *tests, "-rs")
    assert done.returncode == 0 and "failed" not in done.stdout and f"{len(tests)} skipped" in done.stdout, done.stdout
    assert "tools/guard isn't in this render" in done.stdout


def test_the_registry_fails_when_the_manifest_says_the_guard_was_written_and_it_is_gone(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    edit_json(
        repo / ".rekha/manifest.json",
        lambda m: m["files"].update({"tools/guard/hook.py": {"kind": "owned", "sha256": "0" * 64}}),
    )
    done = registry(repo)
    assert done.returncode != 0 and "tools/guard/hook.py is missing" in done.stdout, done.stdout[-2000:]
    for name in ("hook.py", "config.toml", "stack.toml"):
        (repo / "tools/guard").mkdir(exist_ok=True)
        (repo / "tools/guard" / name).write_text("x = 1\n")
    assert registry(repo).returncode == 0


# --- the registry knows the guard shape --------------------------------------------------------------------------


GEN_TEST = (
    "from tests.rules import harness\n"
    "def test_r_gen_is_caught():\n"
    '    harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))\n'
)


def test_the_render_writes_guard_planted_tests_in_the_guard_shape(rendered):
    repo = rendered("full-high")
    for rule, capability in (("R-GEN", "generated-path"), ("R-MIGR", "immutable-path"), ("R-ASK", "ask-gate")):
        slug = rule.lower().replace("-", "_")
        text = (repo / f"backend/tests/rules/planted/{slug}.py").read_text()
        want = (
            "from tests.rules import harness\n"
            f"def test_{slug}_is_caught():\n"
            f'    harness.expect_guarded("{capability}", "{rule}", '
            f'harness.planted_{capability.replace("-", "_")}("{rule}"))\n'
        )
        assert text.rstrip() == want.rstrip(), (rule, text)
        entry = re.search(rf"### {rule}: .*?\n((?:- .*\n)+)", (repo / "docs/rules.md").read_text())
        assert entry and f"backend/tests/rules/planted/{slug}.py" in entry.group(1), rule


def test_registry_accepts_the_guard_shape_and_refuses_the_wrong_helper(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    assert registry(repo).returncode == 0
    gen = repo / "backend/tests/rules/planted/r_gen.py"
    for wrong in (
        GEN_TEST.replace("expect_guarded", "expect_broken"),  # a file check for a hook rule
        GEN_TEST.replace("planted_generated_path", "planted_banned_api"),
    ):
        gen.write_text(wrong)
        done = registry(repo)
        assert done.returncode != 0, wrong


# --- the real hook (after plan 04) --------------------------------------------------------------------------------


def real_hook(repo: Path) -> bool:
    return (repo / "tools/guard/hook.py").is_file() and (repo / "tools/guard/config.toml").is_file()


def core_writes_the_guard() -> bool:
    """Whether plan 04 is on this branch: core then writes tools/guard/ into every render, at every level."""
    return (rekha.ROOT / "core/guard/hook.py").is_file()


def needs_real_hook(repo: Path) -> None:
    """Skip while plan 04 isn't on this branch; once it is, a render without the guard fails here."""
    if real_hook(repo):
        return
    assert not core_writes_the_guard(), (
        f"core writes the guard (core/guard/hook.py), but the render {repo.name} has no tools/guard/hook.py and "
        "config.toml, so its hook rules would go unproved"
    )
    pytest.skip(NO_HOOK)


@pytest.mark.parametrize("profile", ["full-high", "mid-medium", "min-low", "all-nevers"])
def test_the_real_hook_blocks_every_guard_planted_example(rendered, profile):
    repo = rendered(profile)
    needs_real_hook(repo)
    tests = sorted(
        p.relative_to(repo).as_posix()
        for p in (repo / "backend/tests/rules/planted").glob("r_*.py")
        if "expect_guarded" in p.read_text()
    )
    assert tests, "the render wrote no guard planted test"
    done = pytest_in(repo, *tests, "-rs")
    assert done.returncode == 0 and "failed" not in done.stdout, done.stdout[-3000:]
    # nothing skips: R-MIGR and immutable-path commit their example in a scratch repo, whatever main holds
    assert f"{len(tests)} passed" in done.stdout and "skipped" not in done.stdout, done.stdout[-3000:]


def fake_core_with_the_guard(tmp_path: Path) -> Path:
    """A Rekha root whose core writes the guard, as it will once plan 04 is merged."""
    root = tmp_path / "rekha-with-guard"
    (root / "core/guard").mkdir(parents=True)
    (root / "core/guard/hook.py").write_text("")
    return root


def test_once_core_writes_the_guard_a_render_without_it_fails_instead_of_skipping(tmp_path, rendered, monkeypatch):
    """The real-hook tests skip only while plan 04 isn't on the branch, so a render that should have the guard
    and doesn't (a level, a `when`, a lost file) fails then, instead of skipping without a word."""
    rendered("min-low")  # rendered with the real core first
    monkeypatch.setattr(rekha, "ROOT", fake_core_with_the_guard(tmp_path))
    try:
        test_the_real_hook_blocks_every_guard_planted_example(rendered, "min-low")
    except pytest.skip.Exception as e:
        pytest.fail(f"it skipped though core writes the guard: {e}")
    except AssertionError as e:
        assert "core writes the guard" in str(e)
    else:
        pytest.fail("it passed though the render has no guard")


@pytest.mark.parametrize(
    "args",
    [("generated-path",), ("ask-gate", "--rule", "R-ASK"), ("immutable-path", "--rule", "R-NEVER-99", "x.py")],
)
def test_run_py_checks_nothing_for_a_hook_capability_and_says_so_with_a_usage_exit(rendered, args):
    """Exit 0 means "nothing broken"; for a hook rule nothing was checked (and a misspelt rule passed too)."""
    done = run_checks(rendered("full-high"), *args)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "backend/tests/rules/planted" in done.stderr and "Fix:" in done.stderr, done.stderr
