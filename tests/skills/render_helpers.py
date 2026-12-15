"""Render a repo skill or agent template the way the render would, for static tests (plan 05).

The pack (plan 02) is not on this branch, so the context is built from the test pack in
`tests/fixtures/packs/pack-mini` with the flags the test asks for, and "the rendered repo" is the
set of paths the spec's tree (section 04) and the layers' files.toml entries write.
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

# Section 04's tree and make targets: what the pack (plan 02) writes. TODO(plan 02): read the
# pack's own files.toml and Makefile once they are merged, and drop this list.
PACK_PATHS = [
    "AGENTS.md",
    "CLAUDE.md",
    "NOTICE.md",
    "Makefile",
    ".rekha/profile.json",
    ".rekha/manifest.json",
    ".rekha/roles.toml",
    "architecture/layers.toml",
    # Plan 04's wrapper scripts live in tools/guard/wrappers/ (its file structure; plan 02's Makefile
    # calls tools/guard/wrappers/add_dep.py and agent_session.py). merge.py is added below if C2 != person.
    "tools/guard/wrappers/accept_edit.py",
    "tools/guard/wrappers/protect.py",
    "tools/guard/wrappers/push.py",
    "tools/guard/wrappers/add_dep.py",
    "tools/guard/wrappers/agent_session.py",
    "tools/guard/config.toml",
    "tools/checks/*.toml",
    "tools/checks/rules.json",
    "tools/checks/run.py",
    "tools/decision.py",
    "tools/screens.py",
    "tools/scaffold/*.py",
    "tools/health/run.py",
    "docs/product.md",
    "docs/glossary.md",
    "docs/rules.md",
    "docs/deploy.md",
    "docs/cleanup.md",
    "docs/parked.md",
    "docs/decisions/*.md",
    "docs/spec/*.md",
    "docs/plans/active/*",
    "docs/plans/done/*",
    "docs/handoffs/*.md",
    "backend/modules/*/api.py",
    "backend/modules/*/models.py",
    "backend/modules/*/adapters.py",
    "backend/modules/*/tasks.py",
    "backend/modules/*/AGENTS.md",
    "backend/modules/*/*/endpoint.py",
    "backend/modules/*/*/service.py",
    "backend/modules/*/*/logic.py",
    "backend/modules/*/*/schemas.py",
    "backend/modules/*/*/tests/*.py",
    "backend/modules/*/migrations/*.py",
    "backend/tests/rules/*.py",
    "backend/tests/rules/planted/*.py",
    "backend/seed.py",
    "backend/config/env.py",
    "frontend/src/app/nav.ts",
    "frontend/src/shared/links.ts",
    "frontend/src/shared/ui/*",
    "frontend/src/styles/theme.css",
    "frontend/src/features/*/*",
    "frontend/e2e/**",
    ".github/workflows/verify.yml",
    ".github/ISSUE_TEMPLATE/task.yml",
    ".github/pull_request_template.md",
    ".github/CODEOWNERS",
]
_UI_ONLY = ("frontend/", "docs/design.md")
_DB_ONLY = ("backend/modules/*/migrations",)
MAKE_BASE = {
    "setup", "dev", "agent", "fix", "lint", "typecheck", "test", "verify-fast", "verify", "e2e",
    "verify-full", "api", "health", "screens", "decision", "add-dep", "new-module", "new-feature",
    "new-screen", "new-adapter", "new-migration",
}  # fmt: skip


# The variables each target refuses to run without (plan 02's Makefile: `$(call need,NAME,...)`).
# `make screens orders` would ask make for a target named `orders`, so skills write `NAME=<name>`.
# TODO(plan 02): read these from the pack's Makefile once it is merged.
MAKE_ARGS = {
    "screens": {"NAME"},
    "decision": {"NAME"},
    "add-dep": {"ECO", "NAME"},
    "new-module": {"NAME"},
    "new-feature": {"MODULE", "NAME"},
    "new-screen": {"NAME", "ROLES"},
    "new-adapter": {"MODULE", "NAME"},
    "new-migration": {"MODULE"},
    "new-job": {"MODULE", "NAME"},
    "new-ai-job": {"NAME"},
}


def make_targets(ctx: dict[str, Any]) -> set[str]:
    out = set(MAKE_BASE)
    if ctx["answers"].get("E4"):
        out |= {"worker", "new-job"}
    if ctx["answers"].get("B4"):
        out |= {"new-ai-job"}
    return out


def repo_paths(ctx: dict[str, Any]) -> list[str]:
    """Patterns for every file this repo has: the layers' own files plus the pack's tree. `*` is one
    path segment; a trailing `/**` is everything below a folder."""
    paths = list(PACK_PATHS)
    for layer in (ROOT / "core/files.toml", ADAPTER / "files.toml"):
        data = tomllib.loads(layer.read_text())
        for entry in data.get("file", []):
            if truth(entry.get("when", "true"), ctx):
                paths.append(entry["dest"])
        for entry in data.get("tree", []):
            if truth(entry.get("when", "true"), ctx):
                paths.append(entry["dest"] + "/**")
    if not ctx["flags"]["has_ui"]:
        paths = [p for p in paths if not p.startswith(_UI_ONLY)]
    if not ctx["flags"]["has_db"]:
        paths = [p for p in paths if not p.startswith(_DB_ONLY)]
    if ctx["flags"]["has_ai"]:
        paths += ["docs/research/*", "backend/modules/ai/*", "tools/guard/wrappers/prompt_live.py"]
    if ctx["answers"].get("C2") != "person":
        paths.append("tools/guard/wrappers/merge.py")  # plan 04 T6: only when an agent may merge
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


_PATH_SUFFIX = (".md", ".toml", ".py", ".json", ".yml", ".ts", ".sh")


def code_spans(text: str) -> list[str]:
    """The text of every `code span` outside fenced blocks."""
    text = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)
    return re.findall(r"`([^`\n]+)`", text)


def named_paths(text: str) -> set[str]:
    """Path-looking words in backticks, also inside a command (`python tools/x.py <path>`): a
    folder or a known file type, never a placeholder, a flag, an assignment or a URL."""
    out = set()
    for span in code_spans(text):
        for s in span.split():
            if s.startswith(("http", "-", "$", "{", "#", "<")) or "(" in s or "=" in s or "|" in s:
                continue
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
