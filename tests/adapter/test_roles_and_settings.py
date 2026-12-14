"""Plan 04 T7: .rekha/roles.toml, .claude/settings.json, the hook shims, tools/guard/stack.toml and the
role-split check, as the django-react pack and the Claude adapter render them.

The settings are checked against docs/research/claude-code-facts.md: every key, event, field and tool
name they use must be one the facts file records from the Claude Code docs. The shims are run the way
Claude Code runs an exec-form hook: `${CLAUDE_PROJECT_DIR}` replaced as plain text, no shell."""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

import rekha
from rekha.manifest import Manifest
from tests.pack.conftest import render_variant

FACTS = Path(rekha.ROOT) / "docs" / "research" / "claude-code-facts.md"
SECRETS = [
    ".env*",
    "~/.ssh/**",
    "~/.aws/**",
    "~/.config/**",
    "~/.claude/.credentials.json",
    "~/.git-credentials",
    "~/.netrc",
]
GUARD_FILES = ["tools/guard/**", ".claude/**", ".rekha/**", ".githooks/**"]
FIELDS = ("reads_untrusted", "holds", "can", "tools", "deny_read", "network", "task_source")
SHIMS = {"PreToolUse": "pre-tool-use", "PostToolUse": "post-tool-use", "Stop": "stop"}


def roles_of(repo: Path) -> dict:
    return tomllib.loads((repo / ".rekha/roles.toml").read_text())


def settings_of(repo: Path) -> dict:
    return json.loads((repo / ".claude/settings.json").read_text())


def variant(tmp_path: Path, name: str, base: str = "min-low", **answers) -> Path:
    def edit(data: dict) -> None:
        if base != "min-low":
            from tests.helpers import load

            data.clear()
            data.update(load(f"{base}.json"))
        data["answers"].update(answers)
        if "B1" in answers:
            data["strictness"] = answers["B1"]

    return render_variant(tmp_path, name, edit)


# ---- roles.toml -----------------------------------------------------------------------------------


def test_roles_toml_matches_section_13_and_has_schema_version(rendered):
    data = roles_of(rendered("full-high"))
    assert data["schema_version"] == 1
    assert list(data["role"]) == ["builder", "reviewer", "qa_agent", "releaser"]  # High: QA on, no prod reader
    for name, role in data["role"].items():
        assert set(role) == set(FIELDS), name
        assert isinstance(role["reads_untrusted"], bool)
        for key in ("holds", "can", "tools", "deny_read"):
            assert isinstance(role[key], list) and all(isinstance(v, str) and v for v in role[key]), (name, key)
        assert role["deny_read"] == SECRETS, name
    builder = data["role"]["builder"]
    assert builder["reads_untrusted"] is True and builder["can"] == ["push_branch", "open_pr"]
    assert builder["holds"] == ["dev_db", "ai_key_capped", "git_agent_identity"]  # full-high has AI (B4)
    assert builder["task_source"] == "owner"
    assert data["role"]["reviewer"]["tools"] == ["Read", "Grep", "Glob"] and data["role"]["reviewer"]["holds"] == []
    assert "ai_key_capped" not in roles_of(rendered("min-low"))["role"]["builder"]["holds"]  # no AI at min-low


def test_roles_tools_come_from_the_render_context(rendered, pack):
    from rekha.context import build_context
    from rekha.profile import load_profile

    repo = rendered("full-high")
    ctx = build_context(load_profile(repo / ".rekha/profile.json"), pack)
    assert {name: role["tools"] for name, role in roles_of(repo)["role"].items()} == ctx["role_tools"]


def test_chat_bot_only_with_e7_and_holds_nothing(rendered, tmp_path):
    assert "chat_bot" not in roles_of(rendered("min-low"))["role"]
    assert "chat_bot" not in roles_of(rendered("full-high"))["role"]
    bot = roles_of(variant(tmp_path, "bot", E7=True))["role"]["chat_bot"]
    assert bot["reads_untrusted"] is True and bot["holds"] == [] and set(bot["can"]) <= {"comment", "file_task"}
    assert bot["tools"] == ["Read", "Grep", "Glob"] and bot["network"] == "none"


