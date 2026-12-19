"""Instruction templates hold no setup fact (plan 08 T2, R033).

Every seeded entry says what it is: `role = "instruction"` (AGENTS.md and CLAUDE.md files, skills, review agents,
the issue and PR templates, the headers of the docs an agent fills in) or `role = "product"` (documents and code
seeded from the answers). An instruction template may read only the names below, so flipping an answer changes no
instruction file that both renders have; the setup facts are in `docs/facts.md`. Which instruction files exist still
follows the answers (a reviewer is written only when the level has it), so presence is tested per profile and bytes
only on files both renders have."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from jinja2 import FileSystemLoader, TemplateNotFound, nodes

import rekha
from rekha.context import CONTEXT_KEYS
from rekha.templating import make_env
from tests.render.planned import context_of, planned, profile_data

LAYERS = {"core": rekha.CORE, "pack": rekha.ROOT / "packs/django-react", "adapter": rekha.ROOT / "adapters/claude"}
# What an instruction template may read: whole names, and the parts of two names.
ALLOWED = {"flags", "product_name", "created", "role_tools"}
ALLOWED_PARTS = {"answers": {"A1"}, "modules": {"layers", "first", "first_feature"}}


# --- every seeded entry declares its role -------------------------------------------------------------------------


def entries() -> list[tuple[str, Path, dict[str, Any]]]:
    out = []
    for layer, root in LAYERS.items():
        data = tomllib.loads((root / "files.toml").read_text(encoding="utf-8"))
        out += [(layer, root, e) for e in [*data.get("file", []), *data.get("tree", [])]]
    return out


def test_every_seeded_entry_declares_its_role():
    missing = [f"{layer}: {e['dest']}" for layer, _, e in entries() if e.get("kind") == "seeded" and "role" not in e]
    assert not missing, missing
    owned = [f"{layer}: {e['dest']}" for layer, _, e in entries() if e.get("kind", "owned") != "seeded" and "role" in e]
    assert not owned, f"a role is for seeded files; owned and vendored files are Rekha's: {owned}"


def test_instruction_and_product_are_split_as_the_plan_says():
    role = {e["dest"]: e.get("role") for _, _, e in entries()}
    for dest in (
        "AGENTS.md",
        "backend/modules/core/AGENTS.md",
        "backend/modules/{{ module }}/AGENTS.md",
        "backend/modules/{{ module }}/CLAUDE.md",
        ".claude/skills/task/SKILL.md",
        ".claude/agents/spec-reviewer.md",
        ".github/pull_request_template.md",
        ".github/ISSUE_TEMPLATE/task.yml",
        "docs/decisions/README.md",
        "docs/parked.md",
    ):
        assert role[dest] == "instruction", dest
    for dest in (
        "docs/rules.md",
        "docs/product.md",
        "docs/design.md",
        "docs/decisions/0001-initial-setup.md",
        "backend/modules/accounts/roles.py",
        "backend/modules/accounts/role_screens.json",
        "docs/spec/{{ module }}.md",
    ):
        assert role[dest] == "product", dest
    assert "CLAUDE.md" in role and role["CLAUDE.md"] is None  # owned now: Rekha's, like docs/facts.md


# --- the lint: an instruction template reads only the allow-list --------------------------------------------------


@dataclass(frozen=True)
class Read:
    template: str
    line: int
    name: str

    def __str__(self) -> str:
        return f"{self.template}:{self.line} reads `{self.name}`"


def _walk(node: nodes.Node, parent: nodes.Node | None, out: list[tuple[nodes.Node, nodes.Node | None]]) -> None:
    out.append((node, parent))
    for child in node.iter_child_nodes():
        _walk(child, node, out)


def _declared(ast: nodes.Template) -> set[str]:
    """Names the template sets itself (set, for, macro arguments, imports): those are its own, never the context's."""
    names: set[str] = set()
    for node in ast.find_all((nodes.Assign, nodes.For, nodes.AssignBlock)):
        names |= {n.name for n in node.target.find_all(nodes.Name)}  # type: ignore[union-attr]
    for macro in ast.find_all(nodes.Macro):
        names |= {a.name for a in macro.args}
    for imp in ast.find_all(nodes.Import):
        names.add(imp.target)
    for imp in ast.find_all(nodes.FromImport):
        names |= {n if isinstance(n, str) else n[1] for n in imp.names}
    return names


