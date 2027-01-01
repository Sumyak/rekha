"""What follows from the answers and is never asked: what is at stake and what that adds (core/stakes.toml)."""

from __future__ import annotations

import pytest

from rekha.derive import DepPolicy, derive, load_stakes
from rekha.profile import Profile
from tests.helpers import load

ALWAYS = [
    "a change that alters or deletes data already stored (adding a table, a column, an index or a protection needs "
    "no question)",
    "new spending, or a new outside service that gets people's data",
    "messages to real people, and their wording",
    "a change to a setup answer, like one on this page",
]


def profile(**answers) -> Profile:
    data = load("min-low.json")
    data["answers"] |= {"B2": [], "H1": []} | answers
    return Profile.from_dict(data)


@pytest.mark.parametrize(
    ("answers", "stakes"),
    [
        ({}, []),
        ({"B2": ["personal"]}, ["personal"]),
        ({"B2": ["payments"]}, ["personal", "money"]),
        ({"B2": ["personal", "health-children"]}, ["personal", "safety"]),
        ({"H1": ["stock"]}, ["critical"]),
        ({"B2": ["personal", "payments"], "H1": ["stock"]}, ["personal", "money", "critical"]),
    ],
)
def test_what_is_at_stake_follows_from_the_answers(answers, stakes):
    got = derive(profile(**answers))
    assert got.stakes == stakes and len(got.stakes_said) == len(stakes)
    assert (got.adds is None) is (not stakes)


def test_nothing_at_stake_still_has_the_checks_every_repo_gets():
    assert derive(profile()).dep == DepPolicy(cooldown_days=3, audit="pr", semgrep=False, source_builds=True)


def test_something_at_stake_adds_protection():
    dep = derive(profile(B2=["personal"])).dep
    assert dep == DepPolicy(cooldown_days=7, audit="pr+nightly", semgrep=True, source_builds=False)
    assert "through each way in" in (derive(profile(B2=["personal"])).adds or "")


@pytest.mark.parametrize("answers", [{}, {"B2": ["payments"], "H1": ["stock"]}])
def test_the_ask_first_list_is_short_and_the_same_everywhere(answers):
    """What needs a yes doesn't grow with a level: it is what can't be taken back."""
    assert derive(profile(**answers)).ask_first == ALWAYS


def test_size_and_stage_are_never_a_stake():
    """Protection grows with what a mistake would cost, not with how big the app is or how far along."""
    assert derive(profile(S1="production")).stakes == []
    for stake in load_stakes()["stake"]:
        assert set(stake) == {"id", "when", "says"}
        assert "answers.S1" not in stake["when"] and "modules" not in stake["when"]