def test_production_reader_absent_at_high(rendered, tmp_path):
    assert "production_reader" not in roles_of(rendered("full-high"))["role"]
    low = roles_of(rendered("min-low"))["role"]["production_reader"]
    assert low["reads_untrusted"] is False and low["holds"] == ["prod_readonly_db"] and low["can"] == ["run_query"]
    assert "production_reader" in roles_of(variant(tmp_path, "medium", B1="medium"))["role"]


def test_qa_agent_follows_the_level(rendered, tmp_path):
    assert "qa_agent" not in roles_of(rendered("min-low"))["role"]  # off at Low
    assert "qa_agent" in roles_of(variant(tmp_path, "medium", B1="medium"))["role"]  # opt-in at Medium
    qa = roles_of(rendered("full-high"))["role"]["qa_agent"]
    assert qa["reads_untrusted"] is False and "prod" not in " ".join(qa["holds"])


def run_role_split(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/guard/roles.py"], cwd=repo, text=True, capture_output=True, check=False
    )


def test_role_split_passes_as_rendered_and_fails_when_planted(rendered, tmp_path):
    for name in ("min-low", "full-high"):
        done = run_role_split(rendered(name))
        assert done.returncode == 0, done.stdout + done.stderr
    repo = tmp_path / "planted"
    shutil.copytree(rendered("full-high"), repo)
    roles = (repo / ".rekha/roles.toml").read_text()
    builder = roles.split("[role.builder]")[1].split("[role.")[0]
    planted = builder.replace('holds = ["dev_db"', 'holds = ["prod_db", "dev_db"').replace(
        'can = ["push_branch", "open_pr"]', 'can = ["push_branch", "open_pr", "merge"]'
    )
    assert planted != builder
    (repo / ".rekha/roles.toml").write_text(roles.replace(builder, planted))
    done = run_role_split(repo)
    assert done.returncode == 1
    assert "R-ROLESPLIT broken in .rekha/roles.toml" in done.stdout and "builder" in done.stdout
    assert "Fix:" in done.stdout


def test_role_split_fails_closed_without_the_file(rendered, tmp_path):
    repo = tmp_path / "gone"
    shutil.copytree(rendered("min-low"), repo)
    (repo / ".rekha/roles.toml").unlink()
    done = run_role_split(repo)
    assert done.returncode == 1 and "R-ROLESPLIT broken" in done.stdout


# ---- settings.json --------------------------------------------------------------------------------


def test_settings_deny_covers_the_secrets_list_and_role_deny_read(rendered):
    for name in ("min-low", "full-high"):
        repo = rendered(name)
        deny = settings_of(repo)["permissions"]["deny"]
        config = tomllib.loads((repo / "tools/guard/config.toml").read_text())
        wanted = set(SECRETS) | set(config["deny_read"]["globs"])
        for role in roles_of(repo)["role"].values():
            wanted |= set(role["deny_read"])
        for glob in sorted(wanted):
            assert f"Read({glob})" in deny, glob
            assert f"Edit({glob})" in deny, glob  # a Read deny doesn't cover NotebookEdit (F36)


def test_settings_allow_equals_builder_tools(rendered):
    for name in ("min-low", "full-high"):
        repo = rendered(name)
        assert settings_of(repo)["permissions"]["allow"] == roles_of(repo)["role"]["builder"]["tools"]


def test_builder_allow_list_is_narrow(rendered):
    allow = settings_of(rendered("full-high"))["permissions"]["allow"]
    assert "Edit(/**)" in allow  # edits stay in the project folder
    for broad in ("Read", "Edit", "Write", "Bash", "Bash(*)", "Edit(*)", "Edit(**)"):
        assert broad not in allow, broad
    joined = " ".join(allow)
    for word in (
        "gh pr merge",
        "push --force",
        "pip install",
        "uv add",
        "pnpm add",
        "npm install",
        "rm ",
        "Bash(git push",
    ):
        assert word not in joined, word
    assert "Bash(tools/guard/wrappers/push.py *)" in allow


