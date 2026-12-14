"""The pack passes from scratch: a fresh folder, one commit, then `make setup`, `make verify` and
`make e2e`, with no hand fixes. These are `sample` tests (they need Docker, the network and a few minutes).

Everything here goes through tests/samples/run_sample.py, which gives each run its own Compose
project and database and removes the containers and volumes at the end, pass or fail."""

from __future__ import annotations

import tomllib

import pytest

from tests.helpers import fixture
from tests.samples.run_sample import PROJECT_PREFIX, STEPS, SampleResult, leftovers, run_sample

VERIFY_BUDGET_SECONDS = 600  # section 05

_results: list[SampleResult] = []


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_render_install_verify_first_time(profile, tmp_path):
    r = run_sample(fixture(f"{profile}.json"), tmp_path)
    _results.append(r)
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
    assert r.seconds_by_step["verify"] < VERIFY_BUDGET_SECONDS
    print(profile, {k: round(v, 1) for k, v in r.seconds_by_step.items()})  # noqa: T201


@pytest.mark.sample
def test_nothing_is_left_running():
    for r in _results:
        assert leftovers(r.project) == [], r.project
    assert leftovers(PROJECT_PREFIX) == []  # no sample's container or volume anywhere


@pytest.mark.sample
def test_sample_cleans_up_after_failure(tmp_path):
    """A step that starts the database and then fails still leaves nothing behind."""
    r = run_sample(fixture("min-low.json"), tmp_path, steps=("render", "db-then-fail"))
    assert not r.ok and r.failed_step == "db-then-fail"
    assert leftovers(r.project) == []


@pytest.mark.sample
def test_install_failure_names_the_package(tmp_path):
    """When setup fails on a package install, the result and the log say which package and which step."""
    r = run_sample(fixture("min-low.json"), tmp_path, steps=("render", "break-a-pin", "setup"))
    assert not r.ok and r.failed_step == "setup"
    log = r.log_path.read_text()
    assert "rekha-no-such-package" in log
    assert "rekha-no-such-package" in r.detail and "setup" in r.detail
    assert leftovers(r.project) == []


def test_steps_are_pluggable():
    """Plan 07 adds `planted` and `health` by registering them here."""
    assert {"render", "setup", "verify", "e2e"} <= set(STEPS)


def test_an_unknown_step_is_refused_before_anything_starts(tmp_path):
    with pytest.raises(ValueError, match="no-such-step"):
        run_sample(fixture("min-low.json"), tmp_path, steps=("render", "no-such-step"))
    assert list(tmp_path.iterdir()) == []


def test_every_needs_path_in_the_verify_steps_is_rendered(rendered):
    """A `needs` path that a render never writes would skip its step for good, so e2e can't vanish silently."""
    for name in ("min-low", "full-high"):
        repo = rendered(name)
        steps = tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]
        for s in steps:
            for need in s.get("needs", []):
                assert (repo / need).exists(), (name, s["id"], need)


def test_the_e2e_step_does_not_depend_on_a_needs_list(rendered):
    steps = tomllib.loads((rendered("min-low") / "tools/verify_steps.toml").read_text())["step"]
    assert [s for s in steps if s["id"] == "e2e" and s.get("needs")] == []
