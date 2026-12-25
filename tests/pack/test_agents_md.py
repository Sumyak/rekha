"""AGENTS.md and the docs: section 04's parts in order, short, and true (every `make` target and path it names
exists), plus the docs every repo starts with. Plan 08 T2 (R033): parts 3 and 6 (who decides and ask first; the
never list) became one pointer to docs/facts.md, which holds those facts (tests/core/test_facts.py)."""

import re
from pathlib import Path

import pytest
from guard.rules import stop_check

from tests.helpers import load
from tests.pack.conftest import make_targets

PARTS = ["What this is", "Commands", "Setup facts", "When you do X, read Y", "Traps"]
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


def test_agents_md_has_its_parts_in_order_and_under_100_lines(repo):
    text = agents_md(repo)
    assert len(text.splitlines()) < 100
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


def test_agents_md_points_to_facts_once_and_has_no_decides_or_never_block(rendered):
    # The facts themselves are tested where they live (tests/core/test_facts.py): the never list, the ask-first
    # list, who decides and who merges. Here: AGENTS.md says none of them, and points to their file once.
    for profile in ("min-low", "full-high"):
        text = agents_md(rendered(profile))
        assert text.count("`docs/facts.md`") == 1
        assert "Who decides, who merges, ask-first and the never list: `docs/facts.md`. Read it first." in text
        assert not re.search(r"^## .*(Never|Who decides)", text, re.M)
        for fact in (
            "Deleting anything",
            "new dependencies",
            "Agents never merge",
            "Work comes from",
            "Critical modules",
        ):
            assert fact not in text, (profile, fact)
        for never in load(f"{profile}.json")["nevers"]:
            assert never["text"] not in text, (profile, never["id"])
        assert not re.search(r"\(R-[A-Z]+(?:-\d+)?\)$", text, re.M), "no rule list"


def test_ask_first_part_says_how_a_yes_is_given(repo):
    """R034: the owner's yes is spoken in chat and recorded as a decision; the guard's files still click."""
    text = " ".join(parts(agents_md(repo))["Setup facts"])
    assert "ask in chat" in text and "make decision NAME=" in text and "The owner's words:" in text
    assert "--decision <id>" in text and "DECISION=<id>" in text and "What changed:" in text
    assert "isn't the owner's" in text and "click" in text and "tools/guard/README.md" in text


def test_any_message_that_waits_for_the_owner_ends_with_the_line_the_stop_hook_reads(repo):
    """Not only a yes: a product question, or a stop after failed fixes, waits for the owner too."""
    rule = next(line for line in parts(agents_md(repo))["Setup facts"] if line.startswith("- **How to ask:**"))
    assert f"`{stop_check.ASKING} <your question>?`" in rule and "last line" in rule
    assert "any message that waits" in rule and "checks are red" in rule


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


C3_POINTER = "facts › Decides"  # where the C3 answer is written (R070 1a); the file is named once, above


def test_agents_md_states_the_spec_gap_rule_the_same_for_both_settings(tmp_path):
    """R068, R070 1b: AGENTS.md reads no ask-or-decide answer; it points to docs/facts.md › Decides and states
    the four cases in order. 2c: a decision record only where one is needed."""
    from tests.pack.conftest import render_variant

    def with_c3(c3):
        def edit(data):
            data["answers"]["C3"] = c3

        return (render_variant(tmp_path, c3, edit) / "AGENTS.md").read_text()

    ask = with_c3("ask")
    assert ask == with_c3("decide")
    assert C3_POINTER in ask
    cases = [
        "The spec answers it",
        "Turning stated behaviour into checkable criteria",
        "A real gap that adds or changes behaviour",
        "An action on facts › Ask first",
    ]
    at = [ask.index(case) for case in cases]
    assert at == sorted(at)
    assert "Never invent behaviour" not in ask


def test_agents_md_asks_for_a_decision_only_where_one_is_needed(rendered):
    text = (rendered("full-high") / "AGENTS.md").read_text()
    line = next(x for x in text.splitlines() if x.startswith("- **Change behaviour:**"))
    for need in ("owner's words", "a grant", "an ask-first item", "contradicts or narrows an owner decision"):
        assert need in line, need
    assert "agent default" in line and "grants nothing" in line


