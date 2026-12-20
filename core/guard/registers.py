"""Whether a file only registers something new (R086): a new module's line in the settings, its place in the layer
map. `make merge` needn't name such a change to anyone, though the file itself could switch a check off.

Main's copy judges the file as main has it and as the pull request leaves it, by stack.toml's `[[merge.registers]]`:
- `line`: nothing goes away or moves, and every line that comes in is, whole, of that form;
- `layers`: read as TOML, nothing differs but this list of lists, and with the new names taken out again it is main's
  list, in main's order.
Anything else, or a file that can't be read, isn't a registration. Standard library only."""

from __future__ import annotations

import re
import tomllib
from typing import Any

from guard.config import Register

NAME = re.compile(r"[a-z][a-z0-9_]*")


def only_adds(how: Register, before: bytes | None, after: bytes | None) -> bool:
    if before is None or after is None:
        return False
    try:
        old, new = before.decode("utf-8"), after.decode("utf-8")
        return _lines(how.line, old, new) if how.line else _layers(how.layers, tomllib.loads(old), tomllib.loads(new))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, re.error):
        return False


def _lines(form: str, old: str, new: str) -> bool:
    kept, seen = old.split("\n"), 0
    for line in new.split("\n"):
        if seen < len(kept) and line == kept[seen]:
            seen += 1
        elif not re.fullmatch(form, line):
            return False
    return seen == len(kept)


def _layers(key: str, old: dict[str, Any], new: dict[str, Any]) -> bool:
    was, now = old.pop(key, None), new.pop(key, None)
    if old != new or not _names(was) or not _names(now):
        return False
    known = {name for layer in was for name in layer}
    every = [name for layer in now for name in layer]
    kept = [[name for name in layer if name in known] for layer in now]
    return len(every) == len(set(every)) and [layer for layer in kept if layer] == [layer for layer in was if layer]


def _names(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(layer, list) and all(isinstance(n, str) and NAME.fullmatch(n) for n in layer) for layer in value
    )
