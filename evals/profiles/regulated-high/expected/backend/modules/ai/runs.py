"""Asking an AI job, from the product's side: `run` always comes back with an answer that fits the job's
shape, or with a `Fallback` that says why there is none.

    result = ai.run("summarise_order", text, about=order)
    if isinstance(result, ai.Fallback):
        ...                                    # the page works without AI: show the text, or ask a person
    else:
        order.summary_proposed = result.answer.summary      # a proposal: a person or a rule accepts it

- It is asked outside a transaction (a call takes seconds, and would hold the rows' locks): inside one it
  raises, in the tests too.
- The same question isn't paid for twice: the answer it got is given again. `again=True` asks anew.
- A busy provider: the backup model at once. Unavailable, or an answer that doesn't fit: the same model
  once more, then the backup. A request the provider rejects: not again.
- With organisations (E3), it is called inside `scoped(organisation)`, like any work on their rows.
- About the most a request can cost is set aside before it is made, and what it did cost is put in its
  place, so several workers can't pass the day's limit together. One that got no answer counts as nothing.
- No text that was sent, and no answer, is written to a log.
Written by Rekha.
"""

import json
import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import astuple, dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import F, Model
from django.utils.crypto import salted_hmac

from modules.ai.adapters import FakeModelAdapter, ModelAdapter
from modules.ai.models import AiRun, AiSpend
from modules.ai.provider import (
    Busy,
    Finders,
    InputFile,
    LiveSettings,
    NotConnected,
    ProviderError,
    Question,
    Refused,
    StrictAnswer,
    Turn,
    use_tool,
    where_it_failed,
)
from modules.ai.versions import JobNotLive, Unusable, Version, limits, live_version, read_answer, usd
from modules.core import api as core

logger = logging.getLogger(__name__)
ONE_AT_A_TIME = "ai_run_one_at_a_time"  # the constraint in models.py
MOST_TOKENS = 100_000_000  # no request has more: a larger number is a mistake of the adapter
LOST_AFTER = timedelta(minutes=15)  # a run whose worker died: the question may be asked again
TIME_FOR_ALL_TRIES = timedelta(minutes=3)


class Reason(StrEnum):
    """Why there is no answer."""

    NOT_LIVE = "not_live"  # the job has no evaluated version yet
    NOT_CONNECTED = "not_connected"  # no provider, or no key
    NO_INPUT = "no_input"
    TOO_LONG = "too_long"
    OVER_LIMIT = "over_limit"  # the day's spending limit
    IN_PROGRESS = "in_progress"  # the same question is being asked right now
    UNAVAILABLE = "unavailable"  # the provider and the backup model gave nothing
    UNUSABLE = "unusable"  # answers came, and none could be used


@dataclass(frozen=True)
class Proposal:
    """An answer that fits the job's shape. It is a proposal: code or a person decides. Keep `run_id` beside
    what is saved from it, so anybody can see it came from AI, and from which run."""

    answer: Any
    run_id: int


@dataclass(frozen=True)
class Fallback:
    """No answer. Never read it as "nothing wrong": the caller does what it does without AI."""

    reason: Reason
    run_id: int | None = None


@dataclass
class Used:
    """What a run has used so far, kept while it goes on: an answer that is thrown away costs money too."""

    model: str = ""
    asked: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0
    limited: bool = False  # the product's runs keep to the day's limit; the evals are asked for by a person
    stop_at: datetime | None = None  # no further request after it, also in the middle of a tool's questions


@dataclass(frozen=True)
class Material:
    """What a job is asked about, as it is sent."""

    text: str
    files: tuple[InputFile, ...] = ()
    finders: Finders = field(default_factory=dict)
    fingerprint: str = ""


def ask(
    version: Version, material: Material, settings: LiveSettings, used: Used, adapter: ModelAdapter
) -> StrictAnswer:
    """One try on one model, tools included: the answer, or `Unusable` or a `ProviderError`. The evals ask
    through here too, so what was evaluated is what runs."""
    question = Question(
        prompt=version.prompt,
        text=material.text,
        settings=settings,
        shape=version.shape,
        files=material.files,
        tools=version.tools,
    )
    used.model = settings.model
    calls = 0
    while True:
        if used.stop_at and core.now() >= used.stop_at:
            raise Unusable("too_slow")
        with _set_aside(question, used) as spent:
            used.asked += 1
            reply = adapter.ask(question)
            tokens_in, tokens_out = (min(max(0, n), MOST_TOKENS) for n in (reply.tokens_in, reply.tokens_out))
            spent.append(usd(settings.model, tokens_in, tokens_out))
        used.tokens_in += tokens_in
        used.tokens_out += tokens_out
        used.usd += spent[0]
        if reply.stop == "done":
            return read_answer(reply.text, version.shape)
        if reply.stop != "tools" or not reply.calls:
            raise Unusable(str(reply.stop)[:40] or "no_stop")
        calls += len(reply.calls)
        if calls > settings.max_tool_calls:
            raise Unusable("too_many_tool_calls")
        contacts = settings.send_contacts
        results = tuple(use_tool(c, version.tools, material.finders, send_contacts=contacts) for c in reply.calls)
        question = replace(question, turns=(*question.turns, Turn(reply, results)))


