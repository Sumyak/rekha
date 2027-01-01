"""Plan 05's files as rekha's own render writes them (05-review).

The other tests in this folder render one template at a time. These run the real `render()` (core,
the test pack, the real Claude adapter) for each repo variant and read the files it wrote: front
matter Claude Code can load, no leftover template syntax, no empty sections, and every skill, path and
`make` call a skill names exists in that same repo.
"""

import json
import re
import shutil
from pathlib import Path

import pytest

from rekha.render import render
from tests.helpers import FIXTURES
from tests.skills.render_helpers import (
    ADAPTER,
    KNOWN_SKILLS,
    MAKE_ARGS,
    code_spans,
    exists,
    make_calls,
    make_targets,
    named_paths,
    named_skills,
    profile_data,
    repo_paths,
    repo_variants,
)

VARIANTS = repo_variants()
SKILL_KEYS = {"name", "description"}
VENDORED = (".claude/skills/impeccable/", ".claude/skills/webapp-testing/")
# The smallest repo and the biggest, each also with the other's critical modules, and one with nothing at stake.
PROFILES = {
    "min-low": ("min-low", {"has_ui": False, "has_db": False}, {}),
    "low-with-h1": ("low-with-h1", {"has_ui": False, "has_db": False}, {}),
    "calm": ("full-high", {"has_ui": True, "has_db": True}, {"B2": [], "H1": []}),
    "full-high": ("full-high", {"has_ui": True, "has_db": True}, {}),
    "high-no-h1": ("full-high", {"has_ui": True, "has_db": True}, {"H1": []}),
}


def _flags_line(flags: dict[str, bool]) -> str:
    inner = ", ".join(f"{k} = {str(v).lower()}" for k, v in (flags | {"has_api_contract": True}).items())
    return "flags = { " + inner + " }"


@pytest.fixture(scope="module")
def repos(tmp_path_factory) -> dict[str, Path]:
    """variant -> the folder rekha's render wrote, with the real core and Claude adapter."""
    base = tmp_path_factory.mktemp("rendered")
    out: dict[str, Path] = {}
    for variant, (profile, flags, answers) in PROFILES.items():
        root = base / f"root-{variant}"
        shutil.copytree(FIXTURES / "packs/pack-mini", root / "packs/pack-mini")
        shutil.copytree(ADAPTER.parent, root / "adapters")
        pack_toml = root / "packs/pack-mini/pack.toml"
        pack_toml.write_text(re.sub(r"^flags = \{[^}]*\}$", _flags_line(flags), pack_toml.read_text(), flags=re.M))
        data = profile_data(profile)
        data["pack"] = "pack-mini"
        data["answers"].update(answers)
        path = base / f"{variant}.json"
        path.write_text(json.dumps(data))
        render(path, base / variant, rekha_root=root)
        out[variant] = base / variant
    return out


def written(repo: Path) -> list[str]:
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file())


def plan05_files(repo: Path) -> list[str]:
    """The skills and docs this plan writes (vendored skills are upstream's bytes)."""
    return [
        rel
        for rel in written(repo)
        if (rel.startswith((".claude/skills/", ".github/")) or rel == "docs/design.md")
        and not rel.startswith((*VENDORED, ".github/workflows/"))
    ]


def strict_front_matter(text: str) -> dict[str, str]:
    """The front matter as Claude Code reads it, held to a strict shape: `---` on the first line and
    alone on the closing one, one `key: value` per line, a description that is a valid double-quoted
    string, and nothing else."""
    assert text.startswith("---\n"), "front matter must open on the first line"
    end = text.index("\n---\n", 3)
    out: dict[str, str] = {}
    for line in text[4:end].split("\n"):
        m = re.fullmatch(r"([a-z][a-z-]*): (.+)", line)
        assert m, f"not a plain key: value line: {line!r}"
        key, value = m.groups()
        assert key not in out, f"{key} twice"
        if value.startswith('"'):
            value = json.loads(value)  # YAML double-quoted strings are a superset of JSON's
        out[key] = value
    return out


def test_every_variant_renders(repos):
    assert set(repos) == set(VARIANTS)


@pytest.mark.parametrize("variant", sorted(PROFILES))
def test_skills_have_front_matter_claude_code_can_load(repos, variant):
    repo = repos[variant]
    seen = 0
    for rel in plan05_files(repo):
        if rel.startswith(".claude/skills/"):
            fm = strict_front_matter((repo / rel).read_text())
            assert set(fm) == SKILL_KEYS, (rel, fm)
            assert fm["name"] == rel.split("/")[2] and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", fm["name"])
        else:
            continue
        assert 20 < len(fm["description"]) <= 1024 and fm["description"].startswith("Use "), rel
        seen += 1
    assert seen >= 4


@pytest.mark.parametrize("variant", sorted(PROFILES))
def test_no_template_syntax_or_empty_sections_are_left(repos, variant):
    repo = repos[variant]
    for rel in plan05_files(repo):
        text = (repo / rel).read_text()
        assert not re.search(r"\{\{|\}\}|\{%|%\}|\{#|#\}", text), rel
        assert "\n\n\n" not in text and text.endswith("\n") and not text.endswith("\n\n"), rel
        assert not re.search(r"[ \t]$", text, re.M), f"{rel}: trailing space"
        prose = re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)
        assert not re.search(r"\(\s*\)|\(\s*[,;]|[,;]\s*\)", prose), f"{rel}: an empty list in brackets"
        if not rel.endswith(".md"):
            continue
        lines = [line for line in prose.split("\n") if line.strip()]
        for i, line in enumerate(lines):
            m = re.match(r"(#{1,6}) ", line)
            if not m:
                continue
            following = lines[i + 1] if i + 1 < len(lines) else None
            assert following is not None, f"{rel}: {line!r} ends the file with nothing under it"
            n = re.match(r"(#{1,6}) ", following)
            assert not (n and len(n.group(1)) <= len(m.group(1))), f"{rel}: {line!r} is an empty section"


@pytest.mark.parametrize("variant", sorted(PROFILES))
def test_every_name_a_skill_gives_is_in_the_same_repo(repos, variant):
    """Review focus 1: a skill never points at a skill, path or `make` call the
    repo it was rendered into doesn't have."""
    repo, ctx = repos[variant], VARIANTS[variant]
    files = written(repo)
    patterns = repo_paths(ctx) + files
    for rel in plan05_files(repo):
        if not rel.endswith(".md"):
            continue
        text = (repo / rel).read_text()
        for name in named_skills(text):
            assert f".claude/skills/{name}/SKILL.md" in files, f"{rel} names `{name}`, which this repo doesn't have"
        for target, given in make_calls(text):
            assert target in make_targets(ctx), f"{rel}: make {target}"
            assert MAKE_ARGS.get(target, set()) <= given, f"{rel}: `make {target}` needs {MAKE_ARGS[target]}"
        missing = sorted(p for p in named_paths(text) if not exists(p, patterns))
        assert not missing, (rel, missing)


def test_the_name_list_covers_every_template():
    assert {"design", "add-check", "add-module", "webapp-testing", "impeccable"} <= KNOWN_SKILLS
    assert "`design`" not in "".join(code_spans("```\n`design`\n```\n"))


def test_no_reviewer_files_are_written(repos):
    """The page asks for one fresh reviewer, never a second; there is no list of reviewers to run."""
    for variant, repo in repos.items():
        assert not (repo / ".claude/agents").exists(), variant
