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


def test_issue_form_has_the_four_fields_and_the_plan_line():
    text = ISSUE_FORM.read_text()
    labels = re.findall(r"^\s+label: (.+)$", text, re.M)
    assert labels == ["Goal", "Acceptance criteria", "Out of scope", "Who decides", "Part of plan"]
    ids = re.findall(r"^\s+id: (\S+)$", text, re.M)
    assert ids == ["goal", "acceptance", "out_of_scope", "who_decides", "plan"]
    assert text.startswith("name: ") and "\nbody:\n" in text
    required = re.findall(r"required: (true|false)", text)
    assert required == ["true", "true", "false", "false", "false"]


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


# --- plan 08 T12: what the tools built in plan 08 now do ------------------------------------------------


def step(t, n):
    return t[t.index(f"### {n}.") : t.index(f"### {n + 1}.")] if n < 12 else t[t.index("### 12.") :]


def paths_section(t):
    return t[t.index("## Two paths") : t.index("## A task is ready when it has")]


def test_task_has_a_small_task_path_of_six_steps_and_a_way_to_the_full_one():
    s = paths_section(task())
    numbered = re.findall(r"^\s*\d+\. ", s, re.M)
    assert len(numbered) == 6, s
    assert s.index("make context MODULE=<module>") < s.index("make context CHANGED=1") < s.index("VERIFY WITH")
    assert "tests first" in s.lower()
    for switch in ("second module", "rule", "flow", "critical module"):
        assert switch in s, switch
    assert "full path" in s


def test_task_step_1_runs_plan_resume_or_looks_for_an_open_handoff():
    s = step(task(), 1)
    assert "`make plan-resume NAME=<name>`" in s and "Continue from" in s
    assert "`make context` lists them" in s and "open handoff note" in s


def test_task_step_1_leaves_renovates_branches_alone():
    s = step(task(), 1)
    assert "Renovate" in s and "never push a commit" in s and "say so to the owner" in s
    assert "waits for the owner" in s


def test_task_step_2_names_make_context_and_not_the_last_20_decisions():
    s = step2(task())
    assert "last ~20" not in task() and "docs/decisions/`" not in s.split("Write the **impact list**")[0]
    assert "`make context MODULE=<module>" in s and "`make context`" in s


def test_task_starts_from_the_module_list_when_the_module_is_unknown():
    s = step2(task())
    assert "doesn't say which module" in s
    assert s.index("`make context` first") < s.index("`make context MODULE=<module>")


def test_task_says_ask_when_decisions_disagree_and_park_it():
    s = step2(task())
    assert "two current decisions disagree" in s and "Unresolved" in s
    assert "`docs/parked.md`" in s and "your pick" in s
    assert "which instruction wins" in s.lower() and C3_POINTER in s


def test_task_says_what_to_do_with_a_pending_rule():
    s = step2(task())
    assert "PENDING" in s and "`add-check`" in s and "`- Entry points:`" in s


def test_the_impact_list_is_what_make_context_changed_prints():
    s = step2(task())
    assert "`make context CHANGED=1`" in s and "only what it can't know" in s


def test_step_2_says_which_clarify_path_applies_and_reconciles_the_budgets():
    s = step2(task())
    assert "one PR" in s and "`make plan-clarify NAME=<name>`" in s
    assert "5 points a feature" in s and "per-task budget" in s
    assert "one batch" in s
    # R071 3: a feature's yeses are asked together, once, at the start, each naming its files
    assert "together, once, at the start" in s and "each naming its files" in s


def test_step_3_splits_with_make_plan_and_the_owners_agreement_follows_decides():
    s = step(task(), 3)
    assert "`make plan NAME=<name> MODULES=<owning module first>`" in s
    assert "`make plan-clarify NAME=<name>`" in s and "`make plan-resume NAME=<name>`" in s
    assert "Picks made for you" in s and C3_POINTER in s


def test_step_4_names_the_modules_and_supersedes_and_narrows_when_a_decision_is_needed():
    s = step(task(), 4)
    assert "`make decision NAME=<short-name> MODULES=<module or repo>`" in s
    assert "SUPERSEDES=<id>" in s
    for need in ("owner's words", "grant", "ask-first", "contradicts or narrows"):
        assert need in s, need


def test_step_6_sends_a_feature_across_modules_to_add_workflow():
    s = step(task(), 6)
    assert "`add-workflow`" in s


def test_task_step_7_points_to_changed_for_the_verify_level():
    s = step(task(), 7)
    assert "`make context CHANGED=1`" in s and "VERIFY WITH" in s
    assert "ladder" in s and "`make verify-fast`" in s  # test_adapted_skills reads the ladder word


def test_task_step_8_gives_each_reviewer_the_snapshot_and_the_freshness_line():
    s = step(task(), 8)
    assert "`make context CHECK=1`" in s and "snapshot" in s and "freshness line" in s
    assert s.index("`make context CHECK=1`") < s.index("Reviewers are read-only")


def test_task_step_9_carries_the_context_line_the_plan_line_and_the_push_rule():
    s = step(task(), 9)
    assert "`Context:` line" in s and "`Plan: <file>, slice n of m`" in s
    assert "`Last verified commit`" in s and "`Next step`" in s
    assert "`push.py` pushes the branch you are on and nothing else" in s
    assert "needs no decision" in s


def test_task_step_9_asks_for_the_owners_comment_where_a_grant_needs_it():
    s = step(task(), 9)
    assert "owner has commented on the pull request" in s and "naming the decision" in s


