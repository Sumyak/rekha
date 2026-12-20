"""Layer 2: the two sample repos, from nothing to health level 3 (plan 07 T4, plan 08 T13), and the harness that
runs them.

The sample run is one fixed list of steps. Other plans add theirs through `register()`, and a step that is
registered but not built yet fails the run and says which plan builds it, so a gap can't pass quietly.

The `sample` tests run each profile once, the whole list, and read what the run found (minutes; they need Docker).
The others prove the harness and the steps' own reading, without installing anything."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

import rekha
from tests.render.profiles import NAMES, profile
from tests.samples import run_sample as runner
from tests.samples import steps
from tests.samples.run_sample import EXTRA_STEPS, STEPS, NotBuilt, SampleResult, register, run_sample

# Plan 09 (and its `prodread` step) moved to v0.1 (R064), so the run has no production-reader step.
FULL_RUN = ["render", "setup", "verify", "e2e", "planted", "plan08", "health", "stubs"]
LATER = NotBuilt("plan 09 T99")


def ok(sample) -> int:
    return 0


@pytest.fixture
def own_registry(monkeypatch):
    """A copy of the registry, so a test can register steps without changing the real run."""
    table = dict(STEPS)
    monkeypatch.setattr(runner, "STEPS", table)
    return table


def test_the_run_is_the_plans_steps_in_order():
    assert list(STEPS) == FULL_RUN


def test_every_step_of_the_run_is_built():
    assert [name for name, fn in STEPS.items() if isinstance(fn, NotBuilt)] == []


def test_a_registered_step_that_is_not_built_fails_the_run(tmp_path):
    """It says which task builds it, and the run stops there."""
    table = {**dict.fromkeys(STEPS, ok), "planted": LATER}
    r = run_sample(profile("prototype-low"), tmp_path, registry=table)
    assert not r.ok and r.failed_step == "planted"
    assert list(r.seconds_by_step) == ["render", "setup", "verify", "e2e", "planted"]
    assert "not built yet (plan 09 T99)" in r.detail and "not built yet (plan 09 T99)" in r.log_path.read_text()
    assert r.project.startswith("rekha-sample-prototype-low-")  # the sample's name, not "profile"


def test_a_run_with_every_step_built_passes(tmp_path):
    r = run_sample(profile("prototype-low"), tmp_path, registry=dict.fromkeys(STEPS, ok))
    assert r.ok and list(r.seconds_by_step) == FULL_RUN


def test_register_puts_a_step_after_the_one_named(own_registry):
    register("late", ok, after="planted")
    register("last", ok)
    names = list(runner.STEPS)
    assert names.index("late") == names.index("planted") + 1
    assert names[-1] == "last"
    assert list(STEPS) == FULL_RUN  # the real run is untouched


@pytest.mark.parametrize("name", ["planted", "render", "guard-planted"])
def test_register_refuses_a_name_already_taken(own_registry, name):
    with pytest.raises(ValueError, match="already"):
        register(name, ok, after="e2e")


def test_register_refuses_an_unknown_place(own_registry):
    with pytest.raises(ValueError, match="no-such-step"):
        register("late", ok, after="no-such-step")


def test_helper_steps_can_be_named_but_are_not_part_of_the_run():
    assert {"guard-planted", "db-then-fail", "break-a-pin"} <= set(EXTRA_STEPS)
    assert not set(EXTRA_STEPS) & set(STEPS)


def test_a_run_on_a_machine_without_docker_reports_its_own_failure(tmp_path, monkeypatch):
    """Clean-up asks Docker what to remove; with no Docker at all there is nothing to remove, and the
    result is the step's failure, not a crash in the clean-up."""
    empty = tmp_path / "no-tools"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    r = run_sample(profile("prototype-low"), tmp_path / "work", steps=("plan08",), registry={"plan08": LATER})
    assert not r.ok and r.failed_step == "plan08" and "not built yet (plan 09 T99)" in r.detail


# --- what the steps read and refuse, without an installed repo --------------------------------------------------


def a_repo(sample) -> int:
    (sample.repo / "kept.md").parent.mkdir(parents=True)
    (sample.repo / "kept.md").write_text("as installed\n")
    return sample.run("git", "init", "-q") or sample.run("git", "add", "-A")


