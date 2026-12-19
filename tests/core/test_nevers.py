"""A never is saved as checked only when its check catches what it names (section 03, R080)."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from rekha import ROOT
from rekha.interview import (
    InterviewError,
    change_never,
    confirm,
    playback,
    read_draft,
    record_answer,
)
from rekha.nevers import cant_see, looks_for, never_problems
from rekha.pack import load_pack
from rekha.profile import ProfileError
from tests.checks.never_cases import ALLOWED, BACKEND, FRONTEND

PACK = load_pack(ROOT, "django-react")
TEXT = "Never call the message provider outside messaging"


def never(capability: str, text: str = TEXT, **params: Any) -> dict[str, Any]:
    return {"id": "R-NEVER-1", "text": text, "capability": capability, "params": params}


def banned(pattern: str, *allowed: str, text: str = TEXT) -> dict[str, Any]:
    return never("banned-api", text, pattern=pattern, allowed=list(allowed or (ALLOWED,)))


def said(case) -> str:
    return "Never promise it in what we write" if case.name == "a phrase" else TEXT


@pytest.mark.parametrize("case", BACKEND, ids=lambda c: c.name)
def test_every_kind_of_pattern_the_check_catches_is_taken(case):
    assert never_problems([banned(case.pattern, text=said(case))], PACK) == []


@pytest.mark.parametrize("case", FRONTEND, ids=lambda c: c.name)
def test_and_in_the_frontend(case):
    assert never_problems([banned(case.pattern, "frontend/src/features/pay/**", text=said(case))], PACK) == []


REFUSED = {
    "a package's install name": (banned("pay-client"), "name after `import`"),
    "a file": (banned("modules/messaging/gateway.py"), "`modules.messaging.gateway`"),
    "two things": (banned("paysdk, othersdk"), "Save one never for each"),
    "two things with a bar": (banned("paysdk|othersdk"), "Save one never for each"),
    "a regular expression": (banned(r"graph\\.\\w+"), "Write it plainly"),
    "words for people": (banned("the message provider"), "Give the web address, the package"),
    "a brand": (banned("Examplesms", text="Never use Examplesms outside messaging"), "Give the web address"),
    "a brand in another case": (
        banned("Examplesms", text="Never use ExampleSMS outside messaging"),
        "Give the web address",
    ),
    "an address and more": (banned("graph.example.com and messagesdk"), "Write only the address, `graph.example.com`"),
    "an address with a note": (banned("graph.example.com (the API)"), "Write only the address, `graph.example.com`"),
    "a letter that can't be seen": (banned("graph.example.com\u200b"), "Type it again"),
    "a letter that looks like another": (banned("gr\u0430ph.example.com"), "Type it again"),
    "a word most code uses": (banned("send"), "like `modules.messaging.api.send`"),
    "a sign": (banned("."), "Give the web address"),
    "only the start of an address": (banned("https://"), "Give the web address"),
    "an allowed folder": (banned("paysdk", "backend/modules/payments"), "`backend/modules/payments/**`"),
    "an allowed place nowhere": (banned("paysdk", "modules/payments/**"), "`backend/modules/<module>/**`"),
    "everything allowed": (banned("paysdk", "backend/**"), "Allow only the one place"),
    "nothing": (banned('""'), "Give the web address"),
    "itself": (never("boundary", **{"from": "stock", "to": "stock"}), "two different modules"),
    "a folder": (never("immutable-path", glob="docs/contracts"), "`docs/contracts/**`"),
    "a folder with a slash": (never("generated-path", glob="docs/contracts/"), "`docs/contracts/**`"),
    "a path with a dot": (never("immutable-path", glob="./docs/contracts/**"), "`docs/contracts/**`"),
    "a path in quotes": (never("immutable-path", glob='"docs/contracts/**"'), "`docs/contracts/**`"),
    "a path from the root": (never("immutable-path", glob="/docs/contracts/**"), "`docs/contracts/**`"),
    "braces": (never("immutable-path", glob="docs/{a,b}/**"), "one never for each"),
    "a path to ask about": (never("ask-gate", paths=["docs/prices"], commands=[]), "`docs/prices/**`"),
    "a command in words": (never("ask-gate", paths=[], commands=["deploying to production"]), "as it is typed"),
    "a script by its path": (never("ask-gate", paths=[], commands=["./bin/go --now"]), "`go --now`"),
    "a sentence": (never("pii-guard", patterns=["anything that tells who it is"], places=["logs"]), "`patient name`"),
    "names in fixtures": (never("pii-guard", patterns=["buyer names"], places=["fixtures"]), "Add `logs`"),
    "a place that isn't": (never("pii-guard", patterns=["email"], places=["emails"]), "Use logs"),
}


@pytest.mark.parametrize("pattern", ["https://[region/x", "//]x[", 'https://graph.example.com/a"b', "{% raw %}", "a\\"])
def test_an_odd_pattern_is_taken_or_refused_and_never_breaks_the_interview(pattern):
    """urlsplit raises on a lone bracket: the agent saw a traceback."""
    assert len(never_problems([banned(pattern)], PACK)) in (0, 1)


@pytest.mark.parametrize("given", REFUSED)
def test_a_never_its_check_cant_keep_is_refused_with_the_fix(given):
    item, fix = REFUSED[given]
    [problem] = never_problems([item], PACK)
    assert "R-NEVER-1" in problem.path and "can't keep this one yet" in problem.message
    assert fix in problem.fix and "`prose-only`" in problem.fix


@pytest.mark.parametrize(
    "item",
    [
        never("immutable-path", glob="docs/contracts/**"),
        never("immutable-path", glob="docs/*.pdf"),
        never("immutable-path", glob="contracts"),
        never("immutable-path", glob="LICENSE"),
        never("generated-path", glob="backend/contracts/price-list.v1.json"),
        never("ask-gate", paths=["backend/config/**"], commands=["make deploy", "npm publish"]),
        never("pii-guard", patterns=["email", "buyer names", "diagnosis", "addresses"], places=["logs", "fixtures"]),
        never("boundary", **{"from": "orders", "to": "stock"}),
        {"id": "R-NEVER-1", "text": TEXT, "capability": "prose-only", "reason": "no check fits"},
        never("rule-test", module="orders"),
        never("immutable-record", table="orders.Receipt"),
    ],
    ids=lambda n: f"{n['capability']} {json.dumps(n.get('params'))}",
)
def test_one_its_check_can_keep_is_taken(item):
    assert never_problems([item], PACK) == []


# --- in the interview ----------------------------------------------------------------------------------------------


def given(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k != "id"}


def test_b3_refuses_it_at_once_and_saves_nothing(tmp_path):
    draft = tmp_path / ".rekha/profile.draft.json"
    record_answer(draft, "B3", [given(banned("graph.example.com"))], pack=PACK)
    with pytest.raises(InterviewError) as e:
        record_answer(draft, "B3", [given(banned("graph.example.com")), given(banned("pay-client"))], pack=PACK)
    said = str(e.value)
    assert "B3 wasn't saved" in said and "R-NEVER-2" in said and "Fix: Give the name after `import`" in said
    assert [n["params"]["pattern"] for n in read_draft(draft)["nevers"]] == ["graph.example.com"]


def answers() -> dict[str, Any]:
    data = json.loads((ROOT / "tests/fixtures/answers/low.json").read_text())
    data["nevers"] = [given(banned("graph.example.com", "backend/modules/messaging/**"))]
    return data


def drafted(tmp_path, data: dict[str, Any]):
    draft = tmp_path / ".rekha/profile.draft.json"
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])  # without the pack: as a draft saved by an earlier Rekha
    record_answer(draft, "modules", data["modules"])
    return draft


def test_the_playback_says_what_the_check_looks_for(tmp_path):
    data = playback(read_draft(drafted(tmp_path, answers())), PACK)
    [rule] = [r for r in data["rules"] if r["source"] == "never"]
    want = "looks in the backend and the frontend for the web address `graph.example.com`"
    assert rule["looks_for"] == f"{want}, allowed in backend/modules/messaging/**"
    assert any(line.endswith(f"(banned-api: {rule['looks_for']})") for line in data["page"]), data["page"]


def test_a_pattern_that_can_be_two_things_is_played_back_as_both():
    assert "for the code name or web address `pay.gateway.zone`" in (looks_for(banned("pay.gateway.zone"), PACK) or "")
    assert "for the code name `paysdk`" in (looks_for(banned("`paysdk`"), PACK) or "")


def test_the_playback_says_what_the_check_cant_see(tmp_path):
    """The owner reads it: an address that isn't in the code, or a client the module hands out, isn't caught, so the
    rule isn't more than it is."""
    data = answers()
    data["nevers"] = [given(banned("graph.example.com", "backend/modules/messaging/**"))]
    page = playback(read_draft(drafted(tmp_path, data)), PACK)["page"]
    at = next(i for i, line in enumerate(page) if line.startswith("- R-NEVER-1"))
    assert page[at + 1].startswith("  What it can't see: ")
    for told in ("environment variable", "the database", "hands", "package"):
        assert told in page[at + 1], page[at + 1]


