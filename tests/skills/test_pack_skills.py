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
ALL = ["add-check", "add-workflow", *PACK_SKILLS]


def entry(skill):
    return next(f for f in FILES if f["dest"] == f".claude/skills/{skill}/SKILL.md")


def rendered_in(skill, ctx):
    return truth(entry(skill)["when"], ctx)


def test_conditional_skills_follow_the_answers():
    for skill, (when, _) in PACK_SKILLS.items():
        assert entry(skill)["when"] == when and entry(skill)["kind"] == "seeded", skill
    assert entry("add-check")["when"] == "true" and entry("add-check")["kind"] == "seeded"
    have = lambda name: {s for s in ALL if rendered_in(s, VARIANTS[name])}  # noqa: E731
    assert have("min-low") == {"add-check", "add-workflow", "add-module", "add-adapter"}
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


def test_add_screen_leaves_the_menu_snapshots_to_the_tools():
    # tools/guard/stack.toml on main lists frontend/e2e/rules/__snapshots__/** as generated (R-GEN): the
    # hook blocks a hand edit. tools/screens.py writes them from nav.ts (the scaffold calls it; make api
    # runs it), on the checks branch.
    t = skill_text("add-screen", VARIANTS["full-high"])
    assert "update the per-role menu snapshots" not in t
    assert "`make api`" in t and "R-GEN" in t and "never by hand" in t


def test_every_pack_skill_has_a_judgment_section_with_tests_and_the_spec():
    for skill in ("add-module", "add-adapter", "add-job", "add-ai-job", "add-migration"):
        t = skill_text(skill, VARIANTS["full-high"])
        assert "make verify" in t and "test" in t.lower(), skill
    assert "docs/spec/" in skill_text("add-module", VARIANTS["full-high"])


def test_migration_skill_carries_the_never_edit_rule_and_the_ask_first_wording():
    t = skill_text("add-migration", VARIANTS["full-high"])
    assert "never edit" in t.lower() and "reversible" in t.lower()
    assert "changes existing data" in skill_text("add-migration", VARIANTS["mid-medium"])


def test_add_migration_asks_before_the_scaffold_where_a_new_migration_is_ask_first():
    # The hook (guard/rules/ask_gate.py) blocks a new migration file written with an edit tool, but
    # `make new-migration` writes it from a script the hook can't see (an accepted limit, R035), and
    # the file's name is known only after it runs. So the skill says to ask first and name the file after.
    for variant in ("mid-medium", "full-high"):
        t = skill_text("add-migration", VARIANTS[variant])
        ask = t.index("`new_migrations = true`")
        assert ask < t.index("`make new-migration MODULE="), variant
        assert "can't see" in t and "after the scaffold" in t.lower(), variant


def test_add_migration_says_an_add_only_one_needs_no_yes():
    """R071.2: DRY=1 says which; the proof is the reviewer's PASS line in the PR, and CI reads the file itself."""
    for variant in ("mid-medium", "full-high"):
        t = skill_text("add-migration", VARIANTS[variant])
        assert "`add-only`" in t and "`needs a yes`" in t and "no yes" in t, variant
        assert "`migration-reviewer: PASS`" in t and "Reviews section" in t, variant
        assert t.index("DRY=1") < t.index("`add-only`") < t.index("Ask the owner"), variant
        assert "in a migration of its own" in t, variant  # don't mix what needs a yes into one that doesn't


def test_add_adapter_points_at_facts_for_a_service_the_owner_hasnt_named():
    for variant in VARIANTS:
        t = skill_text("add-adapter", VARIANTS[variant])
        assert "`docs/facts.md` › Ask first" in t and "have not named" in t, variant


def test_the_task_skill_says_where_the_migration_reviewers_pass_goes():
    for variant in ("mid-medium", "full-high"):
        t = skill_text("task", VARIANTS[variant])
        assert "`migration-reviewer: PASS`" in t and "more than add tables or columns" in t, variant


