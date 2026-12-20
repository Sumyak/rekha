"""`role_tools` in the render context: the tools of each agent role written for a profile (plan 04 T7).
Plan 05's review and QA agents read it; the Claude adapter turns the builder's into permissions.allow."""

import json
import re
import tomllib

import pytest

import rekha
from rekha import context
from rekha.context import build_context
from rekha.pack import load_pack
from rekha.profile import load_profile
from tests.core.test_render import FIXTURES
from tests.helpers import with_answers

NS = {"answers": {}, "flags": {}, "strictness": "low", "derived": {"qa_agent": "off", "prod_access": "none"}}
NS["github_checks"] = True
REAL = (rekha.CORE / "role_tools.toml").read_text()


def ctx_for(name: str, tmp_path, **answers):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(with_answers(name, **answers)))
    return build_context(load_profile(path), load_pack(FIXTURES, "pack-mini"))


def with_file(monkeypatch, tmp_path, text: str) -> None:
    fake = tmp_path / "core"
    fake.mkdir(exist_ok=True)
    (fake / "role_tools.toml").write_text(text)
    monkeypatch.setattr(context, "CORE", fake)


def test_roles_written_follow_the_profile(tmp_path):
    high = ctx_for("full-high.json", tmp_path)["role_tools"]
    assert list(high) == [
        "builder",
        "reviewer",
        "releaser",
    ]  # no QA agent in v0 (PQ7), no production reader, no chat bot
    low = ctx_for("min-low.json", tmp_path)["role_tools"]
    assert list(low) == ["builder", "reviewer", "releaser"]  # QA off at Low; no production reader anywhere (R057)
    assert "chat_bot" in ctx_for("min-low.json", tmp_path, E7=True)["role_tools"]
    assert "qa_agent" not in ctx_for("min-low.json", tmp_path, B1="medium")["role_tools"]  # PQ7: off at every level
    assert "qa_agent" in context.role_tools(NS | {"derived": NS["derived"] | {"qa_agent": "on"}})  # v0.1 turns it on


def test_the_reviewer_and_chat_bot_only_read():
    tools = context.role_tools(NS | {"answers": {"E7": True}})
    assert tools["reviewer"] == ["Read", "Grep", "Glob"] and tools["chat_bot"] == ["Read", "Grep", "Glob"]


@pytest.mark.parametrize(
    "bad",
    ["", "tools = []", "tools = 'Read'", "tools = [1]", 'tools = ["Read", ""]', 'tools = ["Read", "Write"]',
     'tools = ["Read", "Bash(make *)"]', 'tools = ["Read", "Edit(/**)"]'],
)  # fmt: skip
def test_a_missing_malformed_or_widened_reviewer_fails_closed_to_read_grep_glob(monkeypatch, tmp_path, bad):
    assert tomllib.loads(REAL)["role"]["reviewer"]["tools"] == ["Read", "Grep", "Glob"]
    text = REAL.replace('[role.reviewer]\ntools = ["Read", "Grep", "Glob"]', f"[role.reviewer]\n{bad}")
    assert text != REAL
    with_file(monkeypatch, tmp_path, text)
    assert context.role_tools(NS)["reviewer"] == ["Read", "Grep", "Glob"], bad


def test_a_missing_reviewer_entry_is_still_written_read_only(monkeypatch, tmp_path):
    text = REAL.replace('[role.reviewer]\ntools = ["Read", "Grep", "Glob"]\n', "")
    assert "[role.reviewer]" not in text
    with_file(monkeypatch, tmp_path, text)
    assert context.role_tools(NS)["reviewer"] == ["Read", "Grep", "Glob"]


def test_a_widened_chat_bot_fails_closed_too(monkeypatch, tmp_path):
    old = '[role.chat_bot]\nwhen = "answers.E7 | default(false)"\ntools = ["Read", "Grep", "Glob"]'
    text = REAL.replace(old, old.replace('["Read", "Grep", "Glob"]', '["Read", "Bash"]'))
    assert text != REAL
    with_file(monkeypatch, tmp_path, text)
    assert context.role_tools(NS | {"answers": {"E7": True}})["chat_bot"] == ["Read", "Grep", "Glob"]


@pytest.mark.parametrize("bad", ["tools = []", "tools = 'Edit(/**)'", "tools = [1]"])
def test_a_malformed_builder_is_an_error_not_an_empty_allow_list(monkeypatch, tmp_path, bad):
    start = REAL.index("[role.builder]")
    end = REAL.index("[role.reviewer]")
    with_file(monkeypatch, tmp_path, REAL[:start] + f"[role.builder]\n{bad}\n\n" + REAL[end:])
    with pytest.raises(ValueError, match="role_tools.toml.*builder"):
        context.role_tools(NS)


def test_the_builder_has_no_merge_force_or_raw_install_in_its_allow_list(tmp_path):
    tools = ctx_for("full-high.json", tmp_path)["role_tools"]["builder"]
    joined = " ".join(tools)
    for word in (
        "gh pr merge",
        "push --force",
        "pip install",
        "uv add",
        "pnpm add",
        "npm install",
        "rm ",
        "protect.py",
    ):
        assert word not in joined
    assert "Bash(git push" not in joined  # pushes go through the push wrapper
    # R034: the wrappers that need the owner's decision are allowed (each refuses without one); push.py
    # needs none (pushing a branch is in the builder's `can`). prod_query.py is off (R057).
    wrappers = {re.sub(r".*wrappers/(\w+)\.py.*", r"\1", t) for t in tools if "wrappers/" in t}
    assert wrappers == {"push", "accept_edit", "merge", "prompt_live"}
    assert "Edit(/**)" in tools and "Read" not in tools and "Edit" not in tools  # edits stay in the project


def test_every_tool_rule_is_one_claude_code_reads():
    """Write, Grep and Glob path rules never match, and `//` is only for file paths (facts F32, F36)."""
    for name, role in tomllib.loads(REAL)["role"].items():
        for tool in role["tools"]:
            head = tool.split("(")[0]
            assert head in {"Read", "Grep", "Glob", "Edit", "Bash"}, (name, tool)
            if head == "Bash":
                assert "//" not in tool, (name, tool)
            if "(" in tool:
                assert head in {"Edit", "Bash"}, (name, tool)


def test_the_builder_reads_issues_when_work_comes_from_github_issues(tmp_path):
    """AGENTS.md says work comes from GitHub issues (D1), so listing and reading them is allowed; the try's
    agents were denied `gh issue list` twice. Nothing that writes to an issue is."""
    builder = ctx_for("min-low.json", tmp_path)["role_tools"]["builder"]
    assert {"Bash(gh issue list *)", "Bash(gh issue view *)"} <= set(builder)
    assert not [t for t in builder if t.startswith("Bash(gh issue") and "list" not in t and "view" not in t]
    elsewhere = context.role_tools(NS | {"answers": {"D1": "linear"}})["builder"]
    assert not [t for t in elsewhere if "gh issue" in t]


def test_the_builder_brings_main_up_to_date_only_where_it_merges_on_this_computer():
    """R086: `make merge` runs on main as it is on GitHub, so the agent that runs it may pull; nobody else may."""
    pull = "Bash(git pull --ff-only)"
    for checks, merges, may in ((False, "agent", True), (False, "person", False), (True, "agent", False)):
        ns = NS | {"github_checks": checks, "answers": {"C2": merges}}
        assert (pull in context.role_tools(ns)["builder"]) is may, (checks, merges)
