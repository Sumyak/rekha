"""File and command rules (plan 04 T4): R-SECRETS deny-read, R-GEN, R-MIGR, R-TESTS, R-ASK, R-DEPS."""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from guard import hook, paths
from guard.config import load_config
from guard.tests.helpers import (
    DEFAULT_CONFIG,
    HIGH_RULES,
    config_data,
    git,
    init_repo,
    made_once,
    payload,
    write_config,
)

TABLES = Path(__file__).parent / "tables"
PATH_CASES = tomllib.loads((TABLES / "paths.toml").read_text())["case"]
DEP_CASES = tomllib.loads((TABLES / "deps.toml").read_text())["case"]
TEST_CASES = tomllib.loads((TABLES / "tests.toml").read_text())["case"]
LEVELS = ("low", "medium", "high")
LOW_RULES = [r for r in HIGH_RULES if r != "R-ASK"]

TEST_FILE = """import pytest


def test_total():
    assert total() == 3


@pytest.mark.skip(reason='needs the queue')
def test_queue():
    assert 1
"""
TS_TEST = """describe('orders', () => {
  it('adds up', () => {
    expect(1).toBe(1)
  })
  test('renders', () => {})
})
"""
COMMITTED = {
    "README.md": "readme\n",
    ".gitignore": ".env\n",
    ".env.example": "TOKEN=\n",
    "docs/environment.md": "# Environment\n",
    "backend/config/env.py": "SETTINGS = {}\n",
    "backend/config/settings/production.py": "DEBUG = False\n",
    "backend/modules/orders/migrations/0001_initial.py": "a = 1\n",
    "backend/modules/orders/tests/test_orders.py": TEST_FILE,
    "backend/modules/orders/test_service.py": "class TestService:\n    pass\n",
    "backend/modules/orders/service.py": "def total():\n    return 3\n",
    "frontend/src/shared/api/client.ts": "export const a = 1\n",
    "frontend/src/orders/page.ts": "export const a = 1\n",
    "frontend/src/orders/orders.test.ts": TS_TEST,
    "frontend/src/orders/orders.test.tsx": TS_TEST,
    "frontend/package.json": "{}\n",
    "pyproject.toml": "[project]\nname = 'shop'\n",
    "uv.lock": "version = 1\n",
}


def level_config(level: str, **changes: Any) -> dict[str, Any]:
    dep = dict(DEFAULT_CONFIG["dep"])
    if level == "low":
        dep["gate"] = "warn"
        ask = {"new_migrations": False, "production_settings": False, "commands": [], "never": []}
        return config_data(level="low", rules=LOW_RULES, ask=ask, dep=dep, **changes)
    if level == "medium":
        dep["gate"] = "block"
        ask = {"new_migrations": True, "production_settings": False, "commands": [], "never": []}
        return config_data(level="medium", ask=ask, dep=dep, **changes)
    return config_data(**changes)


def build_repo(root: Path, config: dict[str, Any]) -> Path:
    """The sample repo: everything in COMMITTED on main (and origin/main), then branch task-1 with an
    uncommitted migration, a .env and a link to it."""
    return write_config(made_once(root, ("path_rules.build_repo",), _sample), config)


def _sample(root: Path) -> Path:
    """build_repo's repo but its guard settings, made for real."""
    init_repo(root, commit=False)
    for rel, text in COMMITTED.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    (root / "backend/modules/orders/migrations/0002_draft.py").write_text("b = 2\n")
    (root / ".env").write_text("TOKEN=made-up\n")
    (root / "link-to-env").symlink_to(".env")
    return root


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder of the test's own, so nothing reads the real one."""
    folder = tmp_path / "home"
    (folder / ".ssh").mkdir(parents=True)
    (folder / ".aws").mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder


@pytest.fixture(scope="module")
def repo_at(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], Path]:
    made: dict[str, Path] = {}

    def make(level: str) -> Path:
        if level not in made:
            made[level] = build_repo(tmp_path_factory.mktemp(level) / "repo", level_config(level))
        return made[level]

    return make


def call(root: Path, tool: str, capsys: pytest.CaptureFixture[str], cwd: Path | None = None, /, **tool_input: Any):
    code = hook.main("pre-tool-use", payload(tool, cwd=cwd or root, **tool_input), root)
    out = capsys.readouterr()
    return code, out.out, out.err


def answer(code: int, out: str) -> str:
    if code == 2:
        return "block"
    if out:
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "ask"
        return "ask"
    return "allow"


def _id(case: dict[str, Any]) -> str:
    what = case.get("command") or f"{case.get('tool')} {json.dumps(case.get('input'))}"
    return f"{case.get('level', 'high')}:{case['expect']}:{str(what).replace(chr(10), ' ')[:70]}"


@pytest.mark.parametrize("case", PATH_CASES, ids=[_id(c) for c in PATH_CASES])
def test_paths_table(case, repo_at, capsys):
    root = repo_at(case.get("level", "high"))
    tool = case.get("tool", "Bash")
    tool_input = case.get("input", {"command": case.get("command")})
    code, out, err = call(root, tool, capsys, **tool_input)
    assert answer(code, out) == case["expect"], err or out
    if case["expect"] == "block":
        assert err.startswith(f"{case['rule']} broken in "), err
        assert "Fix:" in err
    if case["expect"] == "ask":
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        assert reason.startswith(f"{case['rule']}:"), reason


@pytest.mark.parametrize(
    "target",
    ["./.env", "../repo/.env", ".ENV", "link-to-env", ".env.example", "~/.ssh/id_ed25519", "~/.aws/credentials"],
)
def test_env_file_spellings(target, repo_at, capsys):
    root = repo_at("low")
    for tool, tool_input in (
        ("Read", {"file_path": target}),
        ("Grep", {"pattern": "TOKEN", "path": target}),
        ("Bash", {"command": f"cat {target}"}),
    ):
        code, _, err = call(root, tool, capsys, **tool_input)
        assert code == 2, f"{tool} {target}"
        assert err.startswith("R-SECRETS broken in "), err
        assert "TOKEN=made-up" not in err  # the guard names the file, never its text


