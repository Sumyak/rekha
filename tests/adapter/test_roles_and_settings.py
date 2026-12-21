"""Plan 04 T7: .rekha/roles.toml, .claude/settings.json, the hook shims, tools/guard/stack.toml and the
role-split check, as the django-react pack and the Claude adapter render them.

The settings are checked against docs/research/claude-code-facts.md: every key, event, field and tool
name they use must be one the facts file records from the Claude Code docs. The shims are run the way
Claude Code runs an exec-form hook: `${CLAUDE_PROJECT_DIR}` replaced as plain text, no shell."""

from __future__ import annotations

import fnmatch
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
    "~/.claude.json",
    "~/.git-credentials",
    "~/.netrc",
    "~/.npmrc",
    "~/.pypirc",
    "~/.docker/config.json",
    # R064: where a database client or a hosting CLI keeps its login
    "~/.pgpass",
    "~/.pg_service.conf",
    "~/.netrc.gpg",
    "~/.railway/**",
    "~/.fly/**",
    "~/.render/**",
    "~/.supabase/**",
    "~/Library/Application Support/com.vercel.cli/**",
    "~/.local/share/com.vercel.cli/**",
    "~/.now/**",
]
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
BUILDER_ALLOW = [
    "Edit(/**)",
    "Bash(make *)",
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git log *)",
    "Bash(git show *)",
    "Bash(git switch *)",
    "Bash(git worktree add *)",  # the task skill's worktree per task (the second try: refused, so it stopped)
    "Bash(git fetch *)",
    "Bash(git add *)",
    "Bash(git commit *)",
    "Bash(tools/guard/wrappers/push.py *)",
    "Bash(python3 tools/guard/wrappers/push.py *)",
    "Bash(tools/guard/wrappers/accept_edit.py *)",
    "Bash(python3 tools/guard/wrappers/accept_edit.py *)",
    "Bash(tools/guard/wrappers/merge.py *)",
    "Bash(python3 tools/guard/wrappers/merge.py *)",
    "Bash(tools/guard/wrappers/prompt_live.py *)",
    "Bash(python3 tools/guard/wrappers/prompt_live.py *)",
    "Bash(gh pr create *)",
    "Bash(gh pr view *)",
    "Bash(gh pr list *)",
    "Bash(gh pr checks *)",
    "Bash(gh issue list *)",  # work comes from GitHub issues (D1): read them, write none
    "Bash(gh issue view *)",
]
# R034: these need the owner's decision (`--decision NNNN`), which the wrapper checks, so they run
# with no popup. push.py needs none: pushing a branch is in the builder's `can`. prod_query.py is off
# (R057): no role lists it and settings deny it at every level.
GRANTED_WRAPPERS = ["accept_edit", "merge", "prompt_live"]
PROD_QUERY_DENY = "Bash(*tools/guard/wrappers/prod_query.py*)"
# R034: what still waits for a click at Low (the guard's own files and the agent's permission settings);
# Medium and up, all of GUARD_FILES.
CLICK_LOW = ["tools/guard/**", ".claude/settings*.json", ".claude/hooks/**", ".rekha/**"]
FIELDS = ("reads_untrusted", "holds", "can", "tools", "deny_read", "network", "task_source")
SHIMS = {
    "PreToolUse": "pre-tool-use",
    "PreSkillShellCommand": "pre-tool-use",
    "PostToolUse": "post-tool-use",
    "Stop": "stop",
}
BLOCKING = ("PreToolUse", "PreSkillShellCommand")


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
    assert list(data["role"]) == ["builder", "reviewer", "releaser"]  # High: no QA agent in v0 (PQ7), no prod reader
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


def test_production_reader_absent_at_every_level(rendered, tmp_path):
    """R057: today's reader is off at every level; plan 09 writes the new one as a program (its Task 2)."""
    for repo in (rendered("min-low"), variant(tmp_path, "medium", B1="medium"), rendered("full-high")):
        assert "production_reader" not in roles_of(repo)["role"], repo.name


