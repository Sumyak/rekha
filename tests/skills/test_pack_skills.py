"""The skills a repo gets: they name only what that repo has, and hold what a newcomer couldn't guess."""

import re
import tomllib

import pytest

from rekha import ROOT
from rekha.expr import truth
from tests.skills.render_helpers import (
    FULL,
    MAKE_ARGS,
    SKILLS,
    context,
    exists,
    front_matter,
    make_calls,
    make_targets,
    named_make_targets,
    named_paths,
    profile_data,
    repo_paths,
    repo_variants,
    skill_text,
)

VARIANTS = repo_variants()
FILES = tomllib.loads((ROOT / "adapters/claude/files.toml").read_text())["file"]
CAPS = tomllib.loads((ROOT / "core/capabilities.toml").read_text())["capability"]
NEVER_MENU = {k: v for k, v in CAPS.items() if v.get("never_menu")}
# skill -> (the `when` it must carry, the make target it wraps)
SCAFFOLDS = {
    "add-module": ("'new-module' in commands", "new-module"),
    "add-screen": ("flags.has_ui", "new-screen"),
    "add-adapter": ("'new-adapter' in commands", "new-adapter"),
    "add-migration": ("flags.has_db and 'new-migration' in commands", "new-migration"),
    "add-job": ("flags.has_jobs and 'new-job' in commands", "new-job"),
    "add-ai-job": ("flags.has_ai and 'new-ai-job' in commands", "new-ai-job"),
    "add-workflow": ("'new-workflow' in commands", "new-workflow"),
    "cleanup": ("true", "cleanup"),
}
ALL = ["add-check", *SCAFFOLDS]


def entry(skill):
    return next(f for f in FILES if f["dest"] == f".claude/skills/{skill}/SKILL.md")


def rendered_in(skill, ctx):
    return truth(entry(skill)["when"], ctx)


def recipe(skill, name="full-high"):
    return skill_text(skill, VARIANTS[name])


def test_a_repo_gets_the_skills_its_answers_need():
    for skill, (when, _) in {"add-check": ("true", ""), **SCAFFOLDS}.items():
        e = entry(skill)
        assert (e["when"], e["kind"], e["role"]) == (when, "seeded", "instruction"), skill
    have = {name: {s for s in ALL if rendered_in(s, ctx)} for name, ctx in VARIANTS.items()}
    assert have["min-low"] == {"add-check", "add-workflow", "add-module", "add-adapter", "cleanup"}
    assert have["full-high"] == set(ALL)


def test_the_folder_holds_the_listed_skills_and_nothing_else():
    """What the page says in a line has no skill: the way of working, reports, tests first, debugging."""
    folders = {p.name for p in SKILLS.iterdir() if p.is_dir()}
    listed = {f["dest"].split("/")[2] for f in FILES if f["dest"].startswith(".claude/skills/")}
    assert folders == listed == {*ALL, "design"}
    assert not [f["dest"] for f in FILES if f["dest"].startswith(".claude/agents/")]


def test_add_job_needs_e4_and_add_ai_job_needs_b4():
    data = profile_data("full-high")
    data["answers"]["E4"] = False
    ctx = context(data, **FULL)
    assert not rendered_in("add-job", ctx) and rendered_in("add-ai-job", ctx)
    data["answers"].update(E4=True, B4=False)
    ctx = context(data, **FULL)
    assert rendered_in("add-job", ctx) and not rendered_in("add-ai-job", ctx)


@pytest.mark.parametrize("skill", ALL)
def test_front_matter(skill):
    fm = front_matter(recipe(skill))
    assert fm["name"] == skill and fm["description"].startswith('"Use when ')


@pytest.mark.parametrize("skill", ALL)
def test_a_skill_is_short(skill):
    assert len(recipe(skill).splitlines()) <= 90


@pytest.mark.parametrize("skill", sorted(SCAFFOLDS))
def test_each_scaffold_skill_gives_its_command_with_what_it_needs(skill):
    target = SCAFFOLDS[skill][1]
    given = [args for name, args in make_calls(recipe(skill)) if name == target]
    assert given and all(MAKE_ARGS.get(target, set()) <= args for args in given), (skill, given)
    assert target in make_targets(VARIANTS["full-high"])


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


def test_the_smallest_repo_has_no_target_for_what_it_lacks():
    assert not {"new-job", "new-ai-job", "worker"} & make_targets(VARIANTS["min-low"])


# --- what each one must say ------------------------------------------------------------------------


def test_a_screen_lives_in_one_place_and_the_server_enforces_its_roles():
    t = recipe("add-screen")
    for part in ("frontend/src/app/nav.ts", "frontend/src/shared/links.ts", "loading, empty and error", "`design`"):
        assert part in t, part
    assert "The server enforces the same map" in t and "`make api` rewrites" in t


