"""The approval flow (R034) and the review-note items for plan 05, as the rendered skills say them.

A risky step needs the owner's yes: ask in chat, record the words with `make decision`, pass
`--decision`. These tests read the skills as a repo gets them and check the names against the
guard's real wrappers and the pack's real Makefile.
"""

import re

import pytest

from rekha import ROOT
from tests.skills.render_helpers import (
    FULL,
    MAKE_ARGS,
    context,
    exists,
    make_calls,
    profile_data,
    repo_paths,
    repo_variants,
    skill_text,
)

VARIANTS = repo_variants()
WRAPPERS = ROOT / "core/guard/wrappers"
WEB_TEXT = "isn't the owner's yes"  # the one line every risky skill carries
# skill -> (variants it renders in, what its yes must name on `- What changed:`)
RISKY = {
    "task": (
        sorted(VARIANTS),
        ["real path", "the command on the ask-first list", "`make add-dep ECO=<eco> NAME=<package>`"],
    ),
    "add-check": (sorted(VARIANTS), ["`accept_edit.py`", "real path"]),
    "add-module": (sorted(VARIANTS), ["real path"]),
    "add-adapter": (sorted(VARIANTS), ["`make add-dep ECO=<eco> NAME=<package>`", "`DECISION=<id>`"]),
    "add-migration": (["mid-medium", "full-high", "high-no-h1"], ["real path", "migration"]),
    "add-ai-job": (["mid-medium", "full-high", "high-no-h1"], ["`prompt_live.py`", "`--decision <id>`"]),
}
CASES = [(skill, v) for skill, (variants, _) in RISKY.items() for v in variants]


def text(skill, variant):
    return skill_text(skill, VARIANTS[variant])


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_each_risky_skill_teaches_the_spoken_approval(skill, variant):
    t = text(skill, variant)
    assert "make decision NAME=" in t, "ask in chat, then record the owner's words with make decision"
    assert "--decision" in t
    assert "`- The owner's words:`" in t and "`- What changed:`" in t
    assert WEB_TEXT in t and "web page" in t and "tool's output" in t
    assert "what, why" in t and "your pick" in t  # what to ask the owner in chat


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_the_yes_names_what_it_covers(skill, variant):
    t = text(skill, variant)
    for word in RISKY[skill][1]:
        assert word in t, (skill, word)


def approval(t):
    return t[t.index("## Asking the owner for a yes") :].split("\n## ")[0]


@pytest.mark.parametrize("c2", ["person", "agent", "agent-low-risk"])
def test_task_names_merge_py_only_where_an_agent_may_merge(c2):
    # Where a person merges (C2 = person), settings deny merge.py and the task skill says "you never
    # merge": the approval section mustn't offer it as something a yes can cover.
    data = profile_data("full-high")
    data["answers"]["C2"] = c2
    t = skill_text("task", context(data, **FULL))
    assert ("`merge.py`" in approval(t)) == (c2 != "person"), c2
    assert "`DECISION=<id>`" in approval(t)


def test_what_changed_may_run_on_indented_lines():
    # guard/decisions.py what_changed(): the `- What changed:` line and the indented lines under it; a
    # list of files written as top-level bullets under it isn't read.
    for skill in ("task", "add-check"):
        assert "indented under it" in approval(text(skill, "full-high")), skill


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_the_yes_is_bound_to_the_question_and_the_session(skill, variant):
    # R056: the hook reads this session's transcript and needs the owner's words as their next message
    # after a question naming the call and everything on `- What changed:`; a decision that grows loses it.
    t = approval(text(skill, variant))
    assert "this session" in t and "next message" in t, skill
    assert "everything the decision will name on `- What changed:`" in t, skill
    assert "ask again" in t, skill


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_the_owners_pr_comment_is_taught_where_the_status_is_required(skill, variant):
    # R059, R061: where the approvals status is a required check, the pull request waits for the owner's own
    # comment, `yes <id>`; the skill says how to ask for it and never posts it itself. (It names no status by
    # its full name: skills name only what the repo holds.)
    t = approval(text(skill, variant))
    assert "required approvals check" in t and "`yes <id>`" in t, skill
    assert "their own GitHub account" in t and "never write it yourself" in t, skill


def test_edits_to_the_guards_own_files_still_wait_for_a_click():
    for skill in ("task", "add-check", "add-module"):
        t = text(skill, "full-high")
        assert "click" in t and "guard" in t, skill
        assert "permission settings" in t, skill


