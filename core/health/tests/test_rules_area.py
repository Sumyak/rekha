"""The rules area: every rule in force is proven by the proof its kind of check calls for, taken from a run, and the
rules with no check or a waiting one are listed every time."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from health import proof
from health.checks import rules
from health.model import Finding, level_of
from health.output import line
from health.registry import Registry, run_checks
from health.repo import Repo
from health.tests import conftest
from health.tests.fakes import CAUGHT, evidence_says, guard_says, install

NEVER_3 = "Never send an order reminder after 9 pm"
JOBS = '''"""Jobs."""

from modules.core.api import job


@job()
def send_due() -> None: ...
'''
SECOND_JOB = """

@job()
def send_late() -> None: ...
"""


@pytest.fixture
def ready(copy: Path) -> Path:
    """A repo whose planted tests and guard cases all pass, as fakes answer them."""
    install(copy)
    guard_says(copy)
    evidence_says(copy)
    return copy


def run(root: Path, *ids: str) -> list[Finding]:
    reg = Registry()
    for c in rules_checks():
        if not ids or c.id in ids:
            reg.check(c.id, c.area, c.level)(c.fn)
    report = run_checks(Repo(root), registry=reg)
    assert not report.crashed_ids, [f.what for f in report.findings]
    return report.findings


def rules_checks():
    from health.registry import REGISTRY

    return [c for c in REGISTRY.checks.values() if c.area == "rules"]


def rows(root: Path) -> list[dict]:
    return json.loads((root / "tools/checks/rules.json").read_text())


def set_row(root: Path, rule: str, **changes) -> None:
    data = rows(root)
    next(r for r in data if r["id"] == rule).update(changes)
    (root / "tools/checks/rules.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def behaviour_rule(root: Path, *, entry_points: str = "job `orders.send_due`", extra: str = "", level: str = "high"):
    """R-NEVER-3, switched on: its table test, the job it applies to, and a wiring test per case."""
    set_row(root, "R-NEVER-3", state="active", waiting=[])
    text = (root / "docs/rules.md").read_text()
    at = text.index(f"### R-NEVER-3: {NEVER_3}")
    end = text.index("\n\n", at)
    entry = text[at:end]
    entry = re.sub(r"- Planted violation: .*", "- Planted violation: backend/tests/rules/planted/r_never_3.py", entry)
    entry = re.sub(r"- Entry points: .*", f"- Entry points: {entry_points}{extra}", entry)
    (root / "docs/rules.md").write_text(text[:at] + entry + text[end:])
    lib = Repo(root).tool("tools/checks/checklib.py")
    path, planted = lib.planted_test("rule-test", "R-NEVER-3")
    (root / path).write_text(planted)
    (root / "backend/modules/orders/tasks.py").write_text(JOBS)
    tests = root / "backend/modules/orders/tests"
    (tests / "test_reminders.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('hour', [pytest.param(22, id='blocked'), "
        "pytest.param(9, id='allowed'), pytest.param(21, id='boundary')])\n"
        "def test_r_never_3_table(hour):\n    assert hour\n"
    )
    wiring(root, "blocked", "allowed", "boundary")
    if level != "high":
        strictness(root, level)


def wiring(root: Path, *cases: str, job: str = "send_due", name: str = "test_wired.py") -> None:
    body = "from tests.rules import harness\n"
    for case in cases:
        body += (
            f'\n\n@harness.wired("R-NEVER-3", entry="job:orders.{job}", case="{case}")\n'
            f'def test_{job}_{case}(run_job):\n    run_job("orders.{job}")\n    assert run_job\n'
        )
    (root / "backend/modules/orders/tests" / name).write_text(body)


def strictness(root: Path, level: str) -> None:
    path = root / ".rekha/profile.json"
    data = json.loads(path.read_text())
    data["strictness"] = level
    path.write_text(json.dumps(data, indent=2) + "\n")


# --- the registry ----------------------------------------------------------------------------------------------------


def test_malformed_registry_is_a_finding(ready):
    path = ready / "docs/rules.md"
    text = path.read_text().replace("- Capability: banned-api", "- Capability: nonsense here", 1)
    path.write_text(text)
    found = run(ready)
    [f] = [f for f in found if f.id == "rules.registry-readable"]
    at = text[: text.index("nonsense here")].count("\n") + 1
    assert (f.status, f.level) == ("fail", 2) and re.fullmatch(r"docs/rules\.md:\d+", f.where)
    assert abs(int(f.where.split(":")[1]) - at) <= 1
    # what doesn't read docs/rules.md still ran
    assert not [f for f in found if f.id in ("rules.in-step", "rules.planted-still-caught") and f.status == "fail"]


def test_a_set_up_repo_with_its_proofs_passing_has_no_failure(ready):
    assert [f for f in run(ready) if f.status not in ("pending", "info")] == []


# --- what proves a rule ----------------------------------------------------------------------------------------------


def test_rule_without_planted_file_fails_level_2(ready):
    (ready / "backend/tests/rules/planted/r_clock.py").unlink()
    found = run(ready)
    mine = [f for f in found if "R-CLOCK (banned-api, planted)" in f.what]
    assert {(f.id, f.status, f.level) for f in mine} == {
        ("rules.every-rule-has-a-check", "fail", 2),
        ("rules.planted-still-caught", "fail", 2),
    }
    assert {f.where for f in mine} == {"backend/tests/rules/planted/r_clock.py"}
    assert len({line(f) for f in mine}) == 1  # the two checks say it in one line, which is printed once


def test_a_rule_taken_out_of_its_checks_data_fails_by_name(ready):
    path = ready / "tools/checks/banned_api.toml"
    text = path.read_text()
    path.write_text(re.sub(r'\[\[instance\]\]\nrule = "R-CLOCK"\n(?:.+\n)*', "", text))
    assert path.read_text() != text
    [f] = run(ready, "rules.every-rule-has-a-check")
    assert "R-CLOCK (banned-api)" in f.what and f.where == "tools/checks/banned_api.toml"


def test_a_kind_of_check_nobody_runs_is_never_taken_for_proven(ready):
    """A rule whose capability the repo's checks don't know: nothing runs it, so it fails, never passes unseen."""
    set_row(ready, "R-CLOCK", capabilities=["made-up"])
    found = run(ready, "rules.every-rule-has-a-check", "rules.planted-still-caught")
    assert {f.id for f in found if "R-CLOCK (made-up" in f.what and f.status == "fail"} == {
        "rules.every-rule-has-a-check",
        "rules.planted-still-caught",
    }


@pytest.mark.parametrize("outcome, word", [("skipped", "skipped"), ("missing", "never run"), ("failed", "failed")])
def test_skipped_or_missing_proof_fails_and_names_rule_capability_and_type(ready, outcome, word):
    install(ready, planted={"r_clock": outcome})
    [f] = run(ready, "rules.planted-still-caught")
    assert (f.status, f.level) == ("fail", 2)
    assert "R-CLOCK (banned-api, planted)" in f.what and word in f.what
    assert f.where == "backend/tests/rules/planted/r_clock.py" and "R-CLOCK" not in f.where


def test_two_proofs_for_one_rule_do_not_cover_another(ready):
    """As many planted tests as rules, but one rule has two and another none: the one without is named."""
    planted = ready / "backend/tests/rules/planted"
    text = (planted / "r_env.py").read_text()
    (planted / "r_clock.py").write_text(text)  # R-ENV's test again, in R-CLOCK's file
    found = run(ready, "rules.planted-still-caught")
    assert len(found) == 1 and "R-CLOCK (banned-api, planted)" in found[0].what


def test_a_planted_test_emptied_out_proves_nothing(ready):
    (ready / "backend/tests/rules/planted/r_clock.py").write_text("def test_r_clock_is_caught():\n    pass\n")
    found = run(ready, "rules.planted-still-caught")
    assert ["R-CLOCK (banned-api, planted)" in f.what for f in found] == [True]


def test_a_guard_rule_is_proven_by_the_guards_planted_case(ready):
    guard_says(ready, without=("R-GIT",))
    [f] = run(ready, "rules.planted-still-caught")
    assert "R-GIT (git-guard, guard-planted)" in f.what and f.status == "fail"
    guard_says(
        ready,
        ["R-GIT missed 1 of 3 planted cases:", "  - a force-push (expected block): the hook allowed it"],
        without=("R-GIT",),
        code=1,
    )
    [f] = run(ready, "rules.planted-still-caught")
    assert "R-GIT (git-guard, guard-planted)" in f.what and "a force-push" in f.what
    guard_says(ready, ["skipped R-DONE: this folder isn't a git repo"], without=("R-DONE",))
    [f] = run(ready, "rules.planted-still-caught")
    assert "R-DONE (stop-check, guard-planted)" in f.what and "skipped" in f.what


def test_a_missed_guard_case_fails_whatever_it_is_required_for(ready):
    """R-MAP's decisions are guarded by the hook too, though its own check is `doc-fresh`."""
    guard_says(
        ready, ["R-MAP missed 1 of 1 planted cases:", "  - edit a decision: allowed"], without=("R-MAP",), code=1
    )
    [f] = run(ready, "rules.planted-still-caught")
    assert "R-MAP" in f.what and f.status == "fail"


