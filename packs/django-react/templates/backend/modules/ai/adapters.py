"""The AI provider, behind an adapter: a real class and a fake (see `modules.core.api.Adapter`).

This module is the only place a provider's package may be imported. Connect the provider you choose in
`ModelAdapter.ask`; the tries, the backup model, the check of the answer and the record are done around it
(`runs.py`), so this stays a translation and nothing else.
"""

import json
from typing import Any, ClassVar

from modules.ai.provider import NotConnected, ProviderError, Question, Reply
from modules.core.api import Adapter


class ModelAdapter(Adapter):
    """The language model the AI jobs call."""

    name = "model"
    timeout_s = 60.0

    @property
    def host(self) -> str:
        """The host that answers, like "api.example.com" (from the settings, where they name it). An eval record
        says it, so a pass on a trial server on this computer never counts as one on the real model."""
        return ""

    def ask(self, question: Question) -> Reply:
        """One request to the provider, and its response as a `Reply`.

        - Send `question.prompt` as the instructions, `question.text` and `question.files` as the user's
          message, and exactly the settings that aren't None.
        - Hold the model to `question.schema` where the provider can (structured output).
        - `question.tools`: each has a name, a description and `arguments.model_json_schema()`. For every
          `question.turns`, send `turn.reply.raw` back unchanged, then its results.
        - Raise `NotConnected` (no key), `Busy` (429, 529), `Unavailable` (a time-out, a lost connection, 5xx)
          or `Refused` (400, 401, 403, 404). Map every stop reason to a `Reply.stop`; one this code doesn't
          know is `cut_off`. Set `timeout_s`, and keep the package's own debug log off: it writes the text.
        """
        raise NotConnected

    @classmethod
    def fake(cls) -> "FakeModelAdapter":
        return FakeModelAdapter()


class FakeModelAdapter(ModelAdapter):
    """An offline stand-in for tests and local runs, with no key and no cost. It answers with the shape's
    `EXAMPLE`, or with what a test lined up (`modules.ai.api.scripted`)."""

    script: ClassVar[list[Any]] = []
    asked: ClassVar[list[Question]] = []
    lined_up: ClassVar[bool] = False  # inside `scripted`, where a job that isn't live answers too

    def ask(self, question: Question) -> Reply:
        self.asked.append(question)
        given = self.script.pop(0) if self.script else question.shape.EXAMPLE
        if isinstance(given, ProviderError):
            raise given
        if isinstance(given, Reply):
            return given
        return Reply(text=given if isinstance(given, str) else json.dumps(given), tokens_in=100, tokens_out=20)
