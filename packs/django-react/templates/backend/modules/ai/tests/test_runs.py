"""What `ai.run` holds, whatever the provider does (runs.py). Written by Rekha."""

import json
import logging
from datetime import timedelta
from typing import Any

import pytest
from django.db import DataError, IntegrityError, transaction
from pydantic import ConfigDict, Field, computed_field

from modules.ai import api as ai
from modules.ai import runs
from modules.ai.adapters import FakeModelAdapter, ModelAdapter
from modules.ai.models import AiRun, AiSpend
from modules.ai.runs import empty_old_answers
from modules.ai.versions import Unusable, live_version
from modules.core import api as core

from .conftest import FIND, Job

pytestmark = pytest.mark.usefixtures("scope")
GOOD = {"summary": "Two boxes, packed.", "urgent": True}
A_CALL = ai.Reply(text="", stop="tools", calls=(ai.ToolCall("c1", "find_order", '{"number": 12}'),), raw={"kept": 1})


def fallback(result: Any) -> ai.Reason:
    assert isinstance(result, ai.Fallback), result
    return result.reason


def answer(result: Any) -> Any:
    assert isinstance(result, ai.Proposal), result
    return result.answer


def test_an_answer_that_fits_comes_back_typed_and_recorded(job: Job):
    with ai.scripted(ai.Reply(text=json.dumps(GOOD), tokens_in=1000, tokens_out=100)) as asked:
        result = ai.run("sum_up", "Order 12 is packed.")
    assert answer(result).summary == GOOD["summary"] and answer(result).urgent is True
    row = AiRun.objects.get()
    assert (row.job, row.version, row.status, row.model, row.asked) == ("sum_up", 1, "answered", "model-a", 1)
    assert (row.tokens_in, row.tokens_out, float(row.usd)) == (1000, 100, 0.02)  # at live.toml's prices
    assert float(AiSpend.objects.get().usd) == 0.02
    assert asked[0].prompt == "Sum it up.\n" and asked[0].settings.max_tokens == 500
    assert "urgent" in asked[0].schema["properties"]


def test_the_example_answers_when_nothing_is_lined_up(job: Job):
    assert answer(ai.run("sum_up", "Order 12.")).summary == "Made up."


@pytest.mark.parametrize(
    "bad",
    [
        "Sure! Here you go: {}",
        '{"summary": "x"}',
        '{"summary": "x", "urgent": "yes"}',
        '{"summary": "x", "urgent": true, "refund": 100}',
        '{"summary": "x", "urgent": true, "urgent": false}',
        '{"summary": NaN, "urgent": true}',
        '{"summary": "a\\u0000b", "urgent": true}',  # Postgres can't keep these two
        '{"summary": "a\\ud800b", "urgent": true}',
        "",
        ai.Reply(text=json.dumps(GOOD), stop="cut_off"),
        ai.Reply(text=json.dumps(GOOD), stop="refused"),
        ai.Reply(text=json.dumps(GOOD), stop=None),  # pyright: ignore[reportArgumentType]
        ai.Reply(text="x", stop="a stop nobody ever heard of, and a very long one" * 3),  # pyright: ignore[reportArgumentType]
    ],
)
def test_an_answer_that_does_not_fit_never_reaches_the_caller(job: Job, bad: Any):
    with ai.scripted(bad, bad, bad, bad) as asked:
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.UNUSABLE
    assert [q.settings.model for q in asked] == ["model-a", "model-a", "model-b", "model-b"]
    row = AiRun.objects.get()
    assert row.status == "failed" and row.reason and row.answer is None


def test_an_answer_in_a_code_fence_is_read(job: Job):
    with ai.scripted(f"```json\n{json.dumps(GOOD)}\n```"):
        assert answer(ai.run("sum_up", "Order 12.")).urgent is True


@pytest.mark.parametrize(
    ("errors", "models"),
    [
        ([ai.Busy()], ["model-a", "model-b"]),  # no second knock on a busy door
        ([ai.Unavailable()], ["model-a", "model-a"]),
        ([ai.Unavailable(), ai.Unavailable()], ["model-a", "model-a", "model-b"]),
        ([ai.Refused()], ["model-a", "model-b"]),
    ],
)
def test_a_provider_in_trouble_is_asked_again_or_the_backup_is(job: Job, errors: list[Any], models: list[str]):
    with ai.scripted(*errors, GOOD) as asked:
        assert answer(ai.run("sum_up", "Order 12.")).summary == GOOD["summary"]
    assert [q.settings.model for q in asked] == models