def test_merge_deny_rule_only_when_a_person_merges(rendered, tmp_path):
    assert "Bash(gh pr merge*)" in settings_of(rendered("full-high"))["permissions"]["deny"]  # C2 = person
    for merger in ("agent", "agent-low-risk"):
        repo = variant(tmp_path, f"merge-{merger}", base="full-high", C2=merger)
        assert "Bash(gh pr merge*)" not in settings_of(repo)["permissions"]["deny"]


def test_settings_deny_raw_risky_commands(rendered):
    for name in ("min-low", "full-high"):
        deny = settings_of(rendered(name))["permissions"]["deny"]
        for rule in (
            "Bash(git push --force*)",
            "Bash(git push -f*)",
            "Bash(git push * --force*)",
            "Bash(git commit --no-verify*)",
            "Bash(uv add*)",
            "Bash(pip install*)",
            "Bash(pnpm add*)",
            "Bash(npm install*)",
            "Bash(npx *)",
            "Bash(pnpm dlx*)",
        ):
            assert rule in deny, (name, rule)
        # a commit message that only mentions a flag isn't denied (Review Focus 2): no `* --no-verify` rule
        assert not [r for r in deny if r.startswith("Bash(git commit *")]


def test_impeccable_launcher_denied_with_a_ui(rendered):
    deny = settings_of(rendered("full-high"))["permissions"]["deny"]
    for launcher in ("Bash(npx impeccable*)", "Bash(pnpm dlx impeccable*)", "Bash(bunx impeccable*)"):
        assert launcher in deny


def settings_for(ctx: dict) -> dict:
    """The adapter's settings template rendered with a given context (a stack the v0 pack doesn't have)."""
    from jinja2 import FileSystemLoader

    from rekha.templating import make_env

    env = make_env(FileSystemLoader(str(Path(rekha.ROOT) / "adapters" / "claude")))
    return json.loads(env.get_template("templates/.claude/settings.json.j2").render(ctx))


def test_impeccable_launcher_follows_has_ui(rendered, pack):
    from rekha.context import build_context
    from rekha.profile import load_profile

    ctx = build_context(load_profile(rendered("full-high") / ".rekha/profile.json"), pack)
    assert "Bash(npx impeccable*)" in settings_for(ctx)["permissions"]["deny"]
    no_ui = settings_for(ctx | {"flags": ctx["flags"] | {"has_ui": False}})["permissions"]["deny"]
    assert not [rule for rule in no_ui if "impeccable" in rule]
    assert "Bash(npx *)" in no_ui  # raw runners stay denied (R-DEPS)


def test_guard_files_ask_at_medium_and_up(rendered, tmp_path):
    asks = {
        "low": settings_of(rendered("min-low"))["permissions"].get("ask", []),
        "medium": settings_of(variant(tmp_path, "medium", B1="medium"))["permissions"].get("ask", []),
        "high": settings_of(rendered("full-high"))["permissions"].get("ask", []),
    }
    assert asks["low"] == []
    for level in ("medium", "high"):
        for glob in GUARD_FILES:
            assert f"Edit(/{glob})" in asks[level], (level, glob)
    assert "Bash(make add-dep*)" in asks["high"] and "Bash(make add-dep*)" not in asks["medium"]


def test_guard_config_asks_for_guard_files_at_medium_and_up(rendered, tmp_path):
    from guard.config import load_config

    assert load_config(rendered("min-low")).ask == ()
    for repo in (variant(tmp_path, "medium", B1="medium"), rendered("full-high")):
        items = {item.rule: item for item in load_config(repo).ask}
        assert items["R-GUARDS"].paths == tuple(GUARD_FILES)


def facts_names() -> set[str]:
    """Every backticked word in the facts file: the names the guards may use (SQ22)."""
    text = FACTS.read_text()
    names: set[str] = set()
    for quoted in re.findall(r"`([^`]+)`", text):
        names.update(re.findall(r"[A-Za-z_$][\w${}.-]*", quoted))
    return names


