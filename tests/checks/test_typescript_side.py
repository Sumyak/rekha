"""What the shared checks do for a side written in TypeScript, where no pack's own tests reach them."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.pack.conftest import load_tool

SELECTOR = {
    "code": "no-eval",
    "selector": "CallExpression[callee.name='eval']",
    "what": "text run as code",
    "fix": "don't",
}
SAST = {"rule": "R-SAST", "message": "m", "fix": "f", "selectors": [SELECTOR]}
SAST |= {"selector_side": "frontend", "selector_files": ["frontend/src/**/*.ts"]}


@pytest.mark.parametrize(
    ("line", "taken"),
    [
        ('import { tool } from "#modules/ai/provider.ts";', []),
        ('import { z } from "zod";', []),
        ('// import { a } from "./other.ts";', []),
        ('import { a } from "./other.ts";', ["./other.ts"]),
        ('import {\n  a,\n} from "#modules/orders/api.ts";', ["#modules/orders/api.ts"]),
        ('export * from "./other.ts";', ["./other.ts"]),
        ("const a = await import('./other.ts');", ["./other.ts"]),
        ('import "./other.ts";', ["./other.ts"]),
    ],
)
def test_an_answers_file_borrows_from_nobody_but_the_provider(tmp_path: Path, line: str, taken: list[str]):
    file = tmp_path / "sort_v1.ts"
    file.write_text(line + "\n")
    assert load_tool("tools/checks/ai_gate.py").borrowed(file) == taken


def test_a_selector_says_where_it_looks_and_what_it_finds():
    sast = load_tool("tools/checks/sast.py")
    sast.validate(SAST)
    assert "frontend/src/**/*.ts" in sast.targets(SAST)
    for wrong in (
        SAST | {"selectors": [{"code": "no-eval"}]},
        SAST | {"selector_side": "nowhere"},
        {k: v for k, v in SAST.items() if k != "selector_files"},
    ):
        with pytest.raises(Exception, match="Fix:"):
            sast.validate(wrong)


def test_its_planted_file_is_one_the_selector_reads(tmp_path: Path):
    [(path, text)] = load_tool("tools/checks/sast.py").planted(SAST, 1, tmp_path).items()
    assert path.startswith("frontend/src/") and path.endswith(".ts") and "eval(" in text