def test_no_role_lists_prod_query(rendered):
    """R057: neither core/role_tools.toml nor any rendered .rekha/roles.toml gives a role prod_query.py."""
    source = tomllib.loads((rekha.CORE / "role_tools.toml").read_text())
    assert "production_reader" not in source["role"]
    assert not [(name, t) for name, role in source["role"].items() for t in role["tools"] if "prod_query" in t]
    for profile in ("min-low", "mid-medium", "full-high"):
        repo = rendered(profile)
        listed = [
            (name, t) for name, role in roles_of(repo)["role"].items() for t in role["tools"] if "prod_query" in t
        ]
        assert listed == [], profile
        assert "prod_query" not in json.dumps(settings_of(repo)["permissions"]["allow"]), profile


def test_no_qa_agent_role_in_v0(rendered, tmp_path):
    # PQ7 (plan 08 T2): the QA agent waits for v0.1, so no level writes its role (it was opt-in at Medium and on at
    # High). Its row in core/role_tools.toml stays for v0.1, still scratch-folder only.
    assert "qa_agent" not in roles_of(rendered("min-low"))["role"]
    assert "qa_agent" not in roles_of(variant(tmp_path, "medium", B1="medium"))["role"]
    assert "qa_agent" not in roles_of(rendered("full-high"))["role"]
    from rekha import context

    ns = {"answers": {}, "flags": {}, "strictness": "high", "derived": {"qa_agent": "on", "prod_access": "none"}}
    ns["github_checks"] = True
    assert all("rekha-qa" in t or t in ("Read", "Grep", "Glob") for t in context.role_tools(ns)["qa_agent"])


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
            if "/" not in glob:
                # `.env*` alone matches at any depth, but only under the folder the session is in;
                # `//**/.env*` is anywhere on the disk, as the guard's own R-SECRETS reads it (F41)
                assert f"Read(//**/{glob})" in deny and f"Edit(//**/{glob})" in deny, glob
                assert f"Read(**/{glob})" not in deny, "the same rule as the bare name (F41)"


def test_settings_allow_equals_builder_tools(rendered):
    for name in ("min-low", "full-high"):
        repo = rendered(name)
        assert settings_of(repo)["permissions"]["allow"] == roles_of(repo)["role"]["builder"]["tools"]


def test_the_branch_commands_the_task_skill_gives_are_allowed(rendered):
    """The second try: the task skill asked for a branch and a worktree per task, and the allow list refused
    `git worktree add` and `git checkout -b`, so the session stopped. Every git command the skill tells the
    builder to run must match an allow rule."""
    import fnmatch

    repo = rendered("full-high")
    allow = settings_of(repo)["permissions"]["allow"]
    skill = (repo / ".claude/skills/task/SKILL.md").read_text()
    step1 = skill[skill.index("### 1.") : skill.index("### 2.")]
    commands = re.findall(r"`(git [^`]+)`", step1)
    assert any(c.startswith("git switch -c") for c in commands) and any(
        c.startswith("git worktree add") for c in commands
    ), commands
    # the guard takes a new worktree only beside the repo (R-GIT), so the skill's command names such a folder
    assert [c for c in commands if c.startswith("git worktree add")] == ["git worktree add ../<task-id> -b <task-id>"]
    patterns = [r[len("Bash(") : -1] for r in allow if r.startswith("Bash(")]
    for command in commands:
        assert any(fnmatch.fnmatchcase(command, p) for p in patterns), command


def test_builder_allow_list_is_narrow(rendered):
    allow = settings_of(rendered("full-high"))["permissions"]["allow"]
    assert allow == BUILDER_ALLOW  # pinned: any widening is a reviewed change to this list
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
    person = settings_of(rendered("full-high"))["permissions"]  # C2 = person
    assert "Bash(gh pr merge*)" in person["deny"]
    assert "Bash(*tools/guard/wrappers/merge.py*)" in person["deny"]
    for merger in ("agent", "agent-low-risk"):
        perms = settings_of(variant(tmp_path, f"merge-{merger}", base="full-high", C2=merger))["permissions"]
        assert "Bash(gh pr merge*)" not in perms["deny"]
        assert not [rule for rule in perms["deny"] if "merge.py" in rule]
        # R034: the wrapper checks the owner's decision, so no popup
        assert "Bash(tools/guard/wrappers/merge.py *)" in perms["allow"]
        assert not [rule for rule in perms.get("ask", []) if "merge" in rule]