def test_settings_use_only_names_listed_in_the_facts_file(rendered, odd):
    names = facts_names()
    for repo in (rendered("min-low"), rendered("full-high"), odd):
        settings = settings_of(repo)
        assert set(settings) == {"permissions", "hooks"}
        assert set(settings["permissions"]) <= {"allow", "ask", "deny"} <= names
        assert set(settings["hooks"]) == set(SHIMS)
        for event, entries in settings["hooks"].items():
            assert event in names, event
            assert len(entries) == 1
            entry = entries[0]
            assert set(entry) <= {"matcher", "hooks"}
            if event == "Stop":
                assert "matcher" not in entry  # Stop has no matcher (F2/hooks reference)
            else:
                assert re.fullmatch(r"[A-Za-z|]+", entry["matcher"]), entry["matcher"]  # exact names (F2)
                for tool in entry["matcher"].split("|"):
                    assert tool in names, tool
            (handler,) = entry["hooks"]
            assert set(handler) <= {"type", "command", "args", "timeout", "onFailure"}
            for key in handler:
                assert key in names, key
            assert handler["type"] == "command"
            assert handler["command"] == f"${{CLAUDE_PROJECT_DIR}}/.claude/hooks/{SHIMS[event]}.sh"  # F10
            assert handler["args"] == []  # exec form: no shell, so a space in the folder is one argument (F9)
            assert isinstance(handler["timeout"], int)
            if event == "PreToolUse":
                assert handler["onFailure"] == "block"  # F5
            else:
                assert "onFailure" not in handler  # no effect on Stop (F7); PostToolUse never blocks
        rules = [r for key in ("allow", "ask", "deny") for r in settings["permissions"].get(key, [])]
        for rule in rules:
            match = re.fullmatch(r"([A-Za-z]+)(?:\((.+)\))?", rule)
            assert match, rule
            assert match.group(1) in names, rule
            assert match.group(1) in {"Read", "Edit", "Bash"}, rule  # Write/Grep/Glob path rules don't match (F32, F36)
        assert "CLAUDE_PLUGIN_ROOT" not in json.dumps(settings)


COMMAND_AND_FILE_TOOLS = [
    "Bash",
    "Monitor",
    "PowerShell",
    "Read",
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "Grep",
    "Glob",
]


def test_pre_tool_use_matcher(rendered):
    """Every tool that runs a command or reads or writes a file passes the guard (facts F38)."""
    matcher = settings_of(rendered("full-high"))["hooks"]["PreToolUse"][0]["matcher"].split("|")
    assert matcher == COMMAND_AND_FILE_TOOLS
    post = settings_of(rendered("full-high"))["hooks"]["PostToolUse"][0]["matcher"].split("|")
    assert post == ["Edit", "Write", "MultiEdit", "NotebookEdit"]


def test_pre_tool_use_timeout_outlasts_the_guards_own_deadline(rendered):
    from guard import hook
    from guard.config import load_config

    repo = rendered("full-high")
    hooks = settings_of(repo)["hooks"]
    assert hooks["PreToolUse"][0]["hooks"][0]["timeout"] > hook.DEADLINE_S
    assert hooks["Stop"][0]["hooks"][0]["timeout"] > load_config(repo).stop.cap_s
    assert hooks["PostToolUse"][0]["hooks"][0]["timeout"] >= 5


# ---- the shims ------------------------------------------------------------------------------------


def handler(repo: Path, event: str) -> list[str]:
    """The argv Claude Code spawns for an exec-form hook: placeholders replaced as plain strings."""
    (h,) = settings_of(repo)["hooks"][event][0]["hooks"]
    return [s.replace("${CLAUDE_PROJECT_DIR}", str(repo)) for s in (h["command"], *h["args"])]


def call(tool: str, cwd: Path, **tool_input) -> str:
    return json.dumps(
        {
            "session_id": "t7",
            "hook_event_name": "PreToolUse",
            "cwd": str(cwd),
            "tool_name": tool,
            "tool_input": tool_input,
        }
    )


