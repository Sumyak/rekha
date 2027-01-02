"""The AI module's public functions: the only file other modules import from `ai`.

    result = ai.run("summarise_order", text, about=order)     # a Proposal or a Fallback, never an error

AI proposes; code and people decide. A `Proposal` fits the job's shape and may still be wrong, so nothing
is sent to a person or acted on because an AI said so, and an AI may raise an alarm but never clear one. A
`Fallback` is "no answer", never "nothing wrong". `runs.py` says what happens in between, `versions.py`
which files make up a job, and docs/research/ holds the evidence for each prompt.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from django.conf import settings

from modules.ai.adapters import FakeModelAdapter
from modules.ai.provider import (
    Busy,
    InputFile,
    NotConnected,
    Question,
    Refused,
    Reply,
    StrictAnswer,
    Tool,
    ToolCall,
    Unavailable,
)
from modules.ai.runs import Fallback, Proposal, Reason, run

__all__ = [
    "Busy",
    "Fallback",
    "InputFile",
    "NotConnected",
    "Proposal",
    "Question",
    "Reason",
    "Refused",
    "Reply",
    "StrictAnswer",
    "Tool",
    "ToolCall",
    "Unavailable",
    "run",
    "scripted",
]


@contextmanager
def scripted(*replies: Any) -> Iterator[list[Question]]:
    """For tests: the fake model gives these, one for each request, then each shape's EXAMPLE again. A dict is
    an answer, a string is raw text, `Reply(...)` a whole response, and an error (`Busy()`) is raised. Yields
    the questions as the model got them.

        with ai.scripted(ai.Unavailable(), ai.Unavailable()):
            ...                                                # the page without AI

    A job that isn't live yet answers here too, at its newest version, so its callers can be tested before it goes live.
    """
    before = FakeModelAdapter.lined_up
    FakeModelAdapter.script[:] = replies
    FakeModelAdapter.asked.clear()
    FakeModelAdapter.lined_up = settings.ADAPTERS_FAKE  # never where the real provider would answer
    try:
        yield FakeModelAdapter.asked
    finally:
        FakeModelAdapter.script.clear()
        FakeModelAdapter.lined_up = before
