"""The base class for outside services.

An adapter is the only place a module talks to an outside service. It has a real version and a
fake one, so tests and local runs work offline. A subclass without a `fake()` can't be defined.
"""

from typing import ClassVar, Self

from django.conf import settings


class Adapter:
    name: ClassVar[str] = ""
    timeout_s: ClassVar[float] = 10.0

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if not cls.name:
            raise TypeError(f"{cls.__name__} needs a `name`, like name = 'payments'. Fix: add it to the class.")
        if cls.timeout_s <= 0:
            raise TypeError(f"{cls.__name__}.timeout_s must be above 0. Fix: set a timeout in seconds.")
        if cls.fake.__func__ is Adapter.fake.__func__:  # type: ignore[attr-defined]
            raise TypeError(
                f"{cls.__name__} has no fake. Fix: add `@classmethod def fake(cls)` that returns an offline stand-in."
            )

    @classmethod
    def fake(cls) -> Self:
        """An offline stand-in with the same methods. Every adapter defines its own."""
        raise NotImplementedError

    @classmethod
    def build(cls) -> Self:
        """The fake when `ADAPTERS_FAKE` is on (tests and local runs), the real adapter otherwise."""
        return cls.fake() if settings.ADAPTERS_FAKE else cls()
