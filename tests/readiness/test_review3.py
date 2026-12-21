"""R100, the third review: the reads that still didn't ask the time, test scripts named loosely, an `on:` key
that isn't there, and JSON printed where the output can't hold every character.

Each test here failed on 62cd01e and passes now. The repos are made up.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

import rekha.readiness as readiness
from rekha.readiness import checks, score
from rekha.readiness.files import Folder
from tests.readiness.test_review import WF, repo_with, status

# --- A: every read of many files asks the time ------------------------------------------------------------------------


def _late(tmp_path, contents: dict[str, str]) -> Folder:
    folder = Folder(repo_with(tmp_path, "late", contents))
    folder.deadline = time.monotonic() - 1  # the time is already out
    return folder


PUSH_ONLY = {f".github/workflows/w{i}.yml": "on: push\njobs: {}\n" for i in range(5)}
PYPROJECTS = {f"p{i}/pyproject.toml": "[project]\nname = 'p'\n" for i in range(5)}


@pytest.mark.parametrize("check", [checks.ci, checks.ci_tests])
def test_the_workflows_are_not_read_once_the_time_is_out(tmp_path, check):
    folder = _late(tmp_path, PUSH_ONLY)
    found = check(folder)
    assert [f.status for f in found] == ["unknown"] and "time" in found[0].what
    assert folder.cached() == 0


def test_the_manifests_are_not_read_once_the_time_is_out(tmp_path):
    folder = _late(tmp_path, PYPROJECTS)
    found = checks.lockfiles(folder)
    assert [f.status for f in found] == ["unknown"] and "time" in found[0].what
    assert folder.cached() == 0


def test_the_stacks_are_not_read_after_the_score_runs_out_of_time(tmp_path, monkeypatch):
    repo = repo_with(tmp_path, "stacks", PYPROJECTS)
    monkeypatch.setattr(readiness, "TIME_BUDGET_S", 0.0)
    read: list[str] = []
    real = Folder.text

    def text(self: Folder, rel: str) -> str | None:
        read.append(rel)
        return real(self, rel)

    monkeypatch.setattr(Folder, "text", text)
    report = score(repo)
    assert not [r for r in read if r.endswith("pyproject.toml")]
    assert any("stack" in n.lower() and "time" in n for n in report.notes)


# --- C: a script counts only when its name says it runs the tests -----------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "./scripts/test-report-upload.sh",
        "bash scripts/test_env_setup.sh",
        "python test_data_gen.py",
        "node test-server.js &",
        "./scripts/test-fixtures",
    ],
)
def test_a_script_merely_named_from_test_is_couldnt_tell(command):
    assert checks.test_step(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "./scripts/test.sh",
        "./scripts/run-tests.sh",
        "bash scripts/test_all.sh",
        "./scripts/test-e2e.sh",
        "sh ci/tests-integration.sh",
        "python tests.py",
        "./test",
        "script/test",
    ],
)
def test_a_script_named_for_the_tests_runs_them(command):
    assert checks.test_step(command) is True


# --- nits ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["jobs: {}\n", '{"on": {"pull_request": {}}}\n', "true:\n  pull_request:\n", ""])
def test_a_workflow_with_no_top_level_on_is_couldnt_tell(text):
    assert checks.events(text) is None


def test_a_workflow_with_no_on_key_holds_the_ci_check_as_couldnt_tell(tmp_path):
    assert status(tmp_path, "noon", {WF: "jobs: {}\n"}, "guards.ci") == "unknown"


def test_json_stays_json_where_the_output_cannot_hold_every_character(tmp_path):
    repo = tmp_path / "shop"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("Read `docs/\U0001f600.md` first.\n", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "ascii"}
    done = subprocess.run(
        [sys.executable, "-m", "rekha", "health", "--repo", str(repo), "--json"],
        env=env,
        capture_output=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-600:]
    findings = json.loads(done.stdout)["findings"]
    assert any("docs/\U0001f600.md" in f["what"] for f in findings)