COMPUTED = "a template named at render time"


def _named(node: nodes.Node) -> list[str] | None:
    """The templates an import, include or extends names, or None when the name is worked out at render time."""
    target = node.template  # type: ignore[attr-defined]
    if isinstance(target, nodes.Const) and isinstance(target.value, str):
        return [target.value]
    if isinstance(target, nodes.List | nodes.Tuple):
        items = target.items
        if all(isinstance(i, nodes.Const) and isinstance(i.value, str) for i in items):
            return [i.value for i in items]  # type: ignore[attr-defined]
    return None


def reads(env, src: str, local: frozenset[str] = frozenset(), seen: set[str] | None = None) -> list[Read]:
    """Every read of the render context a template makes that the allow-list doesn't permit, with the templates it
    imports, includes or extends (followed by their path under the layer's folder). A name the template declares
    itself is its own only when no context key has it: a macro argument called `answers` hides nothing. A template
    named at render time can't be opened, so it is a finding too."""
    seen = {src} if seen is None else seen
    source = env.loader.get_source(env, src)[0]
    ast = env.parse(source)
    own = (_declared(ast) | set(local)) - set(CONTEXT_KEYS)
    found: list[Read] = []
    pairs: list[tuple[nodes.Node, nodes.Node | None]] = []
    _walk(ast, None, pairs)
    for node, parent in pairs:
        if not (isinstance(node, nodes.Name) and node.ctx == "load") or node.name in own:
            continue
        if node.name not in CONTEXT_KEYS or node.name in ALLOWED:
            continue
        part = None
        if isinstance(parent, nodes.Getattr) and parent.node is node:
            part = parent.attr
        elif isinstance(parent, nodes.Getitem) and parent.node is node and isinstance(parent.arg, nodes.Const):
            part = parent.arg.value
        if node.name in ALLOWED_PARTS and part in ALLOWED_PARTS[node.name]:
            continue
        found.append(Read(src, node.lineno, f"{node.name}.{part}" if part is not None else node.name))
    for node in ast.find_all((nodes.Import, nodes.FromImport, nodes.Include, nodes.Extends)):
        names = _named(node)
        if names is None:
            found.append(Read(src, node.lineno, COMPUTED))
            continue
        for name in names:
            if name in seen:
                continue
            try:
                env.loader.get_source(env, name)
            except TemplateNotFound:
                if getattr(node, "ignore_missing", False) or len(names) > 1:
                    continue  # the render skips it too
                raise
            seen.add(name)
            found += reads(env, name, local, seen)
    return found


def instruction_templates() -> list[tuple[str, Any, str, frozenset[str]]]:
    """(layer, its Jinja environment, a template under it, the entry's own loop name) for every instruction entry
    whose source is written and rendered (a `.j2` file, or a folder's `.j2` files)."""
    out = []
    for layer, root, e in entries():
        if e.get("role") != "instruction":
            continue
        env = make_env(FileSystemLoader(str(root)))
        local = frozenset({e.get("as", "item")} if "for_each" in e else set())
        path = root / e["src"]
        if path.is_dir():
            out += [(layer, env, p.relative_to(root).as_posix(), local) for p in sorted(path.rglob("*.j2"))]
        elif path.is_file() and e["src"].endswith(".j2"):
            out.append((layer, env, e["src"], local))
    return out


def test_instruction_templates_read_only_the_allowed_names():
    found = [str(r) for _, env, src, local in instruction_templates() for r in reads(env, src, local)]
    assert not found, "instruction templates read setup facts; point to docs/facts.md instead:\n" + "\n".join(found)


