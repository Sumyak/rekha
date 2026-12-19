"""docs/facts.md, the owned root CLAUDE.md and the product documents (plan 08 T2, R033).

Every setup fact has one home: `docs/facts.md`, rebuilt from the profile by every render. Root `CLAUDE.md` imports
it beside AGENTS.md; the skills, the review agents and AGENTS.md point to it and hold none of its facts."""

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
    "Product",
    "Decides",
    "Merge",
    "Stage",
    "Level",
    "Ask first",
    "Reviewers",
    "Limits",
    "Production data",
    "Never",
]
PROFILES = ["min-low", "mid-medium", "full-high", "worst-case"]
FIRST_LINE = "Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render."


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
def test_facts_md_has_the_ten_headings_in_order_and_fits_40_lines_and_4000_characters(files, profile):
    md = text(files[profile], FACTS)
    assert md.splitlines()[0] == FIRST_LINE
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
    # line is a pointer), every reviewer, AI on, the longest list of critical modules that is still printed, and
    # every value of every answer the template reads.
    env = make_env(FileSystemLoader(str(rekha.CORE)))
    template = env.get_template(FACTS_TEMPLATE)
    data = profile_data("worst-case")
    data["answers"]["A0"] = "`" * NAME_MAX
    for never in data["nevers"]:
        never["text"] = "Never " + "x" * 294
    # the schema's largest limits (08-T3 gave them a maximum: was 999, which no valid profile can hold now)
    limits = json.loads((rekha.CORE / "profile.schema.json").read_text(encoding="utf-8"))["properties"]["limits"]
    data["limits"] = {k: v["maximum"] for k, v in limits["properties"].items()}
    assert text(planned(data), FACTS) == template.render(context_of(data))  # the same file, rendered alone

    by_level_line: dict[int, dict] = {}
    for count in range(1, 16):  # past some count the list is a pointer; keep the longest line of either kind
        names = [f"shop_stock_{i:02d}" for i in range(count)]
        data["modules"]["layers"] = [["reports"], ["orders", "payments", *names]]
        data["answers"]["H1"] = names
        ctx = context_of(data)
        level = sections(template.render(ctx))["Level"]
        by_level_line[len(level[0])] = ctx
    ctx = by_level_line[max(by_level_line)]
    assert "shop_stock_00" in " ".join(sections(template.render(ctx))["Level"]), "the longest Level line is a list"

    asked = facts_answers()
    assert {"C1", "C2", "C4", "D1", "S1", "F2"} <= set(asked)
    longest, most_lines = "", 0
    for values in itertools.product(*asked.values()):
        md = template.render(ctx | {"answers": ctx["answers"] | dict(zip(asked, values, strict=True))})
        longest = max(longest, md, key=len)
        most_lines = max(most_lines, len(md.splitlines()))
    never = [line for line in sections(longest)["Never"] if line.startswith("- ")]
    assert len(never) == 5 and not [line for line in never if "a long rule" in line], "five nevers, each in full"
    assert len(sections(longest)["Reviewers"]) == 4
    assert most_lines <= 40, most_lines
    assert len(longest) <= 4000, f"{len(longest)} characters:\n{longest}"


def test_the_limits_have_a_maximum_so_the_caps_hold():
    from rekha.profile import ProfileError

    limits = json.loads((rekha.CORE / "profile.schema.json").read_text(encoding="utf-8"))["properties"]["limits"]
    assert all("maximum" in spec for spec in limits["properties"].values())
    data = profile_data("full-high")
    data["limits"] = {"question_budget": 100}
    with pytest.raises(ProfileError, match="too large"):
        context_of(data)
    data["limits"] = {"question_budget": 99, "ci_rounds": 99}
    assert "at most 99 questions per task" in text(planned(data), FACTS)


# --- each fact ----------------------------------------------------------------------------------------------------


def test_product_names_the_product_and_points_to_its_page():
    product = sections(facts())["Product"]
    assert product == ["Corner Shop Orders. What it is, and for whom: `docs/product.md`."]


def test_decides_says_who_decides_where_work_comes_from_and_what_wins():
    decides = " ".join(sections(facts())["Decides"])
    assert "The owner decides what the product does" in decides and "in the session" in decides
    assert "GitHub issues" in decides and "plain words" in decides
    # OQ8, word for word in its parts: no universal "code wins".
    assert "a rule in `docs/rules.md` or a fact here beats a skill or an `AGENTS.md` line" in decides
    assert "a current decision beats an older spec line" in decides
    assert "anything else, ask the owner" in decides


@pytest.mark.parametrize(
    "c2,has,lacks",
    [
        ("person", ["A person merges every PR. Agents never merge"], ["merge.py"]),
        (
            "agent",
            ["`python3 tools/guard/wrappers/merge.py <pr> --decision <id>`", "names `merge.py`"],
            ["person merges"],
        ),
        (
            "agent-low-risk",
            ["`python3 tools/guard/wrappers/merge.py <pr> --decision <id>`", "a person merges the rest"],
            [],
        ),
    ],
)
def test_merge_gives_the_wrapper_command_only_when_an_agent_may(c2, has, lacks):
    merge = " ".join(sections(facts(C2=c2))["Merge"])
    for words in has:
        assert words in merge, (c2, words)
    for words in lacks:
        assert words not in merge, (c2, words)
    assert "never the raw merge command" in merge.lower() or c2 == "person"