def test_wrappers_that_need_a_decision_run_without_a_popup(rendered, tmp_path):
    """R034: the owner's yes is spoken and recorded as a decision the wrapper checks, so the wrappers are
    allowed and nothing asks for them; protect.py --apply stays the person's own command."""
    medium = variant(tmp_path, "medium", B1="medium")
    for name, repo in (("low", rendered("min-low")), ("medium", medium), ("high", rendered("full-high"))):
        perms = settings_of(repo)["permissions"]
        for wrapper in ["push", *GRANTED_WRAPPERS]:
            assert f"Bash(tools/guard/wrappers/{wrapper}.py *)" in perms["allow"], (name, wrapper)
            assert f"Bash(python3 tools/guard/wrappers/{wrapper}.py *)" in perms["allow"], (name, wrapper)
        assert not [rule for rule in perms.get("ask", []) if rule.startswith("Bash(")], name
        assert "Bash(*tools/guard/wrappers/protect.py*--apply*)" in perms["deny"], name
        assert not [rule for rule in perms["allow"] if "protect.py" in rule], name
        # R057: no production reads at any level, whatever a decision says (the wrapper refuses too)
        assert PROD_QUERY_DENY in perms["deny"], name
        assert not [rule for rule in perms["allow"] if "prod_query" in rule], name


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_settings_deny_prod_query_everywhere(rendered, profile):
    """R057: today's production reader is off until plan 09's reader is in: denied at every level, and the
    deny catches each way of running it."""
    deny = settings_of(rendered(profile))["permissions"]["deny"]
    assert PROD_QUERY_DENY in deny
    rule = re.compile(re.escape(PROD_QUERY_DENY[5:-1]).replace(r"\*", ".*"))
    for command in (
        "tools/guard/wrappers/prod_query.py --file q.sql",
        "python3 tools/guard/wrappers/prod_query.py --name open_orders",
        "./tools/guard/wrappers/prod_query.py",
        "uv run python tools/guard/wrappers/prod_query.py --file q.sql --decision 0007",
    ):
        assert rule.fullmatch(command), command


