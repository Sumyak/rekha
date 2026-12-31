"""The evals' own code: what counts as a pass, and what is refused before anything is paid for (evaluate.py).
Written by Rekha."""

import hashlib
import json
from typing import Any

import pytest
from django.core.management import CommandError, call_command

from modules.ai import api as ai
from modules.ai import evaluate
from modules.ai.adapters import ModelAdapter
from modules.ai.evaluate import BadCases, load_cases, unmet

from .conftest import FIND, Answer, Job

CASE: dict[str, Any] = {
    "name": "a fire", "why": "a missed alarm hurts somebody", "safety": True, "text": "The oven is on fire.",
    "expect": {"urgent": {"is": True}, "summary": {"includes": ["fire"], "at_most_words": 6}},
}  # fmt: skip
CALM = CASE | {"name": "a box", "safety": False, "text": "A box.", "expect": {"urgent": {"is": False}}}
FIRE = ai.Reply(text='{"summary": "A fire in the oven.", "urgent": true}', tokens_in=1000)
FINE = ai.Reply(text='{"summary": "All is well.", "urgent": false}')


def write(job: Job, *cases: Any) -> None:
    (job.folder / "eval_cases/sum_up.json").write_text(json.dumps({"job": "sum_up", "cases": cases}))


def record(job: Job, name: str = "v1.json") -> dict[str, Any]:
    return json.loads((job.folder / "evals/sum_up" / name).read_text())


def test_a_pass_writes_the_record_the_gate_wants(job: Job, real_adapter: list[Any]):
    write(job, CASE, CALM)
    real_adapter += [FIRE] * 3 + [FINE] * 3
    call_command("ai_eval", "sum_up")
    made = record(job)
    assert (made["cases"], made["passed"], made["safety_failed"], made["runs_per_case"]) == (2, 2, 0, 3)
    assert made["settings"] == {"model": "model-a", "max_tokens": 500} and made["usd"] == 0.03
    assert made["prompt_sha256"] == hashlib.sha256(b"Sum it up.\n").hexdigest()
    assert not real_adapter  # the real adapter was asked, once for each run


def test_one_wrong_answer_in_three_fails_the_case(job: Job, real_adapter: list[Any]):
    write(job, CASE, CALM)
    real_adapter += [FIRE, FINE, FIRE] + [FINE] * 3
    with pytest.raises(CommandError, match="can't go live"):
        call_command("ai_eval", "sum_up")
    assert record(job)["failed"] == ["a fire"] and record(job)["safety_failed"] == 1


def test_an_unusable_answer_fails_and_the_backup_has_its_own_record(job: Job, real_adapter: list[Any]):
    write(job, CASE)
    real_adapter += [FIRE, FIRE, ai.Reply(text="{}", stop="cut_off")]
    with pytest.raises(CommandError):
        call_command("ai_eval", "sum_up", "--backup")
    assert record(job, "v1.backup.json")["settings"]["model"] == "model-b"
    assert not (job.folder / "evals/sum_up/v1.json").exists()


def test_a_provider_that_gives_nothing_writes_nothing(job: Job, monkeypatch: pytest.MonkeyPatch):
    def no_key(self: Any, question: Any) -> Any:
        raise ai.NotConnected

    monkeypatch.setattr(ModelAdapter, "ask", no_key)
    write(job, CASE)
    with pytest.raises(CommandError, match="not_connected"):
        call_command("ai_eval", "sum_up")
    assert not (job.folder / "evals").exists()


def test_a_busy_moment_does_not_throw_the_whole_eval_away(job: Job, monkeypatch: pytest.MonkeyPatch):
    waited: list[float] = []
    replies: list[Any] = [ai.Busy(), FIRE, ai.Unavailable(), ai.Busy(), FIRE, FIRE]

    def ask(self: Any, question: Any) -> Any:
        given = replies.pop(0)
        if isinstance(given, Exception):
            raise given
        return given

    monkeypatch.setattr(evaluate.time, "sleep", waited.append)
    monkeypatch.setattr(ModelAdapter, "ask", ask)
    monkeypatch.setattr(ModelAdapter, "host", "api.example.test")
    write(job, CASE)
    call_command("ai_eval", "sum_up")
    assert record(job)["passed"] == 1 and waited == [5, 5, 20]