def test_the_lint_names_the_template_the_line_and_the_name(tmp_path):
    (tmp_path / "skill.md.j2").write_text(
        "{% import 'common.j2' as common %}\n# A skill\n{{ flags.has_ui }} {{ answers.A1 }} {{ modules.first }}\n"
        "{% set mine = 3 %}{{ mine }}\nMerge: {{ answers.C2 }}\n{{ common.ask() }}\n"
    )
    (tmp_path / "common.j2").write_text("{% macro ask() %}\n\n{{ derived.ask_first }}{% endmacro %}\n")
    env = make_env(FileSystemLoader(str(tmp_path)))
    assert [str(r) for r in reads(env, "skill.md.j2")] == [
        "skill.md.j2:5 reads `answers.C2`",
        "common.j2:3 reads `derived.ask_first`",
    ]
    (tmp_path / "whole.md.j2").write_text(
        "{{ answers | tojson }}\n{{ modules['critical'] }}\n{% if strictness %}{% endif %}\n"
    )
    assert [str(r) for r in reads(env, "whole.md.j2")] == [
        "whole.md.j2:1 reads `answers`",
        "whole.md.j2:2 reads `modules.critical`",
        "whole.md.j2:3 reads `strictness`",
    ]


def test_the_lint_is_not_fooled_by_a_borrowed_name_a_base_template_or_a_computed_include(tmp_path):
    # Three ways a template could read a setup fact unseen: a macro argument (or loop name) called like a context
    # key, which hid every read of that name in the file; a base template (`extends`), which nobody opened; and an
    # include whose name is worked out at render time, which nobody can open.
    (tmp_path / "base.j2").write_text("Level: {{ strictness }}\n{% block body %}{% endblock %}\n")
    (tmp_path / "part.j2").write_text("Merge: {{ answers.C2 }}\n")
    env = make_env(FileSystemLoader(str(tmp_path)))

    def found(name: str, source: str) -> list[str]:
        (tmp_path / name).write_text(source)
        return [str(r) for r in reads(env, name)]

    assert found("borrowed.j2", "{% macro row(answers) %}{{ answers }}{% endmacro %}\n{{ answers.C2 }}\n") == [
        "borrowed.j2:1 reads `answers`",
        "borrowed.j2:2 reads `answers.C2`",
    ]
    assert found("loop.j2", "{% for limits, rules in [] %}{% endfor %}\n{{ limits.ci_rounds }}\n") == [
        "loop.j2:2 reads `limits.ci_rounds`"
    ]
    assert found("child.j2", "{% extends 'base.j2' %}\n{% block body %}{{ flags.has_ui }}{% endblock %}\n") == [
        "base.j2:1 reads `strictness`"
    ]
    assert found("either.j2", "{% include ['part.j2', 'base.j2'] %}\n") == [
        "part.j2:1 reads `answers.C2`",
        "base.j2:1 reads `strictness`",
    ]
    assert found("missing.j2", "{% include 'not-there.j2' ignore missing %}\n{% include 'part.j2' %}\n") == [
        "part.j2:1 reads `answers.C2`"
    ]
    for source in (
        "{% set name = 'part.j2' %}\n{% include name %}\n",
        "{% include 'part' ~ '.j2' %}\n",
        "{% import flags.has_ui and 'part.j2' or 'base.j2' as part %}\n",
    ):
        (got,) = found("computed.j2", source)
        assert got.startswith("computed.j2:") and "a template named at render time" in got, got
    (tmp_path / "round.j2").write_text("{% include 'round.j2' %}\n{{ derived.reviewers }}\n")
    assert [str(r) for r in reads(env, "round.j2")] == ["round.j2:2 reads `derived.reviewers`"]  # and it ends


def test_the_lint_reads_every_instruction_template():
    names = {src for _, _, src, _ in instruction_templates()}
    for src in (
        "templates/AGENTS.md.j2",
        "templates/backend/modules/core/AGENTS.md.j2",
        "templates/.claude/skills/task/SKILL.md.j2",
        "templates/.claude/agents/safety-reviewer.md.j2",
    ):
        assert src in names, src