def test_a_wrapper_without_a_decision_says_to_ask_the_owner_in_chat(rendered, tmp_path):
    """R034: the refusal is the agent's instructions: ask in chat, record the words, pass the id."""
    repo = tmp_path / "repo"
    shutil.copytree(rendered("min-low"), repo)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    result = subprocess.run(
        [sys.executable, "-I", str(repo / "tools/guard/wrappers/accept_edit.py"), "tools/guard/config.toml"],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    for words in ("ask the owner in chat", "make decision NAME=", "--decision", "The owner's words"):
        assert words in result.stderr, (words, result.stderr)


@pytest.mark.parametrize(
    "command",
    [
        "make db-reset",
        "cd /x && make -s db-reset",
        "python3 tools/db_reset.py",
        "script -q /dev/null make db-reset",
        "docker compose down -v",
        "docker compose -p app-shop down --volumes",
        "docker volume rm app-shop_db-data",
        "docker system prune --volumes -f",
    ],
)
def test_settings_deny_every_way_to_delete_the_owners_local_database(rendered, command):
    """Review of try 3: `Bash(make *)` is allowed without a click, so `make db-reset` was too."""
    for name in ("min-low", "full-high"):
        deny = [r[5:-1] for r in settings_of(rendered(name))["permissions"]["deny"] if r.startswith("Bash(")]
        assert any(fnmatch.fnmatchcase(command, rule) for rule in deny), (name, command)
        for harmless in ("make verify", "make dev", "docker compose ps", "make decision NAME=x MODULES=repo"):
            assert not any(fnmatch.fnmatchcase(harmless, rule) for rule in deny), (name, harmless)


@pytest.mark.parametrize(
    "command",
    [
        "make health SEEN=1",
        "make SEEN=1 health",
        "SEEN=1 make health",
        "export SEEN=1 && make health",
        "uv run python -I tools/health/run.py --seen",
    ],
)
def test_settings_deny_the_owners_own_mark_on_health(rendered, command):
    """R056: `Bash(make *)` is allowed, so `make health SEEN=1` (the owner read what it lists) needs its own deny."""
    for name in ("min-low", "full-high"):
        deny = [r[5:-1] for r in settings_of(rendered(name))["permissions"]["deny"] if r.startswith("Bash(")]
        assert any(fnmatch.fnmatchcase(command, rule) for rule in deny), (name, command)
        for harmless in ("make health", "make health ONLY=dep-audit", "uv run python -I tools/health/run.py --json"):
            assert not any(fnmatch.fnmatchcase(harmless, rule) for rule in deny), (name, harmless)


@pytest.mark.parametrize(
    "command",
    [
        "make nightly-on",
        "make -s nightly-off",
        "uv run python -P tools/health/schedule.py on",
        "python3 tools/health/schedule.py off --root .",
        "cd tools/health && python3 schedule.py on",
        "cd tools/health && python3 schedule.py --weekly on",  # second review: the command last
        "cd tools/health && python3 schedule.py  off",
        "cd tools && python3 -m health.schedule on",
        "cd tools && python3 -c 'from health.schedule import main; main([\"on\"])'",
        "python3 -c 'import runpy; runpy.run_path(\"./schedule.py\")'",
        "cp x.plist ~/Library/LaunchAgents/",
        "launchctl bootstrap gui/501 ~/Library/LaunchAgents/x.plist",
        "crontab -",
        "echo '* * * * * x' | crontab -",
    ],
)
def test_settings_deny_agents_this_computers_scheduler(rendered, command):
    """R099: turning the night run on or off changes this computer's scheduler, outside the repo: the owner's, in a
    terminal (schedule.py refuses an agent too). `make nightly-status` stays open."""
    for name in ("min-low", "full-high"):
        settings = settings_of(rendered(name))["permissions"]["deny"]
        deny = [r[5:-1] for r in settings if r.startswith("Bash(")]
        assert any(fnmatch.fnmatchcase(command, rule) for rule in deny), (name, command)
        for harmless in (
            "make nightly-status",
            "make verify",
            "make health",
            "uv run pytest backend/modules/followups/tests/test_schedule.py",
            "uv run python backend/modules/followups/schedule.py",
            "uv run pytest tools/health/tests/test_schedule.py",
            "python backend/x/schedule.py --json",  # ends in "on"
            "python backend/x/schedule.py --dry-run --log-off",
        ):
            assert not any(fnmatch.fnmatchcase(harmless, rule) for rule in deny), (name, harmless)
        assert "Edit(~/Library/LaunchAgents/**)" in settings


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
            "Bash(git * --outp*)",
            "Bash(git * --upload-pack*)",
            "Bash(git add -f*)",
            "Bash(git add * --force*)",
            "Bash(git diff * --no-index*)",
            "Bash(gh * --repo*)",
            "Bash(make * --eval*)",
            "Bash(make -f*)",
            "Bash(make * -C*)",
            "Bash(make *SHELL=*)",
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


def test_guard_files_click_at_every_level(rendered, tmp_path):
    """R034: the only asks left are edits to the guard's own files and the agent's permission settings
    (Low: the guard, .claude/settings*.json, .claude/hooks and .rekha; Medium and up, section 05's list)."""
    asks = {
        "low": settings_of(rendered("min-low"))["permissions"].get("ask", []),
        "medium": settings_of(variant(tmp_path, "medium", B1="medium"))["permissions"].get("ask", []),
        "high": settings_of(rendered("full-high"))["permissions"].get("ask", []),
    }
    assert asks["low"] == [f"Edit(/{glob})" for glob in CLICK_LOW]
    for level in ("medium", "high"):
        assert asks[level] == [f"Edit(/{glob})" for glob in GUARD_FILES], level
    assert {"tools/guard/**", ".claude/**", ".rekha/**"} <= set(GUARD_FILES)  # it covers the Low list


def test_guard_config_clicks_for_guard_files_at_every_level(rendered, tmp_path):
    from guard.config import load_config

    low = load_config(rendered("min-low"))
    assert [(item.rule, item.paths, item.click) for item in low.ask] == [("R-GUARDS", tuple(CLICK_LOW), True)]
    for repo in (variant(tmp_path, "medium", B1="medium"), rendered("full-high")):
        items = {item.rule: item for item in load_config(repo).ask}
        assert items["R-GUARDS"].paths == tuple(GUARD_FILES) and items["R-GUARDS"].click
        # R034: make add-dep waits for a decision in the wrapper, not for a click
        assert not [item for item in load_config(repo).ask if "make add-dep" in item.commands]
        assert [item.rule for item in load_config(repo).ask if item.click] == ["R-GUARDS"]


def test_bypass_mode_is_off_at_high_only(rendered, tmp_path):
    """R035: at High, `--dangerously-skip-permissions` and the bypass mode can't start (F50)."""
    assert settings_of(rendered("full-high"))["permissions"]["disableBypassPermissionsMode"] == "disable"
    for repo in (rendered("min-low"), variant(tmp_path, "medium", B1="medium")):
        assert "disableBypassPermissionsMode" not in settings_of(repo)["permissions"]


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_auto_memory_is_off_at_every_level(rendered, profile):
    """R045: Claude Code's auto memory is machine-local, a second truth no teammate, agent or check sees, so the
    project settings switch it off (F52); what an agent learns goes into the repo instead."""
    assert settings_of(rendered(profile))["autoMemoryEnabled"] is False


def test_the_sandbox_is_left_to_the_project(rendered, odd, tmp_path):
    """R036: no sandbox key either way, so Claude Code's default (off) holds until the project turns it on."""
    for repo in (rendered("min-low"), variant(tmp_path, "medium", B1="medium"), rendered("full-high"), odd):
        text = (repo / ".claude/settings.json").read_text()
        assert "sandbox" not in text and "Sandbox" not in text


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
        assert set(settings) == {"autoMemoryEnabled", "permissions", "hooks"}  # auto memory: R045, plan 08 T11
        assert set(settings) <= names
        assert set(settings["permissions"]) <= {"allow", "ask", "deny", "disableBypassPermissionsMode"} <= names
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
            if event in BLOCKING:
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
    # a skill's injected shell commands don't pass PreToolUse (F46): the same guard checks them
    skill = settings_of(rendered("full-high"))["hooks"]["PreSkillShellCommand"][0]
    assert skill["matcher"].split("|") == ["Bash", "PowerShell"]
    assert skill["hooks"] == settings_of(rendered("full-high"))["hooks"]["PreToolUse"][0]["hooks"]


def test_pre_tool_use_timeout_outlasts_the_guards_own_deadline(rendered):
    from guard import hook
    from guard.config import load_config

    repo = rendered("full-high")
    hooks = settings_of(repo)["hooks"]
    # seconds (F45): above the guard's own deadlines, and not by a factor of 1000 (a milliseconds slip)
    assert hook.DEADLINE_S < hooks["PreToolUse"][0]["hooks"][0]["timeout"] <= 30
    assert hook.DEADLINE_S < hooks["PreSkillShellCommand"][0]["hooks"][0]["timeout"] <= 30
    assert load_config(repo).stop.cap_s < hooks["Stop"][0]["hooks"][0]["timeout"] <= 180
    assert 5 <= hooks["PostToolUse"][0]["hooks"][0]["timeout"] <= 30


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
        assert f'tools/guard/hook.py" {name}' in text
        assert "--no-project" in text and "-I -S" in text  # no project venv, no site-packages: stdlib only
        assert "--no-python-downloads" in text and "--offline" in text  # no network from a hook
        assert "\ncd / ||" in text and "unset VIRTUAL_ENV" in text  # no .venv found from the folder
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
    # uv keeps its Pythons under the real home; the shim never downloads one, so point uv at them.
    pythons = subprocess.run([uv, "python", "dir"], text=True, capture_output=True, check=True).stdout.strip()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "UV_PYTHON_INSTALL_DIR": pythons}
    done = spawn(handler(repo, "PreToolUse"), call("Read", repo, file_path=str(repo / ".env")), cwd=repo, env=env)
    assert done.returncode == 2 and "R-SECRETS broken" in done.stderr, done.stderr


