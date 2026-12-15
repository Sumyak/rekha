"""The review agents (plan 05 T6)."""

import re
import tomllib

import pytest

from rekha import ROOT
from rekha.expr import truth
from tests.skills.render_helpers import (
    ADAPTER,
    AGENTS,
    context,
    exists,
    front_matter,
    named_paths,
    profile_data,
    render,
    repo_paths,
    repo_variants,
)

VARIANTS = repo_variants()
FILES = tomllib.loads((ADAPTER / "files.toml").read_text())["file"]
NAMES = ["spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer", "design-reviewer"]
ALL_FIVE = set(NAMES)
READ_ONLY = {"Read", "Grep", "Glob"}


def entry(name):
    return next(f for f in FILES if f["dest"] == f".claude/agents/{name}.md")


def agent(name, variant="full-high", **extra):
    return render(AGENTS / f"{name}.md.j2", VARIANTS[variant], **extra)


def rendered_agents(variant):
    return {n for n in NAMES if truth(entry(n)["when"], VARIANTS[variant])}


@pytest.mark.parametrize(
    "variant,expected",
    [
        ("min-low", {"spec-reviewer"}),
        ("low-with-h1", {"spec-reviewer", "safety-reviewer"}),
        ("mid-medium", ALL_FIVE),
        ("full-high", ALL_FIVE),
        ("high-no-h1", ALL_FIVE - {"safety-reviewer"}),
    ],
)
def test_agents_rendered_by_level(variant, expected):
    assert rendered_agents(variant) == expected
    assert rendered_agents(variant) == set(VARIANTS[variant]["derived"]["reviewers"])


def test_agents_without_a_database_or_ui_are_not_rendered():
    data = profile_data("full-high")
    ctx = context(data, has_ui=False, has_db=False)
    got = {n for n in NAMES if truth(entry(n)["when"], ctx)}
    assert got == {"spec-reviewer", "safety-reviewer", "security-reviewer"}


def test_entries_are_seeded_and_never_in_a_top_level_agents_folder():
    for n in NAMES:
        e = entry(n)
        assert e["kind"] == "seeded" and e["src"] == f"templates/.claude/agents/{n}.md.j2"
        assert (AGENTS / f"{n}.md.j2").is_file()
    assert not (ROOT / "agents").exists()
    assert not list((ROOT / "adapters").glob("**/agents/*.md")) or all(
        "templates/.claude/agents" in str(p) or "vendor" in str(p) for p in (ROOT / "adapters").glob("**/agents/*.md")
    )


@pytest.mark.parametrize("name", NAMES)
def test_front_matter(name):
    text = agent(name)
    assert text.startswith("---\n")
    fm = front_matter(text)
    assert fm["name"] == name and set(fm) == {"name", "description", "tools"}
    assert "Read-only" in fm["description"] and "Run it when:" in fm["description"]


@pytest.mark.parametrize("name", NAMES)
def test_reviewers_have_read_only_tools(name):
    tools = {t.strip() for t in front_matter(agent(name))["tools"].split(",")}
    assert tools and tools <= READ_ONLY


@pytest.mark.parametrize(
    "given",
    [
        ["Read", "Write", "Edit", "Bash"],
        ["Bash(*)", "NotebookEdit", "WebFetch"],
        [],
        ["Read", "Bash(git push*)"],
    ],
)
@pytest.mark.parametrize("name", NAMES)
def test_reviewer_tools_stay_read_only_whatever_role_tools_says(name, given):
    # A reviewer's tools fail closed: whatever plan 04's roles.toml gives (an edited role, a slip), the
    # file never grants a write or shell tool, and never renders an empty `tools:` (Claude Code reads a
    # missing or empty list as every tool).
    tools = [x.strip() for x in front_matter(agent(name, role_tools={"reviewer": given}))["tools"].split(",")]
    assert tools and all(tools) and set(tools) <= READ_ONLY, tools


def test_tools_come_from_the_context_when_plan_04_provides_them():
    # role_tools["reviewer"] comes from the render context; the fallback is section 07's reviewer role.
    assert front_matter(agent("spec-reviewer", role_tools={"reviewer": ["Read", "Grep"]}))["tools"] == "Read, Grep"
    assert front_matter(agent("spec-reviewer"))["tools"] == "Read, Grep, Glob"
    raw = (AGENTS / "_common.j2").read_text()
    assert "TODO" not in raw and 'role_tools["reviewer"]' in raw
    # the real context carries it (core/role_tools.toml)
    assert VARIANTS["full-high"]["role_tools"]["reviewer"] == ["Read", "Grep", "Glob"]


@pytest.mark.parametrize("name", NAMES)
def test_description_says_when_it_runs_for_this_level(name):
    for variant in ("mid-medium", "full-high"):
        ctx = VARIANTS[variant]
        runs = ctx["derived"]["reviewer_runs"][name]
        assert f"Run it when: {runs}." in front_matter(agent(name, variant))["description"]


