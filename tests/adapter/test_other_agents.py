"""Codex, Cursor (Grok Build), Gemini CLI and Antigravity: each is made to run the one guard, which answers every call
of the guard's own table the same way, asked as that program asks. The shapes are what the programs sent on
1 January 2027 (docs/research/other-agents.md), Antigravity's from its documentation."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.guard import test_guard as table

GUARD = ".claude/guard/guard.py"


def codex(tool: str, call: dict, cwd: str) -> dict:
    if tool == "Edit":
        patch = f"*** Begin Patch\n*** Update File: {call['path']}\n@@\n-a\n+b\n*** End Patch\n"
        tool, call = "apply_patch", {"command": patch}
    elif tool == "Read":
        tool = "view_image"  # the one way it opens a file without its shell
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": call, "cwd": cwd}


def cursor(tool: str, call: dict, cwd: str) -> dict:
    name = {"Bash": "Shell", "Edit": "Write"}.get(tool, tool)
    sent = {**call, "cwd": ""} if tool == "Bash" else {"file_path": call["path"]}
    return {"hook_event_name": "preToolUse", "tool_name": name, "tool_input": sent, "cwd": cwd}


def grok(tool: str, call: dict, cwd: str) -> dict:
    name = {"Bash": "run_terminal_command", "Read": "read_file", "Edit": "search_replace"}[tool]
    key = {"Read": "target_file", "Edit": "file_path"}.get(tool)
    sent = {key: call["path"]} if key else call
    return {"hookEventName": "pre_tool_use", "toolName": name, "tool_name": name, "tool_input": sent, "cwd": cwd}


def gemini(tool: str, call: dict, cwd: str) -> dict:
    name = {"Bash": "run_shell_command", "Read": "read_file", "Edit": "replace"}[tool]
    sent = call if tool == "Bash" else {"file_path": call["path"]}
    return {"hook_event_name": "BeforeTool", "tool_name": name, "tool_input": sent, "cwd": cwd}


def antigravity(tool: str, call: dict, cwd: str) -> dict:
    name = {"Bash": "run_command", "Read": "read_file", "Edit": "edit_file"}[tool]
    args = {"CommandLine": call["command"]} if tool == "Bash" else {"Path": call["path"]}
    return {"hookEventName": "PreToolUse", "toolCall": {"id": "t", "name": name, "args": args}, "cwd": cwd}


PROGRAMS = (codex, cursor, grok, gemini, antigravity)
repo = table.repo
config = table.config


def refused(data: dict) -> bool:
    try:
        table.guard.check_calls(table.guard.calls_in(data), table.guard.load_config())
    except table.guard.Refuse:
        return True
    return False


@pytest.mark.parametrize("program", PROGRAMS)
def test_the_guards_whole_table_holds_in_each_program(program, repo: Path) -> None:
    def asked(command: str) -> bool:
        return refused(program("Bash", {"command": command.replace("\\n", "\n")}, str(repo)))

    assert [c for c in table.REFUSE if not asked(c)] == []
    assert [c for c in table.RUN if asked(c)] == []


SWITCHES = (
    ".claude/settings.json",
    ".claude/guard/guard.py",
    ".codex/hooks.json",
    ".codex/config.toml",
    ".cursor/hooks.json",
    ".gemini/settings.json",
    ".agents/hooks.json",
    ".grok/config.toml",
    ".Codex/hooks.json",  # the same file on a Mac
)


@pytest.mark.parametrize("program", PROGRAMS)
def test_files_too(program, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(table.guard, "HERE", repo / ".claude/guard")
    assert refused(program("Read", {"path": ".env"}, str(repo)))
    assert not refused(program("Read", {"path": "backend/app.py"}, str(repo)))
    assert refused(program("Edit", {"path": ".env"}, str(repo)))
    assert not refused(program("Edit", {"path": "backend/app.py"}, str(repo)))
    assert [s for s in SWITCHES if not refused(program("Edit", {"path": s}, str(repo)))] == []
    assert [s for s in SWITCHES if not refused(program("Bash", {"command": f"rm {s}"}, str(repo)))] == []


def test_every_file_of_a_patch_counts_and_what_is_written_into_one_does_not(repo: Path) -> None:
    def patch(text: str) -> bool:
        call = {"command": f"*** Begin Patch\n{text}\n*** End Patch"}
        return refused({"tool_name": "apply_patch", "tool_input": call, "cwd": str(repo)})

    assert patch("*** Add File: a.txt\n+x\n*** Delete File: .env")
    assert patch("*** Update File: a.txt\n*** Move to: .codex/hooks.json\n@@\n-x\n+y")
    assert not patch("*** Add File: notes.md\n+*** Delete File: .env")


def test_the_folder_a_command_runs_in_counts(repo: Path) -> None:
    def asked(name: str, **call) -> bool:
        return refused({"tool_name": name, "tool_input": call, "cwd": str(repo)})

    assert asked("Shell", command="rm -rf ..", cwd=str(repo / "backend"))
    assert asked("run_shell_command", command="rm -rf ..", dir_path="backend")
    assert not asked("run_shell_command", command="rm -rf ../dist", dir_path="backend")


def test_searches_and_deletions_of_a_secrets_file_are_refused(repo: Path) -> None:
    for name, call in (
        ("Delete", {"file_path": ".env"}),
        ("Grep", {"pattern": "x", "file_path": ".env"}),
        ("grep", {"pattern": "x", "glob": ".env*"}),
        ("grep_search", {"pattern": "x", "include_pattern": ".env"}),
        ("read_many_files", {"include": ["README.md", "**/.env"]}),
    ):
        assert refused({"tool_name": name, "tool_input": call, "cwd": str(repo)}), name
    assert not refused({"tool_name": "grep_search", "tool_input": {"pattern": "x"}, "cwd": str(repo)})


def test_every_field_that_names_a_file_or_a_folder_counts(repo: Path) -> None:
    """Grok Build's other sets of tools, and a tool no table knows yet."""
    (repo / "keys").mkdir()
    for name, call in (
        ("StrReplace", {"path": ".claude/settings.json", "old_string": "a", "new_string": "b"}),
        ("EditNotebook", {"target_notebook": ".env"}),
        ("Delete", {"path": ".cursor/hooks.json"}),
        ("apply_patch", {"patch": "*** Begin Patch\n*** Delete File: .codex/hooks.json\n*** End Patch"}),
        ("grep_files", {"pattern": "x", "include": ".env"}),
        ("hashline_read", {"path": ".env"}),
        ("read_file", {"file_path": "AGENTS.md", "target_file": ".env"}),
        ("search_file_content", {"pattern": "x", "include_pattern": ".env"}),
        ("Shell", {"command": "cat id_rsa", "working_directory": os.path.expanduser("~/.ssh")}),
        ("view_file", {"AbsolutePath": str(repo / ".env")}),
        ("a_new_shell", {"command": "git push origin main"}),
        ("a_new_shell", {"command": ["bash", "-c", "git push origin main"]}),
        ("a_new_edit", {"path": ".gemini/settings.json"}),
    ):
        assert refused({"tool_name": name, "tool_input": call, "cwd": str(repo)}), (name, call)
    for name, call in (
        ("StrReplace", {"path": "a.py"}),
        ("grep_files", {"pattern": "x", "include": "*.py", "path": "backend"}),
        ("a_new_shell", {"command": "make verify"}),
        ("list_dir", {"target_directory": "."}),
    ):
        assert not refused({"tool_name": name, "tool_input": call, "cwd": str(repo)}), (name, call)


