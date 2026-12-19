"""`make health` in a repo that is really set up (plan 06 T2-T4): it reaches level 2 with nothing changed by hand, and
stops saying so when a guard is switched off, a check is red, or Docker isn't running.

`sample` tests: they install a repo and need Docker and some minutes. The fakes in core/health/tests stand for what
is run for real here."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.helpers import fixture
from tests.samples.run_sample import Sample, leftovers, run_sample

HEALTH = ("uv", "run", "python", "-I", "tools/health/run.py", "--json")


def health(sample: Sample, *args: str, path: str = "") -> dict:
    env = {**sample.env, "PATH": path + os.pathsep + sample.env["PATH"] if path else sample.env["PATH"]}
    # The settings of the person running this stay out of it, as in a home that has none.
    (sample.work / "claude-home").mkdir(exist_ok=True)
    env["CLAUDE_CONFIG_DIR"] = str(sample.work / "claude-home")
    done = subprocess.run([*HEALTH, *args], cwd=sample.repo, env=env, text=True, capture_output=True, timeout=1800)
    sample.log.write(f"$ {' '.join([*HEALTH, *args])}\n{done.stderr}{done.stdout}")
    sample.log.flush()
    return json.loads(done.stdout)


def bad(report: dict, *statuses: str) -> dict[str, dict]:
    return {f["id"]: f for f in report["findings"] if f["status"] in (statuses or ("fail", "unknown"))}


@contextmanager
def changed(path: Path, change: Callable[[str], str]) -> Iterator[None]:
    """The file changed, by the test and not by an agent's session, then put back."""
    before = path.read_text(encoding="utf-8")
    after = change(before)
    assert after != before, path
    path.write_text(after, encoding="utf-8")
    try:
        yield
    finally:
        path.write_text(before, encoding="utf-8")


def step_health(sample: Sample) -> int:
    repo = sample.repo
    for argv in (("git", "add", "-A"), ("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "The setup")):
        assert sample.run(*argv) == 0

    report = health(sample)
    assert bad(report) == {} and report["level"] == 2, bad(report)
    said = {f["id"]: f for f in report["findings"]}
    assert "ran `make verify`" in said["verify.passes"]["what"]
    assert said["guards.server-side"]["status"] == "na" and "isn't on GitHub" in said["guards.server-side"]["what"]
    assert sample.run("git", "diff", "--exit-code", "--quiet") == 0  # health changed nothing

    again = health(sample, "--reuse-verify")
    assert again["level"] == 2
    assert any(f["what"].startswith("reused the verify run of") for f in again["findings"])

    # a guard switched off: nothing calls the repo guarded, whatever else passes
    def no_hooks(text: str) -> str:
        data = json.loads(text)
        data["hooks"].pop("PreToolUse")
        return json.dumps(data, indent=2) + "\n"

    with changed(repo / ".claude/settings.json", no_hooks):
        report = health(sample)
        assert report["level"] == 0
        assert {"guards.owned-unchanged", "guards.hooks-installed"} <= bad(report, "fail").keys()

    # a hook that answers yes to everything
    with changed(repo / ".claude/hooks/pre-tool-use.sh", lambda text: "#!/usr/bin/env bash\nexit 0\n"):
        assert "guards.hooks-answer" in bad(health(sample, "--only", "guards.hooks-answer"), "fail")

    # a red test: level 1, and the step is named
    red = repo / "backend/tests/test_red.py"
    red.write_text("def test_red():\n    assert 1 + 1 == 3\n", encoding="utf-8")
    try:
        report = health(sample)
        assert report["level"] == 1, bad(report)
        assert "`unit-py`" in bad(report, "fail")["verify.passes"]["what"]
    finally:
        red.unlink()

    # Docker off: a docker that answers as it does then, first on PATH; nothing is called broken
    off = sample.work / "docker-off"
    off.mkdir()
    (off / "docker").write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n", encoding="utf-8")
    (off / "docker").chmod(0o755)
    report = health(sample, path=str(off))
    assert report["level"] == 1 and bad(report, "fail") == {}, bad(report)
    assert "Docker isn't running" in bad(report, "unknown")["verify.passes"]["what"]
    return 0


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_health_in_a_repo_that_is_set_up(profile, tmp_path):
    r = run_sample(
        fixture(f"{profile}.json"),
        tmp_path,
        steps=("render", "setup", "real-health"),
        registry={"real-health": step_health},
    )
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
    assert leftovers(r.project) == []
