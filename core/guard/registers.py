"""Whether a file only registers something new (R086): a new module's line in the settings, its place in the layer
map. `make merge` needn't name such a change to anyone, though the file itself could switch a check off.

Main's copy judges the file as main has it and as the pull request leaves it, by stack.toml's `[[merge.registers]]`:
- `line`: nothing goes away or moves, and every line that comes in is, whole, of that form;
- `value`: the lines stay as many and in place, and only one that starts with it has another value, which doesn't
  start with `but`;
- `layers`: read as TOML, nothing differs but this list of lists, and with the new names taken out again it is main's
  list, in main's order.
Anything else, or a file that can't be read, isn't a registration. Standard library only."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Sequence
from typing import Any

from guard.config import Register, Shape

NAME = re.compile(r"[a-z][a-z0-9_]*")


def as_shaped(shapes: Sequence[Shape], rel: str, read: Callable[[str], bytes | None], data: bytes | None) -> bool:
    """Whether the file at `rel` is, to the letter, what the scaffold writes for that name, by main's shape (`read`)."""
    for how in shapes:
        before, _, after = how.path.partition("@NAME@")
        name = rel.removeprefix(before).removesuffix(after)
        if NAME.fullmatch(name) and rel == f"{before}{name}{after}":
            shape = read(how.shape)
            return shape is not None and data == shape.replace(b"@NAME@", name.encode())
    return False


def only_adds(how: Register, before: bytes | None, after: bytes | None) -> bool:
    if before is None or after is None:
        return False
    try:
        old, new = before.decode("utf-8"), after.decode("utf-8")
        if how.value:
            return _values(how.value, how.but, old, new)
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


def _values(start: str, but: str, old: str, new: str) -> bool:
    was, now = old.split("\n"), new.split("\n")

    def fits(before: str, after: str) -> bool:
        value = after.removeprefix(start)
        if before == after:
            return True
        if not before.startswith(start) or not after.startswith(start) or not after.isprintable():
            return False
        return value == value.strip() != "" and not (but and value.startswith(but))

    return len(was) == len(now) and all(map(fits, was, now))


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
