"""`make health` in a repo that is really set up (plan 06 T2-T6): it reaches level 3 with nothing changed by hand, and
stops saying so when a guard is switched off, a check is red, Docker isn't running, or something went stale. Then the
nightly run in the same repo, with a `gh` that writes down what it is asked: GitHub is never reached.

`sample` tests: they install a repo and need Docker and some minutes. The fakes in core/health/tests stand for what
is run for real here."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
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


def a_red_night(sample: Sample) -> None:
    """The nightly run as the workflow starts it on a Monday, with its first step red (a later one would wait for the
    guard's own tests, which verify-full always runs): one issue for the checks and one for
    health, and no word about the level, which can't be told from there."""
    tools = sample.work / "fake-gh"
    tools.mkdir()
    asked = tools / "asked.jsonl"
    (tools / "gh").write_text(
        f"#!{sys.executable}\nimport json, sys\nargs = sys.argv[1:]\n"
        "text = sys.stdin.read() if '--body-file' in args else ''\n"
        f"open({str(asked)!r}, 'a').write(json.dumps([args, text]) + chr(10))\n"
        "if args[0] in ('api', 'auth'):\n    sys.exit('HTTP 403: Resource not accessible by integration')\n"
        "print('[]' if args[1] == 'list' else 'https://github.com/acme/shop/issues/1')\n",
        encoding="utf-8",
    )
    (tools / "gh").chmod(0o755)
    env = {**sample.env, "PATH": f"{tools}{os.pathsep}{sample.env['PATH']}", "CI": "true", "GITHUB_ACTIONS": "true"}
    env["CLAUDE_CONFIG_DIR"] = str(sample.work / "claude-home")
    assert sample.run("git", "remote", "add", "origin", "https://github.com/acme/shop.git") == 0
    try:
        argv = ("uv", "run", "python", "tools/health/nightly.py", "--weekly")
        done = subprocess.run(argv, cwd=sample.repo, env=env, text=True, capture_output=True, timeout=3600)
    finally:
        assert sample.run("git", "remote", "remove", "origin") == 0
    sample.log.write(f"$ {' '.join(argv)}\n{done.stdout}{done.stderr}")
    assert done.returncode == 1, done.stderr
    calls = [json.loads(line) for line in asked.read_text(encoding="utf-8").splitlines()]
    issues = [(args, text) for args, text in calls if args[:2] == ["issue", "create"]]
    by_key = {text.splitlines()[0]: (args, text) for args, text in issues}
    assert set(by_key) == {"<!-- rekha:nightly-verify -->", "<!-- rekha:weekly-health -->"}, by_key.keys()
    assert all(args[-2:] == ["--repo", "acme/shop"] for args, _ in issues)
    assert "Nightly checks: `format-py` fails" in by_key["<!-- rekha:nightly-verify -->"][0]
    told = by_key["<!-- rekha:weekly-health -->"][1]
    assert "- `verify.passes`\n" in told and "can't be seen from a workflow" in told
    assert "format-py" in done.stdout and "format-py" not in told  # what a check says stays in the run's own log


def step_health(sample: Sample) -> int:
    repo = sample.repo
    for argv in (("git", "add", "-A"), ("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "The setup")):
        assert sample.run(*argv) == 0

    report = health(sample)
    assert bad(report) == {} and report["level"] == 3, bad(report)
    said = {f["id"]: f for f in report["findings"]}
    assert "ran `make verify`" in said["verify.passes"]["what"]
    assert said["guards.server-side"]["status"] == "na" and "isn't on GitHub" in said["guards.server-side"]["what"]
    assert sample.run("git", "diff", "--exit-code", "--quiet") == 0  # health changed nothing

    again = health(sample, "--reuse-verify")
    assert again["level"] == 3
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

    # a package with known holes in the lockfile, and a settings file beside it that tells the scanner to skip it
    quiet = repo / "osv-scanner.toml"
    quiet.write_text('[[PackageOverrides]]\nname = "js-yaml"\nignore = true\nreason = "later"\n', encoding="utf-8")
    try:
        with changed(repo / "pnpm-lock.yaml", lambda text: re.sub(r"js-yaml@4\.\d+\.\d+", "js-yaml@4.2.0", text)):
            assert "js-yaml 4.2.0" in bad(health(sample, "--only", "dep-audit"), "fail")["security.dep-audit"]["what"]
    finally:
        quiet.unlink()

    # what the API makes changed, and nobody ran `make api`
    with changed(repo / "backend/config/api.py", lambda text: text.replace("Is the app up?", "Is the app awake?")):
        assert bad(health(sample, "--only", "freshness.api-client")).keys() == {"freshness.api-client"}

    # a page nobody read again for a year
    page = repo / "docs/product.md"
    with changed(page, lambda text: re.sub(r"^last_verified: .*$", "last_verified: 2020-01-01", text, flags=re.M)):
        assert "docs/product.md" in bad(health(sample, "--only", "freshness.docs"), "fail")["freshness.docs"]["where"]

    # a red test: level 1, and the step is named
    red = repo / "backend/tests/test_red.py"
    red.write_text("def test_red():\n    assert 1 + 1 == 3\n", encoding="utf-8")
    try:
        report = health(sample)
        assert report["level"] == 1, bad(report)
        assert "`unit-py`" in bad(report, "fail")["verify.passes"]["what"]
        red.write_text("x  =  1\n", encoding="utf-8")
        a_red_night(sample)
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
