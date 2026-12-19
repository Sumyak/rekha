"""The Stop hook when the agent isn't finishing (2026-12-19, try 3): a turn that ends by asking the owner may
end with red checks, with the owner told they are red; a service that is down isn't a failing test; and the
output leads with the step that failed."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from guard import hook
from guard.config import load_config
from guard.model import Decision
from guard.rules import stop_check
from guard.tests.helpers import git, init_repo, last_log, stack_data, write_config

QUESTION = (
    "I need two yeses:\n1. The new table.\n2. The wording.\n\nWaiting for your answer: yes to both, or what changes?"
)
SERVICE = {
    "name": "Docker",
    "probe": ["docker", "info"],
    "says": "Docker isn't running",
    "fix": "open Docker Desktop and wait until it says it is running",
}
STOP = {
    "command": ["make", "verify-fast"],
    "noise": ["File ignored because of a matching ignore pattern"],
    "service": SERVICE,
}
IGNORED = (
    "\n/repo/frontend/src/routeTree.gen.ts\n"
    '  0:0  warning  File ignored because of a matching ignore pattern. Use "--no-ignore" to disable\n'
)
UNIT_RED = (
    "running  lint-ts: pnpm exec eslint src/a.gen.ts src/b.gen.ts\n"
    + IGNORED * 12
    + "\n✖ 12 problems (0 errors, 12 warnings)\n\nok       lint-ts  1.6s\n"
    "running  unit-py: uv run pytest\nFAILED backend/tests/test_x.py::test_total\n1 failed, 3 passed in 1.2s\n"
    "FAILED   unit-py  16.5s  (exit 1). Stopped here; fix this step and run it again.\n"
    "FAILED  fast  30.4s\nmake: *** [verify-fast] Error 1\n"
)
NO_DATABASE = (
    "running  types-py: uv run pyright\n0 errors\nok       types-py  4.9s\n"
    "Docker isn't running. Fix: Start Docker (open Docker Desktop), then run `make setup` again.\n"
    "FAILED  unit-py: the database isn't running (see above).\nFAILED  fast  9.1s\n"
)
NOT_RUN = NO_DATABASE.replace(
    "FAILED  unit-py: the database isn't running (see above).",
    "NOT RUN  unit-py: Docker isn't running, so the database can't start. This is not a failing test.",
)


class Machine:
    """Stands in for subprocess.run: the check command prints `output`, `docker info` answers `docker`."""

    def __init__(self, output: str = UNIT_RED, code: int = 1, docker: int | BaseException = 0):
        self.output, self.code, self.docker = output, code, docker
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(cmd)
        assert kwargs["timeout"] <= 60
        if cmd[0] == "docker":
            if isinstance(self.docker, BaseException):
                raise self.docker
            return subprocess.CompletedProcess(cmd, self.docker, stdout="", stderr="")
        if isinstance(self.output, BaseException):
            raise self.output
        return subprocess.CompletedProcess(cmd, self.code, stdout=self.output, stderr="")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = write_config(init_repo(tmp_path / "repo"), stack=stack_data(stop=STOP))
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    (root / "README.md").write_text("changed\n")
    return root


def payload(repo: Path, says: object, active: bool) -> dict[str, Any]:
    data = {"session_id": "s1", "hook_event_name": "Stop", "stop_hook_active": active, "cwd": str(repo)}
    return data if says is None else {**data, "last_assistant_message": says}


def stop(repo: Path, machine: Machine, says: object = "done", active: bool = False) -> Decision:
    return stop_check.run(payload(repo, says, active), load_config(repo), repo, runner=machine)


# --- a question to the owner ------------------------------------------------------------------------------


def test_a_turn_that_ends_in_a_question_may_end_red_and_the_owner_is_told(repo):
    machine = Machine()
    decision = stop(repo, machine, QUESTION)
    assert decision.action == "allow" and decision.context == "" and decision.rule == "R-DONE"
    assert "red" in decision.message and "isn't finished" in decision.message and "unit-py" in decision.message
    assert machine.calls == [["make", "verify-fast"]]  # the checks did run: the owner hears what they say
    # the owner doesn't fix steps: the ladder's words for the agent aren't for them
    assert "Stopped here" not in decision.message and "run it again" not in decision.message


def test_the_next_turn_must_be_green_again(repo):
    assert stop(repo, Machine(), QUESTION).action == "allow"
    answered = stop(repo, Machine(), "All done.")
    assert answered.action == "block" and "try 1 of 3" in answered.message
    assert stop(repo, Machine(output="ok\n", code=0), "All done.", active=True).action == "allow"


def test_a_question_is_not_one_of_the_tries_and_does_not_reset_them(repo):
    assert "try 1 of 3" in stop(repo, Machine()).message
    assert stop(repo, Machine(), QUESTION, active=True).action == "allow"
    assert "try 2 of 3" in stop(repo, Machine(), active=True).message


def test_a_question_with_green_checks_says_nothing(repo):
    decision = stop(repo, Machine(output="ok\n", code=0), QUESTION)
    assert decision.action == "allow" and decision.message == ""


def test_a_question_when_the_check_ran_out_of_time_tells_the_owner_so(repo):
    decision = stop(repo, Machine(output=subprocess.TimeoutExpired(["make"], 60)), QUESTION)  # type: ignore[arg-type]
    assert decision.action == "allow" and decision.context == ""
    assert "couldn't finish" in decision.message and "isn't finished" in decision.message


@pytest.mark.parametrize(
    "last",
    [
        "Waiting for your answer: may I add the new table?",
        "**Waiting for your answer:** may I add the new table?",
        "**Waiting for your answer: may I add the new table?**",
        "waiting for your answer: may I add the new table?  ",
        "Waiting for your answer: what should the patient see next?",
        "Waiting for your answer: should I stop the evening reminders?",
        "Waiting for your answer: shall we finish the payments part before the reports?",
        "Waiting for your answer: should I continue with the old price, or the new one?",
    ],
)
def test_the_line_that_marks_a_question(last, repo):
    assert stop_check.asks(f"Here is the plan.\n\n{last}\n\n")


@pytest.mark.parametrize(
    "says",
    [
        None,
        "",
        17,
        ["Waiting for your answer: may I add the table?"],
        "All done. Anything else?",
        "Everything is built. Shall I open the pull request?",
        "The checks are red, is that all right?",
        "Waiting for your answer:",
        "Waiting for your answer: ?",
        "Waiting for your answer: ok?",
        "Waiting for your answer: is there anything else you need?",
        "Waiting for your answer: what's next?",
        "Waiting for your answer: what should I do next?",
        "Waiting for your answer: should I continue with the rest?",
        "Waiting for your answer: shall I stop here?",
        "Waiting for your answer: should I go on now?",
        "Waiting for your answer: may I carry on with it?",
        "Waiting for your answer: none, it is finished.",
        "Waiting for your answer: may I add the table?\n\nThe work is done.",
        "> Waiting for your answer: may I add the table?",
        'The skill says to end with "Waiting for your answer: may I add the table?"',
        "I am not waiting for your answer: may I add the table?",
    ],
)
def test_what_is_not_a_question_to_the_owner_still_needs_green_checks(says, repo):
    decision = stop(repo, Machine(), says)
    assert decision.action == "block", says


def test_the_block_says_how_to_ask(repo):
    message = stop(repo, Machine()).message
    assert "Waiting for your answer:" in message and "try 1 of 3" in message


def test_the_owner_sees_it_through_the_hook(repo, capsys):
    """`systemMessage` is what Claude Code shows the person; no `decision`, so the turn ends."""
    red = [sys.executable, "-c", "print('lint: E501'); raise SystemExit(1)"]
    write_config(repo, stack=stack_data(stop={"command": red}))
    assert hook.main("stop", json.dumps(payload(repo, QUESTION, False)), repo) == 0
    answer = json.loads(capsys.readouterr().out)
    assert set(answer) == {"systemMessage"} and "red" in answer["systemMessage"]
    assert last_log(repo)["decision"] == "allow" and last_log(repo)["rule"] == "R-DONE"


# --- a service that is down -----------------------------------------------------------------------------


@pytest.mark.parametrize("output", [NO_DATABASE, NOT_RUN])
def test_docker_down_is_said_and_is_not_one_of_the_tries(output, repo):
    down = Machine(output, docker=1)
    first = stop(repo, down)
    assert first.action == "allow" and first.message == ""
    assert "Docker isn't running" in first.context and "isn't a failing test" in first.context
    assert "open Docker Desktop" in first.context and "Waiting for your answer:" in first.context
    second = stop(repo, down, active=True)  # the agent was told once: it can't start Docker itself
    assert second.action == "allow" and second.context == ""
    assert "Docker isn't running" in second.message and "open Docker Desktop" in second.message
    assert "isn't checked" in second.message
    assert "try 1 of 3" in stop(repo, Machine(), active=True).message  # none of that was counted


def test_docker_stopped_after_a_red_run_does_not_hide_that_it_was_red(repo):
    """An agent can quit Docker itself: the owner hears the last real result too."""
    assert "try 1 of 3" in stop(repo, Machine()).message
    down = Machine(NO_DATABASE, docker=1)
    assert "failed" in stop(repo, down, active=True).context
    last = stop(repo, down, active=True)
    assert last.action == "allow" and "the last time they all could run, they failed" in last.message
    clean = stop(repo, down, QUESTION)  # a new turn, with no red run in it
    assert "they failed" not in clean.message


def test_docker_down_with_a_question_ends_the_turn_at_once(repo):
    decision = stop(repo, Machine(NO_DATABASE, docker=1), QUESTION)
    assert decision.action == "allow" and decision.context == "" and "Docker isn't running" in decision.message


def test_a_probe_that_hangs_or_cant_start_counts_as_down(repo):
    for e in (subprocess.TimeoutExpired(["docker"], 5), FileNotFoundError(2, "No such file", "docker")):
        assert "Docker isn't running" in stop(repo, Machine(NO_DATABASE, docker=e)).context


def test_words_about_docker_excuse_nothing_while_docker_runs(repo):
    assert "try 1 of 3" in stop(repo, Machine(NO_DATABASE, docker=0)).message


@pytest.mark.parametrize(
    "printed",
    [
        UNIT_RED.replace("1 failed, 3 passed", "Docker isn't running\n1 failed, 3 passed"),
        UNIT_RED.replace("1 failed, 3 passed", "NOT RUN  unit-py: Docker isn't running\n1 failed, 3 passed"),
        UNIT_RED.replace("1 failed, 3 passed", "NOT RUN  zz: Docker isn't running\n1 failed, 3 passed"),
        "Docker isn't running\n" + UNIT_RED,
        "Docker isn't running\n",
    ],
)
def test_a_step_that_ran_and_failed_is_a_failure_even_with_docker_down(printed, repo):
    """A failing check that prints the words, or lint that fails before any database step, is still red."""
    assert "try 1 of 3" in stop(repo, Machine(printed, docker=1)).message


def test_a_database_that_is_down_for_another_reason_is_a_failure(repo):
    output = NO_DATABASE.replace("Docker isn't running. Fix: Start Docker", "Port 5433 is already used. Fix: stop it")
    assert "try 1 of 3" in stop(repo, Machine(output, docker=1)).message


def test_a_stack_with_no_service_counts_every_failure(repo):
    write_config(repo, stack=stack_data())
    machine = Machine(NO_DATABASE, docker=1)
    assert "try 1 of 3" in stop(repo, machine).message and machine.calls == [["make", "verify-fast"]]


# --- the output leads with the failure --------------------------------------------------------------------


def test_the_message_leads_with_the_step_that_failed(repo):
    message = stop(repo, Machine()).message
    lines = message.splitlines()
    assert "unit-py" in lines[1] and "exit 1" in lines[1]
    assert "backend/tests/test_x.py::test_total" in message and "1 failed, 3 passed" in message
    assert "File ignored" not in message and "routeTree.gen.ts" not in message and "lint-ts" not in message


def test_the_noise_goes_and_the_real_lint_error_stays(repo):
    error = "\n/repo/frontend/src/View.tsx\n  3:1  error  Use a link from links.ts\n"
    output = (
        f"running  lint-ts: pnpm exec eslint\n{IGNORED * 3}{error}{IGNORED * 30}\n✖ 34 problems\n"
        "FAILED   lint-ts  1.6s  (exit 1). Stopped here; fix this step and run it again.\nFAILED  fast  2.0s\n"
    )
    message = stop(repo, Machine(output)).message
    assert "/repo/frontend/src/View.tsx\n  3:1  error  Use a link from links.ts" in message
    assert "File ignored" not in message and "routeTree.gen.ts" not in message


def test_output_in_another_shape_still_ends_the_message(repo):
    message = stop(repo, Machine("".join(f"step {i}: ok\n" for i in range(200)) + "boom: E501\n")).message
    assert "boom: E501" in message and "step 0: ok" not in message


def test_error_output_stays_where_it_was_printed(repo):
    """stderr is read in its place, not put after the failing step where it pushed it out of the message."""
    script = (
        "import sys; print('real: E501', flush=True); sys.stderr.write('warning: old setting\\n' * 60); sys.exit(1)"
    )
    write_config(repo, stack=stack_data(stop={"command": [sys.executable, "-c", script]}))
    seen: dict[str, Any] = {}

    def spy(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.run(cmd, **kwargs)

    stop_check.run(payload(repo, "done", False), load_config(repo), repo, runner=spy)
    assert seen["stderr"] == subprocess.STDOUT