def test_a_guard_run_that_broke_proves_nothing(ready):
    guard_says(ready, code=2)
    found = run(ready, "rules.planted-still-caught")
    assert found and all(f.status == "fail" for f in found) and "planted cases" in found[0].what


def test_without_the_repos_tools_the_proofs_are_unknown_not_failed(copy):
    guard_says(copy)
    [f] = run(copy, "rules.planted-still-caught")
    assert f.status == "unknown" and "make setup" in f.fix


# --- behaviour rules: the table, and at High the ways in -------------------------------------------------------------


def test_a_folder_only_half_set_up_is_told_to_finish_not_that_its_checks_are_broken(ready):
    """`uv run`, which starts health, makes the Python in a fresh clone; the frontend's packages come with the
    setup, and the rules on the frontend fail without them."""
    shutil.rmtree(ready / "frontend/node_modules")
    [f] = run(ready, "rules.planted-still-caught")
    assert f.status == "unknown" and "make setup" in f.fix


def test_a_tool_that_is_not_installed_is_said_not_called_a_broken_check(ready):
    install(ready, planted={"r_sast": "no-tool"})
    [f] = run(ready, "rules.planted-still-caught")
    assert (f.status, f.level) == ("unknown", 2)
    assert "R-SAST (sast)" in f.what and "Semgrep isn't installed" in f.what and "make setup" in f.fix


