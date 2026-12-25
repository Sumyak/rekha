"""The Stop hook reads what this pack's `make verify-fast` prints (2026-12-19, try 3): tools/verify.py's own
lines, and setup.py's words for Docker being down, through the settings the pack gives in stack.toml."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from guard import check_output
from guard.config import load_config
from guard.rules import stop_check

from tests.pack.conftest import TEMPLATES
from tests.pack.test_verify_ladder import step, write_repo


def verify_fast(tmp: Path, steps: list[str], docker_exit: int = 1) -> str:
    """The output of `tools/verify.py --fast` in a small repo, with a stand-in `docker` first on PATH."""
    root = write_repo(tmp / "repo", steps)
    (root / "tools/setup.py").write_bytes((TEMPLATES / "tools/setup.py").read_bytes())
    fake = tmp / "bin/docker"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\nexit {docker_exit}\n")
    fake.chmod(0o755)
    done = subprocess.run(
        [sys.executable, "tools/verify.py", "--fast"],
        cwd=root,
        env={**os.environ, "PATH": f"{fake.parent}:{os.environ['PATH']}"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout
    return done.stdout


@pytest.mark.parametrize("probe_exit", [0, 1])
def test_docker_down_is_recognised_in_the_real_output(tmp_path, repo, probe_exit):
    stop = load_config(repo).stop
    assert stop.service is not None
    output = verify_fast(tmp_path, [step("lint", ["true"]), step("unit-py", ["true"], db=True)])
    failure = check_output.read(output, stop.noise)
    assert failure.step and not failure.ran, output

    def probe(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert cmd == ["docker", "info"]
        return subprocess.CompletedProcess(cmd, probe_exit)

    assert stop_check._down(stop.service, failure, tmp_path, probe) is bool(probe_exit)


def test_a_failing_step_leads_and_its_noise_is_gone(tmp_path, repo):
    said = "/r/a.gen.ts\\n  0:0  warning  File ignored because of a matching ignore pattern.\\n\\nreal: E501"
    output = verify_fast(
        tmp_path, [step("types", ["echo", "fine"]), step("lint", ["sh", "-c", f"printf '{said}'; exit 1"])]
    )
    failure = check_output.read(output, load_config(repo).stop.noise)
    assert failure.ran and failure.step.startswith("FAILED") and "lint" in failure.step, output
    assert failure.shown.strip().startswith("real: E501"), failure.shown