def test_only_a_migration_that_touches_what_is_stored_needs_a_yes():
    """R071.2, and the fourth of the six changes: the preview says which one it is, before anything is written."""
    t = recipe("add-migration")
    assert t.index("DRY=1") < t.index("**`needs a yes`**") < t.index("**Write it:**")
    assert "**`needs no yes`**: go on. It adds tables, columns, indexes or protections" in t
    assert "in a migration of its own" in t  # what needs a yes isn't mixed into what doesn't
    assert "quoting them and naming the file" in t  # what tools/checks/immutable_path.py looks for
    assert "on `main` never changes" in t


def test_the_data_safety_page_comes_before_the_first_sensitive_field():
    assert "`docs/data-safety.md`" in recipe("add-migration", "full-high")
    assert "`docs/data-safety.md`" not in recipe("add-migration", "calm")


def test_what_acts_outside_is_safe_to_repeat():
    assert "`idempotency_key`" in recipe("add-adapter")
    job = recipe("add-job")
    assert "Safe to run twice" in job and "idempotency key" in job and "gateway file" in job


def test_an_outside_service_the_owner_hasnt_named_is_theirs_to_agree_to():
    assert "A service the owner hasn't named" in recipe("add-adapter")


def test_a_prompt_goes_live_only_past_the_check():
    t = recipe("add-ai-job")
    assert "`backend/modules/ai/live.toml`" in t and "without a passing eval record" in t
    assert "a version that was evaluated is never edited" in t and "made-up data only" in t


def test_one_command_makes_a_module_critical():
    t = recipe("add-module")
    assert "`CRITICAL=1`" in t and "makes an existing module critical" in t and "`rekha` on PATH" in t
    assert "DECISION=" not in t


# --- add-check -------------------------------------------------------------------------------------


def test_add_check_lists_every_kind_a_never_can_have():
    t = recipe("add-check")
    rows = dict(re.findall(r"^\| `([a-z-]+)` \| (.+) \|$", t, re.M))
    assert set(rows) == set(NEVER_MENU)
    for cap, info in NEVER_MENU.items():
        for param in info["params"]:
            assert f"`{param}`" in rows[cap], (cap, param)
        assert info["kind"].lower().rstrip(".") in rows[cap].lower(), cap
    assert "`prose-only` with a `reason`" in t and "nothing fails when it is broken" in t


def test_add_check_goes_through_the_profile_the_owners_words_and_the_planted_test():
    t = recipe("add-check")
    steps = ["`.rekha/profile.json`", "make decision", "rekha render --profile", "`make verify`. The planted test"]
    assert [t.index(s) for s in steps] == sorted(t.index(s) for s in steps)
    assert "the owner's words quoted" in t


def test_add_check_says_how_a_rule_waits_and_that_it_never_goes_back():
    part = recipe("add-check").split("## A rule that waits")[1].split("## An exception")[0]
    assert "`make rule-activate RULE=<id> TARGET=<module or module.Model>`" in part
    assert "- Entry points: none apply yet (checked:" in part and "- Not applicable:" in part
    assert "never goes back to pending" in part


def test_an_exception_runs_out_and_quotes_the_owner():
    part = recipe("add-check").split("## An exception")[1]
    assert "`.rekha/exceptions.toml`" in part and "90 days" in part and "quotes the owner" in part


# --- add-workflow ----------------------------------------------------------------------------------


def test_add_workflow_is_a_numbered_recipe_of_eight_steps_in_order():
    heads = re.findall(r"^### (\d+)\. (.+)$", recipe("add-workflow"), re.M)
    assert [int(n) for n, _ in heads] == list(range(1, 9)), heads
    words = ["kind", "owner", "order", "give up", "scaffold", "fail", "build", "spec"]
    for (_, title), want in zip(heads, words, strict=True):
        assert want in title.lower(), (title, want)


def test_add_workflow_tells_the_agent_to_update_a_pending_rules_entry_points_line():
    t = recipe("add-workflow")
    assert "`- Entry points:`" in t and "`docs/rules.md`" in t and "`later:`" in t and "`make verify` fails" in t


def test_add_workflow_settles_what_giving_up_means_as_the_facts_say_and_records_it():
    for name in ("full-high", "min-low"):
        t = recipe("add-workflow", name)
        step = t[t.index("### 4.") : t.index("### 5.")]
        assert "`docs/facts.md` › Decides" in step and "spec page" in step and "What an end user receives" not in step


def test_add_workflow_kinds_two_and_three_only_with_jobs_on():
    on, off = recipe("add-workflow"), recipe("add-workflow", "min-low")
    assert "`later`" in on and "`external`" in on and "idempotency key" in on
    assert "`later`" not in off and "`external`" not in off and "`transaction`" in off
    assert "background jobs" in off  # the one line that says why only one kind is here


def test_add_workflow_lists_where_each_thing_lives_and_keeps_the_workflow_below_the_owner():
    t = recipe("add-workflow")
    for f in ("endpoint.py", "service.py", "logic.py", "workflow.py"):
        assert f in t
    assert "above every module it calls" in t and "api.py" in t