def test_ai_job_skill_sends_going_live_through_the_wrapper_and_never_calls_a_provider():
    t = skill_text("add-ai-job", VARIANTS["full-high"])
    # Plan 04's wrappers live in tools/guard/wrappers/ (its file structure, plan 06, plan 02's Makefile).
    assert "`python3 tools/guard/wrappers/prompt_live.py <job> <version> --decision <id>`" in t
    assert "backend/modules/ai/" in t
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
        ["make decision", "tools/checks/", "harness", "docs/rules.md", "wrappers/accept_edit.py", "make verify"],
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


def test_add_check_keeps_every_file_the_render_writes_from_the_profile_in_step():
    # SQ11: a later render must write what the hand edit wrote. The render writes the resolved rule
    # list (tools/checks/rules.json, plan 03) and the guards' config (tools/guard/config.toml, plan 04,
    # whose `rules` list is the set the hook enforces) from the profile, so the skill names both.
    t = check_text()
    steps = re.split(r"^### \d+\. ", t, flags=re.M)[1:]
    assert "`tools/checks/rules.json`" in steps[6]
    step5 = steps[4]
    for part in ("`[[immutable.never]]`", "`[[generated.never]]`", "`[[ask.never]]`", "`rules`"):
        assert part in step5, part
    assert "`python3 tools/guard/wrappers/accept_edit.py <path> --decision <id>`" in steps[7]
    assert '"capability": "prose-only"' in steps[6]  # profile.json is JSON


def test_add_check_rebuilds_the_derived_files_with_make_rules_and_never_edits_them():
    """Plan 08 T3 review: the rule list and the facts file's Never block are rebuilt from the profile by
    `make rules`, never edited (a hand edit fails the rules check and `make rules` refuses to write over it). The
    skill says so, and the docs/rules.md entry it has the agent write carries its anchor line, which
    `docs/rules.md#<id>` links (the facts file's pointer to a long rule, every check's `Why:`) need."""
    step7 = re.split(r"^### \d+\. ", check_text(), flags=re.M)[7]
    assert "make rules" in step7 and "`docs/facts.md`" in step7
    assert "Add it to `tools/checks/rules.json`" not in step7
    assert '"state": "pending"` in `tools/checks/rules.json`' not in step7  # make rules writes it
    assert "never edit" in step7.lower()
    assert '<a name="r-never-<n>"></a>' in step7


def test_add_check_sees_the_planted_test_fail_before_the_instance_counts():
    # Step 5 adds the instance, so step 6's fail-first run must take it out for that run (not say
    # "with the instance left out" as though it was never added).
    step6 = re.split(r"^### \d+\. ", check_text(), flags=re.M)[6]
    assert "take the new `[[instance]]` out" in step6 and "put it back" in step6
    assert "copy it" in step6  # an existing planted file of the same capability: same bytes as the render


def test_add_check_prose_only_skips_the_check_steps_and_the_yes_is_never_defaulted():
    t = check_text()
    assert "skip steps 5 and 6" in t.lower()
    step3 = re.split(r"^### \d+\. ", t, flags=re.M)[3]
    assert "never" in step3.lower() and "default" in step3.lower()
    assert "one of your" not in step3  # a check is the owner's decision, not a question the budget can default


def menu_row(text, capability):
    return next(line for line in text.splitlines() if line.startswith(f"| `{capability}` |"))


HOOK_RULES = {
    "generated-path": "[[generated.never]]",
    "immutable-path": "[[immutable.never]]",
    "ask-gate": "[[ask.never]]",
}


def test_add_check_puts_a_hook_rule_in_the_guards_config_not_a_data_file():
    # The checks (branch v0-03-checks: tools/checks/checklib.py GUARDED_BY_HOOK; generated_path.py,
    # immutable_path.py and ask_gate.py read tools/guard/config.toml) write no tools/checks/<capability>.toml
    # for the three rules the hook enforces, and the guard's key is `globs`, a list.
    t = check_text()
    for capability, table in HOOK_RULES.items():
        row = menu_row(t, capability)
        assert "no data file" in row and f"`{table}`" in row and "`tools/guard/config.toml`" in row, capability
        assert "`glob`" not in row, capability
        assert ("`rule` and `globs`" if capability != "ask-gate" else "`rule`, `paths` and `commands`") in row
    step5 = re.split(r"^### \d+\. ", t, flags=re.M)[5]
    assert "there is no data file" in step5 and "read `tools/guard/config.toml` too" not in step5


