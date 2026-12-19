"""docs/data-safety.md (R083, R084): the level the owner picked, or their own words, what it protects and what it
doesn't, and what is still open; and the three places an agent meets it. Nothing of it is rendered when there is no
sensitive data."""

from __future__ import annotations

import pytest

from tests.render.planned import planned, profile_data, text

PAGE = "docs/data-safety.md"
OPEN = "Not decided yet"
PROTECTS = "What this protects, and what it doesn't"
IMPROVE = "Using the data to improve the product"
BUILD = {
    "locked": "How to build the extra locks",
    "customer-keys": "Before you build a part only the customer can open",
}
HEADINGS = [
    "What the owner said",
    PROTECTS,
    "What we hold, and where",
    "What is encrypted, and how",
    "Who holds the keys, and how they are changed",
    "Who can see what",
    "How long it is kept",
    "How it is deleted",
    "Which outside services receive it",
    IMPROVE,
    "Not decided yet",
    "Legal texts",
]
WORDS = "Encrypt the ID number with a key only we hold."
LEVELS = ["basics", "locked", "customer-keys", WORDS]
POINTERS = (
    "AGENTS.md",
    ".claude/skills/add-migration/SKILL.md",
    ".claude/agents/security-reviewer.md",
)


def files(b6=None, name="full-high", source="owner", **answers):
    data = profile_data(name, **answers)
    if b6 is not None:
        data["answers"]["B6"] = b6
        data["sources"]["B6"] = source
    return planned(data)


def parts(page: str) -> dict[str, str]:
    found = {}
    for part in page.split("\n## ")[1:]:
        title, _, body = part.partition("\n")
        found[title] = body.strip()
    return found


def flat(words: str) -> str:
    return " ".join(words.split())


@pytest.mark.parametrize("b6", [None, *LEVELS])
def test_the_page_has_every_heading_and_is_the_teams(b6):
    out = files(b6)
    page = text(out, PAGE)
    said = parts(page)
    assert [h for h in said if h not in BUILD.values()] == HEADINGS and all(said.values())
    notes = {**BUILD, WORDS: BUILD["locked"]}  # own words may ask for locks too, so the notes are there
    assert [h for h in said if h in BUILD.values()] == ([notes[b6]] if b6 in notes else [])
    assert page.startswith("---\nlast_verified: ") and out[PAGE].kind == "seeded"
    assert "email" in said["What we hold, and where"]  # every new repo has the sign-in table already
    assert "lawyer" in said["Legal texts"] and "approve" in said["Legal texts"]
    assert "complian" not in page.lower()


@pytest.mark.parametrize("b6,source", [(None, "owner"), ("basics", "default"), ("later", "owner")])
def test_a_default_is_never_shown_as_the_owners_own_choice(b6, source):
    said = parts(text(files(b6, source=source), PAGE))["What the owner said"]
    assert "> The basics" in said and "default" in said and "later" not in said.lower()


def test_the_basics_say_what_is_set_and_what_somebody_must_still_do():
    said = parts(text(files("basics"), PAGE))
    assert "default" not in said["What the owner said"]
    how = said["What is encrypted, and how"]
    assert "`backend/config/settings/production.py`" in how and "HTTPS" in how
    assert "backup" in how and "not checked yet" in how  # the host does it, so it isn't true until somebody looked
    assert "searched" in how and "sorted" in how  # the cost of encrypting a single field
    assert "never in the database or this repo" in said["Who holds the keys, and how they are changed"]
    assert OPEN in said["How long it is kept"] and OPEN in said["How it is deleted"]
    assert "How long" in said[OPEN]


@pytest.mark.parametrize("b6", ["basics", "locked"])
def test_the_first_two_levels_never_say_the_team_cant_read_the_data(b6):
    """Honest about the limits: whoever runs the app, or takes it over, reads what the app reads."""
    said = flat(parts(text(files(b6), PAGE))[PROTECTS])
    assert "takes over the running app" in said and "can still read" in said
    assert "Never tell a customer that your team can't read their data" in said


