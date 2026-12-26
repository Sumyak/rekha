"""R104, R106: the parts the lighter Rekha dropped are gone everywhere: from its sources, and from a repo it writes.
Where a word is also plain English, only the exact name the old part had is listed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import rekha

ROOT = rekha.ROOT
SOURCES = ("core", "packs", "adapters/claude/templates", "adapters/claude/files.toml", "skills", "README.md")
SPEC = "docs/spec"

GONE_FILES = (
    "core/guard",
    "core/templates/tools/roles",
    "adapters/claude/templates/.claude/agents",
    "adapters/claude/templates/.claude/hooks",
    *(f"adapters/claude/templates/.claude/skills/{name}" for name in ("task", "report", "tdd", "debugging")),
)
GONE_WORDS = (
    r"tools/guard",
    r"core/guard",
    r"roles\.toml",
    r"approvals\.yml",
    r"strictness",
    r"question_budget",
    r"owner_wait_days",
    r"\bci_rounds\b",
    r"decision-ask",
    r"--decision\b",
    r"For the record:",
    r"Waiting for your answer:",
    r"make add-dep",
    r"accept_edit\.py",
    r"agent_session\.py",
    r"prompt_live\.py",
    r"prod_query\.py",
    r"prodread",
    r"owner_merge\.py",
    r"agent_github_login",
    r"stop_check",
    r"spec-reviewer",
    r"safety-reviewer",
    r"security-reviewer",
    r"migration-reviewer",
    r"design-reviewer",
    r"\bQA agent",
    r"answers\.B1\b",
    r"\bR-(?:DONE|GUARDS|ROLESPLIT|DEPS|MERGE)\b",
    r"add_only\.py",
    r"(?:`task`|`tdd`|`report`|`debugging`) skill",
    r"\b(?:High|Medium|Low) (?:profile|repo|level|strictness)\b",
)
GONE = re.compile("|".join(f"(?:{w})" for w in GONE_WORDS))
# The spec may say what went: these lines tell the history, once each.
TOLD = {
    f"{SPEC}/03-interview.md": "no strictness level",
    f"{SPEC}/09-skills-and-reviewer.md": "of earlier versions",
    f"{SPEC}/12-roadmap.md": "Gone: ",
}
OTHERS = {"__pycache__", "node_modules", "impeccable", "webapp-testing"}  # the last two: outside skills


def texts(root: Path, starts: tuple[str, ...]):
    for start in starts:
        found = [root / start] if (root / start).is_file() else sorted((root / start).rglob("*"))
        for path in found:
            if path.is_file() and not OTHERS & set(path.parts):
                try:
                    yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue


def old_names(root: Path, starts: tuple[str, ...]) -> list[str]:
    return [
        f"{rel}:{i}: {m.group()}"
        for rel, text in texts(root, starts)
        for i, line in enumerate(text.splitlines(), 1)
        if (m := GONE.search(line)) and TOLD.get(rel, "\0") not in line
    ]


def test_no_deleted_part_is_still_there():
    assert [f for f in GONE_FILES if (ROOT / f).exists()] == []


def test_rekhas_sources_and_spec_name_no_deleted_part():
    assert old_names(ROOT, (*SOURCES, SPEC)) == []


@pytest.mark.parametrize("name", ["prototype-low", "regulated-high"])
def test_a_repo_it_writes_names_no_deleted_part(name):
    repo = ROOT / "evals/profiles" / name / "expected"
    assert old_names(repo, tuple(p.name for p in sorted(repo.iterdir()))) == []


def test_the_search_finds_an_old_name(tmp_path):
    (tmp_path / "a.md").write_text("Run make add-dep first.\nNothing here.\n")
    assert old_names(tmp_path, ("a.md",)) == ["a.md:1: make add-dep"]