@pytest.mark.parametrize(
    "s1,words",
    [("prototype", "on when it ships"), ("pilot", "on when it ships"), ("production", "flag rollout")],
)
def test_stage_says_what_switched_on_means(s1, words):
    stage = " ".join(sections(facts(S1=s1))["Stage"])
    assert stage.startswith(s1.capitalize()) and words in stage, stage
    assert "recorded eval" in stage  # full-high calls AI models (B4)
    assert "recorded eval" not in " ".join(sections(facts("min-low"))["Stage"])


def test_level_names_the_strictness_and_the_critical_modules():
    assert sections(facts())["Level"] == ["High. Critical modules (extra review): `orders`, `payments`."]
    assert sections(facts("min-low"))["Level"] == ["Low. No critical modules."]


def test_a_long_list_of_critical_modules_is_a_pointer():
    data = profile_data("full-high")
    many = [f"shop_module_with_a_long_name_{i}" for i in range(12)]
    data["modules"]["layers"] = [["reports"], ["orders", "payments", *many]]
    data["answers"]["H1"] = ["orders", "payments", *many]
    level = sections(text(planned(data), FACTS))["Level"]
    assert level == ["High. Critical modules (extra review): the `critical` list in `architecture/layers.toml`."]


def test_ask_first_lists_the_levels_items():
    low, high = " ".join(sections(facts("min-low"))["Ask first"]), " ".join(sections(facts())["Ask first"])
    assert "Deleting anything" in low and "payments" not in low
    for item in ("Deleting anything", "a new migration", "new dependencies", "payments"):
        assert item in high, item


@pytest.mark.parametrize("profile", PROFILES)
def test_reviewers_lists_who_runs_when_at_this_level(files, profile):
    derived = context_of(profile_data(profile))["derived"]
    rows = sections(text(files[profile], FACTS))["Reviewers"]
    assert rows == [f"- `{name}`: {derived['reviewer_runs'][name]}." for name in derived["reviewers"]]
    # Section 09 writes High's security cell as "The same, plus ..." beside Medium's; a repo shows one level, so each
    # row says it in full (moved here from the task skill's table, test_reviewer_table_rows_are_the_levels_own_words).
    assert not [r for r in rows if r.split(": ", 1)[1].lower().startswith(("the same", "same"))], rows
    assert all(f".claude/agents/{name}.md" in files[profile] for name in derived["reviewers"])


def test_limits_give_the_budget_the_rounds_the_size_and_the_screenshot_order():
    limits = " ".join(sections(facts(C3="ask"))["Limits"])
    assert "at most 3 questions" in limits and "2 rounds" in limits and "about 400 changed lines" in limits
    phone_first = "Screenshots: 390 px (phone), then 1280 px (desktop), always both."
    desktop_first = "Screenshots: 1280 px (desktop), then 390 px (phone), always both."
    for f2, order in (("both", phone_first), ("phone", phone_first), ("desktop", desktop_first)):
        assert order in " ".join(sections(facts(F2=f2))["Limits"]), f2
    data = profile_data("full-high", C3="ask")
    data["limits"] = {"question_budget": 5, "owner_wait_days": 7, "ci_rounds": 4}
    limits = " ".join(sections(text(planned(data), FACTS))["Limits"])
    assert "at most 5 questions" in limits and "4 rounds" in limits


@pytest.mark.parametrize("c3", ["ask", "decide"])
def test_under_decide_no_question_budget_is_offered(c3):
    """Try 2: Claude read "at most 3 questions" as leave to ask under decide. Under decide a spec gap is never a
    question, so Limits names no budget; approvals are never counted either way (R070 1c)."""
    got = sections(facts(C3=c3))
    limits, decides = " ".join(got["Limits"]), " ".join(got["Decides"])
    assert "Approvals are never counted" in limits or "approvals are asked whatever the count" in limits
    if c3 == "decide":
        assert "at most" not in limits and "No questions on spec gaps" in limits
        assert "never a question" in decides
    else:
        assert "at most 3 questions" in limits


@pytest.mark.parametrize("c3", ["ask", "decide"])
def test_who_decides_says_where_to_ask_not_that_you_ask(c3):
    """Review of try 2: under decide, Decides opened with "ask them in the session" before "a gap is never a
    question", an order to ask that reads as leave to ask product questions. The C1 part names only where a
    question goes; whether a spec gap is one is the C3 part's alone. (v0 builds only C1 = session.)"""
    decides = " ".join(sections(facts(C3=c3))["Decides"])
    who = decides.split("Spec gaps")[0]
    assert not re.search(r"; ask\b", who), who
    assert "reach them in the session" in who, who