def test_the_extra_locks_say_what_a_stolen_copy_shows_and_claim_nothing_is_built():
    said = parts(text(files("locked"), PAGE))
    protects = flat(said[PROTECTS])
    assert "copy of the database" in protects and "backup" in protects and "scrambled" in protects
    assert "the keys" in protects
    how = flat(said["What is encrypted, and how"])
    assert "Nothing is locked yet" in how and "to build with the first such field" in how
    assert "exact" in how and "same value" in how  # what finding a locked value again can do, and gives away
    assert "apart from the database" in flat(said["Who holds the keys, and how they are changed"])


def test_the_build_notes_for_the_extra_locks():
    notes = flat(parts(text(files("locked"), PAGE))[BUILD["locked"]]).lower()
    for must in (
        "one module",
        "well-known library",
        "never write your own encryption",
        "master key",
        "key service",
        "key's version",
        "logged",
        "out of the database",  # else a backup brings a deleted key back, and "backups included" isn't true
        "made-up local key",
        "back up the keys before the first real data",
    ):
        assert must in notes, must


@pytest.mark.parametrize("many", [True, False])
def test_the_keys_follow_the_number_of_organisations(many):
    page = flat(text(files("locked", E3=many), PAGE))
    assert ("keys of its own for each organisation" in page) is many
    assert ("Deleting an organisation's keys" in page and "backups included" in page) is many
    assert ("deleted row by row" in page) is not many


def test_only_the_customer_says_what_stops_working_and_asks_which_data_first():
    said = parts(text(files("customer-keys"), PAGE))
    protects = flat(said[PROTECTS])
    for gone in ("search", "AI", "reports", "support"):
        assert gone in protects, gone
    assert "lost key" in protects and "lost data" in protects
    before = flat(said[BUILD["customer-keys"]])
    assert "ask the owner which data" in before.lower() and "what stops working" in before
    assert "never reaches our servers" in before
    assert "to build with the first such field" in flat(said["What is encrypted, and how"])
    assert "Which data" in said[OPEN]


@pytest.mark.parametrize("b6", LEVELS)
def test_using_the_data_to_improve_the_product_is_the_owners_to_decide(b6):
    said = flat(parts(text(files(b6), PAGE))[IMPROVE])
    assert OPEN in said and "isn't used that way" in said
    for must in ("separate copy", "names, contact details and ID numbers", "Free text", "rare", "contract", "consent"):
        assert must in said, must
    assert ("only the customer can open stays out" in said) is (b6 == "customer-keys")


def test_the_owners_own_words_stand_word_for_word():
    words = "Encrypt the ID number, with a key only we hold.\n\n- Delete it after 2 years\n# not a heading <b>"
    page = text(files(words), PAGE)
    assert (
        "> Encrypt the ID number, with a key only we hold.\n>\n"
        "> \\- Delete it after 2 years\n> \\# not a heading \\<b>\n"
    ) in page
    assert [h for h in parts(page) if h != BUILD["locked"]] == HEADINGS
    assert "don't answer" in parts(page)[OPEN] and "the basics" in parts(page)[OPEN]  # everyone should have those


def test_own_words_get_the_lock_notes_only_for_when_they_ask_for_locks():
    own, locked = (parts(text(files(b6), PAGE))[BUILD["locked"]] for b6 in (WORDS, "locked"))
    assert flat(own).startswith("For agents, only if the owner's words above ask the app to encrypt single fields")
    assert own.partition("\n\n")[2] == locked.partition("\n\n")[2]


@pytest.mark.parametrize("b6", LEVELS)
def test_card_numbers_stay_with_the_payment_provider(b6):
    line = "never store a full card number"
    assert line in flat(parts(text(files(b6, B2=["payments"]), PAGE))["What we hold, and where"])
    assert line not in flat(text(files(b6, B2=["personal"]), PAGE))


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