def spawn(
    argv: list[str], stdin: str, *, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, input=stdin, cwd=cwd, env=env, text=True, capture_output=True, timeout=60, check=False)


def test_shims_are_executable_and_call_the_guard(rendered):
    repo = rendered("full-high")
    manifest = Manifest.load(repo)
    for name in SHIMS.values():
        rel = f".claude/hooks/{name}.sh"
        assert manifest.files[rel].kind == "owned" and manifest.files[rel].mode == "755", rel
        assert os.access(repo / rel, os.X_OK), rel
        text = (repo / rel).read_text()
        assert text.startswith("#!/bin/sh\n")
        assert f'tools/guard/hook.py" {name}' in text and "exec " in text
        assert "--no-project" in text and "-I -S" in text  # no project venv, no site-packages: stdlib only
    assert manifest.files[".claude/settings.json"].kind == "owned"
    assert manifest.files[".rekha/roles.toml"].kind == "owned"
    assert manifest.files["tools/guard/stack.toml"].kind == "owned"


def test_exec_form_runs_the_guard_from_a_folder_with_spaces(odd):
    """The `odd` sample lives in `shop (odd) 2`: the hook must still find and run the guard."""
    assert " " in str(odd)
    pre = handler(odd, "PreToolUse")
    blocked = spawn(pre, call("Read", odd, file_path=str(odd / ".env")), cwd=odd)
    assert blocked.returncode == 2 and "R-SECRETS broken" in blocked.stderr, blocked.stderr
    allowed = spawn(pre, call("Read", odd, file_path=str(odd / "AGENTS.md")), cwd=odd)
    assert allowed.returncode == 0 and allowed.stdout == "", allowed.stderr
    pushed = spawn(pre, call("Bash", odd, command="git push --force origin task-1"), cwd=odd)
    assert pushed.returncode == 2 and "R-GIT broken" in pushed.stderr, pushed.stderr
    post = spawn(handler(odd, "PostToolUse"), call("Edit", odd, file_path=str(odd / "AGENTS.md")), cwd=odd)
    assert post.returncode == 0
    stop = spawn(handler(odd, "Stop"), json.dumps({"session_id": "t7", "stop_hook_active": True}), cwd=odd)
    assert stop.returncode == 0


def test_the_shim_runs_from_any_working_folder(rendered, tmp_path):
    repo = rendered("full-high")
    done = spawn(handler(repo, "PreToolUse"), call("Read", repo, file_path=str(repo / ".env.local")), cwd=tmp_path)
    assert done.returncode == 2 and "R-SECRETS broken" in done.stderr