def test_production_data_says_no_agent_reads_it():
    assert sections(facts())["Production data"] == [
        "Not available yet: no agent reads it. Ask the owner instead."  # R082: shorter, for the cap
    ]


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


# --- pointers into the file ---------------------------------------------------------------------------------------

POINTER = re.compile(r"docs/facts\.md`? › ([^\n]{0,24})")
ANCHOR = re.compile(r"docs/facts\.md#([a-z0-9-]*)")


@pytest.mark.parametrize("profile", PROFILES)
def test_every_pointer_into_the_facts_file_names_one_of_its_headings(files, profile):
    # The skills, the review agents and AGENTS.md say "`docs/facts.md` › Limits" where they used to say the fact.
    # A heading renamed here, or a pointer mistyped there, would send an agent to a part that isn't in the file.
    wrong, count = [], 0
    for dest, planned_file in files[profile].items():
        if planned_file.kind == "vendored" or dest == FACTS:
            continue
        body = planned_file.data.decode("utf-8", errors="replace")
        for found in POINTER.finditer(body):
            count += 1
            rest = found.group(1)
            heading = next((h for h in HEADINGS if rest.startswith(h)), None)
            if heading is None or rest[len(heading) : len(heading) + 1].isalnum():
                wrong.append(f"{dest}: `docs/facts.md` › {rest}")
        for found in ANCHOR.finditer(body):
            count += 1
            if found.group(1) not in {h.lower().replace(" ", "-") for h in HEADINGS}:
                wrong.append(f"{dest}: docs/facts.md#{found.group(1)}")
    assert not wrong, wrong
    assert count >= 15, "the task skill alone points to the facts file more often than this"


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


# --- PQ7: the design reviewer and the QA agent are v0.1 -----------------------------------------------------------


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_no_design_reviewer_and_no_qa_agent_are_rendered_in_v0(files, profile):
    got = files[profile]
    assert ".claude/agents/design-reviewer.md" not in got
    assert not any("qa" in d.split("/")[-1].lower() for d in got if d.startswith(".claude/"))
    assert "design-reviewer" not in text(got, FACTS) and "QA agent" not in text(got, FACTS)
    assert "design-reviewer" not in text(got, ".claude/skills/task/SKILL.md")
    assert "qa_agent" not in text(got, ".rekha/roles.toml")
    assert "docs/design.md" in got and ".claude/skills/design/SKILL.md" in got  # the design skill stays


@pytest.mark.parametrize(
    "answers,said",
    [
        ({"C3": "ask"}, "Spec gaps that add or change behaviour: ask, with your pick."),
        ({"C3": "decide"}, "Spec gaps that add or change behaviour: decide, labelled as an agent default"),
        ({"C2": "agent"}, "decide, labelled as an agent default"),  # no C3 answer: an agent that merges decides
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


def test_ask_first_draws_the_line_between_sent_text_and_the_words_on_a_screen():
    """R082: an agent asked for a typed yes to rename one menu label. Below High no text was ever on the list."""
    [high] = sections(facts())["Ask first"]
    [item] = [part for part in high.split("; ") if "users receive" in part]
    sent, screen = item.split(", but not a screen's other text ")  # "other": a price on a button is price text
    for text_ in ("anything users receive", "wording", "legal", "consent", "price"):
        assert text_ in sent, text_
    for text_ in ("labels", "headings", "buttons", "errors", "status"):  # examples: no room for all of them
        assert text_ in screen and text_ not in sent, text_
    for profile in ("min-low", "mid-medium"):
        assert "users receive" not in " ".join(sections(facts(profile))["Ask first"])


def test_ask_first_names_a_new_migration_where_the_guard_asks_for_one():
    low = " ".join(sections(facts("min-low"))["Ask first"])
    medium = " ".join(sections(facts("mid-medium"))["Ask first"])
    high = " ".join(sections(facts())["Ask first"])
    assert "a new migration" not in low
    more = "a new migration that does more than add tables or columns"  # R071.2
    assert more in medium and more in high


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
@pytest.mark.parametrize("gaps", ["ask", "decide"])
def test_ask_first_names_an_outside_service_the_owner_hasnt_named(profile, gaps):
    """The T12 review's pick: the add-adapter skill asks before it, so the list says so, at every level and
    whatever agents do with gaps."""
    asks = " ".join(sections(facts(profile, C3=gaps))["Ask first"])
    assert "an outside service the owner hasn't named" in asks


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_the_playback_shows_the_owner_the_same_ask_first_list(profile):
    """Review: the interview's playback ("Always asked first") and this file's Ask first are one list
    (core/levels.toml, by rekha.derive), so the owner is told at the interview what agents are told here."""
    from rekha.derive import derive
    from rekha.profile import Profile

    data = profile_data(profile)
    listed = derive(Profile.from_dict(data)).ask_first
    [line] = sections(text(planned(data), FACTS))["Ask first"]
    assert line == "Never without the owner's yes, recorded as a decision: " + "; ".join(listed) + "."
