"""Rekha's own documents (plan 08 T0; T14 adds link checking)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "docs" / "plans" / "v0"


def test_plans_and_review_notes_are_on_the_integration_branch():
    names = {p.name for p in PLANS.glob("*.md")}
    for n in range(10):
        assert any(name.startswith(f"0{n}-") for name in names), f"plan 0{n} is missing from {PLANS}"
    assert "review-notes.md" in names
    assert "contracts.md" in names  # the integration owner's register (plan 08 T0)
    for name in names:
        text = (PLANS / name).read_text(encoding="utf-8")
        assert "/Users/" not in text, f"{name} holds a local path"


def test_the_research_the_plans_cite_is_here():
    research = ROOT / "docs" / "research"
    for name in ("context-and-workflows.md", "no-two-truths.md", "prod-access.md", "claude-code-facts.md"):
        assert (research / name).is_file(), name