def shim_without_uv(repo: Path, tmp_path: Path, name: str) -> tuple[Path, dict[str, str]]:
    """A copy of the shim whose fixed uv folders point nowhere, and an environment with no uv on PATH."""
    text = (repo / f".claude/hooks/{name}.sh").read_text()
    for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
        assert folder in text, folder
        text = text.replace(folder, str(tmp_path / "nowhere"))
    copy = tmp_path / "repo/.claude/hooks" / f"{name}.sh"
    copy.parent.mkdir(parents=True)
    copy.write_text(text)
    copy.chmod(0o755)
    return copy, {"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path / "home")}


def test_pre_tool_shim_blocks_when_uv_is_missing(rendered, tmp_path):
    shim, env = shim_without_uv(rendered("full-high"), tmp_path, "pre-tool-use")
    done = spawn(["/bin/sh", str(shim)], call("Read", tmp_path, file_path="README.md"), cwd=tmp_path, env=env)
    assert done.returncode == 2
    assert "uv" in done.stderr and "https://docs.astral.sh/uv/" in done.stderr and "blocked" in done.stderr


@pytest.mark.parametrize("name", ["post-tool-use", "stop"])
def test_stop_and_format_shims_do_not_block_when_uv_is_missing(rendered, tmp_path, name):
    shim, env = shim_without_uv(rendered("full-high"), tmp_path, name)
    done = spawn(["/bin/sh", str(shim)], json.dumps({"session_id": "t7"}), cwd=tmp_path, env=env)
    assert done.returncode == 0 and done.stdout == ""


def test_the_shim_finds_uv_in_the_home_folder(rendered, tmp_path):
    """Claude Code's PATH may lack ~/.local/bin, where uv's installer puts it."""
    uv = shutil.which("uv")
    assert uv
    repo = rendered("full-high")
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/uv").symlink_to(uv)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home)}
    done = spawn(handler(repo, "PreToolUse"), call("Read", repo, file_path=str(repo / ".env")), cwd=repo, env=env)
    assert done.returncode == 2 and "R-SECRETS broken" in done.stderr, done.stderr


def test_a_pre_tool_use_call_through_the_shim_is_quick(rendered):
    repo = rendered("full-high")
    pre = handler(repo, "PreToolUse")
    times = []
    for _ in range(5):
        started = time.monotonic()
        spawn(pre, call("Read", repo, file_path=str(repo / "AGENTS.md")), cwd=repo)
        times.append(time.monotonic() - started)
    assert statistics.median(times) < 1.0, times


# ---- stack.toml, verify, Makefile -----------------------------------------------------------------


def matching_files(files: list[str], globs: list[str]) -> list[str]:
    from guard import paths

    return [f for f in files if paths.matching_rel(f, tuple(globs), ignore_case=False)]


def test_stack_toml_loads_and_names_real_files(rendered):
    from guard.config import load_config

    for name in ("min-low", "full-high"):
        repo = rendered(name)
        stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
        assert stack["schema_version"] == 1
        assert stack["stop"]["command"] == ["make", "verify-fast"]
        assert set(stack["dep"]["add"]) == {"pypi", "npm"}
        for argv in stack["dep"]["add"].values():
            assert "{name}" in " ".join(argv) and "{version}" in " ".join(argv)
        cfg = load_config(repo)  # the guard reads both files without an error
        files = [p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file()]
        hits = functools.partial(matching_files, files)
        assert hits(stack["migrations"]["globs"]) == ["backend/modules/accounts/migrations/0001_initial.py"]
        assert "frontend/src/app/routeTree.gen.ts" in hits(stack["generated"]["globs"])
        assert "backend/modules/accounts/role_screens.json" in hits(stack["generated"]["globs"])
        assert len(hits(stack["tests"]["globs"])) > 5
        assert hits(stack["production"]["paths"]) == ["backend/config/settings/production.py"]
        for dep_file in ("pyproject.toml", "package.json", "frontend/package.json", "pnpm-workspace.yaml"):
            assert dep_file in stack["dep"]["files"] and (repo / dep_file).is_file(), dep_file
        assert cfg.stop.command == ("make", "verify-fast") and "make" in (repo / "Makefile").read_text()


def test_guard_tests_are_a_verify_step(rendered):
    for name in ("min-low", "full-high"):
        steps = tomllib.loads((rendered(name) / "tools/verify_steps.toml").read_text())["step"]
        (step,) = [s for s in steps if s["id"] == "guard-tests"]
        assert step["run"][:3] == ["uv", "run", "pytest"] and "tools/guard/tests" in step["run"]
        assert set(step["levels"]) == {"verify", "full"}  # not fast: the Stop hook's 60 s
        assert "tools/guard/**" in step["paths"] and ".rekha/roles.toml" in step["paths"]


def test_make_agent_and_add_dep_call_the_wrappers(rendered):
    repo = rendered("full-high")
    agent = subprocess.run(["make", "-n", "agent"], cwd=repo, text=True, capture_output=True, check=False)
    assert agent.returncode == 0 and "tools/guard/wrappers/agent_session.py" in agent.stdout
    assert "not installed yet" not in agent.stdout
    add = subprocess.run(
        ["make", "-n", "add-dep", "ECO=pypi", "NAME=attrs", "DECISION=0002"],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert add.returncode == 0
    assert 'tools/guard/wrappers/add_dep.py pypi "attrs" --decision 0002' in add.stdout
    assert "not installed yet" not in add.stdout
