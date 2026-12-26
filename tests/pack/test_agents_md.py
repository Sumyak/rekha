"""AGENTS.md and the docs: one page, short, and true (every `make` target and path it names exists), plus the docs
every repo starts with. The setup facts are in docs/facts.md, which it points to (tests/core/test_facts.py)."""

import re
from pathlib import Path

import pytest

from tests.helpers import load
from tests.pack.conftest import make_targets

PARTS = ["Where things are", "Commands", "How to work"]


def agents_md(repo: Path) -> str:
    return (repo / "AGENTS.md").read_text()


def parts(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            out[current] = []
        elif current:
            out[current].append(line)
    return out


def test_agents_md_is_one_page_with_its_parts_in_order(repo):
    text = agents_md(repo)
    assert len(text.split()) < 650 and len(text.splitlines()) < 50
    assert list(parts(text)) == PARTS
    assert (repo / "CLAUDE.md").read_text() == "@AGENTS.md\n@docs/facts.md\n"


def test_agents_md_names_only_things_that_exist(repo):
    text = agents_md(repo)
    targets = set(make_targets(repo))
    for name in re.findall(r"`make ([a-z][a-z0-9-]*)", text):
        assert name in targets, f"`make {name}` is not a target"
    for token in re.findall(r"`([^`\s]+)`", text):
        if "/" not in token or token.startswith(("make", "http")) or re.search(r"[<>*{}=]", token):
            continue
        assert (repo / token).exists(), f"{token} does not exist"


def test_agents_md_has_no_version_list_or_architecture_overview(repo, pack):
    text = agents_md(repo)
    assert not re.search(r"\d+\.\d+\.\d+", text)
    assert not re.search(r"^#+ .*(architecture|overview|versions|stack)", text, re.I | re.M)
    for key in ("django", "django_ninja", "react", "vite", "pytest"):
        assert f"{key}=={pack.versions[key]}" not in text and pack.versions[key] not in text


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_it_opens_with_the_name_and_the_owners_own_words(rendered, profile):
    answers = load(f"{profile}.json")["answers"]
    title, *rest = agents_md(rendered(profile)).split("\n## ", 1)[0].splitlines()
    assert title == f"# {answers['A0']}"  # R027: the name first, then the owner's words
    said = [line for line in rest if line.strip()]
    assert said == [line.strip() for line in answers["A1"].splitlines()[:3]]


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_agents_md_points_to_the_facts_and_repeats_none(rendered, profile):
    """The never list, the ask-first list, who decides and who merges live in docs/facts.md, where a render changes
    them; AGENTS.md is written once, so a fact said here would go stale."""
    text = agents_md(rendered(profile))
    assert "Who decides, what to ask first, and what must never happen: `docs/facts.md`. Read it before" in text
    assert not re.search(r"^## .*(Never|Who decides|Ask first)", text, re.M)
    for fact in ("merges", "Work comes from", "ritical module", "alters or deletes", "At stake"):
        assert fact not in text, fact
    for never in load(f"{profile}.json")["nevers"]:
        assert never["text"] not in text, never["id"]


def test_docs_exist_with_front_matter_and_are_seeded(repo):
    created = load("min-low.json")["created"]
    docs = ["product.md", "glossary.md", "deploy.md", "cleanup.md", "parked.md", "handoffs/learned.md"]
    for name in docs:
        text = (repo / "docs" / name).read_text()
        assert text.startswith(f"---\nlast_verified: {created}\n---\n"), name
    assert (repo / "docs/plans/active/.gitkeep").exists() and (repo / "docs/plans/done/.gitkeep").exists()


def test_research_readme_only_with_ai(rendered):
    assert not (rendered("min-low") / "docs/research").exists()
    assert (rendered("full-high") / "docs/research/README.md").read_text().startswith("---\nlast_verified: ")


def test_product_doc_carries_the_owners_words(rendered):
    data = load("full-high.json")
    text = (rendered("full-high") / "docs/product.md").read_text()
    assert data["answers"]["A1"] in text and data["answers"]["A3"] in text
    for role in data["answers"]["A2"]:
        assert role in text


def test_deploy_md_lists_env_names_without_values(repo):
    names = set()
    for path in (repo / "backend").rglob("*.py"):
        if "tests" in path.parts or ".venv" in path.parts:
            continue
        text = path.read_text()
        names |= set(re.findall(r"\benv\.(?:str|int|bool|list)\(\s*\"([A-Z][A-Z0-9_]*)\"", text))
        names |= set(re.findall(r"\bset_default\(\s*\"([A-Z][A-Z0-9_]*)\"", text))
    assert {"SECRET_KEY", "DATABASE_URL", "ALLOWED_HOSTS", "APP_DB_NAME"} <= names
    deploy = (repo / "docs/deploy.md").read_text()
    for name in names:
        assert f"`{name}`" in deploy, f"{name} is not in docs/deploy.md"
    assert not re.search(r"\b[A-Z][A-Z0-9_]{3,}\s*=\s*\S", deploy), "deploy.md must not hold values"


def test_no_license_file_and_no_devcontainer_in_v0(repo):  # SQ9, SQ15
    assert not (repo / "LICENSE").exists() and not (repo / ".devcontainer").exists()


def test_agents_md_scaffold_list_has_new_workflow(repo):
    assert "`make new-workflow`" in agents_md(repo)


def test_rekhas_own_modules_carry_their_context_line_first_among_the_bullets(rendered):
    """T6's reminder, for the modules Rekha writes (core, accounts, ai) as for the ones the owner adds."""
    root = rendered("full-high") / "backend/modules"
    for module in ("core", "accounts", "ai"):
        bullets = [x for x in (root / module / "AGENTS.md").read_text().splitlines() if x.startswith("- ")]
        assert bullets[0].startswith(f"- Before changing `{module}`: `make context MODULE={module}`."), module


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_the_way_of_working_is_the_one_that_was_tried(rendered, profile):
    """What the trials settled (evals/probes/light): one fresh reviewer and never a second, one full check at the end,
    every way in looked at, and what the owner says written down."""
    work = parts(agents_md(rendered(profile)))["How to work"]
    [review] = [line for line in work if "subagent" in line]
    assert "one fresh subagent, never a second" in review and "a person, their money or their data" in review
    [last] = [line for line in work if "`make verify`, once" in line]
    assert "If you couldn't run it, say so" in last and work.index(last) > work.index(review)
    whole = " ".join(work)
    for said in ("more than one way in", "`docs/facts.md` says about spec gaps", "`make decision NAME=", "guard"):
        assert said in whole, said


def test_the_page_doesnt_change_with_the_spec_gap_answer(tmp_path):
    """R068: whether a gap is asked or decided is a fact, so it is in docs/facts.md and not on this page."""
    from tests.pack.conftest import render_variant

    pages = {}
    for c3 in ("ask", "decide"):
        repo = render_variant(tmp_path, c3, lambda data, c3=c3: data["answers"].update(C3=c3))
        pages[c3] = agents_md(repo)
        assert f"Spec gaps that add or change behaviour: {c3}" in (repo / "docs/facts.md").read_text()
    assert pages["ask"] == pages["decide"]
