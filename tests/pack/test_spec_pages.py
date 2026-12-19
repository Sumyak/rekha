"""R067: each module's spec page (`docs/spec/<module>.md`) is filled at render from the interview, not
left blank: the product line, the users who touch it, its part in the first flow, the nevers that touch
it and whether it is critical. R068 and R070: a labelled `Purpose:` line, the first flow's start kept apart
from participation, and a section for current behaviour an agent chose, with its origin."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.helpers import fixture
from tests.pack.conftest import render_variant

SHAPES = Path(__file__).parents[2] / "packs/django-react/templates/tools/scaffold/shapes/module"
SCAFFOLD = SHAPES / "spec.md.tmpl"
AGENT_DEFAULTS = "Current behaviour set by agents"


def page(repo: Path, module: str) -> str:
    return (repo / f"docs/spec/{module}.md").read_text()


def section(text: str, heading: str) -> str:
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def headings(text: str) -> list[str]:
    return re.findall(r"^## (.+)$", text, re.M)


def test_the_first_modules_page_says_what_the_interview_said(rendered):
    text = page(rendered("full-high"), "orders")
    what = section(text, "What it does")
    assert "Corner Shop Orders: An ordering tool for small shops" in what
    assert "Who uses it: staff, customer" in what  # the roles the first flow names (A3)
    assert "Customer places an order → staff see it → staff mark it packed" in what
    assert "- Starts the first flow:" in what and "`place_order`" in what
    assert "Critical: yes" in what


def test_a_page_lists_only_the_nevers_that_touch_its_module(rendered):
    repo = rendered("full-high")
    orders, payments, reports = (section(page(repo, m), "Rules") for m in ("orders", "payments", "reports"))
    assert "Never change an order after it is packed" in orders and "(R-NEVER-2)" in orders
    assert "Never send an order reminder after 9 pm" in orders
    assert "Never call the payment provider" not in orders
    assert "Never call the payment provider outside payments (R-NEVER-1)" in payments
    assert "Never change an order" not in payments
    assert "Never" not in reports and "None of the owner's nevers names this module yet" in reports


def test_a_critical_module_the_flow_doesnt_name_has_an_unknown_part_in_it(rendered):
    """R070 3b: no module is declared outside the first flow, and being critical alone isn't taking part."""
    repo = rendered("full-high")
    payments = section(page(repo, "payments"), "What it does")  # critical, and the flow doesn't name it
    assert "Critical: yes" in payments
    assert "part in it is unknown" in payments and "Takes part" not in payments and "Possibly" not in payments
    reports = section(page(repo, "reports"), "What it does")
    assert "Critical: no" in reports and "Who uses it: not said yet" in reports
    assert "part in it is unknown" in reports


def test_no_page_says_a_module_is_outside_the_first_flow(rendered):
    for name in ("full-high", "min-low"):
        for spec in (rendered(name) / "docs/spec").glob("*.md"):
            text = spec.read_text().lower()
            assert "not part of the first flow" not in text and "outside the first flow" not in text, spec


def test_the_first_screens_roles_are_the_users_of_the_first_module(tmp_path):
    def edit(data):
        data["answers"]["A2"] = ["owner", "reception", "porter_on_duty"]
        data["answers"]["A3"] = "Reception checks a guest in → the porter on duty takes the bags up"
        data["nevers"] = []

    repo = render_variant(tmp_path, "one-role", edit)
    first = json.loads(fixture("min-low.json").read_text())["modules"]["first"]
    what = section(page(repo, first), "What it does")
    assert "Who uses it: reception, porter_on_duty" in what


def test_an_interview_without_the_first_flow_says_it_is_not_said(tmp_path):
    def edit(data):
        data["answers"].pop("A3", None)

    repo = render_variant(tmp_path, "no-flow", edit)
    first = json.loads(fixture("min-low.json").read_text())["modules"]["first"]
    what = section(page(repo, first), "What it does")
    assert "Starts the first flow, which the interview hasn't described yet" in what


def test_rendered_and_scaffolded_pages_have_the_same_sections(rendered):
    """`make new-module` writes the blank page; the render writes it filled in. Same sections, same order."""
    want = headings(SCAFFOLD.read_text())
    assert want == ["What it does", "Rules", AGENT_DEFAULTS, "Additions"]
    for m in ("orders", "payments", "reports"):
        assert headings(page(rendered("full-high"), m)) == want, m