def test_production_access_is_said_only_in_one_plain_line():
    # R051 is still being researched: say only that production access goes through the production
    # reader where the repo has one, and nothing about how it works.
    for variant in VARIANTS:
        for skill in ("task", "report"):
            t = text(skill, variant)
            assert "production reader" in t, (skill, variant)
            assert "where the repo has one" in t
            assert "prod_query" not in t and "PROD_READONLY" not in t


def test_no_skill_tells_the_agent_to_run_raw_production_queries_or_name_secrets():
    for skill in RISKY:
        t = text(skill, "full-high")
        assert "PROD_READONLY_DATABASE_URL" not in t


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_every_wrapper_a_skill_names_is_a_real_wrapper_called_with_python3(variant):
    real = {p.name for p in WRAPPERS.glob("*.py") if not p.name.startswith("_")}
    for skill in {s for s, _ in CASES if variant in dict(RISKY_VARIANTS)[s]}:
        t = text(skill, variant)
        assert "`python tools/" not in t, skill  # python3: the repo needs 3.11 or newer, and `python` may be 2
        for name in re.findall(r"tools/guard/wrappers/([a-z_]+\.py)", t):
            assert name in real, (skill, name)
        for target, given in make_calls(t):
            assert MAKE_ARGS.get(target, set()) <= given, (skill, target)
        patterns = repo_paths(VARIANTS[variant])
        for path in re.findall(r"tools/guard/wrappers/[a-z_]+\.py", t):
            assert exists(path, patterns), (skill, path)


RISKY_VARIANTS = [(s, v) for s, (v, _) in RISKY.items()]


def test_task_says_python3_needs_3_11_and_uses_commit_and_pr_files():
    t = text("task", "full-high")
    assert "python3" in t and "3.11" in t
    assert "git commit -F <file>" in t and "gh pr create --body-file <file>" in t
    assert "ere-docs in git and gh commands are blocked" in t
    assert "--decision <id>" in t


def test_the_api_is_closed_by_default():
    t = text("add-module", "full-high")
    assert "closed by default" in t and "require_role" in t and "require_screen" in t
    assert "modules.accounts.api" in t and "PUBLIC" in t and "test_api_auth.py" in t
    assert "a decision" in t[t.index("PUBLIC") :][:300]


def test_scoped_data_traps_are_in_add_module_and_add_check():
    for skill in ("add-module", "add-check"):
        t = text(skill, "full-high")
        assert 'related_name="+"' in t, skill
        assert "unique_fields" in t and "organisation" in t, skill
        assert "scoped(org" in t and "yield" in t, skill
        assert 'unscoped("why")' in t and "loaddata" in t, skill
        assert "deleting a user or an organisation" in t.lower() or "delete a user or an organisation" in t.lower()


def test_frontend_imports_are_relative_only():
    for skill in ("add-screen", "design"):
        t = text(skill, "full-high")
        assert "relative imports" in t and "R029" in t, skill
        assert "alias" in t, skill


def test_add_screen_reads_labels_never_types_them():
    t = text("add-screen", "full-high")
    assert "screenById(id)?.label" in t


def test_add_check_says_what_each_capability_needs():
    t = text("add-check", "full-high")
    assert "`side`" in t and "banned-api" in t
    assert '`kind = "never"`' in t and "boundary" in t
    assert "no `tools/checks/boundary.toml`" in t  # at Low there is nothing to copy from
    assert '`kind = "text"`' in t and '`kind = "regex"`' in t and "objects.raw" in t
    assert "expect_guarded" in t and "expect_broken" in t
    assert "rules" in t and "[[generated.never]]" in t and "[[immutable.never]]" in t and "[[ask.never]]" in t
    assert "`rule` and `globs`" in t and "`rule`, `paths` and `commands`" in t


def test_add_check_needs_the_accept_edit_step_and_a_decision_per_change():
    t = text("add-check", "full-high")
    assert "R030" in t
    assert "accept_edit.py <path> --decision <id>" in t
    assert "fails the registry" in t or "registry fails" in t
    assert ".rekha/manifest.json" in t


def test_add_check_exceptions_expire_within_90_days():
    t = text("add-check", "full-high")
    assert "R037" in t and "90 days" in t and ".rekha/exceptions.toml" in t


def test_add_check_records_the_hand_set_kind():
    t = text("add-check", "full-high")
    # the profile does not carry a never's `kind`, so a re-render would not reproduce a hand-set one
    assert "re-render" in t or "render again" in t
    assert "kind" in t[t.index("render again" if "render again" in t else "re-render") :][:400]