def test_a_behaviour_rule_needs_its_table_test_to_have_run(ready):
    behaviour_rule(ready)
    assert run(ready, "rules.planted-still-caught") == []
    evidence_says(ready, {"test_r_never_3_table": "failed"})
    [f] = run(ready, "rules.planted-still-caught")
    assert "R-NEVER-3 (rule-test, table)" in f.what and "failed" in f.what
    assert f.where.startswith("backend/modules/orders/tests/test_reminders.py")


def test_wiring_proof_is_required_at_high_only(ready):
    behaviour_rule(ready)
    wiring(ready, "blocked", "allowed")
    [f] = run(ready, "rules.planted-still-caught", "rules.wiring-gap")
    assert (f.status, f.level) == ("fail", 2)
    assert "R-NEVER-3 (rule-test, wiring): no passed `boundary` case for job `orders.send_due`" in f.what
    strictness(ready, "medium")
    [f] = run(ready, "rules.planted-still-caught", "rules.wiring-gap")
    assert (f.id, f.status) == ("rules.wiring-gap", "info") and "R-NEVER-3" in f.what and "orders.send_due" in f.what
    strictness(ready, "low")
    assert run(ready, "rules.planted-still-caught", "rules.wiring-gap") == []


@pytest.mark.parametrize(
    "gap, named",
    [
        ("one case skipped", "`boundary` case for job `orders.send_due`"),
        ("one case deselected", "`boundary` case for job `orders.send_due`"),
        ("one case not collected", "`boundary` case for job `orders.send_due`"),
        ("one case failed", "`boundary` case for job `orders.send_due`"),
        ("a second way in with no cases", "`blocked` case for job `orders.send_late`"),
    ],
)
def test_one_missing_entry_point_case_fails_the_wiring_proof_by_name(gap, named, ready):
    behaviour_rule(ready)
    wired = ready / "backend/modules/orders/tests/test_wired.py"
    if gap == "one case skipped":
        mark = '@harness.wired("R-NEVER-3", entry="job:orders.send_due", case="boundary")'
        text = wired.read_text().replace(mark, "@pytest.mark.skip\n" + mark)
        wired.write_text("import pytest\n" + text)
    elif gap == "one case deselected":
        evidence_says(ready, {"test_send_due_boundary": "not found"})
    elif gap == "one case not collected":
        wired.write_text(wired.read_text().replace("def test_send_due_boundary", "def check_send_due_boundary"))
    elif gap == "one case failed":
        evidence_says(ready, {"test_send_due_boundary": "failed"})
    else:
        (ready / "backend/modules/orders/tasks.py").write_text(JOBS + SECOND_JOB)
    [f] = run(ready, "rules.planted-still-caught")
    assert f.what.startswith("R-NEVER-3 (rule-test, wiring): no passed ") and named in f.what, f.what
    assert f.status == "fail" and level_is_below_2(ready)


