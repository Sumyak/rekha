"""R034: approvals are spoken, not clicked. An ask-first file or command (R-ASK, an owner's ask-gate never)
waits for a decision on this branch that quotes the owner's words and names it; without one the hook
blocks with a fix that says to ask in chat and record the answer. The guard's own files still wait for a
click, whatever a decision says."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from guard import decisions, hook
from guard.tests.helpers import config_data, git, init_repo, payload, write_config

PROD = "backend/config/settings/production.py"
NEW_MIGRATION = "backend/modules/orders/migrations/0003_new.py"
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
NEVER = {"rule": "R-NEVER-3", "paths": ["docs/legal/**"], "commands": ["make send-mail"]}


def decision(number: str, words: str, changed: str) -> str:
    return f"# {number} · A change\n- Date: 2026-12-15\n- The owner's words: {words}\n- What changed: {changed}\n"


def repo(tmp_path: Path, level: str = "high", *, merged: dict[str, str] | None = None, **ask: Any) -> Path:
    """main (and origin/main): the production settings, a committed migration, the first decision and
    `merged`; then branch task-1 with an uncommitted draft migration."""
    root = init_repo(tmp_path / "repo", commit=False)
    files = {
        PROD: "DEBUG = False\n",
        "backend/modules/orders/migrations/0001_initial.py": "a = 1\n",
        "docs/legal/terms.md": "terms\n",
        "docs/decisions/0001-initial-setup.md": decision("0001", '"the setup"', "Rekha set up this repo"),
        **{f"docs/decisions/{name}": text for name, text in (merged or {}).items()},
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    (root / "backend/modules/orders/migrations/0002_draft.py").write_text("b = 2\n")
    asks = {
        "new_migrations": level != "low",
        "production_settings": level == "high",
        "commands": [],
        "never": [],
        "paths": [],
        **ask,
    }
    return write_config(root, config_data(level=level, ask=asks))


def record(root: Path, name: str, text: str) -> None:
    (root / "docs/decisions" / name).write_text(text)


def run(root: Path, capsys: pytest.CaptureFixture[str], tool: str = "Edit", event: str = "PreToolUse", **tool_input):
    data = json.loads(payload(tool, cwd=root, **tool_input))
    data["hook_event_name"] = event
    code = hook.main("pre-tool-use", json.dumps(data), root)
    out = capsys.readouterr()
    if code == 2:
        return "block", out.err
    if out.out:
        found = json.loads(out.out)["hookSpecificOutput"]
        assert found["permissionDecision"] == "ask"
        return "ask", found["permissionDecisionReason"]
    return "allow", ""


def edit(path: str) -> dict[str, str]:
    return {"file_path": path, "old_string": "a", "new_string": "b"}


def test_an_ask_first_file_waits_for_a_recorded_yes(tmp_path, capsys):
    root = repo(tmp_path)
    answer, err = run(root, capsys, **edit(PROD))
    assert answer == "block", err
    assert err.startswith(f"R-ASK broken in {PROD}: ")
    assert "ask the owner in chat" in err and "make decision NAME=" in err
    assert f"name {PROD} on its `- What changed:` line" in err
    assert "Why: docs/rules.md#r-ask" in err


def test_a_decision_on_this_branch_naming_the_file_lets_it_through(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-cache-timeout.md", decision("0002", '"yes, set the cache to 60 s"', f"`{PROD}`: cache 60 s"))
    assert run(root, capsys, **edit(PROD))[0] == "allow"
    assert run(root, capsys, "Bash", command=f"sed -i.bak s/False/True/ {PROD}")[0] == "allow"
    git(root, "add", "docs/decisions")
    git(root, "commit", "-q", "-m", "the decision")  # committed on the branch still counts
    assert run(root, capsys, **edit(PROD))[0] == "allow"


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("0002-no-words.md", decision("0002", "", PROD)),
        ("0002-other-file.md", decision("0002", '"yes"', f"{PROD}.bak")),
        ("0002-other-folder.md", decision("0002", '"yes"', f"other/{PROD}")),
        ("0002-only-the-folder.md", decision("0002", '"yes"', "backend/config/settings/")),
        ("notes.md", decision("0002", '"yes"', PROD)),
        ("0002-Upper.md", decision("0002", '"yes"', PROD)),
    ],
)
def test_what_isnt_a_grant(name, text, tmp_path, capsys):
    root = repo(tmp_path)
    record(root, name, text)
    assert run(root, capsys, **edit(PROD))[0] == "block"


def test_a_merged_decision_was_the_yes_for_an_earlier_change(tmp_path, capsys):
    root = repo(tmp_path, merged={"0002-cache.md": decision("0002", '"yes"', PROD)})
    answer, err = run(root, capsys, **edit(PROD))
    assert answer == "block" and "ask the owner in chat" in err
    record(root, "0003-cache-again.md", decision("0003", '"yes, again"', PROD))
    assert run(root, capsys, **edit(PROD))[0] == "allow"


def test_a_link_is_never_a_grant(tmp_path, capsys):
    root = repo(tmp_path)
    (tmp_path / "elsewhere.md").write_text(decision("0002", '"yes"', PROD))
    (root / "docs/decisions/0002-linked.md").symlink_to(tmp_path / "elsewhere.md")
    assert run(root, capsys, **edit(PROD))[0] == "block"


def test_a_new_migration_needs_a_yes_that_names_it(tmp_path, capsys):
    root = repo(tmp_path, "medium")
    answer, err = run(root, capsys, "Write", file_path=NEW_MIGRATION, content="c = 3\n")
    assert answer == "block" and err.startswith(f"R-ASK broken in {NEW_MIGRATION}: ")
    record(root, "0002-totals.md", decision("0002", '"add the totals column"', f"{NEW_MIGRATION} adds totals"))
    assert run(root, capsys, "Write", file_path=NEW_MIGRATION, content="c = 3\n")[0] == "allow"
    assert run(root, capsys, **edit("backend/modules/orders/migrations/0002_draft.py"))[0] == "allow"
    assert run(root, capsys, **edit(PROD))[0] == "allow"  # production settings ask only at High


def test_an_owners_never_takes_a_spoken_yes_too(tmp_path, capsys):
    root = repo(tmp_path, never=[NEVER])
    answer, err = run(root, capsys, "Bash", command="make send-mail TO=team")
    assert answer == "block" and err.startswith("R-NEVER-3 broken in the Bash call: ")
    assert "name make send-mail on its" in err and "ask the owner in chat" in err
    answer, err = run(root, capsys, **edit("docs/legal/terms.md"))
    assert answer == "block" and err.startswith("R-NEVER-3 broken in docs/legal/terms.md: ")

    record(root, "0002-mail.md", decision("0002", '"send it"', "make send-mail ran once for the launch"))
    assert run(root, capsys, "Bash", command="make send-mail TO=team")[0] == "allow"
    assert run(root, capsys, **edit("docs/legal/terms.md"))[0] == "block"  # that decision names the command only
    record(root, "0003-terms.md", decision("0003", '"fix the typo"', "docs/legal/terms.md: a typo"))
    assert run(root, capsys, **edit("docs/legal/terms.md"))[0] == "allow"


def test_a_command_on_the_list_waits_for_a_yes_that_names_it(tmp_path, capsys):
    root = repo(tmp_path, commands=["make add-dep"])
    assert run(root, capsys, "Bash", command="make add-dep ECO=pypi NAME=attrs")[0] == "block"
    record(root, "0002-other.md", decision("0002", '"yes"', "make add-dependency"))
    assert run(root, capsys, "Bash", command="make add-dep ECO=pypi NAME=attrs")[0] == "block"
    record(root, "0003-attrs.md", decision("0003", '"yes, attrs"', "make add-dep ECO=pypi NAME=attrs"))
    assert run(root, capsys, "Bash", command="make add-dep ECO=pypi NAME=attrs")[0] == "allow"


def test_a_skills_command_gets_the_same_fix(tmp_path, capsys):
    root = repo(tmp_path, never=[NEVER])
    answer, err = run(root, capsys, "Bash", event="PreSkillShellCommand", command="make send-mail")
    assert answer == "block" and "ask the owner in chat" in err


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_guard_files_still_wait_for_a_click(level, tmp_path, capsys):
    """Edits to the guard's own files and the agent's permission settings are a click at every level,
    even with a decision naming them: a tricked agent can write a decision too (R034)."""
    listed = CORE_GUARD_FILES if level == "low" else GUARD_FILES
    root = repo(tmp_path, level, paths=listed)
    record(root, "0002-guard.md", decision("0002", '"yes"', "tools/guard/config.toml and .claude/settings.local.json"))
    for tool, tool_input in (
        ("Edit", edit("tools/guard/config.toml")),
        ("Write", {"file_path": ".claude/settings.local.json", "content": '{"disableAllHooks": true}'}),
        ("Bash", {"command": "rm .claude/hooks/pre-tool-use.sh"}),
        ("Edit", edit(".rekha/roles.toml")),
    ):
        answer, reason = run(root, capsys, tool, **tool_input)
        assert answer == "ask", (level, tool, tool_input, reason)
        assert reason.startswith("R-GUARDS: ") and "click" in reason and "R034" in reason
    hooks_folder = run(root, capsys, "Write", file_path=".githooks/pre-push", content="exit 0\n")[0]
    assert hooks_folder == ("allow" if level == "low" else "ask")


def test_a_low_guard_file_ask_points_to_the_guard_docs(tmp_path, capsys):
    root = repo(tmp_path, "low", paths=CORE_GUARD_FILES)
    assert "Why: tools/guard/README.md" in run(root, capsys, **edit("tools/guard/config.toml"))[1]


@pytest.mark.parametrize(
    ("text", "what", "expected"),
    [
        (f"- What changed: {PROD}: cache", PROD, True),
        (f"- What changed: `{PROD}`", PROD, True),
        (f"- What changed: {PROD}.bak", PROD, False),
        (f"- What changed: x/{PROD}", PROD, False),
        (f"- What changed: {PROD}x", PROD, False),
        (f"- What changed: {PROD}.", PROD, True),
        ("ran make   send-mail once", "make send-mail", True),
        ("ran make send-mail-all", "make send-mail", False),
        ("ran remake send-mail", "make send-mail", False),
        ("anything", "", False),
    ],
)
def test_names(text, what, expected):
    assert decisions.names(text, what) is expected
