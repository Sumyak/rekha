"""The AI provider, behind an adapter: a real class and a fake (see `modules.core.api.Adapter`).

This module is the only place a provider's package may be imported. Connect the provider you
choose in `ModelAdapter.complete`.
"""

from modules.core.api import Adapter


class ModelAdapter(Adapter):
    """The language model the AI jobs call."""

    name = "model"
    timeout_s = 60.0

    def complete(self, prompt: str, text: str) -> str:
        """Send the prompt and the input, return the model's reply."""
        raise NotImplementedError("Connect an AI provider here: this is the only place its package may be imported.")

    @classmethod
    def fake(cls) -> "FakeModelAdapter":
        return FakeModelAdapter()


class FakeModelAdapter(ModelAdapter):
    """An offline stand-in: it echoes what it was given, so tests and local runs need no key."""

    def complete(self, prompt: str, text: str) -> str:
        return f"[fake reply to: {text}]"
