"""The only file that reads environment variables (Rule R-ENV).

Everything else gets its settings from `config.settings`, which asks this file. A required
setting that is missing stops the app at start with a message that names it. No `.env` file is
read: values come from the shell, `make` (which sets the database name and ports for this
worktree) or the host's settings.
"""

import builtins
import os
from collections.abc import Sequence
from pathlib import Path


class MissingSetting(Exception):
    """A required environment variable isn't set, or isn't the kind of value it should be."""


class _Required:
    def __repr__(self) -> builtins.str:
        return "<required>"


REQUIRED = _Required()


def _missing(name: str, why: str = "isn't set") -> MissingSetting:
    return MissingSetting(
        f"The environment variable {name} {why}. Fix: set it in the host's settings (or in your shell);"
        " for the database name and ports, run through `make`, which sets them."
    )


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


class Env:
    # The methods are called str, int, bool and list, so inside this class the built-in names are
    # written `builtins.str` and so on.
    def _raw(self, name: builtins.str, default: object) -> builtins.str | None:
        value = os.environ.get(name)
        if value is None and isinstance(default, _Required):
            raise _missing(name)
        return value

    def str(self, name: builtins.str, default: builtins.str | _Required = REQUIRED) -> builtins.str:
        value = self._raw(name, default)
        if value is not None and not value.strip() and isinstance(default, _Required):
            raise _missing(name, "is set but empty")  # a blank secret is no value at all
        if value is not None:
            return value
        assert isinstance(default, builtins.str)
        return default

    def secret(self, name: builtins.str, default: builtins.str | _Required = REQUIRED) -> builtins.str:
        """A key: the text of the file `<name>_FILE` names, so it never shows in a command or a log, or else the
        value of `name`. With a default of "" it may be missing, and the adapter says it isn't connected."""
        path = os.environ.get(f"{name}_FILE", "").strip()
        if not path:
            return self.str(name, default).strip()
        try:
            key = Path(path).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            raise _missing(f"{name}_FILE", "names a file that can't be read") from None
        if not key:
            raise _missing(f"{name}_FILE", "names an empty file")
        return key

    def int(self, name: builtins.str, default: builtins.int | _Required = REQUIRED) -> builtins.int:
        value = self._raw(name, default)
        if value is None:
            assert isinstance(default, builtins.int)
            return default
        try:
            return builtins.int(value)
        except ValueError:
            raise MissingSetting(f"{name} is {value!r}, which isn't a whole number. Fix: set it to a number.") from None

    def bool(self, name: builtins.str, default: builtins.bool | _Required = REQUIRED) -> builtins.bool:
        value = self._raw(name, default)
        if value is None:
            assert isinstance(default, builtins.bool)
            return default
        word = value.strip().lower()
        if word in _TRUE:
            return True
        if word in _FALSE:
            return False
        raise MissingSetting(f"{name} is {value!r}, which isn't true or false. Fix: set it to true or false.")

    def list(
        self, name: builtins.str, default: Sequence[builtins.str] | _Required = REQUIRED
    ) -> builtins.list[builtins.str]:
        value = self._raw(name, default)
        if value is None:
            assert not isinstance(default, _Required)
            return [*default]
        parts = [part.strip() for part in value.split(",") if part.strip()]
        if not parts and isinstance(default, _Required):
            raise _missing(name, "has no values")
        return parts


env = Env()


def set_default(name: str, value: str) -> None:
    """Set an environment variable for this process unless it is already set (used by manage.py and wsgi)."""
    os.environ.setdefault(name, value)