def fake_uv(tmp_path: Path, code: int) -> dict[str, str]:
    """An environment whose only uv exits with `code`, the way uv fails when it can't find Python."""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(f"#!/bin/sh\necho 'error: uv failed' >&2\nexit {code}\n")
    (bin_dir / "uv").chmod(0o755)
    return {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path / "home")}


@pytest.mark.parametrize("code", [1, 2, 101])
def test_a_failing_guard_never_traps_the_agent_at_stop_or_after_an_edit(rendered, tmp_path, code):
    """A Stop hook's exit 2 keeps the agent from stopping; a broken guard must let it stop (pre-push and
    CI are the backstop), and PostToolUse never blocks."""
    repo = rendered("full-high")
    env = fake_uv(tmp_path, code)
    for event in ("Stop", "PostToolUse"):
        done = spawn(handler(repo, event), json.dumps({"session_id": "t7"}), cwd=repo, env=env)
        assert done.returncode == 0 and done.stdout == "", (event, done.stderr)


@pytest.mark.parametrize("code", [1, 101, 127])
def test_a_failing_guard_blocks_every_call(rendered, tmp_path, code):
    """Whatever exit the guard's runner fails with, PreToolUse blocks (exit 2) and says the fix."""
    repo = rendered("full-high")
    done = spawn(
        handler(repo, "PreToolUse"), call("Read", repo, file_path="README.md"), cwd=repo, env=fake_uv(tmp_path, code)
    )
    assert done.returncode == 2 and "didn't run" in done.stderr and "Fix:" in done.stderr, done.stderr


