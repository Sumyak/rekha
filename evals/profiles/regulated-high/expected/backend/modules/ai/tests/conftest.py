"""A made-up AI job for the module's own tests: `sum_up`, in a folder of its own. Written by Rekha."""

import importlib.util
import sys
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from modules.ai import versions
from modules.ai.adapters import ModelAdapter
from modules.ai.models import AiRun
from modules.ai.provider import StrictAnswer, Tool
from modules.core import api as core

LIVE = """
[jobs]
sum_up = 1

[settings.sum_up]
model = "model-a"
max_tokens = 500
backup = "model-b"

[prices.model-a]
input = 10.0
output = 100.0

[prices.model-b]
input = 1.0
output = 1.0

[limits]
usd_per_day = 5
keep_answers_days = 30
"""


class Answer(StrictAnswer):
    summary: str
    urgent: bool

    EXAMPLE = {"summary": "Made up.", "urgent": False}


class OrderNumber(StrictAnswer):
    number: int


FIND = Tool("find_order", "Finds an order by its number.", OrderNumber)


class Job:
    def __init__(self, folder: Path, module: Any):
        self.folder, self.module = folder, module

    def live(self, *changes: tuple[str, str]) -> None:
        text = LIVE
        for old, new in changes:
            assert old in text
            text = text.replace(old, new)
        (self.folder / "live.toml").write_text(text)


@pytest.fixture
def job(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Job:
    module: Any = ModuleType("modules.ai.answers.sum_up_v1")
    module.Answer, module.TOOLS = Answer, ()
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(versions, "AI_DIR", tmp_path)
    (tmp_path / "prompts/sum_up").mkdir(parents=True)
    (tmp_path / "prompts/sum_up/v1.md").write_text("Sum it up.\n")
    (tmp_path / "answers").mkdir()
    (tmp_path / "answers/sum_up_v1.py").write_text("# the shape\n")
    (tmp_path / "eval_cases/files").mkdir(parents=True)
    made = Job(tmp_path, module)
    made.live()
    return made


@pytest.fixture
def scope(db: None) -> Iterator[None]:
    """Inside one organisation, in a product that has them (E3)."""
    if importlib.util.find_spec("modules.core.scoping") is None:
        yield
        return
    organisation: Any = AiRun._meta.get_field("organisation").related_model
    with getattr(core, "scoped", nullcontext)(organisation.objects.create(name="Shop A")):
        yield


@pytest.fixture
def real_adapter(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The evals ask the real adapter: here it gives these replies, one by one."""
    replies: list[Any] = []
    monkeypatch.setattr(ModelAdapter, "ask", lambda self, question: replies.pop(0))
    monkeypatch.setattr(ModelAdapter, "host", "api.example.test")
    return replies