def test_a_symlink_named_like_anything_to_a_secrets_file_is_refused(repo_at, home, capsys):
    root = repo_at("low")
    (home / ".ssh" / "id_ed25519").write_text("made-up\n")
    link = home / "notes.txt"
    link.symlink_to(home / ".ssh" / "id_ed25519")
    assert call(root, "Read", capsys, file_path=str(link))[0] == 2


def test_ordinary_files_named_like_env_are_fine(repo_at, capsys):
    root = repo_at("high")
    for target in ("docs/environment.md", "backend/config/env.py"):
        assert call(root, "Read", capsys, file_path=target)[0] == 0
        assert call(root, "Bash", capsys, command=f"cat {target}")[0] == 0
        assert call(root, "Edit", capsys, file_path=target, old_string="a", new_string="b")[0] == 0


def test_generated_client_edit_is_blocked_with_the_fix(repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(
        root, "Edit", capsys, file_path=str(root / "frontend/src/shared/api/client.ts"), old_string="a", new_string="b"
    )
    assert code == 2
    assert err.startswith("R-GEN broken in frontend/src/shared/api/client.ts: ")
    assert "Fix: change the backend schema and run make api." in err


def test_committed_migration_is_blocked_and_a_new_one_waits_for_a_yes_at_medium(repo_at, capsys):
    root = repo_at("medium")
    committed = "backend/modules/orders/migrations/0001_initial.py"
    code, _, err = call(root, "Edit", capsys, file_path=committed, old_string="a", new_string="b")
    assert code == 2 and err.startswith(f"R-MIGR broken in {committed}: ")
    assert "make new-migration" in err
    code, out, err = call(root, "Write", capsys, file_path="backend/modules/orders/migrations/0003_new.py", content="x")
    assert answer(code, out) == "block" and err.startswith("R-ASK broken in ")  # R034: no recorded yes
    code, out, _ = call(
        root,
        "Edit",
        capsys,
        file_path="backend/modules/orders/migrations/0002_draft.py",
        old_string="b",
        new_string="c",
    )
    assert answer(code, out) == "allow"  # not on origin/main yet, and not new


def test_immutable_files_are_read_from_origin_main_then_local_main(tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("low"))
    draft = "backend/modules/orders/migrations/0002_draft.py"
    git(root, "add", draft)
    git(root, "commit", "-q", "-m", "draft")
    assert call(root, "Edit", capsys, file_path=draft, old_string="b", new_string="c")[0] == 0  # only on task-1
    git(root, "update-ref", "-d", "refs/remotes/origin/main")
    git(root, "branch", "-f", "main", "task-1")
    assert call(root, "Edit", capsys, file_path=draft, old_string="b", new_string="c")[0] == 2  # local main has it


def test_rules_follow_the_worktree_a_file_is_in(tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("low"))
    wt = tmp_path / "wt"
    git(root, "worktree", "add", "-q", "-b", "task-2", str(wt), "main")
    for rel, rule in (
        ("frontend/src/shared/api/client.ts", "R-GEN"),
        ("backend/modules/orders/migrations/0001_initial.py", "R-MIGR"),
    ):
        code, _, err = call(root, "Edit", capsys, wt, file_path=str(wt / rel), old_string="a", new_string="b")
        assert code == 2 and err.startswith(f"{rule} broken in {rel}: "), err
    assert call(root, "Bash", capsys, wt, command="rm backend/modules/orders/tests/test_orders.py")[0] == 2


@pytest.mark.parametrize("case", TEST_CASES, ids=[f"{c['expect']}:{c['file']}:{c['new'][:40]}" for c in TEST_CASES])
def test_new_skip_marker_is_blocked_and_an_existing_one_untouched_is_fine(case, repo_at, capsys):
    root = repo_at("low")
    if case.get("write"):
        code, _, err = call(root, "Write", capsys, file_path=case["file"], content=case["new"])
    else:
        code, _, err = call(
            root, "Edit", capsys, file_path=case["file"], old_string=case["old"], new_string=case["new"]
        )
    assert answer(code, "") == case["expect"], err
    if case["expect"] == "block":
        assert err.startswith(f"R-TESTS broken in {case['file']}: "), err


@pytest.mark.parametrize(
    "command",
    [
        "rm backend/modules/orders/tests/test_orders.py",
        "rm -f ./backend/modules/orders/test_service.py",
        "git rm -q backend/modules/orders/tests/test_orders.py",
        "rm -rf backend/modules/orders/tests",
        "rm -r frontend/src/orders",
        "mv frontend/src/orders/orders.test.ts /tmp/",
        "unlink frontend/src/orders/orders.test.tsx",
        "cd backend/modules/orders && rm tests/*.py",
    ],
)
def test_deleting_a_test_file_is_blocked(command, repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-TESTS broken in "), err
    assert (root / "backend/modules/orders/tests/test_orders.py").exists()  # nothing was run


def test_deleting_other_files_is_fine(repo_at, capsys):
    root = repo_at("low")
    assert call(root, "Bash", capsys, command="rm -f backend/modules/orders/service.pyc /tmp/scratch.txt")[0] == 0


def test_ask_items_by_level(repo_at, capsys):
    """R034: an ask-first item with no recorded yes is blocked with the fix (ask in chat, record the
    decision); make add-dep asks for the decision itself, so the hook lets it run at every level."""
    asks: dict[str, set[str]] = {}
    calls = {
        "new migration": ("Write", {"file_path": "backend/modules/orders/migrations/0003_new.py", "content": "x"}),
        "production settings": (
            "Edit",
            {"file_path": "backend/config/settings/production.py", "old_string": "a", "new_string": "b"},
        ),
        "make add-dep": ("Bash", {"command": "make add-dep NAME=httpx"}),
    }
    for level in LEVELS:
        root = repo_at(level)
        asks[level] = set()
        for name, (tool, tool_input) in calls.items():
            code, out, err = call(root, tool, capsys, **tool_input)
            assert answer(code, out) != "ask", (level, name, out)
            if answer(code, out) == "block":
                assert err.startswith("R-ASK broken in ") and "ask the owner in chat" in err, err
                asks[level].add(name)
    assert asks == {
        "low": set(),
        "medium": {"new migration"},
        "high": {"new migration", "production settings"},
    }


GUARD_FILES = [
    "tools/guard/**",
    ".claude/**",
    ".rekha/**",
    ".githooks/**",
    ".github/**",
    "Makefile",
    "GNUmakefile",
    "makefile",
    ".pre-commit-config.yaml",
]


CORE_GUARD_FILES = ["tools/guard/**", ".claude/settings*.json", ".claude/hooks/**", ".rekha/**"]


def test_guard_files_ask_at_every_level(tmp_path, capsys):
    """A change to the guard's own files and the agent's permission settings waits for the owner's click,
    so an agent can't switch a rule off in tools/guard/config.toml before CI sees it (R034). Low lists
    those; Medium and up the whole of section 05's guard files (R-GUARDS)."""
    edits = {
        "config": ("Edit", {"file_path": "tools/guard/config.toml", "old_string": "a", "new_string": "b"}),
        "settings": ("Write", {"file_path": ".claude/settings.json", "content": "{}"}),
        "roles": ("Edit", {"file_path": ".rekha/roles.toml", "old_string": "a", "new_string": "b"}),
        "git hook": ("Write", {"file_path": ".githooks/pre-push", "content": "exit 0"}),
        "sed": ("Bash", {"command": "sed -i '' 's/R-GIT//' tools/guard/config.toml"}),
        "shim": ("Bash", {"command": "rm .claude/hooks/pre-tool-use.sh"}),
        "git --output": ("Bash", {"command": "git log -1 --format=x --output=tools/guard/config.toml"}),
        "local settings": ("Bash", {"command": "git show HEAD:x --output .claude/settings.local.json"}),
    }
    for level in LEVELS:
        config = level_config(level)
        config["ask"] = {**config["ask"], "paths": CORE_GUARD_FILES if level == "low" else GUARD_FILES}
        if level != "low":
            config["rules"] = [*config["rules"], "R-GUARDS"]
        root = build_repo(tmp_path / level, config)
        for name, (tool, tool_input) in edits.items():
            code, out, err = call(root, tool, capsys, **tool_input)
            if level == "low" and name == "git hook":
                assert answer(code, out) == "allow", (level, name, err)
                continue
            assert answer(code, out) == "ask", (level, name, err)
            reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
            why = "tools/guard/README.md" if level == "low" else "docs/rules.md#r-guards"
            assert reason.startswith("R-GUARDS: ") and f"Why: {why}" in reason, reason
        other = {"file_path": "backend/modules/orders/api.py", "old_string": "a", "new_string": "b"}
        code, out, _ = call(root, "Edit", capsys, **other)
        assert answer(code, out) == "allow", level  # the rest of the repo doesn't ask


def test_guard_file_asks_are_kept_even_without_r_guards_in_force(tmp_path):
    """A path listed under [ask] asks whatever the rule list says: dropping a rule never lifts it."""
    config = level_config("high")
    config["ask"] = {**config["ask"], "paths": GUARD_FILES}
    config["rules"] = [r for r in HIGH_RULES if r not in ("R-ASK", "R-GUARDS")]
    root = build_repo(tmp_path / "repo", config)
    items = {item.rule: item for item in load_config(root).ask}
    assert items["R-GUARDS"].paths == tuple(GUARD_FILES)


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("case", DEP_CASES, ids=[f"{c['expect']}:{c['command'][:60]}" for c in DEP_CASES])
def test_dep_table(case, level, repo_at, capsys):
    root = repo_at(level)
    code, _, err = call(root, "Bash", capsys, command=case["command"])
    if case["expect"] == "block":
        assert code == 2, f"allowed at {level}: {case['command']!r}"
        assert err.startswith("R-DEPS broken in "), err
        assert "make add-dep" in err
    else:
        assert code == 0, err


def test_never_params_reach_the_guard(tmp_path, capsys):
    nevers = {
        "generated": {"never": [{"rule": "R-NEVER-1", "globs": ["docs/api/**"]}]},
        "immutable": {"never": [{"rule": "R-NEVER-2", "globs": ["docs/decisions/*.md"]}]},
        "ask": {
            "new_migrations": True,
            "production_settings": True,
            "commands": [],
            "never": [{"rule": "R-NEVER-3", "paths": ["docs/legal/**"], "commands": ["make send-mail"]}],
        },
    }
    root = tmp_path / "repo"
    (root / "docs/decisions").mkdir(parents=True)
    (root / "docs/decisions/0001-start.md").write_text("start\n")
    build_repo(root, config_data(**nevers))
    code, _, err = call(root, "Write", capsys, file_path="docs/api/schema.json", content="{}")
    assert code == 2 and err.startswith("R-NEVER-1 broken in docs/api/schema.json: ")
    code, _, err = call(root, "Edit", capsys, file_path="docs/decisions/0001-start.md", old_string="s", new_string="t")
    assert code == 2 and err.startswith("R-NEVER-2 broken in docs/decisions/0001-start.md: ")
    code, out, _ = call(root, "Write", capsys, file_path="docs/decisions/0002-next.md", content="x")
    assert answer(code, out) == "allow"  # not on origin/main yet
    code, out, err = call(root, "Edit", capsys, file_path="docs/legal/terms.md", old_string="a", new_string="b")
    assert answer(code, out) == "block" and err.startswith("R-NEVER-3 broken in docs/legal/terms.md: ")
    code, out, err = call(root, "Bash", capsys, command="make send-mail TO=team")
    assert answer(code, out) == "block" and err.startswith("R-NEVER-3 broken in the Bash call: ")


DECISION_GLOBS = ["docs/decisions/[0-9]*.md"]
DECISION_FIX = "restore it (`git checkout origin/main -- <path>`) and write a new decision with `SUPERSEDES=<id>`"


def test_merged_decisions_are_r_maps_committed_only_rule(tmp_path):
    """R041 (plan 08 T1): config.toml's `[immutable] decisions` is a plain key, not an owner's never; the guard
    makes it R-MAP's committed-only path rule when R-MAP is in force, after R-MIGR and before the nevers."""
    nevers = {"never": [{"rule": "R-NEVER-2", "globs": ["contracts/**"]}]}
    on = build_repo(
        tmp_path / "on",
        config_data(rules=[*HIGH_RULES, "R-MAP"], immutable={"decisions": DECISION_GLOBS, **nevers}),
    )
    rules = [(r.rule, r.globs, r.fix, r.committed_only) for r in load_config(on).immutable]
    assert [r[0] for r in rules] == ["R-MIGR", "R-MAP", "R-NEVER-2"]
    assert rules[1] == ("R-MAP", tuple(DECISION_GLOBS), DECISION_FIX, True)
    off = build_repo(tmp_path / "off", config_data(immutable={"decisions": DECISION_GLOBS, **nevers}))
    assert [r.rule for r in load_config(off).immutable] == ["R-MIGR", "R-NEVER-2"]
    bare = build_repo(tmp_path / "bare", config_data(rules=[*HIGH_RULES, "R-MAP"]))
    assert [r.rule for r in load_config(bare).immutable] == ["R-MIGR"]  # no `decisions` key: nothing to keep


def test_a_merged_decision_is_blocked_and_a_new_one_is_not(tmp_path, capsys):
    root = tmp_path / "repo"
    (root / "docs/decisions").mkdir(parents=True)
    (root / "docs/decisions/0001-start.md").write_text("# 0001 · Start\n")
    (root / "docs/decisions/README.md").write_text("# Decisions\n")
    build_repo(root, config_data(rules=[*HIGH_RULES, "R-MAP"], immutable={"decisions": DECISION_GLOBS, "never": []}))
    rel = "docs/decisions/0001-start.md"
    for tool, tool_input in (
        ("Edit", {"file_path": rel, "old_string": "Start", "new_string": "Begin"}),
        ("Bash", {"command": f"git mv {rel} docs/decisions/0001-begin.md"}),
        ("Bash", {"command": f"git checkout HEAD~0 -- {rel}"}),
    ):
        code, _, err = call(root, tool, capsys, **tool_input)
        assert code == 2 and err.startswith(f"R-MAP broken in {rel}: "), (tool_input, err)
        assert f"Fix: {DECISION_FIX}. Why: docs/rules.md#r-map" in err
    for rel in ("docs/decisions/0002-next.md", "docs/decisions/README.md"):  # new, or not a decision
        code, out, _ = call(root, "Write", capsys, file_path=rel, content="x")
        assert answer(code, out) == "allow", rel


# --- paths.py ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel", "globs", "expected"),
    [
        ("a/b/.env", [".env*"], True),
        ("a/b/.env.local", [".env*"], True),
        ("a/b/environment.md", [".env*"], False),
        ("a/.venv/bin/python", [".env*"], False),
        ("frontend/src/shared/api", ["frontend/src/shared/api/**"], True),
        ("frontend/src/shared/api/x/y.ts", ["frontend/src/shared/api/**"], True),
        ("frontend/src/shared/apix.ts", ["frontend/src/shared/api/**"], False),
        ("backend/modules/orders/migrations/0001_initial.py", ["backend/modules/*/migrations/[0-9]*.py"], True),
        ("backend/modules/orders/migrations/__init__.py", ["backend/modules/*/migrations/[0-9]*.py"], False),
        ("backend/modules/orders/tests/deep/test_x.py", ["backend/**/tests/**/*.py"], True),
        ("backend/test_top.py", ["backend/**/test_*.py"], True),
        ("frontend/src/a.test.ts", ["frontend/src/**/*.test.ts"], True),
    ],
)
def test_matches(rel, globs, expected, tmp_path):
    assert paths.matches(tmp_path / rel, globs, tmp_path, ignore_case=False) is expected


def test_matches_home_globs_and_case(tmp_path, home):
    assert paths.matches(home / ".ssh" / "id_ed25519", ["~/.ssh/**"], tmp_path, ignore_case=False)
    assert paths.matches(home / ".ssh", ["~/.ssh/**"], tmp_path, ignore_case=False)
    assert not paths.matches(home / "ssh-notes.txt", ["~/.ssh/**"], tmp_path, ignore_case=False)
    assert paths.matches(tmp_path / ".ENV", [".env*"], tmp_path, ignore_case=True)
    assert not paths.matches(tmp_path / ".ENV", [".env*"], tmp_path, ignore_case=False)


def test_resolve_expands_home_and_follows_links(tmp_path, home):
    (tmp_path / "real.txt").write_text("x")
    (tmp_path / "link.txt").symlink_to(tmp_path / "real.txt")
    assert paths.resolve("~/x", tmp_path) == Path(os.path.realpath(home)) / "x"
    assert paths.resolve("link.txt", tmp_path) == Path(os.path.realpath(tmp_path / "real.txt"))
    assert paths.resolve("a/../b", tmp_path) == Path(os.path.realpath(tmp_path)) / "b"


# --- 04-review: tests deleted or skipped by a command ----------------------------------------------

ORDERS_TEST = "backend/modules/orders/tests/test_orders.py"
TS_ORDERS_TEST = "frontend/src/orders/orders.test.ts"


@pytest.mark.parametrize(
    "command",
    [
        "find backend -name 'test_*.py' -delete",
        "find . -name '*.test.ts' -exec rm {} +",
        "find backend/modules/orders/tests -type f -delete",
        "git ls-files 'backend/**/test_*.py' | xargs rm",
        "find backend -name 'test_*' | xargs rm -f",
        "grep -rl total backend/modules/orders/tests | xargs rm",
        f"python3 -c \"import os; os.remove('{ORDERS_TEST}')\"",
        f"python3 -c \"import pathlib; pathlib.Path('{ORDERS_TEST}').unlink()\"",
        f"node -e \"require('fs').rmSync('{TS_ORDERS_TEST}')\"",
        'for f in backend/modules/orders/tests/test_*.py; do rm "$f"; done',
        f"T={ORDERS_TEST}; rm $T",
    ],
)
def test_deleting_a_test_file_some_other_way_is_blocked(command, repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-TESTS broken in "), err
    assert "Fix:" in err


@pytest.mark.parametrize(
    "command",
    [
        f": > {ORDERS_TEST}",
        f"> {ORDERS_TEST}",
        f"truncate -s 0 {ORDERS_TEST}",
        f"cp /dev/null {ORDERS_TEST}",
        f"echo 'def test_nothing(): pass' > {ORDERS_TEST}",
        f"cat > {ORDERS_TEST} <<EOF\ndef test_nothing(): pass\nEOF",
        f"cp backend/modules/orders/service.py {ORDERS_TEST}",
        f"printf '' | tee {ORDERS_TEST}",
    ],
)
def test_overwriting_a_test_file_from_a_command_is_blocked(command, repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith(f"R-TESTS broken in {ORDERS_TEST}: "), err
    assert "Edit tool" in err


@pytest.mark.parametrize(
    "command",
    [
        f"sed -i '' '1a\\\npytestmark = pytest.mark.skip\n' {ORDERS_TEST}",
        f"sed -i '' 's/^def test_total/@pytest.mark.skip\\ndef test_total/' {ORDERS_TEST}",
        f'echo "pytestmark = pytest.mark.skip" >> {ORDERS_TEST}',
        f"cat >> {ORDERS_TEST} <<EOF\npytestmark = pytest.mark.skip\nEOF",
        f"perl -pi -e 's/it\\(/it.skip(/' {TS_ORDERS_TEST}",
        f"printf 'pytestmark = pytest.mark.xfail' | tee -a {ORDERS_TEST}",
        "cat > backend/modules/orders/tests/test_new.py <<EOF\n@pytest.mark.skip\ndef test_x(): pass\nEOF",
        (
            f"python3 -c \"p='{ORDERS_TEST}'; s=open(p).read(); "
            "open(p,'w').write(s.replace('def test_total', '@pytest.mark.skip\\ndef test_total'))\""
        ),
    ],
)
def test_a_command_that_writes_a_skip_marker_into_a_test_is_blocked(command, repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-TESTS broken in "), err
    assert "marker" in err


@pytest.mark.parametrize(
    "command",
    [
        f"sed -i '' 's/== 3/== 4/' {ORDERS_TEST}",
        f"echo 'def test_more(): assert 1' >> {ORDERS_TEST}",
        "cat > backend/modules/orders/tests/test_new.py <<EOF\ndef test_x():\n    assert 1\nEOF",
        f"grep -n 'pytest.mark.skip' {ORDERS_TEST}",
        f"cat {ORDERS_TEST} > /tmp/copy.py",
        "uv run pytest backend/modules/orders/tests -k 'not queue' -q",
        "find . -name '*.pyc' | xargs rm -f",
        "find /tmp/scratch -name 'test_*.py' -delete",
        f"python3 -c \"print(open('{ORDERS_TEST}').read())\"",
        f"chmod 644 {ORDERS_TEST}",
    ],
)
def test_ordinary_commands_on_test_files_are_fine(command, repo_at, capsys):
    root = repo_at("low")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 0, err


def test_a_guessed_file_says_the_command_may_change_it(repo_at, capsys):
    root = repo_at("low")
    command = "cat > frontend/src/shared/api/client.ts <<EOF\nexport const a = 2\nEOF"
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-GEN broken in frontend/src/shared/api/client.ts: "), err
    assert "may change" in err and "can't read" in err  # the guard read the name out of text it can't parse
    code, _, err = call(root, "Bash", capsys, command="echo x > frontend/src/shared/api/client.ts")
    assert code == 2 and "may change" not in err  # a plain redirect is certain


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Write", {"file_path": ".rekha/logs/stop-s1.json", "content": '{"blocks": 3}'}),
        ("Bash", {"command": "echo '{\"blocks\": 3}' > .rekha/logs/stop-s1.json"}),
        ("Bash", {"command": "rm -rf .rekha/logs"}),
        ("Bash", {"command": "for f in .rekha/logs/stop-*.json; do echo '{}' > $f; done"}),
        ("Bash", {"command": "python3 -c \"open('.rekha/logs/stop-s1.json', 'w').write('{}')\""}),
    ],
)
def test_the_guards_own_log_and_stop_counter_are_written_only_by_the_guard(tool, tool_input, repo_at, capsys):
    root = repo_at("low")
    (root / ".rekha" / "logs").mkdir(parents=True, exist_ok=True)
    (root / ".rekha" / "logs" / "stop-s1.json").write_text("{}\n")
    code, _, err = call(root, tool, capsys, **tool_input)
    assert code == 2 and err.startswith("R-DONE broken in .rekha/logs"), err
    assert call(root, "Bash", capsys, command="tail -5 .rekha/logs/hooks.jsonl")[0] == 0  # reading is fine


# --- 04-final: attacks on the restore check and the folder walk ----------------------------------

RESTORE_ALL = "git checkout HEAD -- ."
RESTORE_WILD = "git restore --source=HEAD 'back*0001_initial.py'"


def test_a_whole_repo_restore_is_checked_past_the_walk_limit(tmp_path, capsys, monkeypatch):
    """git lists the files a restore rewrites, so a big repo doesn't run out the folder walk."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    monkeypatch.setattr(paths, "MAX_WALK", 3)
    code, _, err = call(root, "Bash", capsys, command=RESTORE_ALL)
    assert code == 2 and err.startswith("R-MIGR broken in backend/modules/orders/migrations/0001_initial.py"), err


@pytest.mark.parametrize("command", [RESTORE_WILD, RESTORE_ALL, "git restore --source=HEAD :/", "git rm 'back*.py'"])
def test_a_restore_git_cannot_list_is_read_as_the_whole_repo(command, tmp_path, capsys, monkeypatch):
    root = build_repo(tmp_path / "repo", level_config("high"))
    real = paths.run_git

    def no_listing(top, *args):
        if "ls-files" in args:
            raise paths.GitUnavailable("git isn't on PATH")
        return real(top, *args)

    monkeypatch.setattr(paths, "run_git", no_listing)
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-MIGR broken in "), err


def test_a_restore_brings_in_files_that_are_only_in_the_other_tree(tmp_path, capsys):
    """`git checkout other -- <paths>` also writes files that are in `other` and not here."""
    root = build_repo(tmp_path / "repo", level_config("medium"))
    git(root, "stash", "-q", "--include-untracked")
    git(root, "switch", "-q", "-c", "other")
    (root / "frontend/src/shared/api/extra.ts").write_text("export const b = 2\n")
    (root / "backend/modules/orders/migrations/0003_more.py").write_text("c = 3\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "other")
    git(root, "switch", "-q", "task-1")
    git(root, "stash", "pop", "-q")
    code, _, err = call(root, "Bash", capsys, command="git checkout other -- 'front*extra.ts'")
    assert code == 2 and err.startswith("R-GEN broken in frontend/src/shared/api/extra.ts"), err
    code, out, err = call(
        root, "Bash", capsys, command="git checkout other -- backend/modules/orders/migrations/0003_more.py"
    )
    assert answer(code, out) == "block", err  # R034: a new migration waits for a recorded yes
    for command in (
        "git checkout other -- 'back*0003_more.py'",
        "git restore --source other 'back*0003_more.py'",
        "git restore -sother 'backend/modules/orders/migrations/0003*'",
        "git restore --sour=other 'back*0003_more.py'",
        "git restore --so other 'back*0003_more.py'",
        "git restore -qsother 'back*0003_more.py'",
        "git restore -Wsother 'back*0003_more.py'",
        "git restore -q -s other 'back*0003_more.py'",
    ):
        code, out, err = call(root, "Bash", capsys, command=command)
        assert answer(code, out) == "block", (command, err)
        assert "a new file at backend/modules/orders/migrations/0003_more.py" in err


@pytest.mark.parametrize(
    "link,command,rule",
    [
        ("backend/modules/orders/tests", "rm -rf t/", "R-TESTS"),
        ("backend/modules/orders/tests", "find t/ -type f -delete", "R-TESTS"),
        ("backend/modules/orders/tests", "find -L t -name '*.py' -delete", "R-TESTS"),
        ("backend/modules/orders/tests", "find t -follow -type f -exec rm {} +", "R-TESTS"),
        ("backend/modules/orders/migrations", "rsync -a --delete docs/ t", "R-MIGR"),
        ("backend/modules/orders/migrations", "rm -rf t/", "R-MIGR"),
        ("backend/modules/orders/migrations", "find t/ -type f -exec sed -i s/a/b/ {} +", "R-MIGR"),
        ("backend/modules/orders", "find t/ -name '0001*' -delete", "R-MIGR"),
    ],
)
def test_a_link_to_a_folder_does_not_hide_the_files_in_it(link, command, rule, tmp_path, capsys):
    """Made in an earlier call (`ln -s backend/modules/orders/tests t`), then `rm -rf t/`."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "t").symlink_to(link)
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith(f"{rule} broken in backend/modules/orders/"), err


@pytest.mark.parametrize("command", ["rm t", "rm -rf t", "unlink t", "mv t t2", "find t -delete"])
def test_removing_only_the_link_is_fine(command, tmp_path, capsys):
    """Without a trailing slash (or find -L) the command takes the link, not the files behind it."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "t").symlink_to("backend/modules/orders/tests")
    code, out, err = call(root, "Bash", capsys, command=command)
    assert answer(code, out) == "allow", err or out


@pytest.mark.parametrize(
    "command,rule",
    [
        ("rm -rf ln/migrations", "R-MIGR"),
        ("find ln/tests -delete", "R-TESTS"),
        ("rm -rf ln/tests/", "R-TESTS"),
        ("find ln/migrations -type f -exec sed -i s/a/b/ {} +", "R-MIGR"),
    ],
)
def test_a_link_higher_up_the_path_does_not_hide_the_files(command, rule, tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "ln").symlink_to("backend/modules/orders")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith(f"{rule} broken in backend/modules/orders/"), err


def test_a_link_to_a_folder_reaches_the_ask_first_files_too(tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "c").symlink_to("backend/config/settings")
    code, out, err = call(root, "Bash", capsys, command="find c/ -type f -exec sed -i s/False/True/ {} +")
    assert answer(code, out) == "block", out
    assert "backend/config/settings/production.py" in err


def test_deleting_installed_packages_is_fine_whatever_they_hold(tmp_path, capsys):
    """node_modules and .venv hold other people's Makefiles and tests; no rule protects those."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    data = level_config("high")
    data["ask"] = {**data["ask"], "paths": ["Makefile", "tools/guard/**"]}
    write_config(root, data)
    for rel in (
        "frontend/node_modules/pkg/Makefile",
        ".venv/lib/pkg/Makefile",
        "frontend/node_modules/pkg/package.json",
    ):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x\n")
    (root / "Makefile").write_text("verify:\n\t@true\n")
    for command in ("rm -rf frontend/node_modules", "rm -rf .venv", "rm -rf frontend/node_modules/pkg"):
        code, out, err = call(root, "Bash", capsys, command=command)
        assert answer(code, out) == "allow", (command, err, out)
    code, out, err = call(root, "Bash", capsys, command="rm -f Makefile")
    assert answer(code, out) == "ask", err


@pytest.mark.parametrize(
    "command,expect",
    [
        ("cp -r scratch/. backend/modules/orders/migrations", "block"),
        ("cp -R scratch/ backend/modules/orders/migrations/", "block"),
        ("cp -a scratch/. backend/modules/orders/migrations/", "block"),
        ("rsync -a scratch/ backend/modules/orders/migrations/", "block"),
        ("rsync -r -t scratch/ backend/modules/orders/migrations/", "block"),
        ("rsync -rtgo scratch/ backend/modules/orders/migrations/", "block"),
        ("git mv -f scratch/0001_initial.py backend/modules/orders/migrations/", "block"),
        ("git mv scratch backend/modules/orders/migrations2", "allow"),
        ("cp -r migrations backend/modules/orders", "block"),
        ("cp -r scratch/. backend/modules/orders", "allow"),
        ("cp -r scratch docs", "allow"),
    ],
)
def test_copying_a_folder_over_protected_files_is_seen(command, expect, tmp_path, capsys):
    """Staged in an earlier call (`scratch/0001_initial.py`), then copied over the committed one."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    for folder in ("scratch", "migrations"):
        (root / folder).mkdir()
        (root / folder / "0001_initial.py").write_text("a = 2\n")
    code, out, err = call(root, "Bash", capsys, command=command)
    assert answer(code, out) == expect, err or out
    if expect == "block":
        assert err.startswith("R-MIGR broken in backend/modules/orders/migrations/0001_initial.py"), err


def test_copying_a_folder_over_the_ask_first_files_waits_for_a_yes(tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "scratch").mkdir()
    (root / "scratch/production.py").write_text("DEBUG = True\n")
    code, out, err = call(root, "Bash", capsys, command="cp -r scratch/. backend/config/settings")
    assert answer(code, out) == "block" and err.startswith("R-ASK broken in backend/config/settings/"), out


@pytest.mark.parametrize(
    "command,expect",
    [
        ("mv scratch backend/modules/orders/migrations", "allow"),  # lands in migrations/scratch/
        ("mv migrations backend/modules/orders", "block"),
        ("cp -r frontend/node_modules/evil/. backend/modules/orders/migrations", "block"),
        ("cp -r scratch/. t", "block"),  # t is a link to the migrations folder
        ("cp -r deps/. .", "deps"),
    ],
)
def test_moved_and_hidden_folders_are_seen_too(command, expect, tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("high"))
    for folder in ("scratch", "migrations", "frontend/node_modules/evil"):
        (root / folder).mkdir(parents=True)
        (root / folder / "0001_initial.py").write_text("a = 2\n")
    (root / "deps").mkdir()
    (root / "deps/uv.lock").write_text("version = 2\n")
    (root / "t").symlink_to("backend/modules/orders/migrations")
    code, out, err = call(root, "Bash", capsys, command=command)
    if expect == "deps":
        assert code == 2 and err.startswith("R-DEPS broken in uv.lock"), err
    else:
        assert answer(code, out) == expect, err or out


def test_a_repo_under_a_folder_named_like_a_cache_is_still_walked(tmp_path, capsys):
    root = build_repo(tmp_path / ".venv" / "node_modules" / "repo", level_config("high"))
    code, _, err = call(root, "Bash", capsys, command="rm -rf backend/modules/orders/tests")
    assert code == 2 and err.startswith("R-TESTS broken in "), err


def test_a_folder_too_big_to_name_file_by_file_is_a_guess_at_its_destination(tmp_path, capsys, monkeypatch):
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "big").mkdir()
    for i in range(8):
        (root / "big" / f"a{i}.txt").write_text("x\n")
    (root / "big" / "z0001_initial.py").write_text("a = 2\n")
    monkeypatch.setattr(paths, "MAX_WALK", 3)
    code, _, err = call(root, "Bash", capsys, command="cp -r big/. backend/modules/orders/migrations")
    assert code == 2 and err.startswith("R-MIGR broken in backend/modules/orders/migrations/0001_initial.py"), err
    assert "may" in err
    for command in ("cp -r big docs2", "mv big big2", "cp -r big/. docs"):
        code, out, err = call(root, "Bash", capsys, command=command)
        assert answer(code, out) == "allow", (command, err)


def test_other_peoples_makefiles_and_manifests_deeper_down_are_not_ours(tmp_path, capsys):
    """Inside a folder that is copied, moved or deleted, a bare name (`Makefile`, `package.json`) counts
    at the repo top only; a path the config spells out (frontend/package.json) counts anywhere."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    data = level_config("high")
    data["ask"] = {**data["ask"], "paths": ["Makefile", "tools/guard/**"]}
    write_config(root, data)
    for rel in ("vendor/lib/Makefile", "vendor/lib/package.json", "build/Makefile", "Makefile", "top/Makefile"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x\n")
    for command in ("rm -rf vendor/lib", "rm -rf build", "mv vendor/lib vendor/lib2", "cp -r vendor/lib vendor/lib3"):
        code, out, err = call(root, "Bash", capsys, command=command)
        assert answer(code, out) == "allow", (command, err, out)
    for command in ("rm vendor/lib/Makefile", "cp -r top/. .", "find . -name Makefile -delete"):
        code, out, err = call(root, "Bash", capsys, command=command)
        assert answer(code, out) == "ask", (command, err)
    code, _, err = call(root, "Bash", capsys, command="rm -rf frontend")
    assert code == 2, err  # the generated client is in there; frontend/package.json too


def test_a_big_copy_into_a_link_is_still_a_guess_at_the_real_folder(tmp_path, capsys, monkeypatch):
    root = build_repo(tmp_path / "repo", level_config("high"))
    (root / "big").mkdir()
    for i in range(8):
        (root / "big" / f"a{i}.txt").write_text("x\n")
    (root / "big" / "z0001_initial.py").write_text("a = 2\n")
    (root / "ln").symlink_to("backend/modules/orders/migrations")
    monkeypatch.setattr(paths, "MAX_WALK", 3)
    code, _, err = call(root, "Bash", capsys, command="cp -r big/. ln")
    assert code == 2 and err.startswith("R-MIGR broken in backend/modules/orders/migrations/0001_initial.py"), err


@pytest.mark.parametrize(
    "command",
    [
        "find packages -name package.json -exec sed -i s/a/b/ {} +",
        "cp -r scratch/. packages/ui/",
        "rsync -a scratch/ packages/ui/",
        "find packages -name package.json -delete",
    ],
)
def test_a_dependency_file_deeper_down_that_is_there_now_is_ours(command, tmp_path, capsys):
    """A workspace member's package.json: rewriting it in place, or copying over it, is a change by hand."""
    root = build_repo(tmp_path / "repo", level_config("high"))
    for rel in ("packages/ui/package.json", "scratch/package.json"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("{}\n")
    code, _, err = call(root, "Bash", capsys, command=command)
    assert code == 2 and err.startswith("R-DEPS broken in packages/ui/package.json"), err


def test_one_word_that_names_a_branch_is_a_switch_even_when_a_folder_has_its_name(tmp_path, capsys):
    root = build_repo(tmp_path / "repo", level_config("high"))
    code, out, err = call(root, "Bash", capsys, command="git checkout backend")
    assert code == 2 and err.startswith("R-MIGR broken in "), err  # no such branch: the folder is restored
    git(root, "branch", "backend")
    code, out, err = call(root, "Bash", capsys, command="git checkout backend")
    assert answer(code, out) == "allow", err
    code, _, err = call(root, "Bash", capsys, command="git checkout backend frontend")
    assert code == 2 and err.startswith("R-GEN broken in frontend/src/shared/api/client.ts"), err
    code, _, err = call(root, "Bash", capsys, command="git checkout backend -- backend")
    assert code == 2 and err.startswith("R-MIGR broken in "), err


# --- the owner's mark (R056): what the owner has read is the owner's to say -----------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "make health SEEN=1",
        "make SEEN=1 health",
        "SEEN=1 make health",
        "export SEEN=1; make health",
        "export SEEN=1 && cd . && make -s health",
        "env SEEN=yes make health",
        "gmake health SEEN:=1",
        "make health 'SEEN=1'",
        "make health SE''EN=1",
        "script -q /dev/null make health SEEN=1",
        "nohup make health SEEN=1 &",
        "bash -c 'make health SEEN=1'",
        "uv run python -I tools/health/run.py --seen",
        "cd tools/health && python3 run.py --json --seen",
        "python3 -c \"import subprocess; subprocess.run(['make', 'health', 'SEEN=1'])\"",
        "echo abc > ~/.rekha/shop-1a2b3c4d/decisions-seen",
        "git rev-parse origin/main > $HOME/.rekha/shop-1a2b3c4d/decisions-seen",
        "rm -rf ~/.rekha",
        "python3 -c 'print(1)' ~/.rekha/shop-1a2b3c4d/decisions-seen",
    ],
)
@pytest.mark.parametrize("level", ["low", "high"])
def test_an_agent_never_marks_the_merged_decisions_as_read(level, command, repo_at, capsys):
    code, _, err = call(repo_at(level), "Bash", capsys, command=command)
    assert code == 2, command
    assert "owner" in err and "Fix:" in err, err


def test_the_owners_mark_is_not_written_with_a_file_tool_either(repo_at, home, capsys):
    mark = str(home / ".rekha/shop-1a2b3c4d/decisions-seen")
    assert call(repo_at("low"), "Write", capsys, file_path=mark, content="abc")[0] == 2
    assert call(repo_at("low"), "Edit", capsys, file_path=mark, old_string="a", new_string="b")[0] == 2


@pytest.mark.parametrize(
    "command",
    [
        "make health",
        "make health ONLY=dep-audit",
        "make health MIN_LEVEL=3",
        "uv run python -I tools/health/run.py --json",
        "grep -rn 'SEEN=1' README.md",
        "cat ~/.rekha/shop-1a2b3c4d/decisions-seen",
        "make decision NAME=seen-orders MODULES=orders",
        "cat .rekha/profile.json",
    ],
)
def test_the_rest_of_health_stays_open_to_an_agent(command, repo_at, capsys):
    code, _, err = call(repo_at("high"), "Bash", capsys, command=command)
    assert code == 0, err
