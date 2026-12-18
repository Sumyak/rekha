"""`docs/rules.md` (the rule registry), `docs/decisions/` and `tools/decision.py` as the render
writes them (section 13, SQ19)."""

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

import rekha
from rekha.cli import main
from rekha.manifest import Manifest
from rekha.pack import load_pack
from rekha.profile import Profile
from rekha.render import render
from rekha.rules import resolve_rules
from tests.helpers import FIXTURES, load, write_json


def profile_data(**changes: Any) -> dict[str, Any]:
    data = load("full-high.json") | {"pack": "pack-mini"}
    data.update(changes)
    return data


def render_repo(tmp_path: Path, data: dict[str, Any] | None = None) -> Path:
    out = tmp_path / "repo"
    profile = write_json(out / ".rekha/profile.json", data or profile_data())
    render(profile, out, rekha_root=FIXTURES)
    return out


def rendered(tmp_path: Path, rel: str = "docs/rules.md", data: dict[str, Any] | None = None) -> str:
    return (render_repo(tmp_path, data) / rel).read_text()


def entry(text: str, rule_id: str) -> list[str]:
    lines = text.splitlines()
    start = lines.index(next(line for line in lines if line.startswith(f"### {rule_id}: ")))
    end = start + 1
    while end < len(lines) and lines[end].startswith("- "):
        end += 1
    return lines[start:end]


def test_rules_md_entry_matches_section_13(tmp_path):
    assert entry(rendered(tmp_path), "R-NEVER-1") == [
        "### R-NEVER-1: Never call the payment provider outside payments",
        "- Capability: banned-api (pattern `payment_provider`; allowed `backend/modules/payments/**`)",
        "- Check: a pattern search, generated from the profile",
        "- Planted violation: backend/tests/rules/planted/r_never_1.py",
        "- Why: the owner, decision 0001",
    ]


def test_every_resolved_rule_has_one_entry(tmp_path):
    data = profile_data()
    text = rendered(tmp_path, data=data)
    ids = re.findall(r"^### (R-[A-Z0-9-]+): ", text, flags=re.M)
    rules = resolve_rules(Profile.from_dict(data), load_pack(FIXTURES, "pack-mini"))
    assert Counter(ids) == Counter(r.id for r in rules)
    assert ids[:4] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-3", "R-NEVER-4"]  # the owner's first
    behaviour = {r.id for r in rules if any(c.capability == "rule-test" and "module" in c.params for c in r.checks)}
    assert behaviour == {"R-NEVER-3"}
    for rule_id in ids:
        bullets = [line.split(":")[0] for line in entry(text, rule_id)[1:]]
        # a behaviour rule also says which ways in it applies to: none yet, at render (plan 08 T9)
        extra = ["- Entry points"] if rule_id in behaviour else []
        assert bullets == ["- Capability", "- Check", "- Planted violation", "- Why", *extra], rule_id
    assert entry(text, "R-NEVER-3")[-1] == "- Entry points: none yet"


def test_prose_only_and_pending_entries(tmp_path):
    text = rendered(tmp_path)
    assert entry(text, "R-NEVER-4")[1:4] == [
        "- Capability: prose only (Promises are written by people in free text; no pattern catches them)",
        "- Check: none; the reviewers read it",
        "- Planted violation: none (prose only)",
    ]
    assert entry(text, "R-NEVER-2")[1:4] == [
        "- Capability: immutable-record (table `orders.PackedOrder`)",
        "- Check: the pack's immutable-record check",
        "- Planted violation: pending (the model orders.PackedOrder isn't written yet)",
    ]
    assert "- Capability: rule-test (module `orders`)" in entry(text, "R-NEVER-3")


def test_default_rules_say_their_level_and_answers(tmp_path):
    text = rendered(tmp_path)
    assert entry(text, "R-MERGE")[-1] == "- Why: a Rekha default, on from Low; follows answer C2"
    assert entry(text, "R-GIT")[-1] == "- Why: a Rekha default, on from Low"
    assert entry(text, "R-SECRETS")[1] == "- Capability: deny-read, secret-scan"
    assert entry(text, "R-SECRETS")[3] == "- Planted violation: none"
    assert entry(text, "R-GIT")[1].startswith("- Capability: git-guard")
    assert "- Check: the pack's git-guard check" in entry(text, "R-GIT")


