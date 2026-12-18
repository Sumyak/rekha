"""task, report, the task form and the PR template (plan 05 T3)."""

import re
from pathlib import Path

import pytest

from rekha import ROOT
from tests.skills.render_helpers import (
    FULL,
    MAKE_ARGS,
    SKILLS,
    context,
    exists,
    front_matter,
    make_calls,
    make_targets,
    missing_skills_and_agents,
    named_make_targets,
    named_paths,
    profile_data,
    repo_paths,
    repo_variants,
    skill_text,
)

VARIANTS = repo_variants()
CORE = ROOT / "core"
PR_TEMPLATE = CORE / "templates/.github/pull_request_template.md"
ISSUE_FORM = CORE / "templates/.github/ISSUE_TEMPLATE/task.yml"
# Section 08 step 9 and plan 03 T8: the seven `pr_shape` headings, in this order (R068 added the last).
PR_HEADINGS = ["Decision", "What changed", "Tests", "Checked as a user", "Reviews", "Defaulted", "Picks made for you"]
STEPS = [
    "Pick it up",
    "Understand it before building",
    "Plan",
    "Record the decision",
    "Tests first",
    "Build",
    "Verify",
    "Review",
    "Open the PR",
    "Merge, then finish",
    "Report",
    "Learn",
]


def task(name="full-high"):
    return skill_text("task", VARIANTS[name])


def test_task_skill_front_matter():
    fm = front_matter(task())
    assert fm["name"] == "task" and "Use" in fm["description"]
    assert "disable-model-invocation" not in fm  # repo skills are for the agent to open


def test_task_skill_has_the_twelve_steps_in_order():
    for name in VARIANTS:
        heads = re.findall(r"^### (\d+)\. (.+)$", task(name), re.M)
        assert [int(n) for n, _ in heads] == list(range(1, 13)), name
        for (_, title), want in zip(heads, STEPS, strict=True):
            assert title.startswith(want), (title, want)


def test_task_skill_names_the_five_kinds_and_ready_when():
    t = task()
    for kind in ("Feature", "Bug", "Urgent fix", "Question", "Dependency alert"):
        assert f"| **{kind}**" in t
    for field in ("Goal", "Acceptance criteria", "Out of scope", "Who decides"):
        assert field in t
    assert "reproduc" in t.lower() and "R-CVE" in t


# Plan 08 T2 (R033): the numbers, the screenshot order, the reviewer table, who merges and what "switched on" means
# were read from the profile here; they are setup facts now, in docs/facts.md, and tests/core/test_facts.py tests
# them there (the reviewer rows in the level's own words, the order per F2, the budget and rounds per profile). The
# skill points to them, and reads the same in every repo.


def test_task_skill_points_to_facts_for_merge_budget_rounds_and_reviewers():
    # Replaces test_task_skill_reviewer_table_matches_the_level and test_numbers_come_from_the_profile.
    t = task()
    for pointer in (
        "`docs/facts.md` › Limits",
        "`docs/facts.md` › Merge",
        "`docs/facts.md` › Reviewers",
        "`docs/facts.md` › Ask first",
        "`docs/facts.md` › Stage",
        "`docs/facts.md` › Level",
    ):
        assert pointer in t, pointer
    assert "| Reviewer" not in t and "3 questions" not in t and "2 rounds" not in t and "400" not in t
    for name in ("spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer", "design-reviewer"):
        assert f"`{name}`" not in t, name
    step3 = t[t.index("### 3.") : t.index("### 4.")]
    assert "the PR size in `docs/facts.md` › Limits" in step3


def test_the_task_skill_reads_the_same_whatever_the_answers():
    base = task()
    for answers in ({"C2": "agent"}, {"C2": "agent-low-risk"}, {"S1": "production"}, {"F2": "desktop"}, {"H1": []}):
        assert task_with(**answers) == base, answers
    data = profile_data("full-high")
    data["limits"] = {"question_budget": 5, "owner_wait_days": 7, "ci_rounds": 4}
    assert skill_text("task", context(data, **FULL)) == base
    assert task("mid-medium") == base  # the same flags: only the level differs, and the level is a fact


