"""The rendered repo's own stdlib scripts that the plugin runs too, so the two can't differ (plan 08 T0, T3).

`repo_tool` loads one by its name from `core/templates/tools/`, the file the render copies into every repo.
`tools/rules.py` holds the rows of `tools/checks/rules.json`, the never fingerprint and `top_nevers`."""

from __future__ import annotations

import functools
import importlib.util
import sys
from types import ModuleType

from rekha import CORE

TOOLS = CORE / "templates" / "tools"
RULES_TOOL = TOOLS / "rules.py"


@functools.cache
def repo_tool(name: str) -> ModuleType:
    path, key = TOOLS / f"{name}.py", f"rekha_shared_{name}"
    spec = importlib.util.spec_from_file_location(key, path)
    if spec is None or spec.loader is None:  # pragma: no cover - the file ships with the plugin
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


def rules_tool() -> ModuleType:
    return repo_tool("rules")