def level_is_below_2(root: Path) -> bool:
    reg = Registry()
    reg.check("guards.x", "guards", 1)(lambda repo: [])
    for c in rules_checks():
        reg.check(c.id, c.area, c.level)(c.fn)
    return level_of(run_checks(Repo(root), registry=reg)) == 1


def test_wiring_cases_are_read_from_the_run_not_from_file_names(ready):
    """A file named for the wiring tests, with none in it, proves nothing; the same tests under another file name
    prove it, and only once the run says they passed."""
    behaviour_rule(ready)
    tests = ready / "backend/modules/orders/tests"
    (tests / "test_wired.py").rename(tests / "test_other_name.py")
    assert run(ready, "rules.planted-still-caught") == []
    (tests / "test_other_name.py").unlink()
    (tests / "test_wired.py").write_text("def test_nothing():\n    assert 1 + 1 == 2\n")
    [f] = run(ready, "rules.planted-still-caught")
    assert "`blocked`" in f.what and "`allowed`" in f.what and "`boundary`" in f.what
    evidence_says(ready, {"test_send_due": "not found"})
    wiring(ready, "blocked", "allowed", "boundary")
    [f] = run(ready, "rules.planted-still-caught")
    assert "wiring" in f.what


def test_a_not_applicable_way_in_and_a_lifted_boundary_need_no_case(ready):
    behaviour_rule(
        ready,
        extra="\n- Not applicable: job `orders.send_late` (it sends nothing)\n- Boundary: none (there is no edge)",
    )
    (ready / "backend/modules/orders/tasks.py").write_text(JOBS + SECOND_JOB)
    wiring(ready, "blocked", "allowed")
    assert run(ready, "rules.planted-still-caught") == []


def test_docker_off_is_unknown_for_the_tests_that_need_the_database(ready):
    behaviour_rule(ready)
    evidence_says(ready, docker=False)
    found = run(ready, "rules.planted-still-caught")
    assert [f.status for f in found] == ["unknown"] and "Docker" in found[0].what
    install(ready, planted={"r_clock": "failed"})  # and what did fail is still said
    found = run(ready, "rules.planted-still-caught")
    assert [f.status for f in found] == ["fail", "unknown"] and "R-CLOCK" in found[0].what


# --- required(), exactly ---------------------------------------------------------------------------------------------

