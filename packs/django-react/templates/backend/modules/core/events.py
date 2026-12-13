"""In-process events: one module announces something, others react, with no import between them.

`notify` runs the handlers at once, in the order they were registered, in the same thread and
transaction. A handler that fails raises to the caller (nothing is swallowed). Handlers are
registered with `@subscribe("order.placed")` when their module is loaded.
"""

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

_handlers: dict[str, list[Callable[..., None]]] = defaultdict(list)


def subscribe(event: str) -> Callable[[Callable[..., None]], Callable[..., None]]:
    def register(handler: Callable[..., None]) -> Callable[..., None]:
        _handlers[event].append(handler)
        return handler

    return register


def notify(event: str, **payload: Any) -> None:
    for handler in list(_handlers[event]):
        handler(**payload)


@contextmanager
def isolated() -> Iterator[None]:
    """No handlers inside the block; the ones registered before it come back after it (for tests)."""
    saved = {event: list(handlers) for event, handlers in _handlers.items()}
    _handlers.clear()
    try:
        yield
    finally:
        _handlers.clear()
        _handlers.update(saved)
