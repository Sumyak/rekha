"""The AI provider, behind an adapter: a real class and a fake (see `modules.core.api.Adapter`).

This module is the only place a provider's package may be imported. Connect the provider you
choose in `ModelAdapter.complete`.
"""

from dataclasses import dataclass

from modules.core.api import Adapter


@dataclass(frozen=True)
class LiveSettings:
    """What a job runs at: the settings its eval passed at (live.toml's `[settings.<job>]`)."""

    model: str
    temperature: float
    tools: tuple[str, ...] = ()


class ModelAdapter(Adapter):
    """The language model the AI jobs call."""

    name = "model"
    timeout_s = 60.0

    def complete(self, prompt: str, text: str, settings: LiveSettings) -> str:
        """Send the prompt and the input at the job's live settings (model, temperature, tools: no
        others), and return the model's reply."""
        raise NotImplementedError("Connect an AI provider here: this is the only place its package may be imported.")

    @classmethod
    def fake(cls) -> "FakeModelAdapter":
        return FakeModelAdapter()


class FakeModelAdapter(ModelAdapter):
    """An offline stand-in: it echoes what it was given, so tests and local runs need no key."""

    def complete(self, prompt: str, text: str, settings: LiveSettings) -> str:
        return f"[fake reply to: {text}]"
