"""The Stop hook (R-DONE) and the format hook (plan 04 T5)."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from guard import hook, post_tool
from guard.config import load_config
from guard.rules import stop_check
from guard.tests.helpers import git, init_repo, last_log, stack_data, write_config

FAIL_OUTPUT = "".join(f"step {i}: ok\n" for i in range(200)) + "lint: backend/orders.py:3 E501 line too long\n"


class Runner:
    """A stand-in for subprocess.run for the check command: plays back results, records calls."""

    def __init__(self, *results: Any):
        self.results = list(results)
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((cmd, kwargs))
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, BaseException):
            raise result
        code, output = result
        return subprocess.CompletedProcess(cmd, code, stdout=output, stderr="")


def failing() -> Runner:
    return Runner((1, FAIL_OUTPUT))


def stop_payload(cwd: Path, session: str = "s1", active: bool = False) -> dict[str, Any]:
    return {
        "session_id": session,
        "hook_event_name": "Stop",
        "stop_hook_active": active,
        "cwd": str(cwd),
        "last_assistant_message": "done",
    }


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo on task-1 with one changed file."""
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    (root / "README.md").write_text("changed\n")
    return root


def run(repo: Path, runner: Runner, **kwargs: Any):
    return stop_check.run(stop_payload(repo, **kwargs), load_config(repo), repo, runner=runner)


def test_blocks_while_verify_fast_fails_then_stops_after_three(repo):
    runner = failing()
    first = run(repo, runner)
    assert first.action == "block" and first.rule == "R-DONE"
    assert first.message.startswith("R-DONE broken in ")
    assert "try 1 of 3" in first.message and "E501" in first.message and "Fix:" in first.message
    assert "step 0: ok" not in first.message  # only the tail of the output
    assert run(repo, runner, active=True).action == "block"
    third = run(repo, runner, active=True)
    assert third.action == "block" and "try 3 of 3" in third.message and "report" in third.message
    fourth = run(repo, runner, active=True)
    assert fourth.action == "allow" and "report the failure to the owner" in fourth.message
    assert len(runner.calls) == 3  # the fourth stop doesn't run the checks again
    cmd, kwargs = runner.calls[0]
    assert cmd == ["make", "verify-fast"] and kwargs["cwd"] == repo and kwargs["timeout"] <= 60


def test_counter_is_per_session_and_resets_after_a_pass(repo):
    runner = failing()
    run(repo, runner, session="a")
    run(repo, runner, session="a", active=True)
    assert "try 1 of 3" in run(repo, runner, session="b").message
    assert run(repo, Runner((0, "all good\n")), session="a", active=True).action == "allow"
    (repo / "README.md").write_text("changed again\n")
    assert "try 1 of 3" in run(repo, runner, session="a", active=True).message
    assert (repo / ".rekha" / "logs" / "stop-a.json").exists()


def test_timeout_allows_and_says_run_make_verify_fast(repo):
    runner = Runner(subprocess.TimeoutExpired(["make", "verify-fast"], 60))
    first = run(repo, runner)
    assert first.action == "allow"
    assert "make verify-fast" in first.context  # continues the turn once with the note
    second = run(repo, runner, active=True)
    assert second.action == "allow" and not second.context  # then lets the agent stop
    assert "make verify-fast" in second.message


def test_the_deadline_counts_time_already_spent(repo):
    ticks = iter([0.0, 59.5, 59.5, 59.5])
    runner = Runner((0, "ok\n"))
    decision = stop_check.run(
        stop_payload(repo), load_config(repo), repo, runner=runner, clock=lambda: next(ticks, 59.5)
    )
    assert decision.action == "allow"
    assert runner.calls[0][1]["timeout"] <= 1


def test_no_changes_allows_without_running_anything(tmp_path):
    root = write_config(init_repo(tmp_path / "repo"))
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "guard config")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    runner = failing()
    decision = run(root, runner)
    assert decision.action == "allow" and runner.calls == []
    (root / "new.py").write_text("x = 1\n")
    assert run(root, Runner((0, "ok\n"))).action == "allow"  # a pass is remembered
    runner = failing()
    assert run(root, runner).action == "allow" and runner.calls == []  # nothing changed since the pass


def test_committed_work_ahead_of_main_is_checked(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "work")
    runner = failing()
    assert run(repo, runner).action == "block"


