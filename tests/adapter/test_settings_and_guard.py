"""What the Claude Code adapter writes: the settings, the guard and its own settings."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from rekha.render import render
from tests.pack.conftest import write_profile

GUARD = ".claude/guard/guard.py"


def with_answers(tmp_path: Path, nevers: list[dict] | None = None, **answers) -> Path:
    profile = write_profile(tmp_path / "profile.json", "full-high")
    data = json.loads(profile.read_text())
    data["answers"] |= answers
    data["nevers"] += nevers or []
    profile.write_text(json.dumps(data))
    render(profile, tmp_path / "repo")
    return tmp_path / "repo"


def guard(repo: Path, tool: str, call: dict) -> str:
    """What the rendered guard answers Claude Code, run the way the settings run it. Empty: go on."""
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": call, "cwd": str(repo)}
    done = subprocess.run(["python3", str(repo / GUARD)], input=json.dumps(event), text=True, capture_output=True)
    return done.stdout + done.stderr


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_the_settings_run_the_guard_before_each_tool_that_can_do_harm(rendered, name):
    settings = json.loads((rendered(name) / ".claude/settings.json").read_text())
    assert set(settings) == {"autoMemoryEnabled", "permissions", "hooks"}
    assert settings["autoMemoryEnabled"] is False  # R045
    assert {"Read(.env)", "Read(~/.ssh/**)", "Read(~/.aws/**)"} <= set(settings["permissions"]["deny"])
    assert list(settings["hooks"]) == ["PreToolUse"]
    hook, connectors = settings["hooks"]["PreToolUse"]
    assert connectors == {"matcher": "mcp__.*", "hooks": hook["hooks"]}  # a host's own, such as one that deletes
    assert {"Bash", "Read", "Edit", "Write", "NotebookEdit", "Grep", "monitor"} <= set(hook["matcher"].split("|"))
    [run] = hook["hooks"]
    assert run["command"] == f'python3 "${{CLAUDE_PROJECT_DIR}}/{GUARD}"'
    assert (rendered(name) / GUARD).is_file()


def test_claude_code_gets_no_agents_and_only_the_skills_with_steps_nobody_could_guess(rendered):
    claude = rendered("full-high") / ".claude"
    assert sorted(p.name for p in claude.iterdir()) == ["guard", "settings.json", "skills"]
    ours = {p.name for p in (claude / "skills").iterdir()} - {"impeccable", "webapp-testing"}
    assert ours and all(name in ("design", "cleanup") or name.startswith("add-") for name in ours), ours


@pytest.mark.parametrize(("merge", "owner_merges"), [("person", True), ("agent", False)])
def test_who_merges_decides_what_the_guard_lets_through(tmp_path, merge, owner_merges):
    repo = with_answers(tmp_path, C2=merge)
    settings = json.loads((repo / ".claude/guard/guard.json").read_text())
    assert settings["owner_merges"] is owner_merges
    assert ("make merge" in settings["owner_commands"]) is owner_merges
    subprocess.run(["git", "init", "-q", "-b", "work", str(repo)], check=True)
    for command in ("make merge PR=3", "gh pr merge 3 --squash"):
        assert bool(guard(repo, "Bash", {"command": command})) is owner_merges, command
    assert "main" in guard(repo, "Bash", {"command": "git push origin HEAD:main"})
    assert not guard(repo, "Bash", {"command": "make verify"})


def test_a_command_an_owners_never_names_is_theirs_to_run(tmp_path):
    never = {
        "id": "R-NEVER-5",
        "text": "Never send the newsletter without me",
        "capability": "ask-gate",
        "params": {"paths": ["backend/newsletter/**"], "commands": ["manage.py send_newsletter"]},
    }
    repo = with_answers(tmp_path, [never])
    assert "manage.py send_newsletter" in json.loads((repo / ".claude/guard/guard.json").read_text())["owner_commands"]
    for command in (
        "cd backend && uv run python manage.py send_newsletter --all",
        "python3 -P backend/manage.py send_newsletter",
        "./manage.py send_newsletter",
        "bash -c 'uv run python manage.py send_newsletter'",
    ):
        assert "`manage.py send_newsletter` is the owner's to run" in guard(repo, "Bash", {"command": command}), command
    for command in ("uv run python backend/manage.py migrate", "grep -rn send_newsletter backend/manage.py"):
        assert not guard(repo, "Bash", {"command": command}), command