def test_the_page_says_how_an_agent_default_is_recorded(rendered):
    """R070 2a and 2b: current behaviour with its origin, which grants nothing and gives way to the owner."""
    for text in (page(rendered("full-high"), "orders"), SCAFFOLD.read_text()):
        picks = section(text, AGENT_DEFAULTS)
        assert '"Current behaviour (agent default, YYYY-MM-DD, PR #n): ' in picks
        assert "grants nothing" in picks and "owner decision" in picks
        assert "None yet." in picks


def purpose_line(text: str) -> tuple[int, str]:
    """The `Purpose:` line, and its place: the line number counted from the H1 title."""
    lines = text.splitlines()
    title = next(i for i, line in enumerate(lines) if line.startswith("# "))
    found = [(i - title, line) for i, line in enumerate(lines) if line.startswith("Purpose:")]
    assert len(found) == 1, found
    return found[0]


def test_the_purpose_line_is_on_the_spec_page_in_the_same_place(rendered):
    """R070 3a: one `Purpose:` line, two lines under the title, in the rendered page and the new-module scaffold;
    unanswered it says unknown. It lives only there: the module's AGENTS.md points to it and holds no value."""
    repo = rendered("full-high")
    for m in ("orders", "payments", "reports"):
        assert purpose_line(page(repo, m)) == (2, "Purpose: unknown"), m
        agents = (repo / f"backend/modules/{m}/AGENTS.md").read_text()
        assert "Purpose:" not in agents.replace("`Purpose:`", "") and f"`docs/spec/{m}.md`" in agents, m
        assert "purpose" in agents.lower()
    assert purpose_line(SCAFFOLD.read_text()) == (2, "Purpose: unknown")
    shape = (SHAPES / "AGENTS.md.tmpl").read_text()
    assert "Purpose:" not in shape.replace("`Purpose:`", "")


def flow_parts(tmp_path, name, flow, **modules):
    def edit(data):
        data["answers"]["A3"] = flow
        data["modules"].update(modules)

    repo = render_variant(tmp_path, name, edit, "full-high")
    return {m: section(page(repo, m), "What it does") for m in ("orders", "payments", "reports")}


def test_a_word_match_is_only_a_hint(tmp_path):
    """R070 3b: the flow's words mentioning a module make it "possibly involved", never confirmed."""
    parts = flow_parts(tmp_path, "hint", "Customer places an order → payment is taken → staff mark it packed")
    assert "Possibly involved in the first flow (unconfirmed" in parts["payments"]
    assert "Takes part" not in parts["payments"] and "Starts the first flow" not in parts["payments"]
    assert "part in it is unknown" in parts["reports"]


def test_charge_the_card_is_at_most_a_hint(tmp_path):
    parts = flow_parts(tmp_path, "charge", "Customer places an order → we charge the card → staff pack it")
    assert "Takes part" not in parts["payments"]


def test_without_charging_payments_neither_confirms_nor_excludes(tmp_path):
    parts = flow_parts(tmp_path, "without", "Customer places an order without charging payments → staff pack it")
    assert "Takes part" not in parts["payments"]
    assert "not part" not in parts["payments"].lower() and "outside" not in parts["payments"].lower()


def test_taking_part_is_confirmed_only_by_an_answer_that_names_the_module(tmp_path):
    flow = "Customer places an order → staff mark it packed"
    parts = flow_parts(tmp_path, "named", flow, first_flow=["payments"])
    assert "Takes part in the first flow (confirmed in the interview)" in parts["payments"]
    assert "Possibly" not in parts["payments"]
    assert "part in it is unknown" in parts["reports"]


# --- review of the try fixes: where the first module's users come from is said truthfully ---------------------


def who_uses(tmp_path, name, edit) -> str:
    repo = render_variant(tmp_path, name, edit, "full-high")
    what = section(page(repo, "orders"), "What it does")
    return next(line for line in what.splitlines() if line.startswith("- Who uses it:"))


def test_who_uses_the_first_module_says_where_the_roles_came_from(tmp_path):
    """Review: the line said "(the users the first flow names)" whatever the source. With no role named in the
    flow every user gets the first screen, and with `modules.first_roles` the owner named them: say which."""

    def no_role_named(data):
        data["answers"]["A3"] = "An order is placed and then packed"

    def no_flow(data):
        data["answers"].pop("A3", None)

    def named(data):
        data["answers"]["A3"] = "An order is placed and then packed"
        data["modules"]["first_roles"] = ["staff"]

    assert who_uses(tmp_path, "words", lambda d: None) == (
        "- Who uses it: staff, customer (the users the first flow's words name; the first screen is on their menus)."
    )
    for name, edit in (("none", no_role_named), ("no-flow", no_flow)):
        line = who_uses(tmp_path, name, edit)
        assert line == (
            "- Who uses it: owner, staff, customer (every user: the first flow names none, so the first screen is "
            "on every menu)."
        ), line
    assert who_uses(tmp_path, "named", named) == (
        "- Who uses it: staff (named in the interview; the first screen is on their menus)."
    )


