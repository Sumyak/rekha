"""The copied files of a rendered Django + React repo, as its layers give them (core, the React part, the pack), in one
folder: for the tests that load or copy a tool before there is a repo."""

from __future__ import annotations

import atexit
import functools
import shutil
import tempfile
from pathlib import Path

import rekha
from rekha.pack import load_pack
from rekha.templating import make_env

PACK_NAME = "django-react"


@functools.cache
def templates() -> Path:
    out = Path(tempfile.mkdtemp(prefix="rekha-layers-"))
    atexit.register(shutil.rmtree, out, ignore_errors=True)
    pack = load_pack(rekha.ROOT, PACK_NAME)
    for layer in (rekha.CORE, *pack.parts.values(), pack.root):
        shutil.copytree(layer / "templates", out, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    stack = make_env().from_string((out / "tools/stack.toml.j2").read_text(encoding="utf-8"))
    (out / "tools/stack.toml").write_text(
        stack.render(layout=pack.layout, capabilities=sorted(pack.capabilities), unchecked=[]), encoding="utf-8"
    )
    return out