def test_add_check_names_the_keys_pii_guard_refuses_to_run_without():
    # tools/checks/pii_guard.py (v0-03-checks) validate(): `places` is some of logs, fixtures, prompts;
    # one of kinds, fields, texts; and each place names the files it reads (`code` for logs and prompts,
    # `fixtures`, `prompts`), or the check stops with a DataError.
    row = menu_row(check_text(), "pii-guard")
    for key in ("`places`", "`logs`", "`fixtures`", "`prompts`", "`code`", "`kinds`", "`fields`", "`texts`"):
        assert key in row, key
    for kind in ("`email`", "`phone`", "`id-number`", "`card`"):
        assert kind in row, kind
    assert "required" in row


def test_add_check_says_how_to_start_a_data_file_a_low_repo_lacks():
    # At Low the checks write no boundary.toml, pii_guard.toml, immutable_record.toml or scoped_data.toml.
    t = check_text("min-low")
    assert "no `tools/checks/boundary.toml`" in t
    assert "create it" in t and "other data files" in t
    assert "`tools/checks/<capability>.py`" in t  # each runner's docstring says what its keys mean


def check_steps(name="full-high"):
    return re.split(r"^### \d+\. ", check_text(name), flags=re.M)


def test_a_behaviour_rule_comes_with_its_table_test():
    # tools/checks/rule_test.py (v0-03-checks): an active rule-test rule needs test_<slug>_table in a
    # test_*.py under backend/modules/<module>/, parametrized and asserting; without it the check fails.
    t = check_text()
    # 08-T3: the example is `R-NEVER-<n>` (was R-NEVER-5, which a fresh repo doesn't have: the references check)
    assert "`test_<slug>_table`" in t and "`test_r_never_<n>_table`" in t
    assert "`backend/modules/<module>/`" in t and "parametrize" in t


def test_a_rule_waiting_for_its_target_is_pending_with_no_planted_test():
    # test_registry.py (v0-03-checks) refuses a planted test for a rule that isn't active, and a pending
    # rule's entry must say `- Planted violation: pending (...)`.
    steps = check_steps()
    assert '`"state": "pending"`' in steps[7] and "`- Planted violation: pending (<what it waits for>)`" in steps[7]
    assert "no planted test" in steps[7]
    assert "pending rule" in steps[0] and "skip step 6" in steps[0]


def test_accept_edit_is_run_only_for_owned_files_that_were_there():
    # accept_edit.py refuses a seeded file (docs/rules.md), a file the manifest doesn't list
    # (.rekha/profile.json, a new planted test) and prints "Commit .rekha/manifest.json too".
    step8 = check_steps()[8]
    assert "`docs/rules.md`" in step8 and "`.rekha/profile.json`" in step8 and "created" in step8
    assert "commit `.rekha/manifest.json`" in step8.lower()
    assert "`make test`" in check_steps()[9]  # the planted test runs through make, never bare pytest


def test_an_exception_edit_also_waits_for_the_click():
    t = check_text()
    section = t[t.index("## An exception") :]
    assert "click" in section.split("## Asking")[0]


def test_add_module_makes_a_module_critical_with_one_command():
    # Plan 08 T16 changed this test's expectation (it was: edit `answers.H1`, the `critical` list and R-PURE's
    # `only_in` by hand, then ask the owner to render again): a critical module is one operation now,
    # `make new-module ... CRITICAL=1 DECISION=<id>`, which does all of it together or nothing (and the render).
    t = skill_text("add-module", VARIANTS["full-high"])
    step = t[t.index("### 1.") : t.index("### 2.")]
    assert "`make new-module NAME=<name> CRITICAL=1 DECISION=<id>`" in step
    assert "both the module and `.rekha/profile.json`" in step and "MODULES=<name>" in step
    assert (
        "`answers.H1`" in step
        and "`modules.layers`" in step
        and "`critical` list in `architecture/layers.toml`" in step
    )
    assert "`docs/rules.md`" in step and "`make rules`" in step and "renders the setup again" in step
    assert "`rekha` on PATH" in step and "writes nothing" in step and "already there" in step
    assert "Don't edit those files by hand" in step
    # the hand steps are gone: no `only_in` edit, no accept_edit.py, no "ask the owner to render"
    assert "`only_in`" not in step and "accept_edit.py" not in step and "ask the owner to render" not in step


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
    # Needs plan 03 T1 (test_registry.py, on branch v0-03-checks) and plan 07's sample CI: render a
    # profile, apply the listed edits for a banned-api never with a script, and run
    # `backend/tests/rules/test_registry.py`.
    pytest.skip("needs the registry test (plan 03 T1) and plan 07's sample CI")


