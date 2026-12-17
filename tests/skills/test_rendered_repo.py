"""Plan 05's files as rekha's own render writes them (05-review).

The other tests in this folder render one template at a time. These run the real `render()` (core,
the test pack, the real Claude adapter) for each repo variant and read the files it wrote: front
matter Claude Code can load, no leftover template syntax, no empty sections, and every skill, agent,
path and `make` call a skill or agent names exists in that same repo.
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
    KNOWN_AGENTS,
    KNOWN_SKILLS,
    MAKE_ARGS,
    code_spans,
    exists,
    make_calls,
    make_targets,
    named_paths,
    named_skills_and_agents,
    profile_data,
    repo_paths,
    repo_variants,
)

VARIANTS = repo_variants()
READ_ONLY = {"Read", "Grep", "Glob"}
SKILL_KEYS = {"name", "description"}
AGENT_KEYS = {"name", "description", "tools"}
VENDORED = (".claude/skills/impeccable/", ".claude/skills/webapp-testing/")
# The repos plan 05 names (min-low, full-high), and the other levels and H1 cases.
PROFILES = {
    "min-low": ("min-low", {"has_ui": False, "has_db": False}, {}),
    "low-with-h1": ("low-with-h1", {"has_ui": False, "has_db": False}, {}),
    "mid-medium": ("full-high", {"has_ui": True, "has_db": True}, {"B1": "medium"}),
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
        shutil.copytree(ADAPTER, root / "adapters/claude")
        pack_toml = root / "packs/pack-mini/pack.toml"
        pack_toml.write_text(re.sub(r"^flags = \{[^}]*\}$", _flags_line(flags), pack_toml.read_text(), flags=re.M))
        data = profile_data(profile)
        data["pack"] = "pack-mini"
        data["answers"].update(answers)
        if "B1" in answers:
            data["strictness"] = answers["B1"]
        path = base / f"{variant}.json"
        path.write_text(json.dumps(data))
        render(path, base / variant, rekha_root=root)
        out[variant] = base / variant
    return out


def written(repo: Path) -> list[str]:
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file())


def plan05_files(repo: Path) -> list[str]:
    """The skills, agents and docs this plan writes (vendored skills are upstream's bytes)."""
    return [
        rel
        for rel in written(repo)
        if (rel.startswith((".claude/skills/", ".claude/agents/", ".github/")) or rel == "docs/design.md")
        and not rel.startswith(VENDORED)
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
def test_skills_and_agents_have_front_matter_claude_code_can_load(repos, variant):
    repo = repos[variant]
    seen = 0
    for rel in plan05_files(repo):
        if rel.startswith(".claude/skills/"):
            fm = strict_front_matter((repo / rel).read_text())
            assert set(fm) == SKILL_KEYS, (rel, fm)
            assert fm["name"] == rel.split("/")[2] and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", fm["name"])
        elif rel.startswith(".claude/agents/"):
            fm = strict_front_matter((repo / rel).read_text())
            assert set(fm) == AGENT_KEYS, (rel, fm)
            assert fm["name"] == Path(rel).stem
            tools = [t.strip() for t in fm["tools"].split(",")]
            assert tools and set(tools) <= READ_ONLY, (rel, tools)
        else:
            continue
        assert 20 < len(fm["description"]) <= 1024 and fm["description"].startswith(("Use ", "Read-only ")), rel
        seen += 1
    assert seen >= 8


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
def test_every_name_a_skill_or_agent_gives_is_in_the_same_repo(repos, variant):
    """Review focus 1: a skill or agent never points at a skill, agent, path or `make` call the
    repo it was rendered into doesn't have."""
    repo, ctx = repos[variant], VARIANTS[variant]
    files = written(repo)
    patterns = repo_paths(ctx) + files
    for rel in plan05_files(repo):
        if not rel.endswith(".md"):
            continue
        text = (repo / rel).read_text()
        for name in named_skills_and_agents(text):
            want = f".claude/skills/{name}/SKILL.md" if name in KNOWN_SKILLS else f".claude/agents/{name}.md"
            assert want in files, f"{rel} names `{name}`, which this repo doesn't have"
        for target, given in make_calls(text):
            assert target in make_targets(ctx), f"{rel}: make {target}"
            assert MAKE_ARGS.get(target, set()) <= given, f"{rel}: `make {target}` needs {MAKE_ARGS[target]}"
        missing = sorted(p for p in named_paths(text) if not exists(p, patterns))
        assert not missing, (rel, missing)


def test_the_name_lists_cover_every_template():
    assert {"task", "report", "design", "add-check", "tdd", "debugging"} <= KNOWN_SKILLS
    assert {"spec-reviewer", "safety-reviewer", "security-reviewer"} <= KNOWN_AGENTS
    assert "`qa-agent`" not in "".join(code_spans("```\n`qa-agent`\n```\n"))


def test_reviewers_say_when_they_run_in_words_that_stand_alone(repos):
    # Section 09's table writes High's security row as "The same, plus ..." because Medium's cell sits
    # beside it. A repo renders one level, so each row must say it in full. Plan 08 T2: the rows are in
    # docs/facts.md › Reviewers, and each agent's description points there.
    for variant, repo in repos.items():
        for p in (repo / ".claude/agents").glob("*.md"):
            assert strict_front_matter(p.read_text())["description"].endswith(
                "Run it when `docs/facts.md` › Reviewers says."
            ), (variant, p.name)
        whens = re.findall(r"^- `[a-z-]+-reviewer`: (.+)$", (repo / "docs/facts.md").read_text(), re.M)
        assert len(whens) == len(list((repo / ".claude/agents").glob("*.md"))), variant
        for when in whens:
            assert not when.lower().startswith(("the same", "same")), (variant, when)