def test_the_link_to_the_skills_is_no_way_round_to_the_guard(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(table.guard, "HERE", repo / ".claude/guard")
    (repo / ".claude/skills").mkdir(parents=True)
    (repo / ".claude/guard").mkdir(parents=True, exist_ok=True)
    (repo / ".agents").mkdir()
    (repo / ".agents/skills").symlink_to("../.claude/skills")
    for path in (".agents/skills/../settings.json", ".agents/skills/../guard/guard.py"):
        assert refused(grok("Edit", {"path": path}, str(repo))), path
    for command in ("rm ../guard/guard.py", "echo x >> ../guard/guard.json", "rm ../settings.json"):
        assert refused(codex("Bash", {"command": f"cd .agents/skills && {command}"}, str(repo))), command
    assert not refused(grok("Edit", {"path": ".agents/skills/add-check/SKILL.md"}, str(repo)))


# --- as the programs run it ------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def whole(rendered, tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("whole") / "repo with a space"
    shutil.copytree(rendered("full-high"), root, symlinks=True)
    subprocess.run(["git", "init", "-qb", "work", str(root)], check=True)
    return root


def hook(repo: Path, rel: str) -> tuple[str, str]:
    """The matcher and the command in a program's settings."""
    data = json.loads((repo / rel).read_text())
    events = data.get("hooks") or data["guard"]
    [[group]] = events.values()
    return group["matcher"], group["command"] if "command" in group else group["hooks"][0]["command"]


def run(command: str, data: dict, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    keep = {k: v for k, v in os.environ.items() if not k.endswith("_PROJECT_DIR")}
    return subprocess.run(
        ["sh", "-c", command], input=json.dumps(data), cwd=cwd, env=keep | env, text=True, capture_output=True
    )


WHERE = (
    (codex, ".codex/hooks.json", "backend", ""),
    (cursor, ".cursor/hooks.json", ".", "CURSOR_PROJECT_DIR"),
    (gemini, ".gemini/settings.json", ".", "GEMINI_PROJECT_DIR"),
    (antigravity, ".agents/hooks.json", ".agents", ""),
)


@pytest.mark.parametrize(("program", "rel", "folder", "variable"), WHERE)
def test_its_settings_run_the_guard_and_it_understands_the_answer(whole, program, rel, folder, variable):
    matcher, command = hook(whole, rel)
    env = {variable: str(whole)} if variable else {}

    def ask(data: dict) -> subprocess.CompletedProcess[str]:
        name = data.get("tool_name") or data["toolCall"]["name"]
        assert re.fullmatch(matcher, name), f"{rel} doesn't run the guard before {name}"
        return run(command, data, whole / folder, **env)

    no = ask(program("Bash", {"command": "git push origin HEAD:main"}, str(whole)))
    if program is antigravity:
        assert no.returncode == 0  # any other code lets the call run there
        answer = json.loads(no.stdout)
        assert answer["decision"] == "deny" and "main" in answer["reason"]
    else:
        assert no.returncode == 2 and "main" in no.stderr and not no.stdout
    for fine in (
        program("Bash", {"command": "make verify"}, str(whole)),
        program("Edit", {"path": "a.py"}, str(whole)),
    ):
        yes = ask(fine)
        assert (yes.returncode, yes.stdout, yes.stderr) == (0, "", "")


def test_a_mark_in_front_of_the_call_does_not_switch_the_guard_off(whole):
    """Cursor on Windows sends one, and reading it as an error would let every call run."""
    data = json.dumps(cursor("Bash", {"command": "git push origin HEAD:main"}, str(whole)))
    done = subprocess.run(["python3", str(whole / GUARD)], input=b"\xef\xbb\xbf" + data.encode(), capture_output=True)
    assert done.returncode == 2


def test_gemini_reads_the_same_pages_as_claude_code(whole):
    assert json.loads((whole / ".gemini/settings.json").read_text())["context"] == {"fileName": ["CLAUDE.md"]}


def test_the_skills_are_one_folder_under_two_names(whole):
    link = whole / ".agents/skills"
    assert link.is_symlink() and os.readlink(link) == "../.claude/skills"
    assert (link / "add-module/SKILL.md").is_file()


def test_every_file_of_a_patch_is_judged_when_the_settings_are_broken(whole, tmp_path):
    shutil.copytree(whole, tmp_path / "r", symlinks=True)
    (tmp_path / "r/.claude/guard/guard.json").write_text("<<<<<<< HEAD")
    patch = "*** Begin Patch\n*** Add File: a.txt\n+x\n*** Delete File: .env\n*** End Patch"
    call = {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": str(tmp_path / "r")}
    assert run(f"python3 {GUARD}", call, tmp_path / "r").returncode == 2


def test_a_patch_of_hundreds_of_files_is_read_in_time(whole, tmp_path):
    """Each program waits 10 seconds for the guard and then lets the call run."""
    config = json.loads((whole / ".claude/guard/guard.json").read_text())
    config["owner_merges"] = False  # then the guard asks git what `main` says
    shutil.copytree(whole, tmp_path / "r", symlinks=True)
    (tmp_path / "r/.claude/guard/guard.json").write_text(json.dumps(config))
    files = "\n".join(f"*** Add File: f{i}.txt\n+x" for i in range(400))
    patch = f"*** Begin Patch\n{files}\n*** Delete File: .claude/settings.json\n*** End Patch"
    call = {"tool_name": "apply_patch", "tool_input": {"command": patch}, "cwd": str(tmp_path / "r")}
    started = time.monotonic()
    done = run(f"python3 {GUARD}", call, tmp_path / "r")
    assert done.returncode == 2 and time.monotonic() - started < 3