@pytest.mark.parametrize("name", runner.LEAVE_ALONE)
@pytest.mark.parametrize("change", ["edit", "add", "delete"])
def test_a_step_that_changes_the_installed_sample_fails(name, change, tmp_path):
    """The steps that plant and delete work in copies. One that forgets is caught, also when it says it passed."""

    def careless(sample) -> int:
        if change == "delete":
            (sample.repo / "kept.md").unlink()
        else:
            (sample.repo / ("kept.md" if change == "edit" else "new.md")).write_text("planted\n")
        return 0

    r = run_sample(
        profile("prototype-low"), tmp_path, steps=("render", name), registry={"render": a_repo, name: careless}
    )
    assert not r.ok and r.failed_step == name
    assert f"changed the installed sample: {'new.md' if change == 'add' else 'kept.md'}" in r.detail


def test_a_missing_proof_is_named_by_rule_capability_and_kind():
    """Two proofs of one rule never make up for a rule that has none, though the counts are equal."""
    required = [("R-A", "x", "planted"), ("R-B", "x", "planted"), ("R-B", "x", "guard-planted")]
    shown = {("R-A", "x", "planted"): "passed", ("R-A", "y", "planted"): "passed", ("R-B", "x", "planted"): "skipped"}
    assert steps.unproven(required, shown) == {
        ("R-B", "x", "planted"): "skipped",
        ("R-B", "x", "guard-planted"): "nothing ran for it",
    }
    assert steps.unproven(required, dict.fromkeys(required, "passed")) == {}


def test_the_guards_lines_are_read_per_rule():
    said = (
        "R-GIT caught all 21 planted cases (median 60 ms).\n"
        "R-SECRETS missed 1 of 9 planted cases:\n  - cat .env: allowed\n"
        "skipped R-DEPS: left out (--skip)\n"
    )
    assert steps.guard_said(said, "R-GIT") == "passed"
    assert "missed 1 of 9" in steps.guard_said(said, "R-SECRETS")
    assert "skipped" in steps.guard_said(said, "R-DEPS")
    assert (
        steps.guard_said(said, "R-TESTS") == ""
        and steps.guard_said("R-GIT-2 caught all 2 planted cases", "R-GIT") == ""
    )


def test_only_twice_the_aim_is_too_slow():
    """Plan 08 T13: 10 seconds for its verify steps together and 2 a `make context`; past the aim is for a person to
    look at, past twice the aim fails."""
    assert steps.too_slow({"verify: a": 9.0, "verify: b": 10.9, "context": 3.9}) == ""
    assert "20.2 s together" in steps.too_slow({"verify: a": 9.2, "verify: b": 11.0, "context": 1.0})
    assert "`make context: the change` takes 4.1 s" in steps.too_slow({"verify: a": 1, "context: the change": 4.1})


@pytest.mark.parametrize("name", NAMES)
def test_no_target_of_a_sample_is_a_placeholder(name, tmp_path):
    r = run_sample(profile(name), tmp_path, steps=("render", "stubs"))
    assert r.ok, r.detail


def test_a_placeholder_is_named_by_its_target(tmp_path):
    """A script that is missing, and one that only says it comes later."""

    def spoil(sample) -> int:
        (sample.repo / "tools/plan.py").unlink()
        (sample.repo / "tools/context.py").write_text('raise SystemExit("make context: not built yet (plan 08 T4)")\n')
        return 0

    steps_ = ("render", "spoil", "stubs")
    r = run_sample(profile("prototype-low"), tmp_path, steps=steps_, registry={"spoil": spoil})
    said = r.log_path.read_text()
    assert not r.ok and r.failed_step == "stubs"
    for target in ("plan", "plan-clarify", "plan-resume", "plan-done"):
        assert f"`make {target}` is a placeholder: tools/plan.py isn't in the repo" in said
    assert "`make context`: tools/context.py says `not built yet`" in said
    assert "`make health`" not in r.detail


# --- the samples themselves -------------------------------------------------------------------------------------

VERIFY_BUDGET_S = 600
_runs: dict[str, SampleResult] = {}


@pytest.fixture(params=NAMES)
def sample_run(request, tmp_path_factory) -> SampleResult:
    """One whole run of the sample, shared by the tests that read it."""
    name = request.param
    if name not in _runs:
        _runs[name] = run_sample(profile(name), tmp_path_factory.mktemp(name))
    return _runs[name]


def whole(r: SampleResult) -> runner.Found:
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
    return r.found


