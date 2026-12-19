"""docs/data-safety.md (R083): the owner's answer on protecting sensitive data, word for word, and what is still
open; and the three places an agent meets it. Nothing of it is rendered when there is no sensitive data."""

from __future__ import annotations

import pytest

from tests.render.planned import planned, profile_data, text

PAGE = "docs/data-safety.md"
OPEN = "Not decided yet"
HEADINGS = [
    "What the owner said",
    "What we hold, and where",
    "What is encrypted, and how",
    "Who holds the keys, and how they are changed",
    "Who can see what",
    "How long it is kept",
    "How it is deleted",
    "Which outside services receive it",
    "Not decided yet",
    "Legal texts",
]
POINTERS = (
    "AGENTS.md",
    ".claude/skills/add-migration/SKILL.md",
    ".claude/agents/security-reviewer.md",
)


def files(b6=None, name="full-high", **answers):
    data = profile_data(name, **answers)
    if b6 is not None:
        data["answers"]["B6"] = b6
        data["sources"]["B6"] = "owner"
    return planned(data)


def parts(page: str) -> dict[str, str]:
    found = {}
    for part in page.split("\n## ")[1:]:
        title, _, body = part.partition("\n")
        found[title] = body.strip()
    return found


@pytest.mark.parametrize("b6", [None, "later", "basics", "Encrypt the ID number with a key only we hold."])
def test_the_page_has_every_heading_and_is_the_teams(b6):
    out = files(b6)
    page = text(out, PAGE)
    assert list(parts(page)) == HEADINGS and all(parts(page).values())
    assert page.startswith("---\nlast_verified: ") and out[PAGE].kind == "seeded"
    assert "email" in parts(page)["What we hold, and where"]  # every new repo has the sign-in table already
    assert "lawyer" in parts(page)["Legal texts"] and "approve" in parts(page)["Legal texts"]


def test_decide_later_and_an_old_profile_promise_nothing():
    for b6 in (None, "later"):
        said = parts(text(files(b6), PAGE))
        assert "Decide later" in said["What the owner said"]
        assert ("skipped" in said["What the owner said"]) is (b6 is None)  # never shown as the owner's own choice
        for heading in HEADINGS[2:7]:
            assert OPEN in said[heading], heading
        assert "Everything" in said[OPEN]


def test_the_basics_say_what_is_set_and_what_somebody_must_still_do():
    page = text(files("basics"), PAGE)
    said = parts(page)
    how = said["What is encrypted, and how"]
    assert "`backend/config/settings/production.py`" in how and "HTTPS" in how
    assert "backup" in how and "not checked yet" in how  # the host does it, so it isn't true until somebody looked
    assert "searched" in how and "sorted" in how  # the cost of encrypting a single field
    assert "never in the database or this repo" in said["Who holds the keys, and how they are changed"]
    assert OPEN in said["How long it is kept"] and OPEN in said["How it is deleted"]
    assert "How long" in said[OPEN]
    assert "complian" not in page.lower()


def test_the_owners_own_words_stand_word_for_word():
    words = "Encrypt the ID number, with a key only we hold.\n\n- Delete it after 2 years\n# not a heading <b>"
    page = text(files(words), PAGE)
    assert (
        "> Encrypt the ID number, with a key only we hold.\n>\n"
        "> \\- Delete it after 2 years\n> \\# not a heading \\<b>\n"
    ) in page
    assert list(parts(page)) == HEADINGS
    assert "don't answer" in parts(page)[OPEN]


@pytest.mark.parametrize("dest", POINTERS)
def test_an_agent_meets_the_page_before_the_first_sensitive_field(dest):
    assert f"`{PAGE}`" in text(files(), dest)


def test_agents_md_says_what_to_do_with_an_open_point():
    [line] = [x for x in text(files(), "AGENTS.md").splitlines() if PAGE in x]
    assert "before the first model or field that stores sensitive data" in line.lower()
    assert "ask the owner once" in line and "your pick" in line and "write" in line
    assert "not a spec gap" in line  # under "decide" (C3) a spec gap is never a question; this one is


def test_no_sensitive_data_renders_nothing_of_it():
    for name in ("full-high", "min-low"):
        out = files(name=name, B2=[])
        assert PAGE not in out
        named = [d for d, f in out.items() if b"data-safety" in f.data]
        assert not named, named
