"""Outside services the orders module talks to.

A real class and a fake each (see `modules.core.api.Adapter`).
"""

from typing import ClassVar, Self

from modules.core.api import Adapter


class TextMessageAdapter(Adapter):
    """Sends a text message to a customer's phone."""

    name = "text_messages"

    def send(self, phone: str, text: str, *, idempotency_key: str) -> None:
        raise NotImplementedError("The text message provider isn't connected yet.")

    @classmethod
    def fake(cls) -> Self:
        return _FakeTextMessageAdapter()  # type: ignore[return-value]


class _FakeTextMessageAdapter(TextMessageAdapter):
    """Keeps what it was given in `outbox` instead of sending it."""

    name = "text_messages_fake"
    outbox: ClassVar[list[tuple[str, str]]] = []

    def send(self, phone: str, text: str, *, idempotency_key: str) -> None:
        self.outbox.append((phone, text))

    @classmethod
    def fake(cls) -> Self:
        return cls()