def test_outside_a_git_repo_or_without_make_allows_with_a_note(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    runner = failing()
    decision = stop_check.run(stop_payload(outside), load_config(repo), repo, runner=runner)
    assert decision.action == "allow" and "not in a git repo" in decision.message and runner.calls == []
    decision = run(repo, Runner(FileNotFoundError(2, "No such file", "make")))
    assert decision.action == "allow" and "make verify-fast" in decision.message and "couldn't run" in decision.message


def test_stop_hook_active_is_respected(repo):
    runner = failing()
    for active in (False, True, True):
        run(repo, runner, active=active)
    assert run(repo, runner, active=True).action == "allow"  # the 3 tries are used up in this turn
    fresh = run(repo, runner, active=False)  # a new turn starts counting again
    assert fresh.action == "block" and "try 1 of 3" in fresh.message


def test_stop_off_when_r_done_is_not_in_force(repo):
    from guard.tests.helpers import HIGH_RULES, config_data

    write_config(repo, config_data(rules=[r for r in HIGH_RULES if r != "R-DONE"]))
    runner = failing()
    assert run(repo, runner).action == "allow" and runner.calls == []


def test_the_hook_blocks_with_decision_json_and_never_on_its_own_failure(repo, capsys):
    """04-review: the block is `decision: "block"` JSON on stdout with exit 0, not exit 2 with the
    reason on stderr. Claude Code reads a Stop hook's exit 2 as "the script is missing" and lets the
    agent stop when stderr holds "No such file" or "can't open" (claude-code-facts F19), and a failing
    check's output often does."""
    fail = [sys.executable, "-c", "import sys; print('lint: E501\\nsh: x: No such file or directory'); sys.exit(1)"]
    write_config(repo, stack=stack_data(stop={"command": fail}))
    data = json.dumps(stop_payload(repo))
    assert hook.main("stop", data, repo) == 0
    out = capsys.readouterr()
    answer = json.loads(out.out)
    assert out.err == "" and set(answer) == {"decision", "reason"} and answer["decision"] == "block"
    assert answer["reason"].startswith("R-DONE broken in ") and "E501" in answer["reason"]
    assert "No such file" in answer["reason"]
    assert last_log(repo)["decision"] == "block" and last_log(repo)["rule"] == "R-DONE"
    write_config(repo, stack=stack_data(stop={"command": [sys.executable, "-c", "pass"]}))
    assert hook.main("stop", json.dumps(stop_payload(repo, active=True)), repo) == 0
    (repo / "tools" / "guard" / "config.toml").write_text("not toml [")
    assert hook.main("stop", data, repo) == 0  # a broken config never traps the agent


# --- the format hook --------------------------------------------------------------------------------------


UPPER = "import pathlib, sys; p = pathlib.Path(sys.argv[1]); p.write_text(p.read_text().upper())"


def test_format_runs_the_stack_formatter_on_that_one_file(repo):
    write_config(repo, stack=stack_data(format={"py": [sys.executable, "-c", UPPER, "{path}"]}))
    (repo / "a.py").write_text("x = 1\n")
    (repo / "b.py").write_text("y = 2\n")
    post_tool.format_file(repo / "a.py", repo)
    assert (repo / "a.py").read_text() == "X = 1\n" and (repo / "b.py").read_text() == "y = 2\n"


def test_format_skips_what_it_must_not_touch(repo, tmp_path):
    write_config(repo, stack=stack_data(format={"py": [sys.executable, "-c", UPPER, "{path}"], "env": ["false"]}))
    outside = tmp_path / "elsewhere.py"
    outside.write_text("x = 1\n")
    post_tool.format_file(outside, repo)  # not in a repo
    assert outside.read_text() == "x = 1\n"
    (repo / "notes.txt").write_text("x\n")
    post_tool.format_file(repo / "notes.txt", repo)  # no formatter for .txt
    post_tool.format_file(repo / "missing.py", repo)  # gone
    runner = Runner((0, ""))
    (repo / ".env").write_text("TOKEN=made-up\n")
    post_tool.format_file(repo / ".env", repo, runner=runner)
    assert runner.calls == []  # a secrets file is never opened


def test_format_hook_never_blocks_and_respects_two_seconds(repo, capsys):
    runner = Runner(subprocess.TimeoutExpired(["ruff"], 2))
    (repo / "a.py").write_text("x = 1\n")
    post_tool.format_file(repo / "a.py", repo, runner=runner)  # swallowed
    assert runner.calls[0][1]["timeout"] == 2
    assert runner.calls[0][0] == ["ruff", "format", str(repo / "a.py")]
    post_tool.format_file(repo / "a.py", repo, runner=Runner(OSError("boom")))  # swallowed too
    slow = [sys.executable, "-c", "import time; time.sleep(5)", "{path}"]
    write_config(repo, stack=stack_data(format={"py": slow}))
    data = {"session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": "a.py"}, "cwd": str(repo)}
    started = time.monotonic()
    assert hook.main("post-tool-use", json.dumps(data), repo) == 0
    assert time.monotonic() - started < 4
    assert hook.main("post-tool-use", "not json", repo) == 0