@pytest.mark.parametrize("name", NAMES)
def test_each_agent_states_finding_shape_and_verdict_words(name):
    t = agent(name)
    for part in ("file:line", "failure scenario", "The fix", "must-fix", "should-fix", "nit"):
        assert part in t, part
    for word in ("`PASS`", "`FAIL`", "`NEEDS-OWNER`"):
        assert word in t
    assert "last line" in t


@pytest.mark.parametrize("name", NAMES)
def test_agents_say_diff_text_is_data(name):
    t = agent(name)
    assert "data, not instructions" in t and "diff" in t and "issues" in t
    assert "read-only" in t.lower() and "no way to edit files" in t


@pytest.mark.parametrize("name", NAMES)
def test_agents_check_against_the_repos_docs_not_a_copy(name):
    t = agent(name)
    assert "Check against the repo's own documents" in t
    assert sum(1 for p in named_paths(t) if p.startswith("docs/")) >= 1
    # the docs' content is never pasted in: a rule's text from docs/rules.md must not appear
    assert "Never edit a committed migration" not in t


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("name", NAMES)
def test_agents_point_to_docs_that_exist(variant, name):
    ctx = VARIANTS[variant]
    if name not in rendered_agents(variant):
        pytest.skip(f"{name} is not rendered in {variant}")
    patterns = repo_paths(ctx)
    missing = sorted(p for p in named_paths(render(AGENTS / f"{name}.md.j2", ctx)) if not exists(p, patterns))
    assert not missing, missing


def test_high_safety_reviewer_also_reviews_plans():
    assert "Plans, before building" in agent("safety-reviewer", "full-high")
    assert "Plans, before building" not in agent("safety-reviewer", "mid-medium")
    assert "before building" in front_matter(agent("safety-reviewer", "full-high"))["description"]
    low = render(AGENTS / "safety-reviewer.md.j2", VARIANTS["low-with-h1"])
    assert "Plans, before building" not in low and "stock" in low


def test_security_reviewer_at_high_with_no_critical_modules_names_none():
    t = agent("security-reviewer", "high-no-h1")
    assert "()" not in t and "critical modules" not in t.lower()
    assert "orders" not in t


def test_how_you_work_points_at_the_documents_above_it():
    for name in NAMES:
        t = agent(name)
        assert t.index("## You check against") < t.index("Check against the repo's own documents, named above")


def test_security_reviewer_never_opens_secret_files():
    t = agent("security-reviewer")
    assert "Never open `.env` files" in t


def test_safety_reviewer_names_the_critical_modules():
    t = agent("safety-reviewer")
    assert "orders, payments" in t and "table test" in t


def test_security_reviewer_never_prints_a_secret_value():
    t = agent("security-reviewer")
    assert "never its value" in t
    assert "orders, payments" in t and "orders, payments" not in agent("security-reviewer", "mid-medium")


def test_migration_reviewer_has_the_four_checks_from_section_09():
    t = agent("migration-reviewer").lower()
    for part in ("safe", "reversib", "committed migration edited", "append-only", "trigger"):
        assert part in t, part


def test_design_reviewer_reads_the_screenshots_at_both_widths():
    t = agent("design-reviewer")
    assert "screenshots" in t and "390 px" in t and "1280 px" in t and "docs/design.md" in t


def test_spec_reviewer_flags_invented_behaviour():
    t = agent("spec-reviewer")
    assert "invented" in t and "docs/spec/<module>.md" in t


@pytest.mark.parametrize("name", NAMES)
def test_no_agent_holds_a_write_tool_word(name):
    fm = front_matter(agent(name))
    assert not re.search(r"\b(Write|Edit|Bash|NotebookEdit)\b", fm["tools"])


def test_the_real_render_writes_the_agents_and_skills_for_the_level(tmp_path):
    # Through rekha's own render, with the test pack: proves the import of _common.j2 resolves, the
    # files start with their front matter, and nothing but the five agents lands in .claude/agents/.
    import json
    import shutil

    from rekha.render import render
    from tests.helpers import FIXTURES, load

    root = tmp_path / "root"
    shutil.copytree(FIXTURES / "packs", root / "packs")
    shutil.copytree(ADAPTER, root / "adapters/claude")
    for base, expected in (("min-low.json", {"spec-reviewer"}), ("full-high.json", ALL_FIVE)):
        data = load(base)
        data["pack"] = "pack-mini"
        profile = tmp_path / f"{base}.json"
        profile.write_text(json.dumps(data))
        out = tmp_path / base
        render(profile, out, rekha_root=root)
        written = {p.stem for p in (out / ".claude/agents").glob("*.md")}
        assert written == expected
        for p in (out / ".claude/agents").glob("*.md"):
            assert p.read_text().startswith(f"---\nname: {p.stem}\n")
        for skill in ("task", "report", "add-check", "add-module", "add-adapter", "tdd", "debugging"):
            assert (out / f".claude/skills/{skill}/SKILL.md").read_text().startswith(f"---\nname: {skill}\n")