def test_the_budget_never_reads_as_leave_to_ask():
    """Try 2: "Questions stay within the question budget" read as permission to ask under decide. The skill
    says a question exists only where facts › Decides says ask; the budget only caps those."""
    step2 = task()[task().index("### 2.") : task().index("### 3.")]
    assert "within the question budget" not in step2
    assert "only where `docs/facts.md` › Decides says to ask" in step2
    assert "never permits one" in step2


def test_step_2_runs_make_context_before_the_first_edit():
    """The second try: 0 of 6 sessions ran `make context`; it is the first thing step 2 does."""
    step2 = task()[task().index("### 2.") : task().index("### 3.")]
    assert "Before your first edit in a module: `make context MODULE=<module>`" in step2
    assert step2.index("make context") < step2.index("impact list")


def test_screenshots_take_both_widths_in_the_facts_order():
    step7 = task()[task().index("### 7.") : task().index("### 8.")]
    assert "390 px (phone) and 1280 px (desktop), always both" in step7
    assert "in the order `docs/facts.md` › Limits gives" in step7


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("name", ["task", "report"])
def test_skills_name_only_skills_and_agents_the_repo_has(variant, name):
    assert not missing_skills_and_agents(skill_text(name, VARIANTS[variant]), VARIANTS[variant])


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("name", ["task", "report"])
def test_make_calls_carry_the_variables_the_makefile_needs(variant, name):
    # `make screens orders` asks make for a target called `orders`; plan 02's Makefile takes NAME=.
    for target, given in make_calls(skill_text(name, VARIANTS[variant])):
        assert MAKE_ARGS.get(target, set()) <= given, (target, given)


def test_reviewers_are_read_only_and_findings_are_fixed_with_a_test():
    t = task()
    assert "read-only" in t.lower() and "file:line" in t
    assert "must-fix" in t and "should-fix" in t and "with a test" in t
    assert "different model" in t


def test_hands_back_in_the_four_cases():
    t = task()
    section = t[t.index("## When you stop and hand back") :]
    for case in ("ask-first", "CI failed", "cap", "split"):
        assert case in section
    assert "what you tried" in section and "last error" in section and "your pick" in section
    assert "`docs/facts.md` › Limits" in section and "`docs/facts.md` › Ask first" in section


def test_async_question_wording_is_there():
    t = task()
    assert "waiting on owner" in t and "word for word" in t and "numbered" in t


def test_a_task_without_acceptance_criteria_is_not_started():
    assert "not started" in task() and "Draft them from the task" in task()  # R070: confirmed only on a real gap


def test_no_ui_repo_has_no_screen_steps_and_a_ui_repo_does():
    assert "screenshot" not in task("min-low").lower() and "make screens" not in task("min-low")
    assert "make screens" in task("full-high") and "webapp-testing" in task("full-high")


def test_ai_step_only_with_b4():
    assert "docs/research/" not in task("min-low") and "docs/research/" in task("full-high")


def test_switch_on_points_to_the_stage_fact():
    step10 = task()[task().index("### 10.") : task().index("### 11.")]
    assert "It is switched on, as `docs/facts.md` › Stage says" in step10


def task_with(**answers):
    data = profile_data("full-high")
    data["answers"].update(answers)
    return skill_text("task", context(data, **FULL))


def test_merge_points_to_the_merge_fact():
    # Who merges, and the wrapper command where an agent may, are in docs/facts.md › Merge (test_facts.py).
    step10 = task()[task().index("### 10.") : task().index("### 11.")]
    assert "`docs/facts.md` › Merge" in step10
    assert "never use the raw merge command" in step10 and "never approve your own PR" in step10


def test_no_merge_or_push_to_main_and_no_raw_merge_command():
    for c2 in ("person", "agent", "agent-low-risk"):
        t = task_with(C2=c2)
        for line in t.splitlines():
            low = line.lower()
            if "gh pr merge" in low or "push --force" in low or "push -f" in low:
                assert "never" in low, line
            assert not re.search(r"\bpush\b[^.]*\bto `?main`?", low) or "never" in low, line
        step9 = t[t.index("### 9.") : t.index("### 10.")]
        assert "`python3 tools/guard/wrappers/push.py`" in step9
        assert "never `main`" in step9 and "never a force push" in step9