LOW = """
R-SECRETS deny-read guard-planted | R-SECRETS secret-scan planted | R-GIT git-guard guard-planted
R-MERGE merge-guard guard-planted | R-TESTS test-integrity guard-planted
R-GEN generated-path planted | R-GEN generated-path guard-planted | R-MIGR immutable-path planted
R-DONE stop-check guard-planted | R-NAV nav-map planted | R-LINKS banned-api planted | R-ROLES nav-map planted
R-A11Y a11y planted | R-RULES rule-test planted | R-DEPS dep-gate guard-planted | R-COOLDOWN dep-cooldown planted
R-LOCK dep-lock planted | R-CVE dep-audit planted | R-SAST sast planted | R-ROLESPLIT role-split guard-planted
R-PR pr-shape planted | R-TODO banned-api planted | R-MAP doc-fresh planted
"""
MEDIUM = (
    LOW
    + """| R-GUARDS guard-owners planted | R-GUARDS guard-owners guard-planted | R-LAYERS boundary planted
R-CLOCK banned-api planted | R-ENV banned-api planted | R-LOGS log-shape planted | R-PII pii-guard planted
R-TENANT scoped-data planted | R-STAGE banned-api planted | R-ASK ask-gate planted | R-ASK ask-gate guard-planted
R-TOKENS design-tokens planted | R-STATES ui-states planted | R-PURE banned-api planted
"""
)
EXPECTED = {
    "min-low": LOW + "| R-NEVER-1 generated-path planted | R-NEVER-1 generated-path guard-planted",
    "mid-medium": MEDIUM
    + "| R-NEVER-1 banned-api planted | R-NEVER-2 ask-gate planted | R-NEVER-2 ask-gate guard-planted",
    # R-APPEND, R-NEVER-2 and R-NEVER-3 wait for code, and R-NEVER-4 is prose only: nothing to prove yet
    "full-high": MEDIUM + "| R-AI boundary planted | R-AI ai-gate planted | R-NEVER-1 banned-api planted",
}


def triples(text: str) -> set[proof.Triple]:
    return {tuple(t.split()) for t in re.split(r"[|\n]", text) if t.strip()}  # type: ignore[misc]


@pytest.mark.skipif(not conftest.in_rekha(), reason="renders Rekha's own fixture profiles")
@pytest.mark.parametrize("name", list(EXPECTED))
def test_required_is_exact_for_the_three_fixture_profiles(name, tmp_path):
    conftest.render(tmp_path, name)
    repo = Repo(tmp_path)
    level = repo.profile["strictness"]
    assert rules.required(rows(tmp_path), level, rules.kinds(repo)) == triples(EXPECTED[name])


def test_required_for_a_behaviour_rule_follows_the_strictness(copy):
    row = {"id": "R-NEVER-9", "state": "active", "capabilities": ["rule-test"], "source": "never"}
    kinds = rules.kinds(Repo(copy))
    assert rules.required([row], "low", kinds) == triples("R-NEVER-9 rule-test planted | R-NEVER-9 rule-test table")
    assert rules.required([row], "medium", kinds) == rules.required([row], "low", kinds)
    assert rules.required([row], "high", kinds) == triples(
        "R-NEVER-9 rule-test planted | R-NEVER-9 rule-test table | R-NEVER-9 rule-test wiring"
    )
    assert rules.required([{**row, "state": "pending"}], "high", kinds) == set()


# --- in step, empty, the lifecycle, and what is only listed ----------------------------------------------------------


def test_rules_json_out_of_step_with_the_profile_fails(ready):
    assert run(ready, "rules.in-step") == []
    path = ready / ".rekha/profile.json"
    data = json.loads(path.read_text())
    data["nevers"][0]["text"] = "Never call the payment provider outside its module"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    found = run(ready, "rules.in-step")
    assert found and all((f.status, f.level) == ("fail", 2) for f in found)
    assert any(f.where == "tools/checks/rules.json" and "make rules" in f.fix for f in found)