def test_a_package_and_an_address_each_say_the_other_is_missing_unless_it_is_there():
    address, package = banned("graph.example.com"), banned("messagesdk")
    assert "web address" in (cant_see(package, [package], PACK) or "")
    assert "web address" not in (cant_see(package, [package, address], PACK) or "")
    assert "package" in (cant_see(address, [address], PACK) or "")
    assert "package" not in (cant_see(address, [package, address], PACK) or "")
    other = banned("messagesdk", text="Never use it at night")
    assert "package" in (cant_see(address, [address, other], PACK) or "")  # another rule's package isn't this one's


def test_a_service_named_in_small_letters_is_saved_with_what_it_misses(tmp_path, monkeypatch, capsys):
    """`whatsapp` could be a package, so it is taken; the agent is told at once that a call to the address passes."""
    from rekha.cli import main

    monkeypatch.chdir(tmp_path)
    text = "Every WhatsApp message only through messaging"
    item = given(banned("whatsapp", "backend/modules/messaging/**", text=text))
    assert main(["interview", "answer", "B3", json.dumps([item])]) == 0
    out = capsys.readouterr().out
    assert "R-NEVER-1 looks in the backend for the code name `whatsapp`" in out
    assert "It can't see: a call to the service's web address" in out


def test_the_init_skills_example_gives_the_address_and_the_package():
    """The agent copies what the example shows, so it shows both ways to a service, and both are taken."""
    skill = (ROOT / "skills/init/SKILL.md").read_text()
    example = re.search(r"rekha interview answer B3 '(\[.*?\])'\n", skill)
    assert example is not None
    nevers = [{"id": f"R-NEVER-{n}", **item} for n, item in enumerate(json.loads(example.group(1)), 1)]
    assert never_problems(nevers, PACK) == []
    address, package = nevers[:2]
    assert address["text"] == package["text"]
    assert "the web address" in (looks_for(address, PACK) or "") and "the code name" in (looks_for(package, PACK) or "")