@pytest.mark.sample
def test_sample_repo(sample_run):
    """Spec 11, layer 2: rendered, installed from scratch, `make verify` first time, every rule's planted violation
    caught, health level 3. The budget is spec 05's for a change that doesn't touch the guard: then its own tests are
    left out, as here, where nothing differs from `main`. It takes one to two minutes; with them it is about 15 more."""
    found = whole(sample_run)
    assert list(sample_run.seconds_by_step) == FULL_RUN
    assert found.unproven == [] and found.proven >= 20
    assert found.health_level is not None and found.health_level >= 3
    assert sample_run.seconds_by_step["verify"] < VERIFY_BUDGET_S
    assert runner.leftovers(sample_run.project) == []


@pytest.mark.sample
def test_each_flow_kind_scaffolds_and_verifies(sample_run):
    did = whole(sample_run).did
    flows = {line for line in did if line.startswith("flow")}
    if "regulated-high" in sample_run.project:
        assert flows == {
            "flow: transaction", "flow: later", "flow: external", "flow refused: a step in a higher module"
        }  # fmt: skip
    else:
        assert flows == {"flow: transaction", "flow refused: later", "flow refused: external"}
    assert "make verify passes with all of it" in did


@pytest.mark.sample
def test_a_rule_is_switched_on_and_fails_by_name_without_its_proof(sample_run):
    """At High a test through the way in for each case; at Low the table test alone."""
    rule = [line for line in whole(sample_run).did if line.startswith("rule")]
    if "regulated-high" in sample_run.project:
        case = "no `boundary` case for endpoint POST /api/orders/send_reminder/{item_id}"
        assert rule == ["rule: in force with its wiring tests", f"rule: fails by name ({case})"]
    else:
        assert rule == [
            "rule: in force with its table test alone", "rule: fails by name (no `test_r_never_3_table`)"
        ]  # fmt: skip


@pytest.mark.sample
def test_plan_resume_catches_a_broken_claim_and_context_fits_its_budget(sample_run):
    did = whole(sample_run).did
    assert "plan: a broken claim is named" in did
    [context] = [line for line in did if line.startswith("make context")]
    assert all(m in context for m in ("core", "accounts", "billing"))


@pytest.mark.sample
def test_this_plans_timings_are_recorded_and_fail_only_past_twice_the_aim(sample_run):
    medians = whole(sample_run).medians
    assert len(medians) == 6 and all(v > 0 for v in medians.values())
    assert steps.too_slow(medians) == ""


@pytest.mark.sample
def test_planted_step_fails_if_a_rule_has_no_proof(tmp_path):
    """One planted test taken out, and one that is skipped: each is named, and only those."""

    def lose_two(sample) -> int:
        planted = sample.repo / "backend/tests/rules/planted"
        (planted / "r_todo.py").unlink()
        text = (planted / "r_links.py").read_text()
        (planted / "r_links.py").write_text("import pytest\n" + text.replace("def test", "@pytest.mark.skip\ndef test"))
        return 0

    r = run_sample(
        profile("prototype-low"),
        tmp_path,
        steps=("render", "setup", "lose-two", "planted"),
        registry={"lose-two": lose_two},
    )
    assert not r.ok and r.failed_step == "planted"
    assert r.found.unproven == [("R-LINKS", "banned-api", "planted"), ("R-TODO", "banned-api", "planted")]
    assert "unproven: R-TODO (banned-api, planted): nothing ran for it" in r.detail


# --- .github/workflows/evals.yml (plan 07 T4's file, landed in stage 1) -------------------------------
# Plan 08 T15 adds its hand-started proof job to this file, and plan 07 T6 the plugin-eval job.

EVALS = rekha.ROOT / ".github" / "workflows" / "evals.yml"
PIN = re.compile(r"^\s*(?:- )?uses: (\S+)(.*)$", re.M)
LONGEST_COOLDOWN = timedelta(days=7)


def evals_workflow() -> dict[str, Any]:
    data = yaml.safe_load(EVALS.read_text())
    data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads the key `on` as true
    return data


def test_evals_workflow_exists_from_stage_1_and_never_runs_on_a_pull_request():
    triggers = evals_workflow()["on"]
    assert set(triggers) == {"workflow_dispatch", "schedule"}, "started by hand and weekly, nothing else"
    (cron,) = [entry["cron"] for entry in triggers["schedule"]]
    minute, hour, day, month, weekday = cron.split()
    assert (day, month) == ("*", "*") and re.fullmatch(r"[0-6]", weekday) and minute.isdigit() and hour.isdigit()
    assert not re.search(r"pull_request|push:", EVALS.read_text())


