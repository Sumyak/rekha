"""add-check and the pack skills (plan 05 T5)."""

import re
import tomllib

import pytest

from rekha import ROOT
from rekha.expr import truth
from tests.skills.render_helpers import (
    SKILLS,
    exists,
    front_matter,
    make_targets,
    named_make_targets,
    named_paths,
    repo_paths,
    repo_variants,
    skill_text,
)

VARIANTS = repo_variants()
FILES = tomllib.loads((ROOT / "adapters/claude/files.toml").read_text())["file"]
CAPS = tomllib.loads((ROOT / "core/capabilities.toml").read_text())["capability"]
NEVER_MENU = {k: v for k, v in CAPS.items() if v.get("never_menu")}
# skill -> (the `when` it must carry, the make target it wraps)
PACK_SKILLS = {
    "add-module": ("true", "new-module"),
    "add-screen": ("flags.has_ui", "new-screen"),
    "add-adapter": ("true", "new-adapter"),
    "add-migration": ("flags.has_db", "new-migration"),
    "add-job": ("flags.has_jobs", "new-job"),
    "add-ai-job": ("flags.has_ai", "new-ai-job"),
}
ALL = ["add-check", *PACK_SKILLS]


def entry(skill):
    return next(f for f in FILES if f["dest"] == f".claude/skills/{skill}/SKILL.md")


def rendered_in(skill, ctx):
    return truth(entry(skill)["when"], ctx)


def test_conditional_skills_follow_the_answers():
    for skill, (when, _) in PACK_SKILLS.items():
        assert entry(skill)["when"] == when and entry(skill)["kind"] == "seeded", skill
    assert entry("add-check")["when"] == "true" and entry("add-check")["kind"] == "seeded"
    have = lambda name: {s for s in ALL if rendered_in(s, VARIANTS[name])}  # noqa: E731
    assert have("min-low") == {"add-check", "add-module", "add-adapter"}
    assert have("full-high") == set(ALL)
    assert "add-job" in have("mid-medium") and "add-ai-job" in have("mid-medium")


def test_add_job_needs_e4_and_add_ai_job_needs_b4():
    from tests.skills.render_helpers import FULL, context, profile_data

    data = profile_data("full-high")
    data["answers"]["E4"] = False
    ctx = context(data, **FULL)
    assert not rendered_in("add-job", ctx) and rendered_in("add-ai-job", ctx)
    data["answers"].update(E4=True, B4=False)
    ctx = context(data, **FULL)
    assert rendered_in("add-job", ctx) and not rendered_in("add-ai-job", ctx)


@pytest.mark.parametrize("skill", ALL)
def test_front_matter(skill):
    fm = front_matter(skill_text(skill, VARIANTS["full-high"]))
    assert fm["name"] == skill and fm["description"].startswith('"Use ')
    assert (SKILLS / skill / "SKILL.md.j2").is_file()


@pytest.mark.parametrize("skill", sorted(PACK_SKILLS))
def test_each_pack_skill_names_its_scaffold_target(skill):
    text = skill_text(skill, VARIANTS["full-high"])
    assert f"`make {PACK_SKILLS[skill][1]} " in text
    assert PACK_SKILLS[skill][1] in make_targets(VARIANTS["full-high"])
    assert "hand back to the `task` skill" in text.splitlines()[-1]


def test_scaffold_arguments_are_the_ones_plan_02_names():
    t = {s: skill_text(s, VARIANTS["full-high"]) for s in PACK_SKILLS}
    assert "`make new-module NAME=" in t["add-module"] and "ABOVE=" in t["add-module"]
    assert "`make new-screen NAME=" in t["add-screen"] and "ROLES=" in t["add-screen"]
    assert "`make new-adapter MODULE=" in t["add-adapter"] and "NAME=" in t["add-adapter"]
    assert "`make new-migration MODULE=" in t["add-migration"]
    assert "`make new-job MODULE=" in t["add-job"]
    assert "`make new-ai-job NAME=" in t["add-ai-job"]


def test_add_screen_lists_the_judgment_parts():
    t = skill_text("add-screen", VARIANTS["full-high"])
    for part in (
        "route",
        "frontend/src/app/nav.ts",
        "frontend/src/shared/links.ts",
        "snapshot",
        "loading",
        "empty",
        "error",
    ):
        assert part in t, part
    assert "`design` skill" in t


def test_every_pack_skill_has_a_judgment_section_with_tests_and_the_spec():
    for skill in ("add-module", "add-adapter", "add-job", "add-ai-job", "add-migration"):
        t = skill_text(skill, VARIANTS["full-high"])
        assert "make verify" in t and "test" in t.lower(), skill
    assert "docs/spec/" in skill_text("add-module", VARIANTS["full-high"])


