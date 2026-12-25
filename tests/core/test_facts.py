"""docs/facts.md, the owned root CLAUDE.md and the product documents (plan 08 T2, R033).

Every setup fact has one home: `docs/facts.md`, rebuilt from the profile by every render. Root `CLAUDE.md` imports
it beside AGENTS.md, which holds none of its facts."""

from __future__ import annotations

import itertools
import json
import re

import pytest
from jinja2 import FileSystemLoader, nodes

import rekha
from rekha.profile import NAME_MAX
from rekha.render import render
from rekha.templating import make_env, md_escape, one_line
from tests.helpers import load
from tests.render.planned import context_of, planned, profile_data, text

FACTS = "docs/facts.md"
HEADINGS = [
    "Decides",
    "Ask first, and wait for a yes",
    "The owner does these, never an agent",
    "At stake",
    "Never",
]
PROFILES = ["min-low", "mid-medium", "full-high", "worst-case"]
FIRST_LINE = "Written from `.rekha/profile.json`: change the answer there and render again, never this file."


def facts(name: str = "full-high", **answers) -> str:
    return text(planned(profile_data(name, **answers)), FACTS)


def sections(md: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    current = None
    for line in md.splitlines():
        if line.startswith("## "):
            current = line[3:]
            out[current] = []
        elif current is not None and line.strip():
            out[current].append(line)
    return out


def shown(rule_text: str) -> str:
    return md_escape(one_line(rule_text))


def bullet_id(line: str) -> str:
    found = re.match(r"- `([^`]+)`", line)
    assert found, line
    return found.group(1)


@pytest.fixture(scope="module")
def files():
    return {name: planned(profile_data(name)) for name in PROFILES}


# --- the file's shape ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", PROFILES)
def test_facts_md_has_its_headings_in_order_and_fits_40_lines_and_4000_characters(files, profile):
    md = text(files[profile], FACTS)
    assert md.splitlines()[:3] == ["# Setup facts", "", FIRST_LINE]
    assert re.findall(r"^## (.+)$", md, re.M) == HEADINGS
    assert len(md.splitlines()) <= 40, len(md.splitlines())
    assert len(md) <= 4000, len(md)
    assert all(sections(md)[h] for h in HEADINGS), "every heading holds its fact"
    assert files[profile][FACTS].kind == "owned"


def test_the_never_block_is_the_top_five_word_for_word_and_ends_the_file(files):
    md = text(files["full-high"], FACTS)
    never = sections(md)["Never"]
    bullets = [line for line in never if line.startswith("- ")]
    nevers = load("full-high.json")["nevers"]
    assert bullets[:4] == [f"- `{n['id']}`: {shown(n['text'])}" for n in nevers]
    assert bullets[4].startswith("- `R-") and "NEVER" not in bullets[4]  # the first of Rekha's defaults
    assert len(bullets) == 5
    assert never[-1] == "All of them, with their checks: `docs/rules.md`."
    assert md.rstrip("\n").splitlines()[-1] == never[-1], "the Never block is the file's last section (make rules, T3)"


def test_the_never_block_follows_top_nevers(files):
    from rekha.shared import rules_tool

    for name in PROFILES:
        rows = json.loads(text(files[name], "tools/checks/rules.json"))
        top = rules_tool().top_nevers(rows)
        bullets = [line for line in sections(text(files[name], FACTS))["Never"] if line.startswith("- ")]
        assert [bullet_id(b) for b in bullets] == [r["id"] for r in top], name


def test_a_rule_over_300_characters_is_a_required_reference_never_a_shortened_text(files):
    # OQ6: past 300 characters (as the file shows it, escapes counted) the line names the rule and where to read
    # it whole; no part of its text is printed, so nothing reads as the whole rule when it isn't.
    nevers = {n["id"]: n["text"] for n in load("worst-case.json")["nevers"]}
    bullets = [line for line in sections(text(files["worst-case"], FACTS))["Never"] if line.startswith("- ")]
    by_id = {bullet_id(b): b for b in bullets}
    for rule_id in ("R-NEVER-1", "R-NEVER-2", "R-NEVER-4"):  # 302, 293 (302 once escaped) and 4,500 characters
        assert len(shown(nevers[rule_id])) > 300
        anchor = rule_id.lower()
        assert by_id[rule_id] == (f"- `{rule_id}`: a long rule. Read it whole: `docs/rules.md#{anchor}` (required)"), (
            by_id[rule_id]
        )
        assert nevers[rule_id][:40] not in text(files["worst-case"], FACTS)
    for rule_id in ("R-NEVER-3", "R-NEVER-5"):
        assert len(shown(nevers[rule_id])) <= 300
        assert by_id[rule_id] == f"- `{rule_id}`: {shown(nevers[rule_id])}"


# --- the caps hold for any profile --------------------------------------------------------------------------------

FACTS_TEMPLATE = "templates/docs/facts.md.j2"


def facts_answers() -> dict[str, list[str]]:
    """Every answer the facts template reads, with the values the profile's schema allows for it. An answer with
    no fixed list of values (free text, a number) fails here until this test says how long it can get."""
    ast = make_env().parse((rekha.CORE / FACTS_TEMPLATE).read_text(encoding="utf-8"))
    read = {n.attr for n in ast.find_all(nodes.Getattr) if isinstance(n.node, nodes.Name) and n.node.name == "answers"}
    schema = json.loads((rekha.CORE / "profile.schema.json").read_text(encoding="utf-8"))
    allowed = schema["$defs"]["answers"]["properties"]
    assert all("enum" in allowed[q] for q in read), "say how long this answer's text can get: " + ", ".join(
        sorted(q for q in read if "enum" not in allowed[q])
    )
    return {q: list(allowed[q]["enum"]) for q in sorted(read)}


def test_the_caps_hold_for_the_longest_file_a_valid_profile_can_ask_for():
    # Every part at its longest at once (R033, PQ8: 40 lines and 4,000 characters "for any profile"): the longest
    # name the profile takes with every character escaped, five nevers of exactly 300 characters (one more and the
    # line is a pointer), the longest list of critical modules that is still printed, and
    # every value of every answer the template reads.
    env = make_env(FileSystemLoader(str(rekha.CORE)))
    template = env.get_template(FACTS_TEMPLATE)
    data = profile_data("worst-case")
    data["answers"]["A0"] = "`" * NAME_MAX
    for never in data["nevers"]:
        never["text"] = "Never " + "x" * 294
    assert text(planned(data), FACTS) == template.render(context_of(data))  # the same file, rendered alone

    by_line: dict[int, dict] = {}
    for count in range(1, 16):  # past some count the list is a pointer; keep the longest line of either kind
        names = [f"shop_stock_{i:02d}" for i in range(count)]
        data["modules"]["layers"] = [["reports"], ["orders", "payments", *names]]
        data["answers"]["H1"] = names
        ctx = context_of(data)
        stake = sections(template.render(ctx))["At stake"]
        by_line[len(stake[0])] = ctx
    ctx = by_line[max(by_line)]
    assert "shop_stock_00" in " ".join(sections(template.render(ctx))["At stake"]), "the longest line is a list"

    asked = facts_answers()
    assert {"C1", "C2", "C4", "D1", "S1"} <= set(asked)
    longest, most_lines = "", 0
    for values in itertools.product(*asked.values()):
        md = template.render(ctx | {"answers": ctx["answers"] | dict(zip(asked, values, strict=True))})
        longest = max(longest, md, key=len)
        most_lines = max(most_lines, len(md.splitlines()))
    never = [line for line in sections(longest)["Never"] if line.startswith("- ")]
    assert len(never) == 5 and not [line for line in never if "a long rule" in line], "five nevers, each in full"
    assert most_lines <= 40, most_lines
    assert len(longest) <= 4000, f"{len(longest)} characters:\n{longest}"


# --- each fact ----------------------------------------------------------------------------------------------------


def test_decides_says_who_decides_and_where_work_comes_from():
    decides = " ".join(sections(facts())["Decides"])
    assert "The owner decides what the product does" in decides and "in the session" in decides
    assert "GitHub issues" in decides and "plain words" in decides


@pytest.mark.parametrize(
    "c2, says, owners", [("person", "an agent never does", True), ("agent", "An agent merges", False)]
)
def test_who_merges_is_said_once_and_the_same_in_both_places(c2, says, owners):
    said = sections(facts(C2=c2))
    assert says in " ".join(said["Decides"])
    assert ("- merging" in said["The owner does these, never an agent"]) is owners


@pytest.mark.parametrize(
    "s1,words",
    [("prototype", "on when it ships"), ("pilot", "on when it ships"), ("production", "behind a switch")],
)
def test_stage_says_what_switched_on_means(s1, words):
    assert words in " ".join(sections(facts(S1=s1))["Decides"])


def test_at_stake_says_what_it_is_and_what_that_adds():
    [line] = sections(facts())["At stake"]
    assert "real people's data" in line and "`orders`" in line and "each way in" in line
    [line] = sections(facts("min-low"))["At stake"]
    assert "nothing yet" in line and "make health" in line


def test_a_long_list_of_critical_modules_is_a_pointer():
    data = profile_data("full-high")
    data["modules"]["layers"] = [["reports"], [f"a_module_with_a_long_name_{i}" for i in range(4)]]
    data["answers"]["H1"] = data["modules"]["layers"][1]
    [line] = sections(text(planned(data), FACTS))["At stake"]
    assert "architecture/layers.toml" in line and "a_module_with_a_long_name_0" not in line


@pytest.mark.parametrize("c3", ["ask", "decide"])
def test_who_decides_says_where_to_ask_not_that_you_ask(c3):
    """Review of try 2: under decide, Decides opened with "ask them in the session" before "a gap is never a
    question", an order to ask that reads as leave to ask product questions. The C1 part names only where a
    question goes; whether a spec gap is one is the C3 part's alone. (v0 builds only C1 = session.)"""
    decides = " ".join(sections(facts(C3=c3))["Decides"])
    who = decides.split("Spec gaps")[0]
    assert not re.search(r"; ask\b", who), who
    assert "reach them in the session" in who, who


# --- CLAUDE.md and the always-loaded text -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    out = tmp_path_factory.mktemp("facts") / "repo"
    profile = out / ".rekha/profile.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(profile_data("full-high")))
    render(profile, out)
    return out


def test_root_claude_md_is_owned_and_imports_both(written):
    manifest = json.loads((written / ".rekha/manifest.json").read_text())
    assert (written / "CLAUDE.md").read_text() == "@AGENTS.md\n@docs/facts.md\n"
    assert manifest["files"]["CLAUDE.md"]["kind"] == "owned"
    assert manifest["files"][FACTS]["kind"] == "owned"


def test_every_other_claude_md_is_exactly_the_agents_import(written):
    others = [p for p in written.rglob("CLAUDE.md") if p != written / "CLAUDE.md" and ".claude" not in p.parts]
    assert len(others) >= 3  # core, accounts and each module of the layer map
    for path in others:
        assert path.read_text() == "@AGENTS.md\n", path


@pytest.mark.parametrize("profile", PROFILES)
def test_always_loaded_files_fit_140_lines(files, profile):
    agents = len(text(files[profile], "AGENTS.md").splitlines())
    assert agents < 100
    assert agents + len(text(files[profile], FACTS).splitlines()) <= 140


# --- what flipping an answer changes ------------------------------------------------------------------------------


def test_flipping_c2_changes_facts_and_owned_files_only(tmp_path):
    # In a fresh render the seeded product documents that follow C2 differ too (R-MERGE in docs/rules.md, the
    # Renovate grants), and no instruction file does. Re-rendering a repo after the flip writes owned files only:
    # the facts file among them, every seeded file kept as the team has it.
    before, after = planned(profile_data("full-high")), planned(profile_data("full-high", C2="agent"))
    assert set(before) == set(after)
    changed = sorted(d for d in before if before[d].data != after[d].data)
    assert FACTS in changed
    seeded = [d for d in changed if before[d].kind == "seeded"]
    assert seeded and all(before[d].role == "product" for d in seeded), seeded

    out = tmp_path / "repo"
    profile = out / ".rekha/profile.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(profile_data("full-high")))
    render(profile, out)
    was = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    profile.write_text(json.dumps(profile_data("full-high", C2="agent")))
    result = render(profile, out)
    now = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    rewritten = sorted(d for d in now if d in after and was.get(d) != now[d])
    assert FACTS in rewritten and not result.removed
    assert all(after[d].kind == "owned" for d in rewritten), rewritten


# --- product documents agree with the profile ---------------------------------------------------------------------


@pytest.mark.parametrize("profile", PROFILES)
def test_product_documents_agree_with_the_profile_on_a_fresh_render(files, profile):
    data = load(f"{profile}.json")
    rows = json.loads(text(files[profile], "tools/checks/rules.json"))
    rules_md = text(files[profile], "docs/rules.md")
    entries = dict(re.findall(r"^### (\S+): (.*)$", rules_md, re.M))
    assert list(entries) == [r["id"] for r in rows if r["source"] == "never"] + [
        r["id"] for r in rows if r["source"] == "default"
    ]
    for row in rows:
        want = shown(row["text"]) if row["source"] == "never" else row["text"]
        assert entries[row["id"]] == want, row["id"]
    product = text(files[profile], "docs/product.md")
    assert md_escape(data["answers"]["A1"]) in product
    assert data["answers"]["A1"] in product  # the fixtures' words hold nothing to escape: word for word
    first = text(files[profile], "docs/decisions/0001-initial-setup.md")
    for never in data["nevers"]:
        assert f'- {never["id"]}: "{shown(never["text"])}"' in first, never["id"]


@pytest.mark.parametrize(
    "answers,said",
    [
        ({"C3": "ask"}, "Spec gaps that add or change behaviour: ask, with your pick."),
        ({"C3": "decide"}, "Spec gaps that add or change behaviour: decide, and say so on the spec page"),
        ({"C2": "agent"}, "decide, and say so on the spec page"),  # no C3 answer: an agent that merges decides
        ({"C2": "person"}, "ask, with your pick"),
    ],
)
def test_decides_carries_the_ask_or_decide_answer(answers, said):
    """R068, R070 1a: C3 is written here and nowhere else; the old "ask ... before you build" is gone."""
    data = profile_data("full-high", **answers)
    if "C3" not in answers:
        data["answers"].pop("C3", None)
    decides = " ".join(sections(text(planned(data), FACTS))["Decides"])
    assert said in decides and "before you build" not in decides


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_the_playback_shows_the_owner_the_same_ask_first_list(profile):
    """The interview's playback ("Always asked first") and this file's list are one (core/stakes.toml, by
    rekha.derive), so the owner is told at the interview what agents are told here."""
    from rekha.derive import derive
    from rekha.profile import Profile

    data = profile_data(profile)
    listed = derive(Profile.from_dict(data)).ask_first
    assert sections(text(planned(data), FACTS))["Ask first, and wait for a yes"] == [f"- {item}" for item in listed]
