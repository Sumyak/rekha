"""Level 3, the rulebook: AGENTS.md and docs/facts.md, which every session reads first, are short and true.

The checks' own code (tools/checks/doc_fresh.py) says what is wrong in an AGENTS.md; this area adds what that code
leaves out (a rule line written twice) and reads docs/facts.md against its limits (R050). Written by Rekha; standard
library only.
"""

from __future__ import annotations

import re

from health.model import Finding
from health.registry import check
from health.repo import RERENDER, Repo, RepoFileError

AREA = "rulebook"
AGENTS, FACTS = "AGENTS.md", "docs/facts.md"
DOC_FRESH = "tools/checks/doc_fresh.py"
MAX_LINES = 100  # an AGENTS.md stays under this many
FACTS_LINES, FACTS_CHARS = 40, 4000
HEADINGS = (
    "Product",
    "Decides",
    "Merge",
    "Stage",
    "Level",
    "Ask first",
    "Reviewers",
    "Limits",
    "Production data",
    "Never",
)
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")


def _fail(id_: str, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 3, "fail", what, where, fix)


@check("rulebook.agents-md", AREA, 3)
def agents_md(repo: Repo) -> list[Finding]:
    """Each AGENTS.md is under 100 lines, names only paths and commands that exist, and says each thing once."""
    id_ = "rulebook.agents-md"
    if not (repo.root / AGENTS).is_file():
        raise RepoFileError(AGENTS, f"{AGENTS} is missing, so a session starts without the repo's rules", _back(AGENTS))
    tool = repo.tool(DOC_FRESH)
    every = tool.checklib.all_files(repo.root)
    names, make = {f.rsplit("/", 1)[-1] for f in every}, tool.make_targets(repo.root)
    limits = {"max_lines": MAX_LINES, "allow_missing": []}
    out: list[Finding] = []
    for rel in (f for f in every if f == AGENTS or f.endswith(f"/{AGENTS}")):
        for line, what, fix in tool.agents_problems(rel, repo.root, limits, names, make):
            out.append(_fail(id_, what, f"{rel}:{line}" if line else rel, fix))
        out += [
            _fail(
                id_,
                f"line {n} says again what line {first} says",
                f"{rel}:{n}",
                "keep one of the two lines",
            )
            for first, n in _repeated((repo.root / rel).read_text(encoding="utf-8", errors="replace"))
        ]
    return out


def _repeated(text: str) -> list[tuple[int, int]]:
    """(first line, line) of each list item written before, its spacing, case and last stop aside."""
    seen: dict[str, int] = {}
    out: list[tuple[int, int]] = []
    for n, line in enumerate(text.splitlines(), 1):
        if m := _ITEM.match(line):
            said = " ".join(m.group(1).lower().split()).rstrip(".")
            if said in seen:
                out.append((seen[said], n))
            else:
                seen[said] = n
    return out


@check("rulebook.facts", AREA, 3)
def facts(repo: Repo) -> list[Finding]:
    """docs/facts.md is there, within its limits, with its ten headings (R050)."""
    id_ = "rulebook.facts"
    try:
        text = (repo.root / FACTS).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RepoFileError(FACTS, f"{FACTS} is missing: who decides, and what is never done", _back(FACTS)) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise RepoFileError(FACTS, f"{FACTS} can't be read ({exc})", _back(FACTS)) from None
    out: list[Finding] = []
    shorter = "shorten the answers it is made from and render again (`rekha render`): every session reads all of it"
    lines = len(text.splitlines())
    if lines > FACTS_LINES:
        out.append(_fail(id_, f"it is {lines} lines long, and {FACTS_LINES} is the most", FACTS, shorter))
    if len(text) > FACTS_CHARS:
        out.append(_fail(id_, f"it is {len(text):,} characters long, and {FACTS_CHARS:,} is the most", FACTS, shorter))
    there = re.findall(r"^## (.+?)\s*$", text, re.M)
    missing = [h for h in HEADINGS if h not in there]
    if missing:
        listed = ", ".join(f"“{h}”" for h in missing)
        what = f"its heading{'s' if len(missing) > 1 else ''} {listed} {'are' if len(missing) > 1 else 'is'} missing"
        out.append(_fail(id_, what, FACTS, _back(FACTS)))
    return out


def _back(rel: str) -> str:
    return RERENDER.format(path=rel)