def test_the_record_covers_the_files_the_cases_name(job: Job, real_adapter: list[Any]):
    (job.folder / "eval_cases/files/a.png").write_bytes(b"made up")
    write(job, CASE | {"files": ["a.png"]})
    real_adapter += [FIRE] * 3
    call_command("ai_eval", "sum_up")
    cases = (job.folder / "eval_cases/sum_up.json").read_bytes()
    assert record(job)["cases_sha256"] == hashlib.sha256(cases + b"a.png" + b"made up").hexdigest()


@pytest.mark.parametrize(
    "address",
    [
        "",
        "http://127.0.0.1:8899",
        "localhost:1",
        "localhost.",
        "http://[::1]:80/v1",
        "::1",
        "http://0.0.0.0:1",
        "http://me@localhost/",
        "host.docker.internal:80",
        "models.localhost",
    ],  # fmt: skip
)
def test_a_trial_server_is_a_rehearsal(
    job: Job, real_adapter: list[Any], monkeypatch: pytest.MonkeyPatch, address: str
):
    monkeypatch.setattr(ModelAdapter, "host", address)
    write(job, CASE)
    real_adapter += [FIRE] * 3
    with pytest.raises(CommandError, match="A rehearsal"):
        call_command("ai_eval", "sum_up")
    assert not (job.folder / "evals").exists()


def test_a_tool_finds_what_the_case_says(job: Job, real_adapter: list[Any], db: None):
    job.module.TOOLS = (FIND,)
    write(job, CASE | {"tools": {"find_order": "burnt"}})
    call = ai.Reply(text="", stop="tools", calls=(ai.ToolCall("c1", "find_order", '{"number": 1}'),))
    real_adapter += [call, FIRE] * 3
    call_command("ai_eval", "sum_up")
    assert record(job)["passed"] == 1


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"why": " "}, "`why` is missing"),
        ({"expect": {}}, "nothing is checked"),
        ({"expect": {"colour": {"is": "red"}}}, "no field `colour`"),
        ({"expect": {"urgent": {"looks": True}}}, "`looks` isn't a rule"),
        ({"expect": {"summary": {"includes": "fire"}}}, "can't be held against"),
        ({"expect": {"summary": {"excludes": []}}}, "can't be held against"),
        ({"expect": {"summary": {"includes": [12]}}}, "can't be held against"),
        ({"expect": {"summary": {"count": True}}}, "can't be held against"),
        ({"text": ""}, "no `text` and no `files`"),
        ({"files": ["gone.png"]}, "files/gone.png isn't there"),
        ({"tools": {"find_order": "x"}}, "each of the job's tools"),
        ({"saftey": True}, "`saftey` isn't part of a case"),
    ],
)
def test_a_case_that_checks_nothing_is_refused_before_it_costs_anything(job: Job, change: dict[str, Any], words: str):
    write(job, CASE | change)
    with pytest.raises(BadCases, match=words):
        load_cases("sum_up", Answer)


def test_no_cases_and_two_of_one_name_are_refused(job: Job):
    write(job)
    with pytest.raises(CommandError, match="has no cases"):
        call_command("ai_eval", "sum_up")
    write(job, CASE, CASE)
    with pytest.raises(BadCases, match="two cases are called"):
        load_cases("sum_up", Answer)


@pytest.mark.parametrize(
    ("rules", "met"),
    [
        ({"summary": {"includes": ["FIRE"]}}, True),
        ({"summary": {"excludes": ["fire"]}}, False),
        ({"summary": {"one_of": ["a fire", "no fire"]}}, True),
        ({"summary": {"empty": True}}, False),
        ({"urgent": {"is": 1}}, False),
        ({"summary": {"count": 6}}, True),
        ({"urgent": {"count": 1}}, False),
        ({"summary.first": {"is": "a"}}, False),
    ],
)
def test_the_rules(rules: dict[str, Any], met: bool):
    assert (unmet(Answer(summary="a fire", urgent=True), rules) == []) is met