def test_the_dependency_alert_names_the_exception_rule():
    t = text("task", "full-high")
    assert ".rekha/exceptions.toml" in t and "90 days" in t and "R037" in t


def test_the_planted_shape_is_the_one_the_checks_render():
    # The checks' template (branch v0-03-checks, packs/django-react/planted/rule.py.j2):
    #   from tests.rules import harness
    #   def test_<slug>_is_caught():
    #       harness.expect_broken(<capability>, <rule id>, harness.planted_<capability with _>(<rule id>))
    t = text("add-check", "full-high")
    assert "from tests.rules import harness" in t
    assert 'harness.expect_broken("banned-api", "R-NEVER-5", harness.planted_banned_api("R-NEVER-5"))' in t
    assert 'harness.expect_guarded("ask-gate", "R-NEVER-5", harness.planted_ask_gate("R-NEVER-5"))' in t
    for line in re.findall(r"^def test_.*$", t, re.M):
        assert line.startswith("def test_r_never_5_is_caught():")


# R033: instruction templates (skills and review agents) hold no decision facts: they don't read the
# interview's answers, `derived`, the limits, the strictness, the rules or the critical modules, so
# flipping an answer changes none of them. These are the reads the first build already makes, for plan
# 08 (v0-08-facts) to move to docs/facts.md; nothing new may join them.
ALREADY_READ = {
    "skills/task": {
        "answers.C2", "answers.S1", "answers.F2", "limits.question_budget", "limits.ci_rounds", "strictness",
        "derived.reviewers", "derived.reviewer_runs", "derived.ask_first", "modules.critical",
    },
    "skills/report": {"answers.C4"},
    "skills/design": {"answers.E6", "answers.F3", "answers.F2"},
    "skills/add-migration": {"derived.ask_first", "derived.reviewers"},
    "agents/spec-reviewer": {"derived.reviewer_runs"},
    "agents/migration-reviewer": {"derived.reviewer_runs"},
    "agents/design-reviewer": {"derived.reviewer_runs"},
    "agents/safety-reviewer": {"derived.reviewer_runs", "modules.critical", "strictness"},
    "agents/security-reviewer": {"derived.reviewer_runs", "modules.critical", "strictness"},
}  # fmt: skip
FACTS = re.compile(r"\b(?:answers|derived|limits|strictness|rules|modules)\b(?:\.\w+)?")


def template_reads(text):
    """The decision-fact names a template's Jinja code reads, with its quoted strings left out (a
    path like 'backend/modules/<module>' in a macro's argument isn't a read)."""
    code = " ".join(re.findall(r"\{[{%].*?[}%]\}", text, re.S))
    code = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", code)
    return set(FACTS.findall(code))


def test_seeded_skills_and_agents_hold_no_new_decision_facts():
    templates = ROOT / "adapters/claude/templates/.claude"
    paths = sorted(templates.glob("skills/*/SKILL.md.j2")) + sorted(templates.glob("agents/*.md.j2"))
    paths += [templates / "skills/_common.j2", templates / "agents/_common.j2"]
    seen = set()
    for path in paths:
        rel = path.relative_to(templates).as_posix()
        name = rel.removesuffix("/SKILL.md.j2").removesuffix(".md.j2").removesuffix(".j2")
        reads = template_reads(path.read_text())
        assert reads <= ALREADY_READ.get(name, set()), (name, sorted(reads - ALREADY_READ.get(name, set())))
        if reads:
            seen.add(name)
    assert seen == set(ALREADY_READ), "the allow-list names a template that no longer reads: shrink it"


def test_the_fact_reader_sees_reads_and_skips_quoted_paths():
    assert template_reads("{{ derived.dep.gate }} {% if answers.C2 %}") == {"derived.dep", "answers.C2"}
    assert template_reads("{{ common.ask('backend/modules/<module>/x.py') }}") == set()
    assert template_reads("{{ modules.critical | join(', ') }}") == {"modules.critical"}


def test_agents_index_points_to_every_pack_skill():
    agents = (ROOT / "packs/django-react/templates/AGENTS.md.j2").read_text()
    for skill in ("add-module", "add-check", "add-adapter"):
        assert f"`{skill}`" in agents, skill


def test_subagents_tools_come_from_role_tools():
    data = profile_data("full-high")
    ctx = context(data, **FULL)
    assert ctx["role_tools"]["reviewer"] == ["Read", "Grep", "Glob"]
