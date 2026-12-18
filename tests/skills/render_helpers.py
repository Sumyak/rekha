"""Render a repo skill or agent template the way the render would, for static tests (plan 05).

The context is built from the test pack in `tests/fixtures/packs/pack-mini` with the flags the test
asks for, so a repo without a UI or a database can be rendered too. "The rendered repo" is the set of
paths the layers' files.toml entries write (core, the Claude adapter and the real django-react pack),
what a command makes later, and what the checks (branch v0-03-checks) will write; make targets and
their variables come from the pack's own Makefile.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import json
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from jinja2 import FileSystemLoader

from rekha import ROOT
from rekha.context import build_context
from rekha.expr import truth
from rekha.pack import load_pack
from rekha.profile import load_profile
from rekha.templating import make_env
from tests.helpers import FIXTURES, load

ADAPTER = ROOT / "adapters/claude"
SKILLS = ADAPTER / "templates/.claude/skills"
AGENTS = ADAPTER / "templates/.claude/agents"

# The two repos every plan-05 test renders: the smallest (low, no UI, no database, no jobs, no AI)
# and the biggest (high, with all of them).
MIN = {"has_ui": False, "has_db": False}
FULL = {"has_ui": True, "has_db": True}


def profile_data(name: str) -> dict[str, Any]:
    return load(f"{name}.json")


def context(data: dict[str, Any], **flags: bool) -> dict[str, Any]:
    pack = load_pack(FIXTURES, "pack-mini")
    pack = dataclasses.replace(pack, flags=pack.flags | flags)
    data = json.loads(json.dumps(data))
    data["pack"] = "pack-mini"
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "profile.json"
        path.write_text(json.dumps(data))
        profile = load_profile(path)
    return build_context(profile, pack)


def render(template: Path, ctx: dict[str, Any], **extra: Any) -> str:
    """Render as the render does: the adapter's folder is the loader's root, so templates can import
    each other by their path under it."""
    env = make_env(FileSystemLoader(str(ADAPTER)))
    return env.from_string(template.read_text()).render(**(ctx | extra))


def repo_variants() -> dict[str, dict[str, Any]]:
    """name -> render context, for the three profiles the plan names, plus a medium one and a
    high one with no critical modules (H1 empty: no safety reviewer, nothing "critical" to name)."""
    mid = profile_data("full-high")
    mid["answers"]["B1"] = "medium"
    mid["strictness"] = "medium"
    no_h1 = profile_data("full-high")
    no_h1["answers"]["H1"] = []
    return {
        "min-low": context(profile_data("min-low"), **MIN),
        "low-with-h1": context(profile_data("low-with-h1"), **MIN),
        "mid-medium": context(mid, **FULL),
        "full-high": context(profile_data("full-high"), **FULL),
        "high-no-h1": context(no_h1, **FULL),
    }


def front_matter(text: str) -> dict[str, str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no front matter"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


# --- what a rendered repo holds (for "names only things that exist") ------------------------------

# What the pack and the layers write is read from their own files.toml (PACK below). Only what a
# command makes later, and what plan 03 (checks, branch v0-03-checks, not merged yet) will write, is
# listed here. TODO(plan 03): drop CHECKS_PATHS once the checks merge and read their files.toml too.
MADE_LATER = [
    ".rekha/profile.json",  # written by the render itself, not by a files.toml entry
    ".rekha/manifest.json",
    "backend/modules/*/*/endpoint.py",
    "backend/modules/*/*/service.py",
    "backend/modules/*/*/logic.py",
    "backend/modules/*/*/schemas.py",
    "backend/modules/*/*/tests/*.py",
    "backend/modules/*/migrations/*.py",
    "docs/decisions/*.md",
    "docs/spec/*.md",
]
CHECKS_PATHS = [
    "tools/checks/*.toml",
    "tools/checks/rules.json",
    "tools/checks/*.py",  # each capability's runner, as tools/checks/<capability>.py
    "tools/checks/run.py",
    "tools/health/run.py",
    "backend/tests/rules/*.py",
    "backend/tests/rules/planted/*.py",
    "backend/tests/rules/test_registry.py",
    "backend/config/tests/test_api_auth.py",
    "docs/rules.md",
    ".rekha/exceptions.toml",
    ".github/workflows/verify.yml",
    ".github/CODEOWNERS",
    "frontend/e2e/**",
]
PACK = ROOT / "packs/django-react"
_UI_ONLY = (
    "frontend/",
    "docs/design.md",
    "package.json",
    "pnpm-workspace.yaml",
    "tools/screens.py",
    "tools/api.py",
    "tools/routes.py",
    "tools/scaffold/new_screen.py",
)
_DB_ONLY = ("backend/modules/*/migrations",)
_MAKEFILE = (PACK / "templates/Makefile.j2").read_text()


def _make_args() -> dict[str, set[str]]:
    """target -> the variables it refuses to run without, from the pack's Makefile
    (`$(call need,NAME,...)`). `make screens orders` would ask make for a target named `orders`, so
    skills write `NAME=<name>`."""
    out: dict[str, set[str]] = {}
    for m in re.finditer(r"^([a-z][a-z-]*):\n((?:\t.*\n|\n|\{%.*\n)*)", _MAKEFILE, re.M):
        needs = set(re.findall(r"\$\(call need,([A-Z_]+),", m.group(2)))
        if needs:
            out[m.group(1)] = needs
    return out


def _make_base() -> set[str]:
    """Every target the pack's Makefile writes at every level (the ones behind a flag are added by
    make_targets)."""
    phony = re.search(r"^\.PHONY:(.*)$", _MAKEFILE, re.M).group(1)  # type: ignore[union-attr]
    phony = re.sub(r"\{%.*?%\}", " ", phony)
    return set(phony.split()) - {"worker", "new-job", "new-ai-job"}


MAKE_BASE = _make_base()
MAKE_ARGS = _make_args()


def make_targets(ctx: dict[str, Any]) -> set[str]:
    out = set(MAKE_BASE)
    if ctx["answers"].get("E4"):
        out |= {"worker", "new-job"}
    if ctx["answers"].get("B4"):
        out |= {"new-ai-job"}
    return out


def _template_path(dest: str) -> str:
    """A pack dest such as `backend/modules/{{ module }}/api.py` is `backend/modules/*/api.py`."""
    return re.sub(r"\{\{.*?\}\}", "*", dest)


def repo_paths(ctx: dict[str, Any]) -> list[str]:
    """Patterns for every file this repo has: the layers' own files (core, the Claude adapter, the
    pack), what a command makes later, and what the checks write. `*` is one path segment; a trailing
    `/**` is everything below a folder."""
    paths = list(MADE_LATER) + list(CHECKS_PATHS)
    for layer in (ROOT / "core/files.toml", ADAPTER / "files.toml", PACK / "files.toml"):
        data = tomllib.loads(layer.read_text())
        for entry in data.get("file", []):
            if truth(entry.get("when", "true"), ctx):
                paths.append(_template_path(entry["dest"]))
        for entry in data.get("tree", []):
            if truth(entry.get("when", "true"), ctx):
                paths.append(entry["dest"] + "/**")
    if not ctx["flags"]["has_ui"]:
        paths = [p for p in paths if not p.startswith(_UI_ONLY)]
    if not ctx["flags"]["has_db"]:
        paths = [p for p in paths if not p.startswith(_DB_ONLY)]
    if ctx["flags"]["has_ai"]:
        paths += ["docs/research/*", "backend/modules/ai/*"]
    if ctx["answers"].get("C2") != "person":
        paths.append("tools/guard/wrappers/merge.py")  # the wrapper is in the guard tree already; kept explicit
    return paths


def exists(path: str, patterns: list[str]) -> bool:
    """Does a path a skill names exist? `<name>` stands for any one segment; a path naming a
    folder is found if any file sits below it."""
    segs = re.sub(r"<[^>]+>", "x", path).strip("/").split("/")
    for p in patterns:
        pat = p.split("/")
        if pat[-1] == "**":
            pat = pat[:-1]
            if len(segs) >= len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(segs, pat, strict=False)):
                return True
            continue
        if len(segs) <= len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(segs, pat, strict=False)):
            return True
    return False


WRAPPERS = {p.name for p in (ROOT / "core/guard/wrappers").glob("*.py") if not p.name.startswith("_")}
_PATH_SUFFIX = (".md", ".toml", ".py", ".json", ".yml", ".ts", ".sh")


def code_spans(text: str) -> list[str]:
    """The text of every `code span` outside fenced blocks."""
    text = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)
    return re.findall(r"`([^`\n]+)`", text)


def named_paths(text: str) -> set[str]:
    """Path-looking words in backticks, also inside a command (`python tools/x.py <path>`): a
    folder or a known file type, never a placeholder, a flag, an assignment, a URL or a folder outside the
    repo (`../<task-id>`, a worktree beside it)."""
    out = set()
    for span in code_spans(text):
        for s in span.split():
            if s.startswith(("http", "-", "$", "{", "#", "<", "../")) or "(" in s or "=" in s or "|" in s:
                continue
            if "/" not in s and s in WRAPPERS:
                s = f"tools/guard/wrappers/{s}"  # a skill may name a wrapper by its file name
            if "/" in s or s.endswith(_PATH_SUFFIX):
                out.add(s)
    return out


def named_make_targets(text: str) -> set[str]:
    return set(re.findall(r"`make ([a-z][a-z0-9-]*)", text))


def make_calls(text: str) -> list[tuple[str, set[str]]]:
    """(target, the variables given) for every `make ...` code span."""
    out = []
    for span in code_spans(text):
        words = span.split()
        if len(words) >= 2 and words[0] == "make":
            out.append((words[1], {w.split("=", 1)[0] for w in words[2:] if "=" in w}))
    return out


# Every skill and agent name Rekha can write; a backticked one in a skill or agent is a pointer to
# that file, which must be rendered in the same repo.
KNOWN_SKILLS = {p.name for p in SKILLS.iterdir() if p.is_dir()} | {"impeccable", "webapp-testing"}
KNOWN_AGENTS = {p.name.removesuffix(".md.j2") for p in AGENTS.glob("*.md.j2")} | {"qa-agent"}


def named_skills_and_agents(text: str) -> set[str]:
    return {s for s in code_spans(text) if s in KNOWN_SKILLS | KNOWN_AGENTS}


def missing_skills_and_agents(text: str, ctx: dict[str, Any]) -> list[str]:
    patterns = repo_paths(ctx)
    out = []
    for name in sorted(named_skills_and_agents(text)):
        path = f".claude/skills/{name}/SKILL.md" if name in KNOWN_SKILLS else f".claude/agents/{name}.md"
        if not exists(path, patterns):
            out.append(name)
    return out


def skill_text(name: str, ctx: dict[str, Any]) -> str:
    return render(SKILLS / name / "SKILL.md.j2", ctx)
