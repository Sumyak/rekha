"""The pack passes from scratch: a fresh folder, one commit, then `make setup`, `make verify` and
`make e2e`, with no hand fixes. These are `sample` tests (they need Docker, the network and a few minutes).

Everything here goes through tests/samples/run_sample.py, which gives each run its own Compose
project and database and removes the containers and volumes at the end, pass or fail."""

from __future__ import annotations

import os
import subprocess
import time
import tomllib

import pytest

from tests.helpers import fixture
from tests.pack.conftest import rendered_or_built_later
from tests.samples import run_sample as runner
from tests.samples.run_sample import PROJECT_PREFIX, STEPS, Sample, SampleResult, leftovers, run_sample, tear_down

VERIFY_BUDGET_SECONDS = 600  # section 05
INSTALL = ("render", "setup", "verify", "e2e")

_results: list[SampleResult] = []


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high", "long-names"])
def test_render_install_verify_first_time(profile, tmp_path):
    # The install half of the sample run: the whole run (plan 07 T4) also has steps built in stage 5.
    r = run_sample(fixture(f"{profile}.json"), tmp_path, steps=INSTALL)
    _results.append(r)
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
    assert r.seconds_by_step["verify"] < VERIFY_BUDGET_SECONDS
    print(profile, {k: round(v, 1) for k, v in r.seconds_by_step.items()})  # noqa: T201


@pytest.mark.sample
def test_nothing_is_left_running():
    """Only this run's own samples are looked at: another branch's samples may be running right now."""
    if not _results:
        pytest.skip("the from-scratch samples didn't run in this session")
    for r in _results:
        assert r.project.startswith(PROJECT_PREFIX)
        assert leftovers(r.project) == [], r.project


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
            for need in s.get("needs", []):  # or a later task writes it (plan 08 T0's `built_by`)
                assert rendered_or_built_later(repo, need), (name, s["id"], need)


def test_the_e2e_step_does_not_depend_on_a_needs_list(rendered):
    steps = tomllib.loads((rendered("min-low") / "tools/verify_steps.toml").read_text())["step"]
    assert [s for s in steps if s["id"] == "e2e" and s.get("needs")] == []


# --- clean-up touches only the sample's own project (no Docker needed: the listing is faked) ----


MINE = f"{PROJECT_PREFIX}min-low-0123abcd"
OTHERS = [
    f"{MINE}9",  # another run whose name only starts like mine
    f"{PROJECT_PREFIX}full-high-ffff0000",  # another branch's sample, running at the same time
    "app-min-low-5915e6",  # someone's `make dev`
]


@pytest.fixture
def fake_docker(monkeypatch):
    """`docker ps` and `docker volume ls` list my project and three others; removals are recorded."""
    containers = [f"{MINE}|{MINE}-db-1", *(f"{o}|{o}-db-1" for o in OTHERS), "|no-compose-label"]
    volumes = [f"{MINE}|{MINE}_db-data", *(f"{o}|{o}_db-data" for o in OTHERS)]
    removed: list[list[str]] = []

    def listing(*argv: str) -> list[str]:
        return list(containers if argv[0] == "ps" else volumes)

    def record(argv, **kwargs):
        removed.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(runner, "_docker", listing)
    monkeypatch.setattr(runner.subprocess, "run", record)
    return removed


def test_leftovers_are_only_the_named_project(fake_docker):
    assert leftovers(MINE) == [f"container {MINE}-db-1", f"volume {MINE}_db-data"]
    assert leftovers(PROJECT_PREFIX) == []  # a prefix is not a project: nothing matches it
    assert leftovers("") == []


def test_tear_down_removes_only_its_own_project(fake_docker):
    tear_down(MINE)
    targets = [argv[-1] for argv in fake_docker]
    assert targets == [f"{MINE}-db-1", f"{MINE}_db-data", f"{MINE}_default"]
    assert not [t for t in targets for other in OTHERS if t.startswith(other)]


@pytest.mark.parametrize("project", ["", PROJECT_PREFIX, "app-min-low-5915e6", "rekha-sample"])
def test_tear_down_refuses_a_name_that_is_not_one_sample(fake_docker, project):
    with pytest.raises(ValueError, match="one sample"):
        tear_down(project)
    assert fake_docker == []


def test_a_timed_out_command_takes_its_child_processes_with_it(tmp_path):
    """`make e2e` starts servers of its own; if it times out they must not stay behind on the sample's ports."""
    with (tmp_path / "log").open("w") as log:
        sample = Sample(fixture("min-low.json"), tmp_path, MINE, log)
        sample.repo.mkdir()
        code = sample.run("sh", "-c", "sleep 300 & echo $! > child.pid; wait", timeout=2)
    assert code == 124
    assert "Timed out after 2 s" in (tmp_path / "log").read_text()
    child = int((sample.repo / "child.pid").read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(child, 9)
    pytest.fail("the timed-out command's child process was left running")
