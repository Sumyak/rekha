"""AGENTS.md and the docs: section 04's six parts in order, short, and true (every `make` target and
path it names exists), plus the docs every repo starts with."""

import re
from pathlib import Path

import pytest

from tests.helpers import load
from tests.pack.conftest import make_targets

PARTS = ["What this is", "Commands", "Who decides, and ask first", "When you do X, read Y", "Traps", "Never"]
# Files other plans write: the guard's scripts (04), the agent's skills and settings (05), and the
# design guide (05). AGENTS.md names them, so they are allowed to be missing in this pack alone.
OTHER_PLANS = ("tools/guard/", ".claude/", "docs/design.md")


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


def test_agents_md_has_the_six_parts_in_order_and_under_100_lines(repo):
    text = agents_md(repo)
    assert len(text.splitlines()) < 100
    assert list(parts(text)) == PARTS
    assert (repo / "CLAUDE.md").read_text().strip() == "@AGENTS.md"


def test_agents_md_names_only_things_that_exist(repo):
    text = agents_md(repo)
    targets = set(make_targets(repo))
    for name in re.findall(r"`make ([a-z][a-z0-9-]*)", text):
        assert name in targets, f"`make {name}` is not a target"
    for token in re.findall(r"`([^`\s]+)`", text):
        if "/" not in token or token.startswith(("make", "http")) or re.search(r"[<>*{}=]", token):
            continue
        if token.startswith(OTHER_PLANS):
            continue
        assert (repo / token).exists(), f"{token} does not exist"


def test_agents_md_has_no_version_list_or_architecture_overview(repo, pack):
    text = agents_md(repo)
    assert not re.search(r"\d+\.\d+\.\d+", text)
    assert not re.search(r"^#+ .*(architecture|overview|versions|stack)", text, re.I | re.M)
    for key in ("django", "django_ninja", "react", "vite", "pytest"):
        assert f"{key}=={pack.versions[key]}" not in text and pack.versions[key] not in text


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_what_this_is_is_the_name_then_the_first_two_lines_of_the_product_answer(rendered, profile):
    answer = load(f"{profile}.json")["answers"]["A1"]
    section = [line for line in parts(agents_md(rendered(profile)))["What this is"] if line.strip()]
    name = load(f"{profile}.json")["answers"]["A0"]
    assert section[0] == f"The product is called {name}."  # R027: the name first, then the owner's words
    assert answer.splitlines()[0].rstrip(".") in section[1]
    assert len(section) <= 3


def test_never_part_has_at_most_five_lines_and_the_pointer(repo):
    lines = [line for line in parts(agents_md(repo))["Never"] if line.strip()]
    bullets = [line for line in lines if line.startswith("- ")]
    assert 1 <= len(bullets) <= 5
    assert "docs/rules.md" in lines[-1] and not lines[-1].startswith("- ")


def test_never_part_lists_the_owners_nevers_first(rendered):
    never = [line for line in parts(agents_md(rendered("full-high")))["Never"] if line.startswith("- ")]
    texts = [n["text"] for n in load("full-high.json")["nevers"]]
    assert [text in line for text, line in zip(texts[:4], never[:4], strict=True)] == [True] * 4
    assert "force-push" not in never[0] and len(never) == 5  # the fifth is the first default rule


def test_ask_first_part_lists_the_levels_ask_first_items(rendered):
    low = parts(agents_md(rendered("min-low")))["Who decides, and ask first"]
    high = parts(agents_md(rendered("full-high")))["Who decides, and ask first"]
    assert any("Deleting anything" in line for line in low) and not any("payments" in line for line in low)
    assert any("payments" in line for line in high) and any("new dependencies" in line for line in high)
    assert any("Agents never merge" in line or "never merge" in line for line in low)


def test_ask_first_part_says_how_a_yes_is_given(repo):
    """R034: the owner's yes is spoken in chat and recorded as a decision; the guard's files still click."""
    text = " ".join(parts(agents_md(repo))["Who decides, and ask first"])
    assert "ask in chat" in text and "make decision NAME=" in text and "The owner's words:" in text
    assert "--decision <id>" in text and "DECISION=<id>" in text and "What changed:" in text
    assert "isn't the owner's" in text and "click" in text and "tools/guard/README.md" in text


def test_when_you_do_x_read_y_points_the_agent_to_its_tools(repo):
    text = " ".join(parts(agents_md(repo))["When you do X, read Y"])
    assert "`task` skill" in text
    # UI work goes to the design skill; Impeccable is written guidance only (R026).
    assert "`design` skill" in text and "Impeccable" in text
    assert re.search(r"never run .*installer", text) and "launcher" in text and "scripts" in text
    # Routes are closed by default (04 review): narrow each, and add a public one only with a decision.
    assert "require_screen" in text and "require_role" in text and "modules.accounts.api" in text
    assert "PUBLIC" in text and "config/tests/test_api_auth.py" in text and "decision" in text
    # Here-docs in git and gh commands are blocked.
    assert "git commit -F" in text and "gh pr create --body-file" in text
    for wrapper in ("push", "merge", "accept_edit", "add_dep"):
        assert wrapper in text
    assert "tools/guard/wrappers/" in text and "make add-dep ECO=" in text and "--decision" in text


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