def test_confirm_refuses_a_draft_saved_before_the_check_was_asked(tmp_path):
    data = answers()
    data["nevers"] = [given(banned("pay-client"))]
    draft = drafted(tmp_path, data)
    with pytest.raises(ProfileError, match="can't keep this one yet"):
        confirm(draft, tmp_path / ".rekha/profile.json", PACK)
    assert draft.exists() and not (tmp_path / ".rekha/profile.json").exists()


def test_changing_a_never_asks_its_new_check_and_only_about_that_one(tmp_path):
    data = answers()
    data["nevers"] = [given(banned("graph.example.com")), given(banned("paysdk"))]
    draft, profile = drafted(tmp_path, data), tmp_path / ".rekha/profile.json"
    confirm(draft, profile, PACK)
    before = profile.read_bytes()
    with pytest.raises(ProfileError, match="can't keep this one yet"):
        change_never(profile, "2", "banned-api", params={"pattern": "pay-client", "allowed": [ALLOWED]}, pack=PACK)
    assert profile.read_bytes() == before
    saved = json.loads(before)
    saved["nevers"][0]["params"]["pattern"] = "pay-client"  # confirmed by an earlier Rekha
    profile.write_text(json.dumps(saved))
    change_never(profile, "2", "banned-api", params={"pattern": "othersdk", "allowed": [ALLOWED]}, pack=PACK)
