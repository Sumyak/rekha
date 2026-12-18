"""G1's recommended answer is "Skip for now" (R069). Every one of the 6 more questions must then take a
default that renders: the second hands-on try crashed in `docs/design.md` on a missing F1."""

from __future__ import annotations

import pytest

import rekha
from rekha.interview import fill_defaults, question
from rekha.pack import load_pack
from rekha.profile import proposed_critical
from tests.helpers import FIXTURES
from tests.pack.conftest import PACK_NAME, render_variant

MORE = ("A3", "A4", "F1", "F2", "S1", "H1")
SAMPLES = sorted(p.stem for p in (FIXTURES / "profiles").glob("*.json"))


def skip_the_six_more(data):
    """The profile `rekha interview confirm` writes when the owner skips G1: none of the six answered,
    H1 proposed from the nevers, the rest left to their defaults."""
    data["answers"]["G1"] = False
    for qid in MORE:
        data["answers"].pop(qid, None)
    data["answers"] = fill_defaults(data["answers"], dict(load_pack(rekha.ROOT, PACK_NAME).flags))
    data["answers"]["H1"] = proposed_critical(data.get("nevers", []), data["modules"], data["answers"].get("B5", []))
    data.setdefault("sources", {})["H1"] = "default"


@pytest.mark.parametrize("name", SAMPLES)
def test_every_sample_renders_with_the_six_more_skipped(tmp_path, name):
    repo = render_variant(tmp_path, name, skip_the_six_more, profile=name)
    design = repo / "docs/design.md"
    if design.exists():
        looks = design.read_text().split("## Products the owner likes\n", 1)[1].split("\n## ", 1)[0]
        assert "Not named yet" in looks  # F1's default says so plainly, never an empty section


def test_each_of_the_six_more_has_a_default_or_stays_out_safely():
    """A3 (the first flow) stays out when skipped: a made-up flow would read as the owner's. Every other
    open question of the six carries a default; the choices take their recommendation."""
    for qid in MORE:
        q = question(qid)
        if qid == "A3":
            assert q.default is None
        elif q.open and q.proposed is None:
            assert q.default is not None, qid