def test_a_critical_module_says_who_it_came_from(tmp_path):
    """R073, 2026-12-19 (try 3): "The owner named it a critical module" was written for a module the agent
    proposed from the defaults."""
    from tests.pack.conftest import render_variant, sample_folder_name

    def edit(sources):
        def go(data):
            data["sources"] |= sources

        return go

    named = render_variant(tmp_path, sample_folder_name("named"), edit({}), profile="full-high")
    assert "The owner named it a critical module" in section(page(named, "payments"), "What it does")
    from_agent = render_variant(
        tmp_path, sample_folder_name("agent"), edit({"H1": "default", "B3": "default"}), profile="full-high"
    )
    text = section(page(from_agent, "payments"), "What it does")
    assert "- Critical: yes. The agent proposed it from the nevers it proposed" in text and "owner named" not in text
    from_nevers = render_variant(tmp_path, sample_folder_name("nevers"), edit({"H1": "default"}), profile="full-high")
    text = section(page(from_nevers, "payments"), "What it does")
    assert "Proposed from the owner's nevers (the owner did not name it)" in text and "owner named" not in text


# --- a sentence made from an answer ends once (try 4: "The doctor can then look at it.. Its first feature") -----------


DOUBLED = re.compile(r"[.?!…][\"'”’]?\.(?!\.)(?=\s|$)")


@pytest.mark.parametrize("ending", ["", ".", "?", "!", "…", '."', " . "])
def test_a_flow_that_ends_like_a_sentence_gets_no_second_full_stop(tmp_path, ending):
    flow = "A guest checks in, then payments are taken" + ending

    def edit(data):
        data["answers"]["A3"] = flow

    repo = render_variant(tmp_path, "shop", edit, profile="full-high")
    pages = {p.name: p.read_text() for p in (repo / "docs/spec").glob("*.md")}
    assert any("Starts the first flow:" in text for text in pages.values())
    assert any("unconfirmed" in text or "Takes part in the first flow" in text for text in pages.values())
    for name, text in pages.items():
        lines = [line for line in text.splitlines() if "payments are taken" in line]
        assert not [line for line in lines if DOUBLED.search(line)], (name, lines)
        for line in lines:  # and it never goes without one
            assert re.search(r"payments are taken ?[.?!…]", line), (name, line)


def test_a_never_that_ends_in_a_full_stop_gets_no_second_one_in_its_checks_message(tmp_path):
    def edit(data):
        for never in data["nevers"]:
            never["text"] += "."

    repo = render_variant(tmp_path, "shop", edit, profile="all-nevers")
    said = 0
    for path in (repo / "tools/checks").glob("*.toml"):
        for line in path.read_text().splitlines():
            if "the owner's rule: " in line:
                said += 1
                assert ".." not in line and not line.endswith('."'), (path.name, line)
    assert said


def test_a_product_name_that_ends_in_a_mark_gets_no_full_stop_after_it(tmp_path):
    repo = render_variant(tmp_path, "shop", lambda data: data["answers"].update(A0="Order Now!"))
    assert "The product is called Order Now!\n" in (repo / "AGENTS.md").read_text()
    plain = render_variant(tmp_path, "plain", lambda data: data["answers"].update(A0="Order Now"))
    assert "The product is called Order Now.\n" in (plain / "AGENTS.md").read_text()


@pytest.mark.parametrize(
    "text,sentence,clause",
    [
        ("Look at it", "Look at it.", "Look at it"),
        ("Look at it.", "Look at it.", "Look at it"),
        ("Ready?", "Ready?", "Ready?"),
        ('Say "yes."', 'Say "yes."', 'Say "yes."'),
        ("and so on...", "and so on...", "and so on..."),
        ("made by Acme (a shop.)", "made by Acme (a shop.).", "made by Acme (a shop.)"),
        ("pay 1.50", "pay 1.50.", "pay 1.50"),
        ("दवा दें।", "दवा दें।", "दवा दें।"),
    ],
)
def test_the_two_filters_that_end_owner_text(text, sentence, clause):
    from rekha import templating

    assert templating.sentence(text) == sentence and templating.clause(text) == clause