class OverLimit(Exception):
    """The request could pass the day's limit, so it isn't made."""


@contextmanager
def _set_aside(question: Question, used: Used) -> Iterator[list[float]]:
    """About the most this request can cost, taken from the day's money before it is made, and what it did
    cost put in its place after. So workers that ask at the same moment can't pass the limit together."""
    spent: list[float] = []
    if not used.limited:
        yield spent
        return
    given = [question.prompt, question.text, json.dumps(question.schema)]
    given += [t.description + json.dumps(t.arguments.model_json_schema()) for t in question.tools]
    for turn in question.turns:
        given += [turn.reply.text, *(c.arguments for c in turn.reply.calls), *(r.text for r in turn.results)]
    size = sum(len(text.encode(errors="replace")) for text in given)
    tokens = size // 3 + sum(f.most_tokens for f in question.files) + 1000
    most = round(usd(question.settings.model, tokens, question.settings.max_tokens), 6)
    day, first_today = AiSpend.objects.get_or_create(day=core.today())
    today = AiSpend.objects.filter(pk=day.pk)
    if first_today:
        empty_old_answers()
    if not today.filter(usd__lte=round(limits().usd_per_day - most, 6)).update(usd=F("usd") + most):
        raise OverLimit
    try:
        yield spent
    finally:
        today.update(usd=F("usd") + round(sum(spent) - most, 6), requests=F("requests") + 1)


def material_for(
    version: Version, text: str, files: Sequence[InputFile], finders: Finders, answers: str = ""
) -> Material:
    """The input as it is sent: contact details masked, unless the job's settings say it needs them. `answers`
    is who answers. Its fingerprint is that of everything an answer depends on, so none is given again after a
    prompt, a shape or the provider changed."""
    wanted = sorted(t.name for t in version.tools)
    if sorted(finders) != wanted:
        raise ValueError(
            f"The AI job `{version.job}` was given the tools {sorted(finders)}, and v{version.number} has {wanted}. "
            f"Fix: pass a function for each tool in answers/{version.job}_v{version.number}.py."
        )
    if not version.settings.send_contacts:
        text, files = core.mask(text), [replace(f, name=core.mask(f.name)) for f in files]
    told = [version.prompt, version.shape.model_json_schema(), [t.description for t in version.tools]]
    asked = [text, [(f.media_type, f.sha256) for f in files]]
    parts = [version.job, version.number, astuple(version.settings), told, asked, answers]
    digest = salted_hmac("modules.ai", repr(parts), algorithm="sha256").hexdigest()
    return Material(text=text, files=tuple(files), finders=finders, fingerprint=digest)


def run(
    job: str,
    text: str,
    *,
    about: Model | None = None,
    files: Sequence[InputFile] = (),
    tools: Finders | None = None,
    again: bool = False,
) -> Proposal | Fallback:
    """Ask the live version of `job` about `text` (and `files`): a `Proposal`, or a `Fallback`."""
    try:
        version = live_version(job, rehearsed=getattr(FakeModelAdapter, "lined_up", False))
    except JobNotLive as e:
        logger.warning("%s", e, exc_info=True)
        return Fallback(Reason.NOT_LIVE)
    try:
        adapter, broken = ModelAdapter.build(), ""
        answers = f"{type(adapter).__name__} {adapter.host}"
    except NotConnected:
        return Fallback(Reason.NOT_CONNECTED)
    except Exception as e:  # its settings, or the provider's own package
        adapter, answers, broken = None, "", where_it_failed(e)
    if adapter is None:
        logger.error("The AI adapter can't be made: %s", broken)
        return Fallback(Reason.UNAVAILABLE)
    material = material_for(version, text, files, tools or {}, answers)
    if not text.strip() and not files:
        return Fallback(Reason.NO_INPUT)
    if len(material.text) > version.settings.max_chars:
        return Fallback(Reason.TOO_LONG)
    # What a tool finds changes from one minute to the next, so an answer that used one isn't given again.
    may_repeat = not again and not tools
    if may_repeat and (known := _answered(version, material)):
        return known
    row = _begin(version, material, about)
    if row is None:
        return Fallback(Reason.IN_PROGRESS)
    if may_repeat and (known := _answered(version, material)):  # another worker got it a moment ago
        row.delete()
        return known
    used = Used(limited=True, stop_at=core.now() + TIME_FOR_ALL_TRIES)
    answer, reason, code, kept = None, Reason.UNAVAILABLE, "stopped", False
    try:
        answer, reason, code = _try(version, material, used, adapter)
    finally:  # a worker that is told to stop says so, and what it spent counts
        kept = _finish(row, used, answer, code)
    return Proposal(answer, row.pk) if answer is not None and kept else Fallback(reason, row.pk)