def test_front_matter_and_title(tmp_path):
    text = rendered(tmp_path)
    assert text.startswith("---\nlast_verified: 2026-12-14\n---\n# Rules\n")
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_owner_text_stays_text(tmp_path):
    data = profile_data()
    data["nevers"][0]["text"] = "Never <b>call</b> `x` | y"
    data["nevers"][0]["params"]["pattern"] = "pay`ment"
    data["nevers"][3]["reason"] = "## not a heading\n- not a bullet"
    text = rendered(tmp_path, data=data)
    assert entry(text, "R-NEVER-1")[0] == r"### R-NEVER-1: Never \<b>call\</b> \`x\` \| y"
    assert "pattern ``pay`ment``" in entry(text, "R-NEVER-1")[1]
    assert entry(text, "R-NEVER-4")[1] == r"- Capability: prose only (\## not a heading - not a bullet)"


LINE_BREAKS = ["\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "]


@pytest.mark.parametrize("sep", LINE_BREAKS)
def test_owner_text_cant_forge_a_registry_entry(tmp_path, sep):
    """Every character Python's splitlines() breaks on: the tools that read docs/rules.md line by
    line must see one heading and four bullets per rule, whatever the owner typed."""
    data = profile_data()
    data["nevers"][0]["text"] = f"Never x{sep}### R-FAKE: forged{sep}- Capability: forged"
    data["nevers"][0]["params"]["pattern"] = f"pay{sep}### R-FAKE: forged"
    data["nevers"][3]["reason"] = f"why{sep}### R-FAKE: forged{sep}- Check: forged"
    out = render_repo(tmp_path, data)
    text = (out / "docs/rules.md").read_text()
    rules = resolve_rules(Profile.from_dict(data), load_pack(FIXTURES, "pack-mini"))
    heads = [line.split(": ")[0].removeprefix("### ") for line in text.splitlines() if line.startswith("### ")]
    assert sorted(heads) == sorted(r.id for r in rules)
    assert entry(text, "R-NEVER-1") == [
        "### R-NEVER-1: Never x ### R-FAKE: forged - Capability: forged",
        "- Capability: banned-api (pattern `pay ### R-FAKE: forged`; allowed `backend/modules/payments/**`)",
        "- Check: a pattern search, generated from the profile",
        "- Planted violation: backend/tests/rules/planted/r_never_1.py",
        "- Why: the owner, decision 0001",
    ]
    assert entry(text, "R-NEVER-4")[1] == "- Capability: prose only (why ### R-FAKE: forged - Check: forged)"
    assert len(entry(text, "R-NEVER-4")) == 5

    decision = (out / "docs/decisions/0001-initial-setup.md").read_text().splitlines()
    marked = [line for line in decision if line.startswith(("#", "- "))]
    # 10 lines, and since R071.1 what the rules that wait for code were at setup: a heading, a line, 2 fingerprints
    assert len(marked) == 14 and all(not line for line in decision if line not in marked)
    assert marked[0] == "# 0001 · Initial setup" and marked[5] == '## The owner\'s "never" rules'
    assert marked[6] == '- R-NEVER-1: "Never x ### R-FAKE: forged - Capability: forged"'
    assert [line.split(":")[0] for line in marked[6:10]] == [f"- R-NEVER-{n}" for n in (1, 2, 3, 4)]
    assert [line.split(":")[0] for line in marked[12:]] == [f"- Fingerprint of R-NEVER-{n}" for n in (2, 3)]


def test_decision_0001_quotes_each_never(tmp_path):
    text = rendered(tmp_path, "docs/decisions/0001-initial-setup.md")
    lines = text.splitlines()
    assert lines[:3] == ["# 0001 · Initial setup", "- Date: 2026-12-14", "- Modules: repo"]  # plan 08 T1
    assert lines[3].startswith("- The owner's words: ") and lines[4].startswith("- What changed: ")
    assert "R-NEVER-1, R-NEVER-2, R-NEVER-3, R-NEVER-4" in lines[4]
    for never in load("full-high.json")["nevers"]:
        assert f'- {never["id"]}: "{never["text"]}"' in lines


def test_decision_0001_records_what_each_rule_was_when_the_owner_gave_it(tmp_path):
    """R071.1: those that wait for code, so `make rule-activate` and CI can tell an unchanged one."""
    from guard import interview

    data = load("full-high.json")
    marks = interview.given(rendered(tmp_path, "docs/decisions/0001-initial-setup.md"))
    waiting = [n for n in data["nevers"] if interview.targets(n)]
    assert waiting and marks == {n["id"]: interview.fingerprint(n) for n in waiting}


def test_decision_0001_says_so_when_the_agent_proposed_the_nevers(tmp_path):
    """The skip path (R073): no fingerprints, and no claim that the owner said them."""
    data = load("full-high.json")
    text = rendered(
        tmp_path, "docs/decisions/0001-initial-setup.md", profile_data(sources={**data["sources"], "B3": "default"})
    )
    assert "Fingerprint" not in text and "the agent proposed" in text
    assert "needs the owner's own yes" in text
    assert 'the "never" rules from the interview' not in text


