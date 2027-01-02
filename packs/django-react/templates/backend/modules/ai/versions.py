"""What each AI job runs: its live version, that version's prompt and answer shape, its settings, and the
owner's limits. All of it is files, so all of it is reviewed like code:

    prompts/<job>/v<N>.md        the instructions
    answers/<job>_v<N>.py        the shape of the answer: `class Answer(StrictAnswer)`, and its `TOOLS`
    eval_cases/<job>.json        the cases a version must pass
    evals/<job>/v<N>.json        the record `make ai-eval` writes (the ai-gate check reads it)
    live.toml                    which version is live, its settings, prices and limits

Written by Rekha.
"""

import importlib
import json
import math
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from modules.ai.provider import LiveSettings, StrictAnswer, Tool

AI_DIR = Path(__file__).resolve().parent
REHEARSED = "rehearsed"  # the made-up model of a job that isn't live yet, in a test: it costs nothing
JOB_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
FENCED = re.compile(r"\s*```(?:json)?\s*\n(.*)\n\s*```\s*", re.DOTALL)
SETTINGS: dict[str, type | tuple[type, ...]] = {
    "model": str,
    "max_tokens": int,
    "effort": str,
    "temperature": (int, float),
    "send_contacts": bool,
    "max_chars": int,
    "max_tool_calls": int,
    "backup": str,
}


class JobNotLive(Exception):
    """The job has no live version, or its lines in live.toml can't be used."""


class Unusable(Exception):
    """The model answered, and the answer can't be used. `code` says why; the answer is never repeated."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Version:
    """Everything one version of a job runs with."""

    job: str
    number: int
    prompt: str
    shape: type[StrictAnswer]
    tools: tuple[Tool, ...]
    settings: LiveSettings
    backup: LiveSettings | None  # the same settings, on another model
    written: dict[str, Any]  # the settings as live.toml writes them, for the eval record


@dataclass(frozen=True)
class Limits:
    usd_per_day: float
    keep_answers_days: int


def _live() -> dict[str, Any]:
    return tomllib.loads((AI_DIR / "live.toml").read_text(encoding="utf-8"))


def _fits(value: Any, kind: type | tuple[type, ...]) -> bool:
    return isinstance(value, kind) and (kind is bool or not isinstance(value, bool))


def live_version(job: str, rehearsed: bool = False) -> Version:
    """The version of `job` that is live, with its settings. A name that isn't a job is a mistake in the code.
    `rehearsed` (a test lined up answers): a job that isn't in live.toml yet runs at its newest version."""
    if not JOB_NAME.fullmatch(job) or not (AI_DIR / "prompts" / job).is_dir():
        raise ValueError(f"{job!r} isn't an AI job. Fix: name a folder of backend/modules/ai/prompts/, like orders.")
    live = _live()
    number, given = live.get("jobs", {}).get(job), live.get("settings", {}).get(job)
    written = [int(f.stem[1:]) for f in (AI_DIR / "prompts" / job).glob("v*.md") if f.stem[1:].isdigit()]
    if rehearsed and number is None and written:
        number, given = max(written), {"model": REHEARSED, "max_tokens": 2000}
        live = {**live, "prices": {REHEARSED: {"input": 0, "output": 0}}}
    if number is None or not _fits(number, int):
        raise JobNotLive(f"The AI job `{job}` has no live version. Fix: put it in live.toml, then make ai-eval.")
    if not isinstance(given, dict) or not given.get("model") or "max_tokens" not in given:
        raise JobNotLive(f"The AI job `{job}` has no model and max_tokens in live.toml. Fix: write [settings.{job}].")
    wrong = sorted(k for k, v in given.items() if k not in SETTINGS or not _fits(v, SETTINGS[k]))
    if wrong:
        raise JobNotLive(f"[settings.{job}] in live.toml has unusable lines: {', '.join(wrong)}. Fix: correct them.")
    for model in filter(None, (given["model"], given.get("backup"))):
        price = live.get("prices", {}).get(model, {})
        if not all(_fits(price.get(k), (int, float)) for k in ("input", "output")):
            raise JobNotLive(f'live.toml has no price for {model}. Fix: write [prices."{model}"]: input and output.')
    known = {k: v for k, v in given.items() if k != "backup"}
    settings = LiveSettings(**known)
    shape, tools = answer_of(job, number)
    return Version(
        job=job,
        number=number,
        prompt=(AI_DIR / "prompts" / job / f"v{number}.md").read_text(encoding="utf-8"),
        shape=shape,
        tools=tools,
        settings=settings,
        backup=replace(settings, model=given["backup"]) if given.get("backup") else None,
        written=known,
    )


def answer_of(job: str, number: int) -> tuple[type[StrictAnswer], tuple[Tool, ...]]:
    """One version's answer shape and tools: `Answer` and `TOOLS` in answers/<job>_v<N>.py."""
    module = importlib.import_module(f"modules.ai.answers.{job}_v{number}")
    return module.Answer, tuple(getattr(module, "TOOLS", ()))


def limits() -> Limits:
    given = _live().get("limits", {})
    return Limits(usd_per_day=float(given["usd_per_day"]), keep_answers_days=int(given["keep_answers_days"]))


def usd(model: str, tokens_in: int, tokens_out: int) -> float:
    """What a call cost, at live.toml's prices (USD for a million tokens)."""
    if model == REHEARSED:
        return 0.0
    price = _live().get("prices", {})[model]
    return (tokens_in * price["input"] + tokens_out * price["output"]) / 1_000_000


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a key is there twice")
    return dict(pairs)


def _no_number(name: str) -> Any:
    raise ValueError(f"{name} isn't JSON")


def _finite(digits: str) -> float:
    number = float(digits)
    if not math.isfinite(number):  # 1e999
        raise ValueError("a number is too large")
    return number


def _can_be_kept(value: Any) -> bool:
    """Whether the database can keep it: no text in it has a NUL or half a character."""
    if isinstance(value, dict):
        return all(_can_be_kept(part) for pair in value.items() for part in pair)
    if isinstance(value, list):
        return all(map(_can_be_kept, value))
    return not isinstance(value, str) or not any(c == "\0" or "\ud800" <= c <= "\udfff" for c in value)


def read_answer(text: str, shape: type[StrictAnswer]) -> StrictAnswer:
    """The model's text as the job's answer, or `Unusable`: JSON and nothing around it (one code fence is
    fine), no key twice, no NaN, nothing the database can't keep, every field there and of its own type, no
    field the shape doesn't name."""
    fenced = FENCED.fullmatch(text)
    body = fenced.group(1) if fenced else text
    try:
        kept = _can_be_kept(json.loads(body, object_pairs_hook=_once, parse_constant=_no_number, parse_float=_finite))
    except (ValueError, RecursionError):
        raise Unusable("not_json") from None
    if not kept:
        raise Unusable("odd_characters")
    try:
        return shape.model_validate_json(body)
    except ValidationError:
        raise Unusable("wrong_shape") from None