# --- flipping an answer -------------------------------------------------------------------------------------------

# Every interview question but the ones an instruction file may follow: A0 (the name, `product_name`) and A1 (the
# product's words), the two that switch a capability (B4 = AI, E4 = jobs: `flags`), and E1 (the stack itself). A
# new question fails here until it is listed: decide whether instructions may follow it (they may not).
FLIPS: dict[str, Any] = {
    "A2": ["owner", "staff"],
    "A3": "Staff open the order list → mark one packed",
    "S1": "production",
    "B1": "medium",
    # another kind only: none at all takes the pointers to docs/data-safety.md with it (`flags`, test_data_safety.py)
    "B2": ["payments"],
    "B6": "locked",  # R083, R084: the answer lives in docs/data-safety.md alone
    "B3": None,  # the nevers: the last one is dropped (below)
    "C2": "agent",
    "C3": "decide",  # R068: the ask-or-decide answer lives in docs/facts.md › Decides alone (R070 1a)
    "E3": False,
    "G1": True,  # R069: the "6 more" offer changes what is asked, not what is rendered
    "H1": ["orders"],
    "F1": "A calm list",
    "F2": "desktop",
    "B5": [],
    "E7": True,
    "F3": "basic",
}
# Questions v0's profile holds only at the recommendation (SQ6): flipped in the render context instead, so a
# template that reads one is still caught.
CONTEXT_FLIPS: dict[str, Any] = {
    "A4": ["SKU: a shop's own code for one product"],
    "C1": "issue",
    "C4": "technical",
    "D1": "linear",
    "D4": "cloud",
    "E2": ["google"],
    "E5": "railway",
    "E6": ["en", "hi"],
    "E8": "email",
}
FOLLOWED = {"A0", "A1", "B4", "E4", "E1"}
NON_CAPABILITY_ANSWERS = sorted([*FLIPS, *CONTEXT_FLIPS])


def test_every_question_is_flipped_or_followed():
    from rekha.interview import load_questions

    ids = {q.id for q in load_questions()}
    assert set(NON_CAPABILITY_ANSWERS) | FOLLOWED == ids


@pytest.fixture(scope="module")
def base():
    return planned(profile_data("full-high"))


def flipped(qid: str):
    if qid in CONTEXT_FLIPS:

        def edit(ctx: dict[str, Any]) -> None:
            ctx["answers"] = ctx["answers"] | {qid: CONTEXT_FLIPS[qid]}

        return planned(profile_data("full-high"), edit)
    if qid == "B3":
        data = profile_data("full-high")
        data["nevers"] = data["nevers"][:-1]
        return planned(data)
    return planned(profile_data("full-high", **{qid: FLIPS[qid]}))


@pytest.mark.parametrize("qid", NON_CAPABILITY_ANSWERS)
def test_flipping_an_answer_changes_no_instruction_file_that_both_renders_have(base, qid):
    after = flipped(qid)
    both = [d for d in base if d in after and base[d].role == "instruction"]
    assert len(both) > 20
    changed = sorted(d for d in both if base[d].data != after[d].data)
    assert not changed, f"flipping {qid} changed instruction files: {changed}"


@pytest.mark.parametrize(
    "variant,expected",
    [
        ("min-low", {"spec-reviewer"}),
        ("mid-medium", {"spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer"}),
        ("full-high", {"spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer"}),
    ],
)
def test_which_reviewers_exist_follows_the_answers(variant, expected):
    files = planned(profile_data(variant))
    agents = {Path(d).stem for d in files if d.startswith(".claude/agents/")}
    assert agents == expected
    assert set(context_of(profile_data(variant))["derived"]["reviewers"]) == expected
    no_h1 = planned(profile_data("full-high", H1=[]))
    assert ".claude/agents/safety-reviewer.md" not in no_h1