def test_evals_workflow_pins_the_model_judge_runs_and_threshold():
    """Spec 11: the model and the judge pinned, 3 runs per case, --threshold 0.8; every eval job reads
    them from here."""
    env = evals_workflow()["env"]
    for key in ("EVAL_MODEL", "EVAL_JUDGE_MODEL"):
        assert re.fullmatch(r"claude-[a-z]+-\d+(-\d+)?", env[key]), (key, env[key])  # an exact model, no alias
    assert (str(env["EVAL_RUNS"]), str(env["EVAL_THRESHOLD"])) == ("3", "0.8")


def test_evals_workflow_is_read_only_pinned_and_holds_no_secrets():
    data, text = evals_workflow(), EVALS.read_text()
    assert data["permissions"] == {}
    for name, job in data["jobs"].items():
        assert job["permissions"] == {"contents": "read"}, name
        assert 0 < job["timeout-minutes"] <= 60, name
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, name
    uses = PIN.findall(text)
    assert uses
    for action, comment in uses:
        assert re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+@[0-9a-f]{40}", action), action
        assert re.fullmatch(r" # v\d+\.\d+\.\d+ \(\d{4}-\d{2}-\d{2}\)", comment), (action, comment)
    assert "secrets." not in text and "pull_request_target" not in text


def run_listing(repo: Path) -> subprocess.CompletedProcess[str]:
    (step,) = [s for s in evals_workflow()["jobs"]["cases"]["steps"] if "run" in s]
    assert step["shell"] == "bash"
    env = {**os.environ, **{k: str(v) for k, v in evals_workflow()["env"].items()}}
    return subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo, env=env, capture_output=True, text=True)


def test_the_cases_job_passes_while_there_are_no_cases(tmp_path):
    done = run_listing(tmp_path)
    assert done.returncode == 0, done.stderr
    assert "No eval cases yet" in done.stdout
    (tmp_path / "evals" / "cases").mkdir(parents=True)
    (tmp_path / "evals" / "cases" / ".gitkeep").write_text("")
    done = run_listing(tmp_path)
    assert done.returncode == 0 and "No eval cases yet" in done.stdout


def test_the_cases_job_lists_the_cases_with_the_pinned_settings(tmp_path):
    cases = tmp_path / "evals" / "cases"
    cases.mkdir(parents=True)
    for name in ("init-playback.yaml", "health-explains.yaml"):
        (cases / name).write_text("{}\n")
    done = run_listing(tmp_path)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[0].startswith("2 eval cases") and "claude-" in lines[0] and "3 runs" in lines[0]
    assert lines[1:] == ["evals/cases/health-explains.yaml", "evals/cases/init-playback.yaml"]


def checked_on() -> date:
    found = re.search(r"Action pins checked against GitHub on (\d{4}-\d{2}-\d{2})", EVALS.read_text())
    assert found, "evals.yml must say the day its action pins were checked"
    return date.fromisoformat(found.group(1))


def github(path: str) -> Any:
    with urllib.request.urlopen(f"https://api.github.com/{path}", timeout=30) as r:
        return json.load(r)


@pytest.mark.network
def test_every_action_pin_is_its_release_and_at_least_7_days_old():
    day = datetime.combine(checked_on(), datetime.min.time(), tzinfo=UTC)
    for action, comment in PIN.findall(EVALS.read_text()):
        repo, sha = action.split("@")
        tag = comment.split()[1]
        ref = github(f"repos/{repo}/git/ref/tags/{tag}")["object"]
        if ref["type"] == "tag":  # an annotated tag points at a tag object first
            ref = github(f"repos/{repo}/git/tags/{ref['sha']}")["object"]
        assert ref["sha"] == sha, f"{repo} {tag} is {ref['sha']}, not {sha}"
        released = datetime.fromisoformat(
            github(f"repos/{repo}/releases/tags/{tag}")["published_at"].replace("Z", "+00:00")
        )
        assert released <= day - LONGEST_COOLDOWN, (
            f"{repo} {tag} was released {released.date()}, under 7 days before {day.date()}"
        )
