"""Layer 2's harness: `run_sample`'s step registry (plan 07 T4, its stage-1 half).

The sample run is one fixed list of steps. Other plans add theirs through `register()`, and a step that is
registered but not built yet fails the run and says which plan builds it, so a gap can't pass quietly.
The steps themselves (`planted`, `health`, `stubs` and plan 08's) come in stage 5."""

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
from tests.render.profiles import profile
from tests.samples import run_sample as runner
from tests.samples.run_sample import EXTRA_STEPS, STEPS, NotBuilt, register, run_sample

# Plan 09 (and its `prodread` step) moved to v0.1 (R064), so the run has no production-reader step.
FULL_RUN = ["render", "setup", "verify", "e2e", "planted", "plan08", "health", "stubs"]
NOT_BUILT = {
    "planted": "plan 07 T4",
    "plan08": "plan 08 T13",
    "health": "plan 07 T4",
    "stubs": "plan 07 T4",
}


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


def test_each_step_not_built_yet_names_the_task_that_builds_it():
    assert {name: fn.where for name, fn in STEPS.items() if isinstance(fn, NotBuilt)} == NOT_BUILT


@pytest.mark.parametrize("name", NOT_BUILT)
def test_a_registered_step_that_is_not_built_fails_the_run(name, tmp_path):
    r = run_sample(profile("prototype-low"), tmp_path, steps=(name,))
    assert not r.ok and r.failed_step == name
    assert f"not built yet ({NOT_BUILT[name]})" in r.detail
    assert f"not built yet ({NOT_BUILT[name]})" in r.log_path.read_text()
    assert r.project.startswith("rekha-sample-prototype-low-")  # the sample's name, not "profile"


def test_the_full_run_stops_at_the_first_step_not_built(tmp_path):
    """With no `steps`, every registered step runs in order: here the built ones pass (stand-ins), and the
    run fails at `planted`, the first one not built."""
    built = {name: ok for name, fn in STEPS.items() if not isinstance(fn, NotBuilt)}
    r = run_sample(profile("prototype-low"), tmp_path, registry=built)
    assert not r.ok and r.failed_step == "planted"
    assert list(r.seconds_by_step) == ["render", "setup", "verify", "e2e", "planted"]
    assert "not built yet (plan 07 T4)" in r.detail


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
    r = run_sample(profile("prototype-low"), tmp_path / "work", steps=("plan08",))
    assert not r.ok and r.failed_step == "plan08" and "not built yet (plan 08 T13)" in r.detail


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