def test_pending_rule_whose_target_exists_fails(ready):
    assert run(ready, "rules.lifecycle") == []
    models = ready / "backend/modules/orders/models.py"
    models.write_text("from django.db import models\n\n\nclass PackedOrder(models.Model):\n    pass\n")
    [f] = run(ready, "rules.lifecycle")
    assert (f.status, f.level) == ("fail", 2)
    assert "R-NEVER-2" in f.what and "orders.PackedOrder" in f.what
    assert f.where.startswith("backend/modules/orders/models.py:")
    assert "make rule-activate RULE=R-NEVER-2 TARGET=orders.PackedOrder" in f.fix


def test_a_pending_behaviour_rule_whose_module_has_a_way_in_fails(ready):
    (ready / "backend/modules/orders/tasks.py").write_text(JOBS)
    found = run(ready, "rules.lifecycle")
    assert found and all("R-NEVER-3" in f.what and f.status == "fail" for f in found)


def test_prose_only_and_pending_are_listed_but_do_not_fail(ready):
    found = run(ready)
    prose = [f for f in found if f.id == "rules.prose-only"]
    assert [f.status for f in prose] == ["info"] and "R-NEVER-4" in prose[0].what
    assert "Promises are written by people in free text" in prose[0].what  # its reason, every time
    pending = [f for f in found if f.id == "rules.pending"]
    assert {f.status for f in pending} == {"pending"}
    assert {f.what.split()[0] for f in pending} == {"R-APPEND", "R-NEVER-2", "R-NEVER-3"}
    assert all("wait" in f.what for f in pending) and any("orders.PackedOrder" in f.what for f in pending)
    assert not [f for f in found if f.status == "fail"]


def test_empty_rule_finding_carries_the_checks_own_fix(ready):
    path = ready / "tools/checks/banned_api.toml"
    text = path.read_text()
    assert "backend/modules/payments/**" in text
    path.write_text(text.replace("backend/modules/payments/**", "backend/modules/no_such/**"))
    import subprocess
    import sys

    said = subprocess.run(
        [sys.executable, str(ready / "tools/checks/run.py"), "empty"], capture_output=True, text=True, cwd=ready
    ).stdout
    found = run(ready, "rules.none-empty")
    assert found and all((f.status, f.level) == ("fail", 2) for f in found)
    assert found[0].fix in " ".join(said.split()) and "R-NEVER-1" in found[0].what


def test_a_stopped_checker_is_a_finding_with_what_it_said(ready):
    (ready / "tools/checks/banned_api.toml").write_text("[[instance]\n")
    for id_ in ("rules.none-empty", "rules.every-rule-has-a-check"):
        found = run(ready, id_)
        assert found and found[0].status == "fail" and "banned_api.toml" in found[0].what + found[0].where, id_


def test_a_finding_names_the_planted_file_the_rule_really_has(copy):
    """Two capabilities of one rule have a file each; the path a finding gives is the one that is there."""
    repo = Repo(copy)
    for rule, capability, kind in rules.required(rows(copy), "high", rules.kinds(repo)):
        if kind == "planted":
            assert (copy / rules.planted_file(repo, rule, capability)).is_file(), (rule, capability)


def test_the_guards_lines_are_read_rule_by_rule():
    text = "\n".join(
        [
            CAUGHT.format(rule="R-GIT"),
            "R-GEN missed 2 of 5 planted cases:",
            "  - edit a (expected block): allowed",
            "  - edit b (expected block): allowed",
            "R-ASK is in force here but has no planted case, so nothing proves the hook enforces it",
            "skipped R-NEVER-2: no file it protects is on main yet",
            "skipped R-GIT's commits in another checkout: git couldn't make the scratch checkouts",
            "9 tool calls through .claude/hooks: median 70 ms, slowest 90 ms",
        ]
    )
    got = proof.read_guard_run(text)
    assert {k: v.outcome for k, v in got.items()} == {
        "R-GIT": "skipped",
        "R-GEN": "failed",
        "R-ASK": "skipped",
        "R-NEVER-2": "skipped",
    }
    assert "edit a" in got["R-GEN"].detail and "edit b" in got["R-GEN"].detail