def test_handoff_starts_with_its_four_lines_and_never_restates_the_plan():
    s = step(task(), 12)
    for line in ("- Task:", "- Branch:", "- Status: open", "- Next step:"):
        assert f"`{line}" in s, line
    assert "`- Status: done`" in s or "open|done" in s or "`done`" in s
    assert "`Plan: <file>`" in s and "never restates the plan" in s


def test_task_never_tells_the_agent_to_run_health_seen_or_write_under_rekha():
    t = task()
    assert "SEEN=1" not in t and "make health" not in t
    for line in t.splitlines():
        if ".rekha/" in line:
            assert "write" not in line.lower() or "never" in line.lower(), line


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_no_skill_or_template_shows_make_decision_without_modules(variant):
    """R042: a decision without MODULES= is a decision `make context` can't find."""
    ctx = VARIANTS[variant]
    texts = [skill_text(p.name, ctx) for p in sorted(SKILLS.iterdir()) if (p / "SKILL.md.j2").is_file()]
    texts.append(ROOT.joinpath("packs/django-react/templates/AGENTS.md.j2").read_text())
    # The PR template, the task form and the reviewers are instructions too (review: the PR template's Decision
    # placeholder showed `make decision NAME=<short-name>` alone).
    texts += [PR_TEMPLATE.read_text(), ISSUE_FORM.read_text()]
    texts += [p.read_text() for p in sorted((ROOT / "adapters/claude/templates/.claude/agents").glob("*.j2"))]
    for text in texts:
        for span in code_spans_of(text):
            if span.startswith("make decision "):
                assert "MODULES=" in span, span


def code_spans_of(text):
    from tests.skills.render_helpers import code_spans

    return code_spans(text)


def test_pr_template_carries_the_two_optional_lines_and_says_where_picks_come_from():
    s = sections(PR_TEMPLATE.read_text())
    assert "`Context:`" in s["What changed"] and "`Plan:" in s["What changed"]
    assert "`make plan-clarify`" in s["Picks made for you"]
    assert list(s) == PR_HEADINGS


# --- review of plan 08 T12 ---------------------------------------------------------------------------------------


def test_the_small_path_keeps_the_branch_the_open_points_and_the_check_as_a_user():
    """Review: the small path listed six steps, then jumped to step 8, so an agent following it never made a branch
    (step 1), never ran step 2's four cases (a spec gap, an approval) and never checked a screen as a user (step 7),
    though the PR asks for all three. It is shorter, not looser."""
    s = paths_section(task())
    assert "steps 8 to 11" not in s
    for kept in ("step 1", "four cases", "approval", "as a user"):
        assert kept in s, kept
    assert "no plan" in s.lower()


def test_one_batch_is_for_the_questions_decides_allows_not_for_every_open_point():
    """Review: "Put every open point in one batch" read, under decide, as "ask them all": a product question
    where facts › Decides says decide."""
    s = step2(task())
    assert "Put every open point in one batch" not in s
    assert "Where you ask, put every question in one batch" in s


def test_a_slice_of_a_plan_counts_an_approval_only_once_it_is_granted():
    """Review: "asks only what the plan's clarify step did not" let a slice skip an approval clarify had only
    asked (or the owner had refused)."""
    s = step2(task())
    assert "clarify step did not." not in s
    assert "`granted <id>`" in s


def test_a_question_past_the_cap_is_written_down_like_a_decided_gap():
    """Review: the spec reviewer finds a change to behaviour with no Addition or agent-default line on the spec
    page; a pick made past the question cap (ask mode) changes behaviour too, so it gets the same line."""
    s = step2(task())
    cap = s[s.index("anything past the cap") :].split("\n")[0]
    assert "case 3" in cap and "**Defaulted**" in cap


def test_task_says_a_critical_module_is_one_command_never_a_hand_edit():
    """After T16: `make new-module ... CRITICAL=1 DECISION=<id>` makes a module critical, new or already there."""
    s = step(task(), 6)
    assert "`make new-module NAME=<name> CRITICAL=1 DECISION=<id>`" in s
    assert "never by editing `answers.H1` or `architecture/layers.toml`" in s


# --- R082: the words on a screen need no yes --------------------------------------------------------------------

SCREEN_WORDS = (
    "labels",
    "headings",
    "buttons",
    "help",
    "empty",
    "error",
    "loading",
    "status text",
    "API's error message",
)


def screen_words(t):
    [line] = [line for line in t.splitlines() if line.startswith("- **Words on a screen")]
    return line


def test_the_words_on_a_screen_are_a_pick_and_never_an_approval():
    """In the hands-on tries the agent asked for a typed yes to rename one menu label, and wrote a decision for it."""
    line = screen_words(step2(task()))
    for words in SCREEN_WORDS:
        assert words in line, words
    assert "the task's own words" in line and "**Picks made for you**" in line
    assert "no question" in line and "no yes" in line and "no decision file" in line
    assert screen_words(step2(task("mid-medium"))) == line


def test_text_sent_to_people_still_follows_ask_first():
    line = screen_words(step2(task()))
    for words in ("WhatsApp", "SMS", "email", "notification", "letter", "legal", "consent", "price"):
        assert words in line, words
    assert "`docs/facts.md` › Ask first" in line
    assert "also when a screen shows it too" in line  # one text in both places is a sent one
    assert "owner decision" in line and "never" in line  # a text the owner fixed stays theirs