# --- plan 08 T12: add-workflow, add-check's lifecycle, the idempotency rules ------------------------------


def recipe(skill, ctx="full-high"):
    return skill_text(skill, VARIANTS[ctx])


def test_add_workflow_is_registered_seeded_and_always_rendered():
    e = entry("add-workflow")
    assert e["kind"] == "seeded" and e["role"] == "instruction" and e["when"] == "true"
    assert (SKILLS / "add-workflow" / "SKILL.md.j2").is_file()


def test_add_workflow_is_a_numbered_recipe_of_eight_steps_in_order():
    t = recipe("add-workflow")
    heads = re.findall(r"^### (\d+)\. (.+)$", t, re.M)
    assert [int(n) for n, _ in heads] == list(range(1, 9)), heads
    words = ["kind", "owner", "order", "give up", "scaffold", "fail", "build", "spec"]
    for (_, title), want in zip(heads, words, strict=True):
        assert want.lower() in title.lower(), (title, want)


def test_add_workflow_uses_make_new_workflow_with_steps_required():
    t = recipe("add-workflow")
    assert "`make new-workflow MODULE=<module> NAME=<name> KIND=<kind> STEPS=<module.function,...>`" in t
    assert "STEPS" in t and "required" in t
    assert "never" in t.lower() and "answers" not in t


def test_add_workflow_tells_the_agent_to_update_a_pending_rules_entry_points_line():
    t = recipe("add-workflow")
    assert "`- Entry points:`" in t and "`docs/rules.md`" in t and "`later:`" in t
    assert "`make verify` fails" in t


def test_add_workflow_asks_the_owner_what_giving_up_means_and_records_it():
    t = recipe("add-workflow")
    step = t[t.index("### 4.") : t.index("### 5.")]
    assert "ask the owner" in step.lower() and "give up" in step and "needs_person" in step
    assert "spec page" in step


def test_add_workflow_kinds_two_and_three_only_with_jobs_on():
    on, off = recipe("add-workflow", "full-high"), recipe("add-workflow", "min-low")
    assert "`later`" in on and "`external`" in on and "idempotency key" in on
    assert "`later`" not in off and "`external`" not in off and "`transaction`" in off
    assert "background jobs" in off  # the one line that says why only one kind is here


def test_add_workflow_lists_where_each_thing_lives_and_keeps_the_workflow_below_the_owner():
    t = recipe("add-workflow")
    for f in ("endpoint.py", "service.py", "logic.py", "workflow.py"):
        assert f in t
    assert "above every module it calls" in t and "api.py" in t


def test_add_workflow_hands_back_to_task():
    assert "hand back to the `task` skill" in recipe("add-workflow").splitlines()[-1]


def test_add_check_never_tells_the_agent_to_edit_rules_json_or_facts():
    t = recipe("add-check")
    assert "`make rules`" in t
    for line in t.splitlines():
        if "rules.json" in line or "docs/facts.md" in line:
            assert "never" in line.lower() or "rebuild" in line.lower() or "make rules" in line, line
    assert "edit `tools/checks/rules.json`" not in t


def test_add_check_decision_names_modules_and_rules_and_real_paths():
    t = recipe("add-check")
    step = t[t.index("### 4.") : t.index("### 5.")]
    assert "`make decision NAME=<short-name> MODULES=<module or repo> RULES=<rule id>`" in step
    assert "real path" in step and "`.rekha/profile.json`" in step


