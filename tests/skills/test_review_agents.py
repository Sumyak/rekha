"""The review agents (plan 05 T6). Plan 08 T2: four in v0, since the design reviewer waits for v0.1 (PQ7; plan 05
T6's "all five" reads "all four"); and none says when it runs or names a critical module: those are setup facts, in
docs/facts.md › Reviewers and › Level (tests/core/test_facts.py)."""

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
NAMES = ["spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer"]
ALL_FOUR = set(NAMES)
RUN = "Run it when `docs/facts.md` › Reviewers says."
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
        ("mid-medium", ALL_FOUR),
        ("full-high", ALL_FOUR),
        ("high-no-h1", ALL_FOUR - {"safety-reviewer"}),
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
    assert "Read-only" in fm["description"] and fm["description"].strip('"').endswith(RUN)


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
def test_description_points_to_the_reviewers_fact_and_reads_the_same_at_every_level(name):
    # When each reviewer runs is a setup fact (docs/facts.md › Reviewers, in the level's own words): the agent's
    # file is the same at Medium and High.
    assert agent(name, "mid-medium") == agent(name, "full-high")
    assert front_matter(agent(name))["description"].strip('"').endswith(RUN)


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


def test_safety_reviewer_reviews_plans_where_the_reviewers_fact_says():
    # At High docs/facts.md › Reviewers says "also its plans, before building" (test_facts.py); the agent's file says
    # to do it where that fact says so, at every level.
    for variant in ("low-with-h1", "mid-medium", "full-high"):
        t = agent("safety-reviewer", variant)
        assert "Plans, before building" in t and "Where `docs/facts.md` › Reviewers says you also review plans" in t
    assert agent("safety-reviewer", "low-with-h1") == agent("safety-reviewer", "full-high")


def test_security_reviewer_names_no_critical_module():
    for variant in ("high-no-h1", "mid-medium", "full-high"):
        t = agent("security-reviewer", variant)
        assert "()" not in t and "orders" not in t and "payments" not in t
        assert "`docs/facts.md` › Level" in t


def test_how_you_work_points_at_the_documents_above_it():
    for name in NAMES:
        t = agent(name)
        assert t.index("## You check against") < t.index("Check against the repo's own documents, named above")


def test_security_reviewer_never_opens_secret_files():
    t = agent("security-reviewer")
    assert "Never open `.env` files" in t


def test_safety_reviewer_points_to_the_critical_modules_fact():
    t = agent("safety-reviewer")
    assert "`docs/facts.md` › Level" in t and "table test" in t and "orders" not in t


def test_security_reviewer_never_prints_a_secret_value():
    t = agent("security-reviewer")
    assert "never its value" in t


def test_migration_reviewer_has_the_four_checks_from_section_09():
    t = agent("migration-reviewer").lower()
    for part in ("safe", "reversib", "committed migration edited", "append-only", "trigger"):
        assert part in t, part


def test_the_design_reviewer_waits_for_v0_1():
    # PQ7: its template stays in the plugin for v0.1, unlisted: no files.toml entry and no row in the level table.
    assert (AGENTS / "design-reviewer.md.j2").is_file()
    assert not any(f["dest"] == ".claude/agents/design-reviewer.md" for f in FILES)
    levels = tomllib.loads((ROOT / "core/levels.toml").read_text())
    assert "design-reviewer" not in {r["name"] for r in levels["reviewer"]}


def test_migration_reviewer_names_the_append_only_rule_only_if_the_repo_has_it():
    t = agent("migration-reviewer")
    assert "R-APPEND" not in t and "the append-only rule, if this repo has one" in t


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
    for base, expected in (("min-low.json", {"spec-reviewer"}), ("full-high.json", ALL_FOUR)):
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


# --- plan 08 T12 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_reviewers_get_the_snapshot_and_the_freshness_line_and_stop_on_a_mismatch(name):
    t = agent(name)
    assert "freshness line" in t and "`make context CHECK=1`" in t
    assert "stale" in t and "stop" in t and "snapshot's header" in t
    assert "ask for a fresh one" in t


def test_spec_reviewer_flags_a_replaced_decision_and_reads_none_apply_yet_lines():
    t = agent("spec-reviewer")
    assert "replaced" in t and "none apply yet" in t and "whether it is true" in t
    assert "agent default" in t and "names a PR" in t


def test_safety_reviewer_checks_flows_and_rule_changes():
    t = agent("safety-reviewer")
    assert "`<feature>/workflow.py`" in t and "each step calls one lower `<module>/api.py` function" in t
    assert "idempotency key" in t and "last try" in t and "chains" in t
    assert "every way in has its cases" in t and "one public function" in t


def test_safety_reviewer_takes_the_give_up_outcome_as_add_workflow_writes_it():
    """Review: add-workflow step 4 follows facts › Decides (under decide, the give-up outcome is a labelled agent
    default), but the safety reviewer called anything but the owner's choice a finding, so every flow in a
    decide repo failed review. It now checks the outcome is written down, and that an ask-first part was asked."""
    t = agent("safety-reviewer")
    flow = next(line for line in t.splitlines() if "`<feature>/workflow.py`" in line)
    assert "owner's choice" not in flow
    assert "agent default" in flow and "spec page" in flow and "Ask first" in flow


def test_spec_reviewer_reads_replaced_decisions_from_what_it_can_see():
    """Review: a reviewer can't run `make context`; it reads the snapshot and the decision files."""
    t = agent("spec-reviewer")
    line = next(line for line in t.splitlines() if "replaced" in line)
    assert "`make context` shows" not in line and "snapshot" in line


def test_spec_reviewer_knows_which_words_need_the_owner():
    """R082: a label the builder chose is no invented behaviour; a text sent to people without its yes is a finding."""
    t = agent("spec-reviewer")
    line = next(x for x in t.splitlines() if x.startswith("- Words on a screen"))
    for words in ("label", "heading", "button", "help", "empty", "error", "loading", "status text"):
        assert words in line, words
    assert "not invented behaviour" in line and "no decision" in line
    assert "sent to people" in line and "`docs/facts.md` › Ask first" in line and "finding" in line
