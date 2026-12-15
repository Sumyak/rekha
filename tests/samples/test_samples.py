"""Layer 2's harness: `run_sample`'s step registry (plan 07 T4, its stage-1 half).

The sample run is one fixed list of steps. Other plans add theirs through `register()`, and a step that is
registered but not built yet fails the run and says which plan builds it, so a gap can't pass quietly.
The steps themselves (`planted`, `health`, `stubs`, plan 08's and plan 09's) come in stage 5."""

from __future__ import annotations

import pytest

from tests.render.profiles import profile
from tests.samples import run_sample as runner
from tests.samples.run_sample import EXTRA_STEPS, STEPS, NotBuilt, register, run_sample

FULL_RUN = ["render", "setup", "verify", "e2e", "planted", "plan08", "prodread", "health", "stubs"]
NOT_BUILT = {
    "planted": "plan 07 T4",
    "plan08": "plan 08 T13",
    "prodread": "plan 09 T11",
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
