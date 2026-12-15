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
# Section 08 step 9 and plan 03 T8: the six `pr_shape` headings, in this order.
PR_HEADINGS = ["Decision", "What changed", "Tests", "Checked as a user", "Reviews", "Defaulted"]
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


def test_numbers_come_from_the_profile():
    t = task()
    assert "3 questions" in t and "2 rounds" in t.replace("fix rounds", "rounds")
    assert "about 400 changed lines" in t and "390" in t and "1280" in t
    data = profile_data("full-high")
    data["limits"] = {"question_budget": 5, "owner_wait_days": 7, "ci_rounds": 4}
    t = skill_text("task", context(data, **FULL))
    assert "5 questions" in t and "4 rounds" in t and "3 questions" not in t


def test_screenshot_order_follows_f2():
    for f2, first in (("desktop", "1280"), ("phone", "390"), ("both", "390")):
        data = profile_data("full-high")
        data["answers"]["F2"] = f2
        t = skill_text("task", context(data, **FULL))
        order = [m for m in re.findall(r"\b(390|1280)\b", t[t.index("### 7.") : t.index("### 8.")])]
        assert order[0] == first, (f2, order)


def table_rows(text):
    block = text[text.index("| Reviewer") :]
    return {m.group(1): m.group(2) for m in re.finditer(r"^\| `([a-z-]+)` \| (.+?) \|$", block, re.M)}


FIVE = {"spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer", "design-reviewer"}


def test_task_skill_reviewer_table_matches_the_level():
    # Section 09's table for this repo's level. The QA agent's row comes with its agent file in plan 05
    # T9 (the first item to slip): until then no repo is told to run an agent it doesn't have.
    low = table_rows(task("min-low"))
    assert set(low) == {"spec-reviewer"}
    assert set(table_rows(task("low-with-h1"))) == {"spec-reviewer", "safety-reviewer"}
    assert set(table_rows(task("mid-medium"))) == FIVE
    high = table_rows(task("full-high"))
    assert set(high) == FIVE
    assert set(table_rows(task("high-no-h1"))) == FIVE - {"safety-reviewer"}
    assert "before building" in high["safety-reviewer"]
    assert table_rows(task("low-with-h1"))["safety-reviewer"] == "A critical module changed"


def test_reviewer_table_rows_are_the_levels_own_words():
    # Each cell is section 09's cell for this level, said in full: High's security row adds the
    # critical modules to Medium's list rather than saying "The same, plus ...".
    mid, high = table_rows(task("mid-medium")), table_rows(task("full-high"))
    assert mid["security-reviewer"] == "Dependencies, sign-in, permissions, secrets, outside input"
    assert high["security-reviewer"].startswith(mid["security-reviewer"])
    assert "every critical-module change" in high["security-reviewer"]
    assert mid["migration-reviewer"] == high["migration-reviewer"] == "A migration"
    assert mid["design-reviewer"] == high["design-reviewer"] == "A visible change"
    assert {r for r in table_rows(task("full-high")).values() if r.lower().startswith("the same")} == set()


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
    assert "2 rounds" in section


def test_async_question_wording_is_there():
    t = task()
    assert "waiting on owner" in t and "word for word" in t and "numbered" in t


def test_a_task_without_acceptance_criteria_is_not_started():
    assert "not started" in task() and "ask the owner to confirm" in task()


def test_no_ui_repo_has_no_screen_steps_and_a_ui_repo_does():
    assert "screenshot" not in task("min-low").lower() and "make screens" not in task("min-low")
    assert "make screens" in task("full-high") and "webapp-testing" in task("full-high")


def test_ai_step_only_with_b4():
    assert "docs/research/" not in task("min-low") and "docs/research/" in task("full-high")


def test_switch_on_wording_follows_the_stage():
    data = profile_data("full-high")
    for stage, words in (("pilot", "it is on"), ("production", "flag rollout"), ("prototype", "it is on")):
        data["answers"]["S1"] = stage
        assert words in skill_text("task", context(data, **FULL)), stage


def task_with(**answers):
    data = profile_data("full-high")
    data["answers"].update(answers)
    return skill_text("task", context(data, **FULL))


def test_merge_wording_follows_c2():
    person = task_with(C2="person")
    assert "never merge" in person and "wrappers/merge.py" not in person
    for c2 in ("agent", "agent-low-risk"):
        t = task_with(C2=c2)
        assert "after checks and reviews" in t, c2
        # Section 07: agents run the merge wrapper, which needs the owner's grant, never the raw command.
        assert "`python3 tools/guard/wrappers/merge.py <pr> --decision <id>`" in t, c2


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
    assert "safety-reviewer" in step3 and "a person too, if the owner asks" in step3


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


def test_report_style_follows_c4():
    plain, technical = report(C4="plain"), report(C4="technical")
    assert "no file paths" in plain.lower() and "no file paths" not in technical.lower()
    assert "file paths" in technical.lower() and plain != technical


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