def test_plans_for_critical_modules_also_go_to_a_person_when_the_owner_asks():
    step3 = task()[task().index("### 3.") : task().index("### 4.")]
    assert "`docs/facts.md` › Reviewers" in step3 and "a person too, if the owner asks" in step3


def test_each_worktree_gets_its_own_database_and_port():
    step1 = task()[task().index("### 1.") : task().index("### 2.")]
    assert "its own database and port" in step1


# --- report ----------------------------------------------------------------------------------


def report(name="full-high", **answers):
    data = profile_data("full-high" if name == "full-high" else "min-low")
    ctx = context(data, **FULL)
    ctx["answers"] = ctx["answers"] | answers  # C4 other than "plain" is not settable in v0 (SQ6)
    return skill_text("report", ctx)


def test_report_skill_states_15_lines_and_check_before_answering():
    t = report()
    assert front_matter(t)["name"] == "report"
    assert "at most 15 lines" in t.lower()
    assert "check before answering" in t.lower()
    for source in ("code path", "data", "screen"):
        assert source in t
    assert "say what you checked" in t.lower()
    assert t.index("Topic line") < t.index("Before") < t.index("Numbered points") < t.index("Open questions")
    assert "My pick" in t and "how to reply" in t.lower()


def test_report_style_points_to_the_decides_fact():
    # Plan 08 T2: C4 is a setup fact (docs/facts.md › Decides); the skill says what both styles mean.
    plain, technical = report(C4="plain"), report(C4="technical")
    assert plain == technical and "`docs/facts.md` › Decides" in plain
    assert "no file paths" in plain.lower() and "file paths, commands and counts are welcome" in plain


def test_report_data_check_is_read_only():
    assert "read-only" in report()


# --- the PR template and the task form ------------------------------------------------------------


