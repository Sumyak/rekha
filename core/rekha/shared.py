"""The rendered repo's own stdlib scripts that the plugin runs too, so the two can't differ (plan 08 T0, T3).

`tools/rules.py` holds the rows of `tools/checks/rules.json`, the never fingerprint and `top_nevers`; the
render imports it from `core/templates/tools/rules.py`, the file it copies into every repo."""

from __future__ import annotations

import functools
import importlib.util
from types import ModuleType

from rekha import CORE

RULES_TOOL = CORE / "templates" / "tools" / "rules.py"


@functools.cache
def rules_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rekha_shared_rules", RULES_TOOL)
    if spec is None or spec.loader is None:  # pragma: no cover - the file ships with the plugin
        raise ImportError(f"can't load {RULES_TOOL}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
