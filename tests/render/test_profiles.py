"""The two v0 sample profiles: each profile.json is the replay of its answers.json (never hand-written)
and together they cover what spec 11 lists. Plus `variant()`, the replayed fixture with some answers
changed (the High sample where an agent merges), which is never stored."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import rekha
from rekha.derive import derive
from rekha.interview import InterviewError, load_questions, replay
from rekha.pack import load_pack
from rekha.profile import Profile, load_profile
from rekha.render import render
from rekha.rules import resolve_rules
from tests.helpers import fixture
from tests.render.profiles import DATE, NAMES, PROFILES, answers, load, load_json, profile, variant

# Detailed questions the samples may answer (F1, F2 are asked in v0; B5, E7, F3 are settable, SQ6).
ANSWERED_DETAILED = {"F1", "F2", "B5", "E7", "F3"}


def rule_ids(p: Profile) -> set[str]:
    return {r.id for r in resolve_rules(p, load_pack(rekha.ROOT, p.pack))}


def tree_digest(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.fixture(scope="module")
def rendered_low(tmp_path_factory) -> Path:
    """`prototype-low` rendered once, fresh: its profile copied in as `interview confirm` leaves it."""
    out = tmp_path_factory.mktemp("prototype-low")
    target = out / ".rekha" / "profile.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(profile("prototype-low").read_bytes())
    render(target, out)
    return out


@pytest.mark.parametrize("name", NAMES)
def test_profile_is_the_replay_of_its_answers(name, tmp_path):
    pack = load_pack(rekha.ROOT, "django-react")
    replay(answers(name), tmp_path, pack, created=DATE)
    replayed = json.loads((tmp_path / ".rekha" / "profile.json").read_text())
    assert replayed == load_json(name)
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
    assert p.answers["C2"] == "person" and "R-MERGE" in ids
    assert [n.capability for n in p.nevers] == ["banned-api", "immutable-record", "rule-test"]
    assert (p.modules["first"], p.modules["first_feature"]) == ("orders", "place_order")


def test_regulated_high_layers_put_orders_above_payments():
    """R043: the example flow, `orders.cancel_order` calling `payments.refund`, needs its owner above every
    module it calls, so `orders` sits in a layer above `payments`, not beside it."""
    layers = load_json("regulated-high")["modules"]["layers"]
    assert layers == [["reports"], ["orders"], ["payments"]]
    layer_of = {m: i for i, layer in enumerate(layers) for m in layer}
    assert layer_of["orders"] < layer_of["payments"]
    assert json.loads(answers("regulated-high").read_text())["modules"]["layers"] == layers


def test_prototype_low_covers_what_section_11_lists():
    p = load("prototype-low")
    assert p.strictness == "low"
    assert not {"R-AI", "R-TENANT", "R-LAYERS", "R-MERGE"} & rule_ids(p)
    assert p.answers["H1"] == [] and p.answers["A2"] == ["owner", "customer"]
    assert p.answers["S1"] == "prototype" and p.answers["C2"] == "agent"
    assert [n.capability for n in p.nevers] == ["banned-api", "prose-only", "rule-test"]
    assert all(n.reason for n in p.nevers if n.capability == "prose-only")
    assert p.modules["layers"] == [["bookings"]] and p.modules["first"] == "bookings"


def test_prototype_low_has_one_pending_behaviour_rule(rendered_low):
    """The Low sample's behaviour rule is what lets the sample run prove the rule lifecycle at Low: it
    renders pending, and plan 08 T13's step activates it with its table test alone."""
    p = load("prototype-low")
    rules = resolve_rules(p, load_pack(rekha.ROOT, p.pack))
    nevers = [r for r in rules if r.source == "never" and [c.capability for c in r.checks] == ["rule-test"]]
    assert len(nevers) == 1, [r.id for r in nevers]
    (rule,) = nevers
    assert rule.text == "Never take a booking for a time that has passed"
    assert rule.checks[0].params == {"module": "bookings"}
    assert rule.state == "pending" and rule.missing and "bookings" in rule.missing
    # ...and so in a fresh render: docs/rules.md lists it as pending, with what it waits for.
    text = (rendered_low / "docs/rules.md").read_text()
    assert f"## {rule.id}" in text, f"{rule.id} isn't in the rendered docs/rules.md"
    section = text.split(f"## {rule.id}", 1)[1].split("\n## ", 1)[0]
    assert "pending (" in section and "bookings" in section


