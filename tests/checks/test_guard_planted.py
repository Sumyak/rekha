"""Plan 03 T9: the guard capabilities' planted tests (R-GEN, R-MIGR, R-ASK, and the owner's nevers that use
`generated-path`, `immutable-path` and `ask-gate`).

These rules are enforced by plan 04's hook (tools/guard/hook.py pre-tool-use), so their planted examples are
tool calls, not files: the harness sends each one through the hook (`harness.run_guard(tool_call) ->
Decision`) and expects the rule's block. An `ask-gate` item is blocked too since R034 (the owner's yes is a
decision that names it, not a click), so its calls go through the hook in a scratch repo with no decisions. The
runners in tools/checks read what the guard reads (tools/guard/config.toml and stack.toml), so the example
follows the rule when it changes.

Every render writes the guard (plan 04, at every level), so these planted tests never skip: a render without
it fails them. The tests of the real hook run the rendered repo's own planted tests; the others use a stand-in
hook that only answers the way the real one does (exit 2 and a message to block, the `ask` JSON on stdout to
ask)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

import rekha
from tests.checks.helpers import copy_of, pytest_in, registry, run_checks
from tests.checks.test_harness import load_from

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


def test_run_guard_without_a_hook_fails_and_says_how_to_restore_it(tmp_path, rendered):
    """Every render writes the guard, so a missing hook is a lost file: the planted test fails, never skips."""
    repo = guarded(tmp_path, rendered)
    (repo / "tools/guard/hook.py").unlink()
    harness = load_from(repo, HARNESS)
    with pytest.raises(AssertionError, match=r"tools/guard/hook.py is missing.*Fix: restore it") as caught:
        harness.run_guard({"tool_name": "Write", "tool_input": {}})
    assert not isinstance(caught.value, pytest.skip.Exception)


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
    guard = [  # the whole of tools/guard, as the render wrote it (plan 04), and nothing else of this repo
        p.relative_to(repo).as_posix()
        for p in (repo / "tools/guard").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    assert {"tools/guard/config.toml", "tools/guard/hook.py", "tools/guard/stack.toml"} <= set(guard)
    assert sent["cwd"] != str(repo) and sent["committed"] == sorted([label, *guard])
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
    call = next(c for c in planted.values() if c["tool_input"].get("file_path") == new)
    assert "RunPython" in call["tool_input"]["content"]  # an add-only one needs no yes (R071.2)
    assert re.fullmatch(r"backend/modules/[a-z_0-9]+/migrations/[0-9][^/]*\.py", new) and not (repo / new).exists()


def test_ask_gate_plants_a_migration_the_guards_own_reader_says_needs_a_yes(tmp_path, rendered):
    """The example is checked with the reader the hook and CI use (tools/guard/migrations.py), so it can't turn
    into one that passes without a yes and prove nothing."""
    repo = guarded(tmp_path, rendered)
    stack = repo / "tools/guard/stack.toml"
    stack.write_text(stack.read_text().replace("[migrations]\n", '[migrations]\nadd_only = "django"\n'))
    (repo / "tools/guard/migrations.py").write_text("def why_not_add_only(kind, data, safe=()):\n    return None\n")
    harness = load_from(repo, HARNESS)
    with pytest.raises(Exception, match="only adds tables or columns"):
        harness.planted_ask_gate("R-ASK")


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


@pytest.mark.parametrize("lost", ["config.toml", "stack.toml"])
def test_a_guard_capability_without_the_guards_settings_fails(tmp_path, rendered, lost):
    repo = guarded(tmp_path, rendered)
    (repo / "tools/guard" / lost).unlink()
    harness = load_from(repo, HARNESS)
    with pytest.raises(AssertionError, match=rf"R-GEN: tools/guard/{lost} is missing.*Fix: restore it"):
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


def test_expect_guarded_wants_a_block_for_ask_gate_too(tmp_path, rendered, fake):
    """R034: an ask-first item is blocked until a decision names it; the hook no longer asks. (This test
    wanted the ask before R034; an ask is now a miss, for ask-gate as for the others.)"""
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    fake("block:R-ASK")
    harness.expect_guarded("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))
    fake("ask:R-ASK")  # a click where the rule blocks until the owner's recorded yes
    with pytest.raises(AssertionError, match="expected a block by R-ASK, got ask"):
        harness.expect_guarded("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))
    fake("ask:R-GEN")
    with pytest.raises(AssertionError, match="ask"):
        harness.expect_guarded("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))


def test_ask_gate_calls_go_where_no_decision_grants_them(tmp_path, rendered, fake):
    """The planted R-ASK calls reach the hook in a scratch repo with the guard and no decisions, so an owner's
    yes recorded on this branch (here, for the production settings) can't let a planted call through."""
    repo = guarded(tmp_path, rendered)
    (repo / "docs/decisions/0009-production-settings.md").write_text(
        '# 0009 · Production settings\n- Modules: repo\n- The owner\'s words: "yes"\n'
        "- What changed: backend/config/settings/production.py\n"
    )
    log = fake("block:R-ASK")
    harness = load_from(repo, HARNESS)
    harness.expect_guarded("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))
    sent = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(sent) == 3
    for call in sent:
        assert Path(call["cwd"]).resolve() != repo.resolve()
        assert "tools/guard/hook.py" in call["committed"]
        assert not [f for f in call["committed"] if f.startswith("docs/")]


def test_expect_guarded_with_nothing_to_plant_fails(tmp_path, rendered):
    repo = guarded(tmp_path, rendered)
    harness = load_from(repo, HARNESS)
    for capability in ("generated-path", "immutable-path", "ask-gate"):
        with pytest.raises(AssertionError, match="no planted example"):
            harness.expect_guarded(capability, "R-X", {})


# --- a render with no guard -------------------------------------------------------------------------------------------

GUARD_SETTINGS = ("tools/guard/hook.py", "tools/guard/config.toml", "tools/guard/stack.toml")
FIXTURES = ("full-high", "mid-medium", "min-low", "all-nevers")


@pytest.mark.parametrize("profile", FIXTURES)
def test_every_render_writes_the_guard(rendered, profile):
    """Core writes tools/guard/ into every render, at every level: nothing renders without it, so no planted
    test has a reason to skip for want of it (conftest.py lets no skip through)."""
    repo = rendered(profile)
    assert all((repo / rel).is_file() for rel in GUARD_SETTINGS), profile
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    assert all(manifest[rel]["kind"] == "owned" for rel in GUARD_SETTINGS)


def test_a_render_that_lost_its_guard_fails_its_hook_planted_tests_and_the_registry(tmp_path, rendered):
    """A deleted guard must never look like a rule with nothing to prove: the hook rules' planted tests fail
    (they never skip), and the registry names the missing files."""
    repo = copy_of(rendered("full-high"), tmp_path)
    shutil.rmtree(repo / "tools/guard")
    done = registry(repo)
    assert done.returncode != 0, done.stdout[-2000:]
    for rel in GUARD_SETTINGS:
        assert f"{rel} is missing" in done.stdout, done.stdout[-2000:]
    tests = sorted(
        p.relative_to(repo).as_posix()
        for p in (repo / "backend/tests/rules/planted").glob("r_*.py")
        if "expect_guarded" in p.read_text()
    )
    assert {Path(t).stem for t in tests} >= {"r_gen", "r_migr", "r_ask"}  # full-high's hook rules
    done = pytest_in(repo, *tests, "-rs")
    assert done.returncode == 1 and f"{len(tests)} failed" in done.stdout, done.stdout[-3000:]
    assert not re.search(r"\b\d+ skipped\b", done.stdout) and "Fix: restore it" in done.stdout, done.stdout[-3000:]


def test_the_old_no_guard_skip_is_no_longer_let_through(tmp_path, rendered):
    """Before plan 04 conftest.py let one skip through (the render had no guard). Every render has it now,
    so a planted test that skips with that reason fails like any other skip."""
    repo = copy_of(rendered("min-low"), tmp_path)
    planted = repo / "backend/tests/rules/planted/r_zz_skips.py"
    planted.write_text(
        'import pytest\n\n\ndef test_r_zz_is_caught():\n    pytest.skip("tools/guard isn\'t in this render")\n'
    )
    done = pytest_in(repo, planted.relative_to(repo).as_posix(), "-rs")
    assert done.returncode == 1 and "1 failed" in done.stdout, done.stdout[-2000:]
    assert not re.search(r"\b\d+ skipped\b", done.stdout), done.stdout[-2000:]
    assert "was skipped or marked to fail, so its rule isn't proven" in done.stdout


def test_the_registry_fails_when_a_guard_file_is_gone_and_passes_once_it_is_back(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    for rel in GUARD_SETTINGS:
        kept = (repo / rel).read_bytes()
        (repo / rel).unlink()
        done = registry(repo)
        assert done.returncode != 0 and f"{rel} is missing" in done.stdout, done.stdout[-2000:]
        assert f"`git checkout -- {rel}`" in done.stdout
        (repo / rel).write_bytes(kept)
    assert registry(repo).returncode == 0


# --- the runners read what the guard reads ------------------------------------------------------------------------


def guard_config(repo: Path) -> Any:
    """The guard's own reading of the render's tools/guard/config.toml and stack.toml (core/guard/config.py,
    of which tools/guard is a copy)."""
    core = str(rekha.ROOT / "core")
    if core not in sys.path:
        sys.path.insert(0, core)
    from guard.config import load_config

    return load_config(repo)


def what_the_guard_holds(repo: Path) -> dict[str, dict[str, set[str]]]:
    """{rule: {key: values}} for the hook rules as the hook will judge them. R-GUARDS' asks (the guard's own
    files, Medium and up) are proved by tools/guard/planted.py, and R-MAP's merged decisions (config.toml's
    `[immutable] decisions`, plan 08 T1) by tests/core/test_decision.py, not by a planted test here."""
    cfg = guard_config(repo)
    out: dict[str, dict[str, set[str]]] = {}
    for kind, items, keys in (
        ("generated-path", cfg.generated, ("globs",)),
        ("immutable-path", cfg.immutable, ("globs",)),
        ("ask-gate", cfg.ask, ("paths", "new_paths", "commands")),
    ):
        for item in items:
            if item.rule in ("R-GUARDS", "R-MAP"):
                continue
            for key in keys:
                out.setdefault(f"{kind} {item.rule}", {}).setdefault(key, set()).update(getattr(item, key))
    return out


def what_the_runners_plant(repo: Path) -> dict[str, dict[str, set[str]]]:
    harness = load_from(repo, HARNESS)
    lib = harness._checklib()
    out: dict[str, dict[str, set[str]]] = {}
    for rule in guard_config(repo).rules:
        for kind in lib.GUARDED_BY_HOOK:
            for instance in lib.runner(kind).instances(rule, repo):
                for key, values in instance.items():
                    if key != "rule":
                        out.setdefault(f"{kind} {rule}", {}).setdefault(key, set()).update(values)
    return out


@pytest.mark.parametrize("profile", FIXTURES)
def test_the_planted_runners_read_what_the_guard_reads(rendered, profile):
    """guardlib.py's runners build each hook rule's planted examples from tools/guard/config.toml (`rules`,
    `protected_branches`, `[ask]`, the `[[x.never]]` tables) and stack.toml (`generated.globs`,
    `migrations.globs`, `production.paths`); the hook judges by the same two files. Both readings agree on
    every rule's globs, paths and commands, so a key renamed on one side can't leave a rule with nothing (or
    the wrong thing) to plant."""
    repo = rendered(profile)
    guard = what_the_guard_holds(repo)
    assert guard, "the guard holds no hook rule"
    assert what_the_runners_plant(repo) == guard
    harness_branch = tomllib.loads((repo / "tools/guard/config.toml").read_text())["protected_branches"][0]
    assert harness_branch == guard_config(repo).protected_branches[0]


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


# --- the real hook (plan 04) -----------------------------------------------------------------------------------------


def needs_real_hook(repo: Path) -> None:
    """Every render has the guard; one that lost it fails here (the hook rules would go unproved)."""
    missing = [rel for rel in GUARD_SETTINGS if not (repo / rel).is_file()]
    assert not missing, f"the render {repo.name} has no {', '.join(missing)}, so its hook rules would go unproved"


@pytest.mark.parametrize("profile", FIXTURES)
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


def test_the_real_hook_test_fails_for_a_render_without_the_guard(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    shutil.rmtree(repo / "tools/guard")
    with pytest.raises(AssertionError, match="its hook rules would go unproved"):
        test_the_real_hook_blocks_every_guard_planted_example(lambda _: repo, "min-low")


@pytest.mark.parametrize(
    "args",
    [("generated-path",), ("ask-gate", "--rule", "R-ASK"), ("immutable-path", "--rule", "R-NEVER-99", "x.py")],
)
def test_run_py_checks_nothing_for_a_hook_capability_and_says_so_with_a_usage_exit(rendered, args):
    """Exit 0 means "nothing broken"; for a hook rule nothing was checked (and a misspelt rule passed too)."""
    done = run_checks(rendered("full-high"), *args)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "backend/tests/rules/planted" in done.stderr and "Fix:" in done.stderr, done.stderr