def _try(
    version: Version, material: Material, used: Used, adapter: ModelAdapter
) -> tuple[StrictAnswer | None, Reason, str]:
    """The tries, in order: (the answer or None, the reason there is none, its short code)."""
    reason, code = Reason.UNAVAILABLE, "unavailable"
    for settings in filter(None, (version.settings, version.backup)):
        for _ in range(2):
            if used.stop_at and core.now() >= used.stop_at:
                return None, reason, code
            where = ""
            try:
                return ask(version, material, settings, used, adapter), reason, ""
            except Unusable as e:
                reason, code = Reason.UNUSABLE, e.code
            except OverLimit:
                reason, code = Reason.OVER_LIMIT, "over_limit"
            except NotConnected as e:
                return None, Reason.NOT_CONNECTED, e.code
            except ProviderError as e:
                reason, code = Reason.UNAVAILABLE, e.code
            except Exception as e:  # the adapter let one of the provider's own errors through
                reason, code = Reason.UNAVAILABLE, type(e).__name__[:40]
                where = f" ({where_it_failed(e)})"
            if reason == Reason.OVER_LIMIT:
                logger.error(
                    "AI has reached the day's $%s (live.toml): %s isn't asked", limits().usd_per_day, version.job
                )
                break  # the backup may cost less
            logger.warning("AI job %s v%s on %s: %s%s", version.job, version.number, settings.model, code, where)
            if code in (Busy.code, Refused.code):
                break  # this model won't answer now: the backup, if there is one
    return None, reason, code


def _answered(version: Version, material: Material) -> Proposal | None:
    """The answer this very question got before, while it is kept."""
    rows = AiRun.objects.filter(fingerprint=material.fingerprint, status=AiRun.Status.ANSWERED, answer__isnull=False)
    kept_since = core.now() - timedelta(days=limits().keep_answers_days)
    row = rows.filter(finished_at__gte=kept_since).order_by("-started_at").first()
    try:
        return Proposal(read_answer(json.dumps(row.answer), version.shape), row.pk) if row else None
    except Unusable:  # the shape's own checks changed since
        return None


def _begin(version: Version, material: Material, about: Model | None) -> AiRun | None:
    """The run's row, saved before anything is asked; None when the same question is being asked now."""
    AiRun.objects.filter(status=AiRun.Status.ASKING, started_at__lt=core.now() - LOST_AFTER).update(
        status=AiRun.Status.FAILED, reason="lost", finished_at=core.now()
    )
    row = AiRun(
        job=version.job,
        version=version.number,
        fingerprint=material.fingerprint,
        about=f"{about._meta.label}:{about.pk}" if about is not None else "",
        model=version.settings.model,
    )
    try:
        with transaction.atomic(durable=True):
            row.save()
    except IntegrityError as e:
        if ONE_AT_A_TIME not in str(e):  # no organisation, say: a mistake in the code, not another worker
            raise
        return None
    except RuntimeError:
        raise RuntimeError(
            f"The AI job `{version.job}` was asked inside a transaction, which would hold its locks while the "
            "provider thinks. Fix: ask first, then open transaction.atomic() to save what came back."
        ) from None
    return row


def _finish(row: AiRun, used: Used, answer: StrictAnswer | None, code: str) -> bool:
    """Write the run's outcome. False when the database can't keep it: then the run failed, and says so."""
    row.status = AiRun.Status.FAILED if answer is None else AiRun.Status.ANSWERED
    row.reason, row.model = code, used.model or row.model
    row.asked, row.tokens_in, row.tokens_out = used.asked, used.tokens_in, used.tokens_out
    row.usd = round(used.usd, 6)  # pyright: ignore[reportAttributeAccessIssue]
    # As the model wrote it, so it can be read again: by its own field names, without what the shape computes.
    row.answer = None if answer is None else answer.model_dump(mode="json", by_alias=True, round_trip=True)
    row.finished_at = core.now()
    try:
        with transaction.atomic():
            row.save()
        return True
    except (DatabaseError, ValueError) as e:
        failed = where_it_failed(e)
    logger.error("AI run %s of %s can't be saved: %s", row.pk, row.job, failed)
    AiRun.objects.filter(pk=row.pk).update(
        status=AiRun.Status.FAILED, reason="not_saved", asked=used.asked, answer=None, finished_at=core.now()
    )
    return False


def empty_old_answers() -> int:
    """Empty the answers older than live.toml's `keep_answers_days`, for every organisation. The day's first
    request does it."""
    before = core.now() - timedelta(days=limits().keep_answers_days)
    everyone: Any = getattr(core, "whole_product", None)  # there with organisations (E3)
    with everyone("emptying old AI answers") if everyone else nullcontext():
        return AiRun.objects.filter(answer__isnull=False, finished_at__lt=before).update(answer=None)
