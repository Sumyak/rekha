"""What a render would write, in memory (plan 08 T2): the real layers (core, the django-react pack, the Claude
adapter) for a fixture profile with some answers changed, without writing a tree. The facts and template-split
tests compare these between two profiles."""

from __future__ import annotations

import copy
import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import rekha
from rekha.context import build_context
from rekha.pack import load_pack
from rekha.profile import load_profile
from rekha.render import Planned, plan
from tests.helpers import load

PACK = "django-react"


def profile_data(name: str, **answers: Any) -> dict[str, Any]:
    """A fixture profile (tests/fixtures/profiles/<name>.json) with these answers changed, the pack's exact pins
    copied in as `interview confirm` writes them. B1 also sets the strictness, which always follows it."""
    data = load(f"{name}.json")
    data["answers"].update(copy.deepcopy(answers))
    if "B1" in answers:
        data["strictness"] = answers["B1"]
    data["versions"] = dict(load_pack(rekha.ROOT, PACK).versions)
    return data


def context_of(data: dict[str, Any]) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "profile.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        profile = load_profile(path)
    return build_context(profile, load_pack(rekha.ROOT, profile.pack))


def planned(data: dict[str, Any], edit: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Planned]:
    """dest -> what the render writes there. `edit(ctx)` may change the render context first (for an answer v0's
    profile refuses to hold, SQ6: the templates must still not read it)."""
    ctx = context_of(data)
    if edit is not None:
        edit(ctx)
    pack = load_pack(rekha.ROOT, data["pack"])
    return {p.dest: p for p in plan(ctx, pack, list(data["adapters"]), rekha.ROOT)}


def text(files: dict[str, Planned], dest: str) -> str:
    return files[dest].data.decode("utf-8")