def test_a_dead_provider_is_a_fallback_and_not_an_error(job: Job, monkeypatch: pytest.MonkeyPatch):
    with ai.scripted(*[ai.Unavailable()] * 4):
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.UNAVAILABLE
    with ai.scripted(ai.NotConnected()):
        assert fallback(ai.run("sum_up", "Order 13.")) == ai.Reason.NOT_CONNECTED

    def breaks(self: Any, question: Any) -> Any:
        raise OSError("the provider's own error, with Order 14 in it")

    monkeypatch.setattr(FakeModelAdapter, "ask", breaks)
    assert fallback(ai.run("sum_up", "Order 14.")) == ai.Reason.UNAVAILABLE
    assert AiRun.objects.latest("pk").reason == "OSError"


def test_an_adapter_that_cannot_be_made_is_a_fallback(
    job: Job, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def breaks() -> Any:
        raise RuntimeError("bad key sk-made-up")

    monkeypatch.setattr(ModelAdapter, "build", breaks)
    assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.UNAVAILABLE
    assert "RuntimeError" in caplog.text and "sk-made-up" not in caplog.text


@pytest.mark.parametrize(
    "odd", [ai.Reply(text=json.dumps(GOOD), tokens_in=-5), ai.Reply(text=json.dumps(GOOD), tokens_in=10**12)]
)
def test_odd_numbers_of_tokens_never_raise_or_give_money_back(job: Job, odd: ai.Reply):
    with ai.scripted(odd):
        result = ai.run("sum_up", "Order 12.")
    row = AiRun.objects.get()
    assert row.status == ("answered" if isinstance(result, ai.Proposal) else "failed") and row.finished_at
    assert float(AiSpend.objects.get().usd) >= 0


def test_a_job_that_is_not_live_or_has_nothing_to_read_asks_nobody(job: Job):
    with ai.scripted() as asked:
        assert fallback(ai.run("sum_up", "  ")) == ai.Reason.NO_INPUT
        assert fallback(ai.run("sum_up", "x" * 100_001)) == ai.Reason.TOO_LONG
        job.live(("max_tokens = 500", 'max_tokens = 500\ntools = ["find_order"]'))
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.NOT_LIVE
        job.live(("[prices.model-b]", "[prices.other]"))
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.NOT_LIVE
    job.live(("sum_up = 1", ""))
    assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.NOT_LIVE
    assert not asked and not AiRun.objects.exists()


def test_callers_of_a_job_that_is_not_live_can_be_tested(job: Job):
    """Its newest version answers inside `scripted`, and nowhere else."""
    job.live(("sum_up = 1", ""))
    with ai.scripted(ai.Unavailable(), ai.Unavailable(), GOOD):
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.UNAVAILABLE
        assert answer(ai.run("sum_up", "Order 12.")).summary == GOOD["summary"]
    assert [float(row.usd) for row in AiRun.objects.all()] == [0, 0]
    assert fallback(ai.run("sum_up", "Order 13.")) == ai.Reason.NOT_LIVE


def test_a_job_that_is_not_live_never_reaches_the_real_provider(job: Job, settings):
    job.live(("sum_up = 1", ""))
    settings.ADAPTERS_FAKE = False
    with ai.scripted(GOOD):
        assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.NOT_LIVE


@pytest.mark.parametrize("name", ["../etc", "Bad", "a/b", "", "nobody_wrote_it"])
def test_a_name_that_is_no_job_is_a_mistake_in_the_code(job: Job, name: str):
    with pytest.raises(ValueError, match="isn't an AI job"):
        ai.run(name, "Order 12.")


def test_an_answer_that_cannot_be_saved_is_a_fallback(job: Job, monkeypatch: pytest.MonkeyPatch):
    save = AiRun.save

    def fails_with_an_answer(self: Any, **kwargs: Any) -> None:
        if self.answer:
            raise DataError("the text of Order 12")
        save(self, **kwargs)

    monkeypatch.setattr(AiRun, "save", fails_with_an_answer)
    assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.UNAVAILABLE
    assert AiRun.objects.get().reason == "not_saved"


def test_the_same_question_is_paid_for_once(job: Job):
    with ai.scripted(GOOD) as asked:
        first, second = ai.run("sum_up", "Order 12."), ai.run("sum_up", "Order 12.")
        assert first == second and len(asked) == 1
        ai.run("sum_up", "Order 12.", again=True)
        ai.run("sum_up", "Order 13.")
        assert len(asked) == 3


def test_an_answer_is_not_given_again_after_what_it_came_from_changed(job: Job, monkeypatch: pytest.MonkeyPatch):
    with ai.scripted() as asked:
        ai.run("sum_up", "Order 12.")
        (job.folder / "prompts/sum_up/v1.md").write_text("Sum it up in one line.\n")
        ai.run("sum_up", "Order 12.")
        monkeypatch.setattr(FakeModelAdapter, "host", "api.example.test")  # the provider was connected
        ai.run("sum_up", "Order 12.")
        assert len(asked) == 3
        AiRun.objects.update(finished_at=core.now() - timedelta(days=31))  # and it is too old to be kept
        ai.run("sum_up", "Order 12.")
        assert len(asked) == 4


class Computed(ai.StrictAnswer):
    model_config = ConfigDict(serialize_by_alias=False)
    summary: str = Field(alias="theSummary")

    EXAMPLE = {"theSummary": "Made up."}

    @computed_field
    @property
    def words(self) -> int:
        return len(self.summary.split())


def test_any_shape_can_be_given_again(job: Job):
    job.module.Answer = Computed
    with ai.scripted() as asked:
        assert ai.run("sum_up", "Order 12.") == ai.run("sum_up", "Order 12.")
        assert len(asked) == 1
    AiRun.objects.update(answer={"summary": "of an older shape"})
    assert answer(ai.run("sum_up", "Order 12.")).words == 2


def test_an_answer_another_worker_just_got_is_used(job: Job, monkeypatch: pytest.MonkeyPatch):
    first = ai.run("sum_up", "Order 12.")
    looks, really = [], runs._answered
    monkeypatch.setattr(runs, "_answered", lambda *a: really(*a) if looks else looks.append(1))
    with ai.scripted() as asked:
        assert ai.run("sum_up", "Order 12.") == first
    assert not asked and AiRun.objects.count() == 1


def test_a_row_that_cannot_be_saved_is_no_other_worker(job: Job, monkeypatch: pytest.MonkeyPatch):
    def breaks(self: Any, **kwargs: Any) -> None:
        raise IntegrityError("null value in column organisation_id")

    monkeypatch.setattr(AiRun, "save", breaks)
    with pytest.raises(IntegrityError):
        ai.run("sum_up", "Order 12.")


def test_the_same_question_is_asked_by_one_worker_at_a_time(job: Job):
    ai.run("sum_up", "Order 12.")
    AiRun.objects.update(status="asking", finished_at=None, answer=None)  # another worker has it
    assert fallback(ai.run("sum_up", "Order 12.")) == ai.Reason.IN_PROGRESS
    AiRun.objects.update(started_at=core.now() - timedelta(minutes=16))  # and that worker died
    assert answer(ai.run("sum_up", "Order 12."))
    assert AiRun.objects.get(reason="lost").status == "failed"


def test_it_refuses_to_hold_a_transaction_open(job: Job):
    with ai.scripted() as asked, transaction.atomic(), pytest.raises(RuntimeError, match="inside a transaction"):
        ai.run("sum_up", "Order 12.")
    assert not asked


def test_the_day_has_a_limit(job: Job):
    costly = ai.Reply(text="not json", tokens_in=600_000)  # $6 at model-a's price, and the answer is thrown away
    with ai.scripted(costly, GOOD) as asked:
        ai.run("sum_up", "Order 12.")
        assert fallback(ai.run("sum_up", "Order 13.")) == ai.Reason.OVER_LIMIT
        assert len(asked) == 1  # the second try would have passed it too


def test_a_request_that_could_pass_the_limit_is_not_made(job: Job):
    AiSpend.objects.create(day=core.today(), usd=4.96)  # 500 tokens out are $0.05 at model-a's price
    with ai.scripted() as asked:
        assert answer(ai.run("sum_up", "Order 12."))
        assert [q.settings.model for q in asked] == ["model-b"]  # the backup is cheaper, and still fits
        AiSpend.objects.update(usd=4.9999)
        assert fallback(ai.run("sum_up", "Order 13.")) == ai.Reason.OVER_LIMIT
    assert len(asked) == 1 and float(AiSpend.objects.get().usd) == 4.9999


@pytest.mark.parametrize(
    ("file", "tokens"),
    [
        (ai.InputFile("a.png", "image/png", b"x" * 5_000_000), 6_000),
        (ai.InputFile("a.pdf", "application/pdf", b"x" * 20_000_000), 333_333),
        (ai.InputFile("a.pdf", "application/pdf", b"<</Type/Pages/Count 90>> <</Count 40>>"), 270_000),
    ],
)
def test_a_file_is_set_aside_by_its_size(job: Job, file: ai.InputFile, tokens: int):
    assert file.most_tokens == tokens
    AiSpend.objects.create(day=core.today(), usd=4.95)
    job.live(('backup = "model-b"\n', ""))
    with ai.scripted() as asked:
        assert fallback(ai.run("sum_up", "Read it.", files=[file])) == ai.Reason.OVER_LIMIT
    assert not asked


def test_what_was_set_aside_comes_back_when_nothing_was_spent(job: Job):
    with ai.scripted(*[ai.Unavailable()] * 4):
        ai.run("sum_up", "Order 12.")
    assert float(AiSpend.objects.get().usd) == 0 and AiSpend.objects.get().requests == 4


def test_nothing_that_was_sent_is_kept_or_logged(job: Job, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    text = "The secret word is aubergine."
    with ai.scripted(*["aubergine soup"] * 4):
        ai.run("sum_up", text)
    kept = str(AiRun.objects.values().get())
    assert "aubergine" not in kept and "aubergine" not in caplog.text


def test_contact_details_are_masked_unless_the_job_needs_them(job: Job):
    text = "Write to sam@example.test."
    with ai.scripted() as asked:
        ai.run("sum_up", text)
        job.live(("max_tokens = 500", "max_tokens = 500\nsend_contacts = true"))
        ai.run("sum_up", text, files=[ai.InputFile("sam@example.test.png", "image/png", b"made up")])
    assert [q.text for q in asked] == ["Write to [email].", text]
    assert asked[1].files[0].name == "sam@example.test.png"


def test_old_answers_are_emptied_and_the_row_stays(job: Job):
    ai.run("sum_up", "Order 12.")
    assert empty_old_answers() == 0
    AiRun.objects.update(finished_at=core.now() - timedelta(days=31))
    assert empty_old_answers() == 1
    assert AiRun.objects.get(answer__isnull=True).tokens_in == 100


def test_the_record_says_what_it_was_for(job: Job):
    spend = AiSpend.objects.create(day=core.today())
    ai.run("sum_up", "Order 12.", about=spend, files=[ai.InputFile("a.png", "image/png", b"made up")])
    assert AiRun.objects.get().about == f"ai.AiSpend:{spend.pk}"


def test_a_tool_finds_things_and_cannot_change_any(job: Job):
    job.module.TOOLS = (FIND,)
    seen: list[int] = []

    def find_order(number: int) -> dict[str, Any]:
        seen.append(number)
        return {"status": "packed", "buyer": "sam@example.test"}

    def change_it(number: int) -> str:
        AiSpend.objects.create(day=core.today())
        return "changed"

    with ai.scripted(A_CALL, GOOD) as asked:
        assert answer(ai.run("sum_up", "Order 12.", tools={"find_order": find_order}))
    [turn] = asked[1].turns
    assert seen == [12] and turn.reply.raw == {"kept": 1}
    assert turn.results[0].text == '{"status": "packed", "buyer": "[email]"}'

    AiSpend.objects.all().delete()
    with ai.scripted(A_CALL, GOOD) as asked:
        assert answer(ai.run("sum_up", "Order 13.", tools={"find_order": change_it}))
    assert asked[1].turns[0].results[0].failed
    assert AiSpend.objects.get().requests == 2  # the run's own row alone: the database refused the tool's
    AiSpend.objects.update(requests=5)  # and writing works again afterwards


def test_a_tool_that_fails_tells_nobody_the_words(job: Job, caplog: pytest.LogCaptureFixture):
    job.module.TOOLS = (FIND,)

    def find_order(number: int) -> str:
        raise LookupError("no order for Sam Smith")

    with ai.scripted(A_CALL, GOOD) as asked:
        assert answer(ai.run("sum_up", "Order 12.", tools={"find_order": find_order}))
    assert asked[1].turns[0].results[0].text == "The tool failed."
    assert "LookupError at " in caplog.text and "Smith" not in caplog.text


def test_a_slow_row_of_tool_calls_ends_in_time(job: Job):
    job.module.TOOLS = (FIND,)

    def slow(number: int) -> str:
        used.stop_at = core.now()
        return "x"

    used = runs.Used(stop_at=core.now() + timedelta(minutes=1))
    version = live_version("sum_up")
    material = runs.material_for(version, "Order 12.", [], {"find_order": slow})
    with ai.scripted(A_CALL, GOOD), pytest.raises(Unusable, match="too_slow"):
        runs.ask(version, material, version.settings, used, FakeModelAdapter())
    assert used.asked == 1


@pytest.mark.parametrize(
    "call", [ai.ToolCall("c1", "drop_table", "{}"), ai.ToolCall("c1", "find_order", '{"number": "12; delete"}')]
)
def test_a_tool_call_that_does_not_fit_is_not_made(job: Job, call: ai.ToolCall):
    job.module.TOOLS = (FIND,)
    with ai.scripted(ai.Reply(text="", stop="tools", calls=(call,)), GOOD) as asked:
        assert answer(ai.run("sum_up", "Order 12.", tools={"find_order": lambda number: pytest.fail("it ran")}))
    assert asked[1].turns[0].results[0].failed


def test_tools_have_an_end_and_must_be_the_ones_evaluated(job: Job):
    job.module.TOOLS = (FIND,)
    with ai.scripted(*[A_CALL] * 40) as asked:
        assert fallback(ai.run("sum_up", "Order 12.", tools={"find_order": lambda number: "x"})) == ai.Reason.UNUSABLE
        assert len(asked) == 4 * 9  # eight calls a try
    with pytest.raises(ValueError, match="pass a function for each tool"):
        ai.run("sum_up", "Order 12.")