def test_add_check_covers_pending_activation_and_the_fingerprint():
    t = recipe("add-check")
    assert "fingerprint" in t and "`make rules`" in t
    assert "Planted violation: pending" in t and "Entry points: none yet" in t
    act = t[t.index("## Activating a pending rule") : t.index("## An exception, not a rule")]
    assert "`make rule-activate RULE=R-NEVER-<n> TARGET=<target> DECISION=<id>`" in act
    assert "names the rule, the target and `.rekha/profile.json`" in act
    # R071.1: none of that for a never the owner gave in the interview, unchanged since
    assert "`make rule-activate RULE=R-NEVER-<n> TARGET=<target>`" in act and "no new yes" in act
    assert "0001" in act and "proposed" in act and "changed since" in act
    assert "default rule" in act and "R-APPEND" not in act
    assert "none apply yet (checked:" in act and "Not applicable:" in act
    assert "blocked" in act and "allowed" in act and "boundary" in act and "retried" in act


def test_add_check_calls_the_gateway_file_level():
    t = recipe("add-check")
    assert "gateway" in t and "file-level" in t and "one public function" in t
    assert "`banned-api`" in t[t.index("A rule that guards an outside effect") :]


def test_add_check_keeps_accept_edit_for_files_the_agent_really_edited():
    t = recipe("add-check")
    assert "really edited" in t and "`accept_edit.py`" in t


def test_tdd_starts_a_rule_change_with_the_failing_table_and_wiring_tests():
    t = recipe("tdd")
    assert "a rule" in t.lower() and "table test" in t and "wiring test" in t


@pytest.mark.parametrize("skill", ["add-adapter", "add-job"])
def test_outside_effects_take_an_idempotency_key(skill):
    t = recipe(skill)
    assert "idempotency_key" in t or "idempotency key" in t


def test_add_job_is_safe_to_run_twice_and_reaches_outside_only_through_the_gateway_file():
    t = recipe("add-job")
    assert "run twice" in t and "gateway" in t and "`docs/rules.md`" in t


def test_report_starts_behaviour_answers_from_make_context():
    t = recipe("report")
    assert "Answers about behaviour start from `make context`, then the code." in t


def test_add_workflow_asks_only_what_facts_ask_first_lists():
    """Review: step 4 added "what an end user receives" as always asked, but at Low that isn't on facts › Ask first,
    so under decide the skill asked a question the facts say not to. The facts file is the one list."""
    t = recipe("add-workflow", "min-low")
    step = t[t.index("### 4.") : t.index("### 5.")]
    assert "What an end user receives" not in step
    assert "`docs/facts.md` › Ask first" in step


def test_add_module_fills_the_spec_page_as_facts_decides_says():
    """Review: "Behaviour is decided by the owner: write only what they decided" sent an agent under decide to ask
    a product question, or to leave the page empty."""
    t = skill_text("add-module", VARIANTS["full-high"])
    step = t[t.index("### 3.") : t.index("### 4.")] if "### 4." in t else t[t.index("### 3.") :]
    assert "write only what they decided" not in step
    assert "`docs/facts.md` › Decides" in step and "agent default" in step


def test_add_module_step_2_shows_the_critical_command_and_step_1_raises_a_never_that_names_the_module():
    """After T16: step 2's example shows CRITICAL=1, and a never of the owner's that names the module plainly is a
    reason to ask whether it is critical (the owner decides: it edits the profile)."""
    t = skill_text("add-module", VARIANTS["full-high"])
    one, two = t[t.index("### 1.") : t.index("### 2.")], t[t.index("### 2.") : t.index("### 3.")]
    assert "`make new-module NAME=<name> CRITICAL=1 DECISION=<id>`" in two
    assert "`docs/facts.md` › Never" in one and "names the module" in one and "raise" in one


def test_add_screen_asks_no_yes_for_a_label():
    """R082: where the label is written, the skill says whose words it has."""
    t = recipe("add-screen")
    route = next(line for line in t.splitlines() if line.startswith("- **The route:**"))
    assert "the task's" in route and "your pick" in route and "needs no yes" in route