def sections(md):
    parts = re.split(r"^## (.+)$", md, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_pr_template_headings_equal_pr_shape_headings():
    assert list(sections(PR_TEMPLATE.read_text())) == PR_HEADINGS


def test_empty_pr_template_fails_pr_shape():
    # The template as written must read as "not filled": every section holds only an HTML comment,
    # which plan 03 T8's pr_shape treats as the placeholder.
    for heading, body in sections(PR_TEMPLATE.read_text()).items():
        assert body.strip(), heading
        assert not re.sub(r"<!--.*?-->", "", body, flags=re.S).strip(), heading
        assert "<!--" in body


def test_pr_template_comments_say_what_goes_there():
    s = sections(PR_TEMPLATE.read_text())
    assert "owner's words" in s["Decision"]
    assert "fail" in s["Tests"].lower() and "pass" in s["Tests"].lower()
    assert "screenshot" in s["Checked as a user"].lower()
    assert "None" in s["Defaulted"]
    assert "None" in s["Picks made for you"] and "spec page" in s["Picks made for you"]
    assert "impact" in s["What changed"].lower()


def test_issue_form_has_the_four_fields():
    text = ISSUE_FORM.read_text()
    labels = re.findall(r"^\s+label: (.+)$", text, re.M)
    assert labels == ["Goal", "Acceptance criteria", "Out of scope", "Who decides"]
    assert re.findall(r"^\s+id: (\S+)$", text, re.M) == ["goal", "acceptance", "out_of_scope", "who_decides"]
    assert text.startswith("name: ") and "\nbody:\n" in text
    required = re.findall(r"required: (true|false)", text)
    assert required == ["true", "true", "false", "false"]


# --- everything a skill names exists --------------------------------------------------------------


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("name", ["task", "report"])
def test_skills_name_only_things_that_exist(variant, name):
    ctx = VARIANTS[variant]
    text = skill_text(name, ctx)
    assert named_make_targets(text) <= make_targets(ctx), named_make_targets(text) - make_targets(ctx)
    patterns = repo_paths(ctx)
    missing = sorted(p for p in named_paths(text) if not exists(p, patterns))
    assert not missing, missing


def test_the_files_are_written_into_every_repo():
    import tomllib

    files = tomllib.loads((CORE / "files.toml").read_text())["file"]
    by_dest = {f["dest"]: f for f in files}
    for dest in (".github/pull_request_template.md", ".github/ISSUE_TEMPLATE/task.yml"):
        assert by_dest[dest]["kind"] == "seeded" and by_dest[dest].get("when", "true") == "true"
        assert (CORE / by_dest[dest]["src"]).is_file()
    adapter = tomllib.loads((ROOT / "adapters/claude/files.toml").read_text())["file"]
    mine = {f["dest"]: f for f in adapter}
    for skill in ("task", "report"):
        entry = mine[f".claude/skills/{skill}/SKILL.md"]
        assert entry["kind"] == "seeded" and entry["when"] == "true"
        assert (SKILLS / skill / "SKILL.md.j2").is_file() and Path(entry["src"]).name == "SKILL.md.j2"


# --- R068 and R070: when the spec doesn't say ---------------------------------------------------------
# The skill reads no answer (R033): it points to docs/facts.md › Decides, where the C3 answer is (R070 1a).
C3_POINTER = "`docs/facts.md` › Decides"

FOUR_CASES = [
    "The spec answers it",
    "Turning stated behaviour into checkable criteria",
    "A real gap that adds or changes behaviour",
    "An action on `docs/facts.md` › Ask first",
]


def step2(t):
    return t[t.index("### 2.") : t.index("### 3.")]


def test_the_rule_renders_the_same_for_both_settings_and_points_to_facts():
    assert task_with(C3="ask") == task_with(C3="decide")
    assert C3_POINTER in step2(task())


def test_the_four_cases_come_in_order():
    s = step2(task())
    at = [s.index(case) for case in FOUR_CASES]
    assert at == sorted(at), at
    assert "Current behaviour (agent default, YYYY-MM-DD, PR #n)" in s and "**Picks made for you**" in s


def test_approvals_are_separate_from_questions():
    """R070 1c: under decide the gaps become agent defaults and only the approval is asked; under ask the gaps go
    in one batch and the approval is still asked on its own. Never defaulted, inferred, capped or met by a spec."""
    s = step2(task())
    assert "never defaulted, inferred, capped or satisfied by a complete spec" in s
    assert "only the approval is asked" in s and "one batch" in s and "on its own" in s
    assert "even when the spec answers the product question" in s


def test_the_acceptance_step_doesnt_always_ask_for_a_confirmation():
    ready = task()[task().index("## A task is ready when it has") : task().index("## Steps")]
    assert "as your first question" not in ready and "confirm" not in ready
    assert "checkable" in ready and C3_POINTER in ready


def test_the_pr_step_names_the_picks_section():
    t = task()
    assert "**Picks made for you:**" in t[t.index("### 9.") : t.index("### 10.")]


def test_a_change_with_no_owner_decision_is_not_pushed_to_invent_one():
    """Review (R070 2c): AGENTS.md asks for a decision only for the owner's words, a grant, an ask-first item or
    a change against an owner decision. The skill and the PR template said every commit and PR carries a
    decision id, which sends an agent-default-only change to make one up (and, at High, to wait for the
    owner's comment on it). They now say what such a PR writes instead."""
    t = task()
    record = t[t.index("### 4.") : t.index("### 5.")]
    assert "No decision file" in record and "agent default" in record
    assert "The commit and the PR carry the decision id." not in record
    pr = t[t.index("### 9.") : t.index("### 10.")]
    assert "end it with the decision id, when there is one" in pr
    decision = next(line for line in pr.splitlines() if line.strip().startswith("- **Decision:**"))
    assert "owner's words" in decision and "No decision:" in decision
    template = PR_TEMPLATE.read_text()
    placeholder = template[template.index("## Decision") : template.index("## What changed")]
    assert "No decision:" in placeholder and "owner's words" in placeholder