def test_each_command_is_its_own_line_and_context_comes_before_the_first_edit(repo):
    """The second try: a removed `make health` line glued two bullets together, and no agent ran `make context`,
    which nothing pointed to."""
    commands = parts(agents_md(repo))["Commands"]
    for line in commands:
        assert line.count("- `make") <= 1 and ".- " not in line, line
    assert any("Before your first edit in a module: `make context MODULE=<module>`" in line for line in commands), (
        commands
    )


def test_agents_md_names_make_health_and_whose_the_mark_is(repo):
    [line] = [s for s in parts(agents_md(repo))["Commands"] if s.startswith("- `make health`")]
    assert "needs Docker" in line and "`SEEN=1` is the owner's" in line


def test_agents_md_commands_gain_the_plan_and_rule_commands(repo):
    text = "\n".join(parts(agents_md(repo))["Commands"])
    for cmd in (
        "make plan ",
        "make plan-clarify",
        "make plan-resume",
        "make plan-done",
        "make new-workflow",
        "make rules",
    ):
        assert cmd in text, cmd
    # T16 merged first, so the scaffold list now names CRITICAL=1 (the test after the scaffold-list one).
    assert "make context CHANGED=1" in text


def test_agents_md_scaffold_list_has_new_workflow(repo):
    assert "`make new-workflow`" in agents_md(repo)


def test_agents_md_read_y_says_to_run_make_context_before_changing_a_module(repo):
    section = "\n".join(parts(agents_md(repo))["When you do X, read Y"])
    assert "**Before changing a module:** `make context MODULE=<name>`" in section


def test_agents_md_points_to_decides_for_which_instruction_wins(repo):
    assert "which instruction wins" in agents_md(repo).lower() and "facts › Decides" in agents_md(repo)


def test_rekhas_own_modules_carry_their_context_line_first_among_the_bullets(rendered):
    """T6's reminder, for the modules Rekha writes (core, accounts, ai) as for the ones the owner adds."""
    root = rendered("full-high") / "backend/modules"
    for module in ("core", "accounts", "ai"):
        bullets = [x for x in (root / module / "AGENTS.md").read_text().splitlines() if x.startswith("- ")]
        assert bullets[0].startswith(f"- Before changing `{module}`: `make context MODULE={module}`."), module


def test_agents_md_scaffold_list_says_how_a_module_becomes_critical(repo):
    """Plan 08 T16: a critical module is one command; the scaffold list names its two arguments."""
    line = next(x for x in parts(agents_md(repo))["Commands"] if "Scaffolds:" in x)
    assert "`make new-module` (`CRITICAL=1 DECISION=<id>` for a critical module)" in line


def test_agents_md_says_the_words_on_a_screen_need_no_yes(rendered):
    """R082: said beside the ask-first rule, the same at every level; the list itself is in docs/facts.md."""
    for profile in ("min-low", "full-high"):
        text = (rendered(profile) / "AGENTS.md").read_text()
        line = next(x for x in text.splitlines() if "An action on facts › Ask first" in x)
        said = line[line.index("Words on a screen") :]
        for words in ("labels", "headings", "buttons", "help", "empty", "error", "loading", "status text"):
            assert words in said, words
        assert "the task's" in said and "your pick" in said and "no yes" in said
        # facts › Ask first keeps these, on a button too; an email has a heading and a button as well
        assert "text sent to people, and legal, consent or price text, isn't that" in said


def test_agents_md_says_the_night_run_on_this_computer_is_the_owners(repo):
    """R099: an agent offers `make nightly-on` and never runs it, nor the scheduler's own commands."""
    [line] = [s for s in parts(agents_md(repo))["Commands"] if s.startswith("- `make health`")]
    assert "`make nightly-on`" in line and "never yours" in line and "`crontab`" in line
    assert "`make nightly-status`" in line