def test_migration_skill_carries_the_never_edit_rule_and_the_ask_first_wording():
    t = skill_text("add-migration", VARIANTS["full-high"])
    assert "never edit" in t.lower() and "reversible" in t.lower()
    assert "migrations that change existing data" in skill_text("add-migration", VARIANTS["mid-medium"])


def test_ai_job_skill_sends_going_live_through_the_wrapper_and_never_calls_a_provider():
    t = skill_text("add-ai-job", VARIANTS["full-high"])
    assert "tools/guard/prompt_live.py" in t and "backend/modules/ai/" in t
    assert "made-up" in t and "docs/research/" in t


# --- add-check ---------------------------------------------------------------------------------


def check_text(name="full-high"):
    return skill_text("add-check", VARIANTS[name])


def test_add_check_lists_the_nine_menu_kinds_and_prose_only():
    t = check_text()
    assert len(NEVER_MENU) == 9
    for cap, info in NEVER_MENU.items():
        row = next(line for line in t.splitlines() if line.startswith(f"| `{cap}` |"))
        for param in info["params"]:
            assert param in row, (cap, param)
        assert info["kind"].lower().rstrip(".") in row.lower(), cap
    assert "prose only" in t.lower() and "reason" in t.lower()


def test_add_check_steps_in_order():
    t = check_text()
    heads = re.findall(r"^### (\d+)\. (.+)$", t, re.M)
    assert [int(n) for n, _ in heads] == list(range(1, 10))
    titles = [h.lower() for _, h in heads]
    for title, key in zip(
        titles,
        [
            "restate",
            "capability",
            "owner's yes",
            "decision",
            "instance",
            "planted",
            "write the rule",
            "owned",
            "verify",
        ],
        strict=True,
    ):
        assert key in title, (title, key)
    # the commands and files appear in step order
    steps = re.split(r"^### \d+\. ", t, flags=re.M)[1:]
    for step, needle in zip(
        steps[3:9],
        ["make decision", "tools/checks/", "harness", "docs/rules.md", "accept_edit.py", "make verify"],
        strict=True,
    ):
        assert needle in step, needle
    assert ".rekha/profile.json" in steps[6]


def test_add_check_names_the_registry_test_and_why():
    t = check_text()
    assert "backend/tests/rules/test_registry.py" in t and "render" in t
    assert "same" in t.lower()


def test_add_check_needs_no_plugin():
    t = check_text()
    assert not re.search(r"`rekha\b|/rekha:", t)
    assert "without Rekha" in t or "no plugin" in t.lower()


def test_add_check_never_edits_owned_files_without_a_decision():
    t = check_text()
    assert "--decision" in t and "accept_edit.py" in t
    assert "owned" in t


def test_add_check_proposes_and_waits():
    t = check_text()
    assert "propose" in t.lower() and "wait for" in t.lower()
    assert "never" in t.lower()
    # a rule that matches nothing, or has no planted test, is not a rule
    assert "planted" in t and "fail" in t


def test_planted_test_is_three_lines_calling_the_shared_harness():
    t = check_text()
    block = re.search(r"```python\n(.+?)```", t, re.S)
    assert block
    lines = [x for x in block.group(1).splitlines() if x.strip()]
    assert len(lines) <= 4 and "harness" in block.group(1)


# --- everything named exists ---------------------------------------------------------------------


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("skill", ALL)
def test_skills_name_only_things_that_exist(variant, skill):
    ctx = VARIANTS[variant]
    if not rendered_in(skill, ctx):
        pytest.skip(f"{skill} is not rendered in {variant}")
    text = skill_text(skill, ctx)
    assert named_make_targets(text) <= make_targets(ctx), named_make_targets(text) - make_targets(ctx)
    patterns = repo_paths(ctx)
    missing = sorted(p for p in named_paths(text) if not exists(p, patterns))
    assert not missing, missing


def test_no_skill_names_a_target_the_repo_lacks_even_at_its_smallest():
    # The point of the plan's first review focus: add-job in a repo without E4 is never rendered.
    low = VARIANTS["min-low"]
    for skill in ("add-job", "add-ai-job", "add-screen", "add-migration"):
        assert not rendered_in(skill, low)
    assert "new-job" not in make_targets(low) and "new-ai-job" not in make_targets(low)


@pytest.mark.sample
def test_following_add_check_by_hand_keeps_the_registry_test_green():
    # Needs plan 02 (the pack) and plan 03 T1 (test_registry.py), neither on this branch. It runs in
    # plan 07's sample CI: render a profile, apply the listed edits for a banned-api never with a
    # script, and run `backend/tests/rules/test_registry.py`.
    pytest.skip("needs the pack (plan 02) and the registry test (plan 03 T1): runs in plan 07's sample CI")
