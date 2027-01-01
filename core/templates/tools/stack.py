"""Where this repo's stack keeps things: tools/stack.toml, which the render writes from the stack pack. Rekha's tools
name no folder of a stack themselves. Written by Rekha; standard library only."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

FILE = "tools/stack.toml"


def load(root: Path) -> dict[str, Any]:
    return tomllib.loads((root / FILE).read_text(encoding="utf-8"))


# `LAYOUT` is set before this runs only by Rekha's interview, which asks a check before there is a repo.
STACK: dict[str, Any] = globals().get("LAYOUT") or load(Path(__file__).resolve().parents[1])
MODULES: str = STACK["modules"]
RULE_TESTS: str = STACK["rule_tests"]
SIDES: dict[str, dict[str, Any]] = STACK["sides"]


def side_of(path: str) -> str | None:
    """The side of the app a file is on, or None."""
    return next((name for name, side in SIDES.items() if f"{path}/".startswith(f"{side['folder']}/")), None)