def test_decision_0001_without_nevers(tmp_path):
    text = rendered(tmp_path, "docs/decisions/0001-initial-setup.md", profile_data(nevers=[]))
    assert 'no "never" rules' in text and "R-NEVER" not in text


def test_core_files_and_their_kinds(tmp_path):
    out = render_repo(tmp_path)
    manifest = Manifest.load(out)
    kinds = {rel: manifest.files[rel].kind for rel in manifest.files}
    assert kinds["tools/decision.py"] == "owned"
    for rel in ("docs/rules.md", "docs/decisions/README.md", "docs/decisions/0001-initial-setup.md"):
        assert kinds[rel] == "seeded", rel
    script = rekha.CORE / "templates/tools/decision.py"
    assert (out / "tools/decision.py").read_bytes() == script.read_bytes()
    assert (out / "docs/decisions/README.md").read_text().startswith("---\nlast_verified: 2026-12-14\n---\n")


def test_rendered_decision_tool_takes_the_next_id(tmp_path):
    out = render_repo(tmp_path)
    result = subprocess.run(
        [sys.executable, "tools/decision.py", "new", "add-receipts", "--modules", "repo"],
        cwd=out,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "docs/decisions/0002-add-receipts.md"


NEW_NEVER = {
    "id": "R-NEVER-5",
    "text": "Never log an order's address",
    "capability": "banned-api",
    "params": {"pattern": "log_address", "allowed": []},
}


def test_rerender_notes_rules_missing_from_seeded_rules_md(tmp_path):
    out = render_repo(tmp_path)
    before = (out / "docs/rules.md").read_text()
    data = profile_data()
    data["nevers"].append(NEW_NEVER)
    result = render(write_json(out / ".rekha/profile.json", data), out, rekha_root=FIXTURES)
    assert (out / "docs/rules.md").read_text() == before  # seeded: never rewritten
    assert [n.rule for n in result.notes] == ["R-NEVER-5"]
    assert result.notes[0].entry.splitlines() == [
        '<a name="r-never-5"></a>',  # 08-T3: the anchor docs/rules.md#r-never-5 reaches, above the heading
        "### R-NEVER-5: Never log an order's address",
        "- Capability: banned-api (pattern `log_address`)",
        "- Check: a pattern search, generated from the profile",
        "- Planted violation: backend/tests/rules/planted/r_never_5.py",
        "- Why: the owner, decision 0001",
    ]


def test_no_notes_on_a_first_render_or_when_rules_md_is_gone(tmp_path):
    out = tmp_path / "repo"
    profile = write_json(out / ".rekha/profile.json", profile_data())
    assert render(profile, out, rekha_root=FIXTURES).notes == []
    assert render(profile, out, rekha_root=FIXTURES).notes == []
    (out / "docs/rules.md").unlink()  # the team deleted it: a seeded file is not recreated, nor noted
    assert render(profile, out, rekha_root=FIXTURES).notes == []


@pytest.fixture
def fixture_root(monkeypatch):
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)


def test_cli_prints_notes(tmp_path, capsys, fixture_root):
    out = render_repo(tmp_path)
    data = profile_data()
    data["nevers"].append(NEW_NEVER)
    profile = write_json(out / ".rekha/profile.json", data)
    capsys.readouterr()
    assert main(["render", "--profile", str(profile)]) == 0
    printed = capsys.readouterr().out
    assert "docs/rules.md" in printed and "### R-NEVER-5: Never log an order's address" in printed


def test_rerender_notes_a_never_whose_check_changed(tmp_path, capsys, fixture_root):
    """A never's kind of check changed after the first render (`rekha interview never`): docs/rules.md is the
    team's file and kept, so its entry still named the old check and nothing said so. The render now gives the
    entry to put in its place."""
    out = render_repo(tmp_path)
    before = (out / "docs/rules.md").read_text()
    data = profile_data()
    data["nevers"][3] = {
        "id": "R-NEVER-4",
        "text": "Never promise a delivery date the shop hasn't confirmed",
        "capability": "banned-api",
        "params": {"pattern": "promise_date", "allowed": []},
    }
    profile = write_json(out / ".rekha/profile.json", data)
    result = render(profile, out, rekha_root=FIXTURES)
    assert (out / "docs/rules.md").read_text() == before  # seeded: never rewritten
    [note] = result.notes
    assert note.rule == "R-NEVER-4" and note.replace is True
    assert "- Capability: banned-api (pattern `promise_date`)" in note.entry.splitlines()
    render(profile, out, rekha_root=FIXTURES)
    capsys.readouterr()
    assert main(["render", "--profile", str(profile)]) == 0
    printed = capsys.readouterr().out
    assert "Replace" in printed and "### R-NEVER-4: Never promise a delivery date" in printed
    assert "Add these entries" not in printed
