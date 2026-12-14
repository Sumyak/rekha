"""The two v0 sample profiles: each profile.json is the replay of its answers.json (never hand-written)
and together they cover what spec 11 lists."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import rekha
from rekha.interview import load_questions, replay
from rekha.pack import load_pack
from rekha.profile import Profile, load_profile
from rekha.rules import resolve_rules

PROFILES = rekha.ROOT / "evals" / "profiles"
NAMES = ["regulated-high", "prototype-low"]
DATE = "2026-12-20"
# Detailed questions the samples may answer (F1, F2 are asked in v0; B5 is settable, SQ6).
ANSWERED_DETAILED = {"F1", "F2", "B5", "E7", "F3"}


def answers_file(name: str) -> Path:
    return PROFILES / name / "answers.json"


def profile_file(name: str) -> Path:
    return PROFILES / name / "profile.json"


def load(name: str) -> Profile:
    return load_profile(profile_file(name))


def rule_ids(profile: Profile) -> set[str]:
    return {r.id for r in resolve_rules(profile, load_pack(rekha.ROOT, profile.pack))}


@pytest.mark.parametrize("name", NAMES)
def test_profile_is_the_replay_of_its_answers(name, tmp_path):
    pack = load_pack(rekha.ROOT, "django-react")
    replay(answers_file(name), tmp_path, pack, created=DATE)
    replayed = json.loads((tmp_path / ".rekha" / "profile.json").read_text())
    assert replayed == json.loads(profile_file(name).read_text())
    assert replayed["created"] == DATE


@pytest.mark.parametrize("name", NAMES)
def test_every_sample_names_its_product(name):
    assert load(name).answers["A0"] == {"regulated-high": "Corner Shop Orders", "prototype-low": "Shelf Booking"}[name]


def test_regulated_high_covers_what_section_11_lists():
    p = load("regulated-high")
    ids = rule_ids(p)
    assert p.strictness == "high"
    assert {"R-AI", "R-PII", "R-APPEND", "R-PURE", "R-TENANT", "R-STAGE", "R-RULES"} <= ids
    assert len(p.answers["H1"]) == 2
    assert p.answers["S1"] == "pilot" and p.answers["E3"] and p.answers["E4"] and p.answers["B4"]
    assert [n.capability for n in p.nevers] == ["banned-api", "immutable-record", "rule-test"]
    assert [m for layer in p.modules["layers"] for m in layer] == ["reports", "orders", "payments"]
    assert (p.modules["first"], p.modules["first_feature"]) == ("orders", "place_order")


def test_prototype_low_covers_what_section_11_lists():
    p = load("prototype-low")
    assert p.strictness == "low"
    assert not {"R-AI", "R-TENANT", "R-LAYERS", "R-MERGE"} & rule_ids(p)
    assert p.answers["H1"] == [] and p.answers["A2"] == ["owner", "customer"]
    assert sorted(n.capability for n in p.nevers) == ["banned-api", "prose-only"]
    assert all(n.reason for n in p.nevers if n.capability == "prose-only")


@pytest.mark.parametrize("name", NAMES)
def test_detailed_questions_are_all_defaulted(name):
    p = load(name)
    detailed = {q.id for q in load_questions() if q.tier == "detailed"} - ANSWERED_DETAILED
    assert detailed and all(p.sources[qid] == "default" for qid in detailed)