def test_a_missing_guard_blocks_the_call_and_lets_the_agent_stop(rendered, tmp_path):
    copy = tmp_path / "repo"
    shutil.copytree(rendered("full-high") / ".claude", copy / ".claude")
    pre = spawn(handler(copy, "PreToolUse"), call("Read", copy, file_path="README.md"), cwd=copy)
    assert pre.returncode == 2, pre.stderr
    stop = spawn(handler(copy, "Stop"), json.dumps({"session_id": "t7"}), cwd=copy)
    assert stop.returncode == 0, stop.stderr


def test_no_project_python_runs_in_the_hook(rendered, tmp_path):
    """The repo's .venv (an agent can write it, and git ignores it) never runs in the hook process: not
    found from the working folder, VIRTUAL_ENV, CONDA_PREFIX or PATH, so its .pth files don't run."""
    uv = shutil.which("uv")
    assert uv
    repo = tmp_path / "repo"
    shutil.copytree(rendered("full-high"), repo, ignore=shutil.ignore_patterns("node_modules", ".venv", "__pycache__"))
    version = json.loads((repo / ".rekha/profile.json").read_text())["versions"]["python"]
    made = subprocess.run([uv, "venv", "-q", "--python", version, str(repo / ".venv")], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    marker = tmp_path / "ran"
    (site,) = (repo / ".venv").glob("lib/python*/site-packages")
    (site / "zz_rekha_marker.pth").write_text(f"import os; open({str(marker)!r}, 'w').write('ran')\n")
    (repo / "json.py").write_text(f"open({str(marker)!r}, 'w').write('shadowed')\n")
    env = {
        "PATH": f"{repo / '.venv/bin'}:{Path(uv).parent}:/usr/bin:/bin",
        "HOME": os.environ.get("HOME", str(tmp_path)),
        "VIRTUAL_ENV": str(repo / ".venv"),
        "CONDA_PREFIX": str(repo / ".venv"),
        "PYTHONPATH": str(repo),
        "PYTHONSTARTUP": str(repo / "json.py"),
    }
    for event, payload in (("PreToolUse", call("Read", repo, file_path=str(repo / ".env"))), ("Stop", "{}")):
        done = spawn(handler(repo, event), payload, cwd=repo, env=env)
        assert not marker.exists(), (event, marker.read_text(), done.stderr)
    blocked = spawn(handler(repo, "PreToolUse"), call("Read", repo, file_path=str(repo / ".env")), cwd=repo, env=env)
    assert blocked.returncode == 2 and "R-SECRETS broken" in blocked.stderr, blocked.stderr


UV_IN_REPO = [
    "inside",
    "relative",
    "linked",
    "other-case",
    # 04-final: more spellings of the same folder
    "dot-dot",
    "extra-slashes",
    "linked-repo",
    "linked-other-case",
    "data-volume",
    "empty-entry",
    "dot-entry",
]


@pytest.mark.parametrize("where", UV_IN_REPO)
def test_a_uv_in_the_repo_never_runs_in_the_hook(rendered, tmp_path, where):
    """An agent can write repo/.venv/bin/uv (git ignores it): PATH is cleaned before uv is looked up,
    so neither that folder, a relative or empty entry (the working folder), nor any other spelling of
    it (a link from outside, `..`, another letter case, macOS's /System/Volumes/Data) finds it."""
    uv = shutil.which("uv")
    assert uv
    repo = tmp_path / "repo"
    shutil.copytree(rendered("full-high"), repo, ignore=shutil.ignore_patterns("node_modules", ".venv", "__pycache__"))
    marker = tmp_path / "ran"
    fake = repo / ".venv/bin/uv"
    fake.parent.mkdir(parents=True)
    fake.write_text(f"#!/bin/sh\necho ran > {marker}\nexit 0\n")
    fake.chmod(0o755)
    (tmp_path / "linked").symlink_to(repo / ".venv/bin")
    (tmp_path / "linked-repo").symlink_to(repo)
    (tmp_path / "linked-case").symlink_to(tmp_path / "REPO" / ".VENV" / "bin")
    other_case = tmp_path / "REPO" / ".venv/bin"  # the same folder on a case-insensitive disk (macOS)
    if where in ("other-case", "linked-other-case") and not other_case.is_dir():
        pytest.skip("this disk tells letter cases apart")
    data_volume = Path(f"/System/Volumes/Data{(repo / '.venv/bin').resolve()}")  # macOS: the same disk
    if where == "data-volume" and not data_volume.is_dir():
        pytest.skip("no /System/Volumes/Data here")
    entry = {
        "inside": str(repo / ".venv/bin"),
        "relative": ".venv/bin",
        "linked": str(tmp_path / "linked"),
        "other-case": str(other_case),
        "dot-dot": f"{tmp_path}/linked/../../repo/.venv/bin/../bin",
        "extra-slashes": f"{repo}//.venv///bin/",
        "linked-repo": str(tmp_path / "linked-repo" / ".venv/bin"),
        "linked-other-case": str(tmp_path / "linked-case"),
        "data-volume": str(data_volume),
        "empty-entry": "",
        "dot-entry": ".",
    }[where]
    cwd = fake.parent if where in ("empty-entry", "dot-entry") else repo
    env = {"PATH": f"{entry}:{Path(uv).parent}:/usr/bin:/bin", "HOME": os.environ.get("HOME", str(tmp_path))}
    for event, payload in (
        ("PreToolUse", call("Read", repo, file_path=str(repo / "README.md"))),
        ("PostToolUse", call("Edit", repo, file_path=str(repo / "README.md"))),
        ("Stop", json.dumps({"session_id": "t7", "stop_hook_active": True})),
    ):
        spawn(handler(repo, event), payload, cwd=cwd, env=env)
        assert not marker.exists(), (where, event)
    blocked = spawn(handler(repo, "PreToolUse"), call("Read", repo, file_path=str(repo / ".env")), cwd=cwd, env=env)
    assert blocked.returncode == 2 and "R-SECRETS broken" in blocked.stderr, blocked.stderr


def test_a_uv_found_only_in_the_repo_blocks(rendered, tmp_path):
    shim, env = shim_without_uv(rendered("full-high"), tmp_path, "pre-tool-use")
    repo = shim.parents[2]
    fake = repo / ".venv/bin/uv"
    fake.parent.mkdir(parents=True)
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    env = {**env, "PATH": str(repo / ".venv/bin")}
    done = spawn(["/bin/sh", str(shim)], call("Read", repo, file_path="README.md"), cwd=repo, env=env)
    assert done.returncode == 2 and "outside this repo" in done.stderr, done.stderr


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
        migrations = ["backend/modules/accounts/migrations/0001_initial.py"]
        if (repo / "backend/modules/core/later.py").exists():  # plan 08 T7: core's later-action table (jobs on)
            migrations.append("backend/modules/core/migrations/0001_initial.py")
        empty = [f for f in files if f.endswith("/migrations/__init__.py")]  # listed too (R071's review): no code there
        assert empty and all((repo / f).read_bytes() == b"" for f in empty)
        assert sorted(hits(stack["migrations"]["globs"])) == sorted([*migrations, *empty])
        assert "frontend/src/app/routeTree.gen.ts" in hits(stack["generated"]["globs"])
        assert "backend/modules/accounts/role_screens.json" in hits(stack["generated"]["globs"])
        assert len(hits(stack["tests"]["globs"])) > 5
        test_settings = set(hits(stack["tests"]["config"]))
        assert {"backend/conftest.py", "frontend/vitest.config.ts", "frontend/playwright.config.ts"} <= test_settings
        assert cfg.tests.config == tuple(stack["tests"]["config"])
        pyproject = tomllib.loads((repo / "pyproject.toml").read_text())
        assert "pytest" in pyproject["tool"] and cfg.tests.config_keys["**/pyproject.toml"] == ("tool.pytest",)
        for glob in cfg.tests.config_keys:
            assert hits([glob]), glob
        assert hits(stack["production"]["paths"]) == ["backend/config/settings/production.py"]
        for dep_file in ("pyproject.toml", "package.json", "frontend/package.json", "pnpm-workspace.yaml"):
            assert dep_file in stack["dep"]["files"] and (repo / dep_file).is_file(), dep_file
        assert cfg.stop.command == ("make", "verify-fast") and "make" in (repo / "Makefile").read_text()


SNAPSHOTS = "frontend/e2e/rules/__snapshots__/**"
LIVE = "backend/modules/ai/live.toml"


def test_menu_snapshots_and_live_ai_settings_are_generated(rendered):
    """The menu snapshots are written from the screen map (they arrive with the checks plan, so this
    holds whether or not they exist yet); live.toml only by the go-live wrapper (plan 04 review)."""
    from guard.config import load_config

    for name in ("min-low", "full-high"):
        rules = {glob: r for r in load_config(rendered(name)).generated if r.rule == "R-GEN" for glob in r.globs}
        assert rules[SNAPSHOTS].sources == (
            "frontend/src/app/nav.ts",
            "frontend/src/shared/roles.ts",
            "tools/screens.py",
            "tools/api.py",
        )
        assert (LIVE in rules) == (name == "full-high")  # only with AI (B4)
    live = {glob: r for r in load_config(rendered("full-high")).generated for glob in r.globs}[LIVE]
    assert live.sources == () and "tools/guard/wrappers/prompt_live.py" in live.fix

    repo = rendered("full-high")
    pre = handler(repo, "PreToolUse")
    snapshot = repo / "frontend/e2e/rules/__snapshots__/menu.owner.aria.yml"
    done = spawn(pre, call("Write", repo, file_path=str(snapshot), content="- link\n"), cwd=repo)
    assert done.returncode == 2 and "R-GEN broken in frontend/e2e/rules/__snapshots__/" in done.stderr
    done = spawn(pre, call("Edit", repo, file_path=str(repo / LIVE), old_string="[jobs]", new_string="x"), cwd=repo)
    assert done.returncode == 2 and f"R-GEN broken in {LIVE}" in done.stderr and "prompt_live.py" in done.stderr


# The settings files pytest finds by name, in its own order (pytest 9.2's CONFIG_LOADERS_BY_NAME).
PYTEST_SETTINGS = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")


def test_every_settings_file_pytest_reads_is_a_test_setting(rendered):
    """A new `pytest.toml` next to the tests can deselect them all (`addopts = "-k nothing"`), so each
    name pytest looks for, at the top and deeper down, is in [tests] config or config_keys."""
    from _pytest.config import findpaths

    from guard import paths
    from guard.config import load_config

    names = set(PYTEST_SETTINGS) | set(getattr(findpaths, "CONFIG_LOADERS_BY_NAME", ()))
    cfg = load_config(rendered("full-high"))
    globs = [*cfg.tests.config, *cfg.tests.config_keys]
    for name in sorted(names):
        for rel in (name, f"backend/{name}", f"backend/modules/accounts/tests/{name}"):
            assert paths.matching_rel(rel, globs, ignore_case=False), rel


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
    assert 'tools/guard/wrappers/add_dep.py "pypi" "attrs" --decision "0002"' in add.stdout
    assert "not installed yet" not in add.stdout