@pytest.mark.parametrize("name", NAMES)
def test_detailed_questions_are_all_defaulted(name):
    p = load(name)
    detailed = {q.id for q in load_questions() if q.tier == "detailed"} - ANSWERED_DETAILED
    assert detailed and all(p.sources[qid] == "default" for qid in detailed)
    # Neither sample sets E9 (production access): it doesn't exist in v0 (R064, plan 09 is v0.1).
    assert "E9" not in json.loads(answers(name).read_text())["answers"]


def test_derived_production_access_per_sample():
    """R064: plan 09 is v0.1, so production reads stay off in v0 (R057) for every sample, High included."""
    for name in NAMES:
        assert derive(load(name)).prod_access == "none", name


# --- variant(): a replayed fixture with some answers changed, never stored ---------------------------


def test_the_agent_merges_variant_differs_from_regulated_high_only_by_c2(tmp_path):
    path = variant("regulated-high", out=tmp_path, C2="agent")
    changed, base = json.loads(path.read_text()), load_json("regulated-high")
    assert changed["answers"].pop("C2") == "agent" and base["answers"].pop("C2") == "person"
    # R068: C3 was left to its default, which follows C2 (an agent that merges decides spec gaps).
    assert changed["answers"].pop("C3") == "decide" and base["answers"].pop("C3") == "ask"
    assert changed == base  # sources, nevers, modules, versions, created: all the same
    p = load_profile(path)
    assert p.strictness == "high"
    assert "R-MERGE" not in rule_ids(p) and "R-MERGE" in rule_ids(load("regulated-high"))


def test_a_variant_is_replayed_not_stored(tmp_path):
    before = tree_digest(PROFILES)
    kept = variant("regulated-high", out=tmp_path / "kept", C2="agent")
    temporary = variant("prototype-low", F2="desktop")
    assert tree_digest(PROFILES) == before, "a variant wrote under evals/profiles"
    for path in (kept, temporary):
        assert rekha.ROOT not in path.parents
        assert path.name == "profile.json" and path.parent.name == ".rekha"
        assert load_profile(path).created == DATE
    assert kept.parent.parent == tmp_path / "kept"
    assert load_profile(temporary).answers["F2"] == "desktop"


def test_a_variant_goes_through_the_interviews_checks(tmp_path):
    with pytest.raises(InterviewError):
        variant("regulated-high", out=tmp_path / "a", C2="nobody")
    with pytest.raises(ValueError, match="no-such-profile"):
        variant("no-such-profile", out=tmp_path / "b")


def test_a_variant_works_on_a_fixture_profile_the_same_way(tmp_path):
    """Plan 08's scenarios need `full-high` with an agent merging: the fixture's answers are replayed with
    the change, so every answer the fixture gives stays and only C2 moves."""
    fixture_data = json.loads(fixture("full-high.json").read_text())
    path = variant("full-high", out=tmp_path, C2="agent")
    p = load_profile(path)
    assert p.answers["C2"] == "agent" and p.strictness == "high"
    assert {q: v for q, v in p.answers.items() if q in fixture_data["answers"] and q != "C2"} == {
        q: v for q, v in fixture_data["answers"].items() if q != "C2"
    }
    assert [n.to_dict() for n in p.nevers] == fixture_data["nevers"]
    assert p.modules == fixture_data["modules"] and p.created == fixture_data["created"]
    assert "R-MERGE" not in rule_ids(p)
