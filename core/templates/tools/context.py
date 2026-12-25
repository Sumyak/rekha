#!/usr/bin/env python3
"""What applies to a change, computed when it is asked for (plan 08 T4 and T5). Nothing it prints is stored.

    make context                                   the modules, for a task that doesn't know its module yet
    make context MODULE=orders                     what applies to the module, in three tiers
    make context MODULE=orders FEATURE=cancel_order    the same, with that feature's decisions in full, first
    make context CHANGED=1                         the impact of the current change (and a snapshot for reviewers)
    make context CHECK=1                           whether that snapshot is still the change's
    … ALL=1                                        no budget;  TODAY=2027-03-02  the date exceptions expire by

The three tiers: MUST READ (never cut: the spec page, the rules that name the module, the rules its kinds of
change bring, its exceptions, what is unresolved, its current decisions, its public API), LIKELY AFFECTED (who
calls it, its ways in, events, tests, plans) and FURTHER READING (paths and counts). A view keeps to 120 lines
and 8,000 characters (CHANGED=1: 150 lines and 10,000): the other tiers are cut to counts, longest first, and
the last block says what was left out and the command that shows it. When Must read alone is longer, or the
view is still over with everything else cut, Must read is printed whole and the first line says so (in the
impact report: the line after the header and the summary, which stay first for CHECK=1 and the reviewers).
The owner's words and a rule's text are never shortened; a rule over 300 characters is printed as its id and a
required link. A name is printed, never obeyed: a newline, an escape or a direction mark in a file's name (or
in anything else read from the repo) is shown as text, so no name can add a line to a view.

A decision's status counts what is merged too: a decision on origin/main (or the local main) that this branch
doesn't have still replaces the ones it names, as the guard reads them. Decisions about the repo (`Modules:
repo`) are never in a module view: they are setup facts. Written by Rekha; standard library only. It writes
nothing, except CHANGED=1's snapshot under .rekha/logs/ (git-ignored; never through a link). CHECK=1 says
stale when the change, the base or the head moved, and when the snapshot's own text was edited.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

sys.dont_write_bytecode = True  # it writes nothing: no __pycache__ beside the scripts it loads
TOOLS = Path(__file__).resolve().parent
VIEW_BUDGET = (120, 8000)
CHANGED_BUDGET = (150, 10000)
LONG_RULE = 300
SPEC = "docs/spec/{module}.md"
FACTS = "docs/facts.md"
PARKED = "docs/parked.md"
PLANS = "docs/plans/active"
DONE_PLANS = "docs/plans/done"
HANDOFFS = "docs/handoffs"
LOGS = ".rekha/logs"
PR_LIMIT = 400  # changed lines, generated files left out: the task skill's number when docs/facts.md has none
SHARED = (
    "backend/modules/core/",
    "architecture/",
    "tools/",
    "backend/config/",
    "frontend/src/shared/",
    "frontend/src/app/routes/",
    "frontend/src/routes/",
    ".github/",
)
SHARED_FILES = (
    "Makefile",
    "docker-compose.yml",
    "pyproject.toml",
    "uv.lock",  # a dependency that moved is everyone's, with or without a line in pyproject.toml
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "renovate.json",
    "frontend/package.json",
    "frontend/src/app/nav.ts",
    "frontend/src/shared/roles.ts",
)
CI_LINE = (
    "CI is configured to run `make verify` and `make e2e` in full, whatever this says. Whether it has run: "
    "`make health`."
)


def _load(name: str) -> ModuleType:
    """A sibling tool script (decision.py, change.py, context_stack.py), loaded by its path."""
    if f"rekha_context_{name}" in sys.modules:
        return sys.modules[f"rekha_context_{name}"]
    spec = importlib.util.spec_from_file_location(f"rekha_context_{name}", TOOLS / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"rekha_context_{name}"] = module
    spec.loader.exec_module(module)
    return module


# --- what the repo holds, read once per run ---------------------------------------------------------------------------


class Repo:
    def __init__(self, root: Path, today: datetime.date):
        self.root = root
        self.today = today
        self.stack = _load("context_stack")
        self.decision = _load("decision")
        self._cache: dict[str, Any] = {}

    def _get(self, key: str, make: Any) -> Any:
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    @property
    def layers(self) -> dict[str, Any]:
        return self._get("layers", lambda: self.stack.layers(self.root))

    @property
    def modules(self) -> list[str]:
        return self._get("modules", lambda: self.stack.modules(self.root))

    @property
    def at_stake(self) -> bool:
        """Whether something is at stake (docs/facts.md), so each behaviour rule is tested through every way in."""

        def read() -> bool:
            try:
                return "**What is at stake now:** nothing" not in (self.root / FACTS).read_text(encoding="utf-8")
            except OSError:
                return True

        return self._get("at_stake", read)

    @property
    def rules(self) -> dict[str, Any]:
        return self._get("rules", lambda: self.stack.rules(self.root))

    @property
    def rule_ids(self) -> set[str]:
        return {r["id"] for r in self.rules["rules"]}

    @property
    def rule_tests(self) -> dict[str, Any]:
        return self._get("rule_tests", lambda: self.stack.rule_tests(self.root))

    @property
    def decisions(self) -> tuple[list[Any], dict[str, str], str | None]:
        """(every decision here and only on main, {id: status}, why main couldn't be read)."""

        def read() -> tuple[list[Any], dict[str, str], str | None]:
            local = self.decision.load_all(self.root)
            merged, problem = self.decision.merged(self.root)
            every = [*local, *merged]
            return every, self.decision.status(every), problem

        return self._get("decisions", read)

    @property
    def python_files(self) -> list[Path]:
        return self._get("python_files", lambda: self.stack.python_files(self.root))

    def links(self, module: str) -> list[Any]:
        return self._get(f"links:{module}", lambda: self.stack.links_to(self.root, module, self.python_files))

    def ways(self, module: str) -> list[Any]:
        return self._get(f"ways:{module}", lambda: self.stack.other_ways(self.root, module))

    @property
    def endpoints(self) -> list[Any]:
        return self._get("endpoints", lambda: self.stack.endpoints(self.root))

    def features(self, module: str) -> list[str]:
        return self._get(f"features:{module}", lambda: self.stack.features(self.root, module))

    def current(self, module: str) -> list[Any]:
        """The module's current decisions, newest first."""
        every, status, _ = self.decisions
        mine = [d for d in every if module in d.modules and status.get(d.id) == "current"]
        return sorted(mine, key=lambda d: (-int(d.id or 0), d.file))

    def replaced(self, module: str) -> list[Any]:
        every, status, _ = self.decisions
        return sorted(
            (d for d in every if module in d.modules and status.get(d.id, "current") != "current"),
            key=lambda d: (-int(d.id or 0), d.file),
        )

    def rules_for(self, module: str) -> list[dict[str, Any]]:
        return self.stack.rules_for(self.root, module, self.rules["rules"])

    def ways_in(self, module: str) -> list[str]:
        return self._get(f"ways_in:{module}", lambda: self.stack.ways_in(self.root, module))


# --- small helpers -------------------------------------------------------------------------------------------------


# What a printed line may not hold: control characters (a newline, a tab, an escape), the line and paragraph
# separators, the marks that reorder text, and the halves a file name that isn't UTF-8 decodes to. Joiners and
# every script stay: people write decisions and purposes in their own language.
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_SHORT = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def plain(line: str) -> str:
    """One printed line, with every character that could start a line, move the cursor or reorder the text
    written out (`\\n`, `\\x1b`, `\\u202e`). Each view is a list of lines and each goes through here, so a file
    named "x<newline>MUST READ" stays one line of text."""

    def written(m: re.Match[str]) -> str:
        char = m.group()
        return _SHORT.get(char) or (f"\\x{ord(char):02x}" if ord(char) < 0x100 else f"\\u{ord(char):04x}")

    return _UNSAFE.sub(written, line)


def _is_test(path: str) -> bool:
    """A test file, a test folder's helper or a conftest: it shows who a change may break, never how the
    product runs."""
    name = path.rsplit("/", 1)[-1]
    return "/tests/" in f"/{path}" or name.startswith("test_") or name == "conftest.py"


def _spec_lines(root: Path, module: str) -> list[str] | None:
    """The module spec page's lines, a list marker and bold stripped; None when there is no page."""
    try:
        text = (root / SPEC.format(module=module)).read_text(encoding="utf-8")
    except OSError:
        return None
    return [re.sub(r"^\s*(?:[-*]\s+)?", "", line).replace("**", "").strip() for line in text.splitlines()]


def purpose(root: Path, module: str) -> str | None:
    """The spec page's labelled `Purpose:` line (R070 3c), whole: the purpose's only home, so it is printed as
    written (cutting it at the first full stop made "Takes payments, e.g." of a real one). None when the line is
    missing or says `unknown`; never a guess from the page's first sentence or the module's AGENTS.md."""
    for line in _spec_lines(root, module) or []:
        if line.startswith("Purpose:"):
            said = " ".join(line.removeprefix("Purpose:").split())
            if not said or said.rstrip(".").lower() == "unknown":
                return None
            return said
    return None


# The spec page's first-flow labels (R070 3b), in both spellings: plan 08's ("Takes part (confirmed)", "Possibly
# involved (unconfirmed)") and the render's ("Takes part in the first flow (confirmed in the interview), which
# starts in `orders`…", "Possibly involved in the first flow (unconfirmed: the flow's words mention it), …").
# Any other line about the flow is never read, "… this module's part in it is unknown" and a line that says a
# module is outside it included: a word in the flow's text can't rule a module out.
FLOW_LABELS = (
    ("start", re.compile(r"Starts the first flow\b", re.IGNORECASE)),
    ("confirmed", re.compile(r"Takes part(?: in the first flow)? \(confirmed\b[^()]*\)", re.IGNORECASE)),
    ("hint", re.compile(r"Possibly involved(?: in the first flow)? \(unconfirmed\b[^()]*\)", re.IGNORECASE)),
)


def flow_label(root: Path, module: str) -> tuple[str, str] | None:
    """(start | confirmed | hint, what follows the label) from the module's spec page, the strongest first."""
    found: dict[str, str] = {}
    for line in _spec_lines(root, module) or []:
        for kind, label in FLOW_LABELS:
            if kind not in found and (m := label.match(line)):
                found[kind] = re.sub(r"^which\s+", "", line[m.end() :].lstrip(":, ").strip())
    return next(((kind, found[kind]) for kind, _ in FLOW_LABELS if kind in found), None)


def additions(root: Path, module: str) -> int | None:
    """How many lines the spec page's `## Additions` section holds; None when there is no spec page."""
    try:
        text = (root / SPEC.format(module=module)).read_text(encoding="utf-8")
    except OSError:
        return None
    part = text.split("## Additions", 1)
    if len(part) < 2:
        return 0
    body = part[1].split("\n## ", 1)[0]
    return sum(1 for line in body.splitlines() if line.startswith(("- ", "* ")) or re.match(r"^\d+\. ", line))


def plans(root: Path, folder: str = PLANS) -> list[dict[str, Any]]:
    """Each plan file in `folder`: {path, modules, features, next}."""
    out = []
    for path in sorted((root / folder).glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        tags = dict(re.findall(r"^- ([A-Za-z ]+):[ \t]*(.*)$", text, re.MULTILINE))
        out.append(
            {
                "path": path.relative_to(root).as_posix(),
                "modules": [m.strip() for m in tags.get("Modules", "").split(",") if m.strip()],
                "features": [f.strip() for f in tags.get("Features", "").split(",") if f.strip()],
                "next": tags.get("Next step", "").strip(),
            }
        )
    return out


def handoffs(root: Path) -> list[dict[str, Any]]:
    """The open handoff notes: a `- Status: open` line (plan 08 T10's four lines)."""
    out = []
    for path in sorted((root / HANDOFFS).glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if re.search(r"^- Status:[ \t]*open\b", text, re.MULTILINE):
            nxt = re.search(r"^- Next step:[ \t]*(.*)$", text, re.MULTILINE)
            out.append({"path": path.relative_to(root).as_posix(), "next": nxt.group(1).strip() if nxt else ""})
    return out


def parked(root: Path, ids: set[str]) -> list[str]:
    """`docs/parked.md` lines naming one of `ids`: "docs/parked.md:12 names 0147: <the line>"."""
    try:
        lines = (root / PARKED).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for n, line in enumerate(lines, 1):
        named = sorted({i for i in re.findall(r"(?<![0-9])([0-9]{4,})(?![0-9])", line) if i in ids})
        if named:
            text = " ".join(cell.strip() for cell in line.strip().strip("|").split("|") if cell.strip())
            out.append(f"{PARKED}:{n} names {', '.join(named)}: {text}")
    return out


def rule_text(rule: dict[str, Any]) -> str:
    text = str(rule["text"])
    return text if len(text) <= LONG_RULE else f"a long rule. Read it whole: {rule['anchor']} (required)"


def _cell(text: str, width: int) -> str:
    return text + " " * max(1, width - len(text))


# --- the budget -------------------------------------------------------------------------------------------------------


class Block:
    """A block of the second or third tier: its full lines, the count lines that stand in for it when it is cut,
    and what the `Left out:` line says about it."""

    def __init__(self, lines: list[str], counts: list[str], what: str):
        self.lines, self.counts, self.what, self.cut = lines, counts, what, False

    def shown(self) -> list[str]:
        return self.counts if self.cut else self.lines


def fit(
    head: list[str],
    must: list[str],
    tiers: list[tuple[str, list[Block]]],
    budget: tuple[int, int] | None,
    left_out: list[str],
    all_of_it: str,
    before: list[Block] | None = None,
    over_first: bool = True,
) -> list[str]:
    """The view, cut to `budget` (lines, characters): Must read whole, the other blocks (`before` it, and the
    tiers after it) cut to their counts, longest first, until it fits. The last line says what was left out,
    and how to see it. When it is still over with every block cut, a line says so and why, truly: first of all
    (`over_first`), or after `head` (the impact report, whose header stays the first line)."""
    first = before or []

    def render(over: str | None) -> list[str]:
        top = ([over, *head] if over_first else [*head, over]) if over else head
        out = top + [line for b in first for line in b.shown()] + must
        for title, blocks in tiers:
            body = [line for b in blocks for line in b.shown()]
            if body:
                out += ["", title, *body] if title else body
        cut = [b.what for b in [*first, *(b for _, blocks in tiers for b in blocks)] if b.cut and b.what]
        said = [*left_out, *cut]
        out += ["", f"Left out: {'; '.join(said)}. All of it: {all_of_it}" if said else "Left out: nothing."]
        return out

    def size(rows: list[str]) -> tuple[int, int]:
        return len(rows), sum(len(x) + 1 for x in rows)

    if budget is None:
        return render(None)
    lines, chars = budget
    out = render(None)
    blocks = sorted([*first, *(b for _, bs in tiers for b in bs)], key=lambda b: -sum(len(x) + 1 for x in b.lines))
    for block in blocks:
        if size(out)[0] <= lines and size(out)[1] <= chars:
            return out
        if block.lines != block.counts:
            block.cut = True
            out = render(None)
    if size(out)[0] <= lines and size(out)[1] <= chars:
        return out
    # Every block is down to its counts and the view is still over: Must read is never cut, so say it.
    read = [line for line in must if line]  # the block as printed, its title included
    n, c = size(read)
    if n > lines:
        over = f"Must read is {n} lines: over the budget of {lines}. It is printed whole."
    elif c > chars:
        over = f"Must read is {c:,} characters: over the budget of {chars:,}. It is printed whole."
    else:
        total, total_chars = size(render("x" * 150))
        now = f"{total} lines" if total > lines else f"about {total_chars:,} characters"
        limit = f"{lines}" if total > lines else f"{chars:,} characters"
        over = (
            f"Must read is {n} lines: with everything else cut to counts this view is {now}, over the budget of "
            f"{limit}. It is printed whole."
        )
    return render(over)


# --- the module list --------------------------------------------------------------------------------------------------


def module_list(repo: Repo) -> list[str]:
    rows = [("MODULE", "LAYER", "PURPOSE", "PUBLIC API", "RULES", "DECISIONS")]
    layer_rows: list[list[str]] = repo.layers["layers"]
    critical = set(repo.layers["critical"])
    for module in repo.modules:
        index = next((i for i, row in enumerate(layer_rows, 1) if module in row), None)
        layer = f"{index} of {len(layer_rows)}" if index else "not in the map"
        if module in critical:
            layer += " · crit"
        said = purpose(repo.root, module) or f"unknown (no Purpose: line in {SPEC.format(module=module)})"
        names = [str(n["name"]) for n in repo.stack.public_api(repo.root, module)]
        api = ", ".join(names[:3]) + (f" +{len(names) - 3} more" if len(names) > 3 else "") if names else "none yet"
        rows.append((module, layer, said, api, str(len(repo.rules_for(module))), str(len(repo.current(module)))))
    widths = [max(len(r[i]) for r in rows) + 2 for i in range(5)]
    out = ["".join(_cell(r[i], widths[i]) for i in range(5)) + r[5] for r in rows]
    work = [f'{p["path"]} (next: "{p["next"]}")' if p["next"] else p["path"] for p in plans(repo.root)]
    work += [f"{h['path']} (open)" for h in handoffs(repo.root)]
    out += ["", "Open work: " + (" · ".join(work) if work else "none (no active plan, no open handoff)")]
    out += ["Next: make context MODULE=<name>"]
    return out


# --- the module view --------------------------------------------------------------------------------------------------


def header(repo: Repo, module: str) -> str:
    layer_rows: list[list[str]] = repo.layers["layers"]
    index = next((i for i, row in enumerate(layer_rows, 1) if module in row), None)
    parts = [module, f"layer {index} of {len(layer_rows)}" if index else "not in architecture/layers.toml"]
    if module in repo.layers["critical"]:
        parts.append("critical")
    below = [m for row in layer_rows[index:] for m in row] if index else []
    parts.append("may call: " + (", ".join(below) if below else "none"))
    callers = sorted(
        {m for link in repo.links(module) if link.sure and (m := repo.stack.module_of(repo.root, link.path))}
    )
    parts.append("called by: " + (", ".join(callers) if callers else "none"))
    return " · ".join(parts)


def flow_line(repo: Repo, module: str) -> str | None:
    """Where the module stands in the first flow (R070 3b, 3c): where it starts; a part the interview confirmed or
    the code shows (the starting module's own code calls the module's public API, or sends an event it hears:
    a test of it, another module's call, the module calling the start, and a name in a string are not evidence);
    else a word match, unconfirmed. Nothing for a module with no evidence, critical or not: no module is said to
    be outside."""
    label = flow_label(repo.root, module)
    if label and label[0] == "start":
        return "First flow: starts here"
    if label and label[0] == "confirmed":
        return "First flow: takes part (confirmed in the interview)"
    starts = [m for m in repo.modules if m != module and (f := flow_label(repo.root, m)) and f[0] == "start"]
    for start in starts:
        calls = sorted(
            (
                link
                for link in repo.links(module)
                if link.sure and not _is_test(link.path) and repo.stack.module_of(repo.root, link.path) == start
            ),
            key=lambda link: (link.path, link.line),
        )
        if calls:
            first = calls[0]
            where = f"{first.path}:{first.line}"
            return f"First flow: takes part (confirmed by code: {start} calls {module}.{first.name} at {where})"
        heard = {w.name: w for w in repo.ways(module) if w.kind == "event"}
        for event, path, line in _sent(repo, start):
            if event in heard:
                return (
                    f"First flow: takes part (confirmed by code: {start} sends {event} at {path}:{line}, "
                    f"heard at {heard[event].file}:{heard[event].line})"
                )
    if label and label[0] == "hint":
        return "First flow: possibly involved (unconfirmed)" + (f": {label[1]}" if label[1] else "")
    return None


def setup_line(root: Path) -> str:
    if (root / FACTS).exists():
        return f"Setup facts: {FACTS} (already loaded)"
    return "Setup facts: AGENTS.md (already loaded); decisions about the repo (Modules: repo) aren't listed here"


def rule_lines(repo: Repo, module: str, rules: list[dict[str, Any]]) -> list[str]:
    tables = repo.rule_tests["tables"]
    wired = repo.rule_tests["wired"]
    at_stake = repo.at_stake
    width = max((len(str(r["id"])) for r in rules), default=8) + 2
    column = min(max((len(rule_text(r)) for r in rules), default=0), 70) + 2
    out = []
    for rule in rules:
        text = rule_text(rule)
        state = rule["state"]
        notes: list[str] = []
        if state == "pending":
            status = "PENDING: nothing enforces it yet"
            if rule["module"]:
                notes.append("activate it when your change adds a way in it applies to: add-check skill")
            elif rule["waiting"]:
                notes.append(f"it switches on once {', '.join(rule['waiting'])} is written: add-check skill")
        elif state == "prose-only":
            status = "prose only: the review reads it"
        elif rule["module"]:
            slug = str(rule["id"]).lower().replace("-", "_")
            has_table = any(not problems for path, problems in tables.get(slug, []) if f"/modules/{module}/" in path)
            status = f"table {'yes' if has_table else 'NO'}"
            if at_stake:
                status += f" · wired {'yes' if _wired(rule, wired) else 'NO'}"
        elif rule["waiting"]:
            status = f"active; still waiting for: {', '.join(rule['waiting'])}"
        else:
            status = ""
        if at_stake and rule["module"] == module:
            named = set(rule["entry_points"] or []) | set(rule["not_applicable"])
            missing = [w for w in repo.ways_in(module) if w not in named]
            if missing:
                notes.append("not in Entry points (?): " + ", ".join(w.replace(":", " ", 1) for w in missing))
        line = f"  {_cell(str(rule['id']), width)}{text}"
        out.append(f"  {_cell(str(rule['id']), width)}{_cell(text, column)}{status}" if status else line)
        out += [f"  {' ' * width}{note}" for note in notes]
    return out


def _wired(rule: dict[str, Any], wired: list[tuple[str, str, str, str, list[str]]]) -> bool:
    entries = rule["entry_points"] or []
    if not entries:
        return False
    cases = ("blocked", "allowed") if rule["no_boundary"] else ("blocked", "allowed", "boundary")
    good = {(entry, case) for r, entry, case, _, problems in wired if r == rule["id"] and not problems}
    return all((entry, case) in good for entry in entries for case in cases)


def kind_lines(repo: Repo, paths: list[str]) -> list[str]:
    """The kinds of change these files show, with the rules each brings (at most eight lines)."""
    present = repo.rule_ids
    rows = []
    for kind in repo.stack.kinds(repo.root, present):
        seen = [p for p in paths if repo.stack.kind_seen(repo.root, kind, p)]
        if not seen:
            continue
        ids = list(kind["rules"])
        if kind.get("nevers"):
            for path in seen:
                ids += [i for i in repo.stack.nevers_naming(repo.rules["rules"], path, repo.root) if i not in ids]
        if ids:
            rows.append((str(kind["name"]), ", ".join(ids), str(kind.get("says", ""))))
    if not rows:
        return []
    w1, w2 = max(len(r[0]) for r in rows) + 2, max(len(r[1]) for r in rows) + 2
    return ["Also applies, by kind of change"] + [f"  {_cell(a, w1)}{_cell(b, w2)}{c}" for a, b, c in rows[:8]]


def exception_lines(repo: Repo, module: str, only_expired: bool = False) -> list[str]:
    every, _, _ = repo.decisions
    tagged = {d.id for d in every if module in d.modules}
    rows = []
    for e in repo.stack.exceptions(repo.root, repo.today):
        mine = (e["path"] or "").startswith(f"backend/modules/{module}/") or e["decision"] in tagged
        if not mine or (only_expired and not e["expired"]):
            continue
        when = f"EXPIRED {e['expires']}: the check is red again" if e["expired"] else f"until {e['expires']}"
        rows.append(f'  {e["rule"]}  {e["target"]}  "{e["reason"]}"  {when}  decision {e["decision"]}')
    return [f"Exceptions ({len(rows)})", *rows] if rows else []


def unresolved_lines(repo: Repo, module: str) -> list[str]:
    rows = []
    _, _, problem = repo.decisions
    if problem:
        rows.append(f"  {problem}: the decisions' statuses below are this branch's only")
    if repo.rules["problem"]:
        rows.append(f"  docs/rules.md doesn't read ({repo.rules['problem']}): make verify names the line")
    current = repo.current(module)
    for d in sorted(current, key=lambda d: int(d.id or 0)):
        for rule in d.rules:
            if rule not in repo.rule_ids and repo.rules["rules"]:
                rows.append(f"  {d.id} cites {rule}, which docs/rules.md doesn't have")
    rows += [f"  {line}" for line in parked(repo.root, {d.id for d in current})]
    return [f"Unresolved ({len(rows)}): ask the owner, don't pick", *rows] if rows else []


def _one_line(d: Any) -> str:
    line = f"  {d.id}  {d.date or '(no date)'}  {d.title}"
    if d.supersedes:
        line += f"   (replaces {', '.join(d.supersedes)})"
    if d.ref:
        line += f"   [only on {d.ref}: git merge {d.ref}]"
    return line


def _in_full(d: Any) -> list[str]:
    out = [_one_line(d), f"        The owner's words: {d.words}"]
    changed = d.changed.splitlines() or [""]
    out.append(f"        What changed: {changed[0]}")
    out += [f"          {line}" for line in changed[1:]]
    return out


def decision_lines(repo: Repo, module: str, feature: str | None, everything: bool) -> tuple[list[str], dict[str, int]]:
    """(the Must read lines, {feature: current decisions left out})."""
    current = repo.current(module)
    feats = repo.features(module)

    def of(d: Any) -> list[str]:
        return [f.split("/", 1)[1] for f in d.features if f.startswith(f"{module}/")]

    out: list[str] = []
    if feature:
        mine = [d for d in current if feature in of(d)]
        missing = "" if feature in feats else "  (no folder yet)"
        out.append(f"Decisions for {module}/{feature} ({len(mine)} current){missing}")
        for d in mine:
            out += _in_full(d)
    wide = [d for d in current if not of(d)]
    out.append(f"Decisions for all of {module} ({len(wide)} current)")
    out += [_one_line(d) for d in wide]
    others: dict[str, int] = {}
    for d in current:
        for f in of(d):
            if f != feature:
                others[f] = others.get(f, 0) + 1
    if everything:
        for f in sorted(others):
            mine = [d for d in current if f in of(d)]
            out.append(f"Decisions for {module}/{f} ({len(mine)} current)")
            out += [_one_line(d) for d in mine]
        others = {}
    return out, others


def contract_lines(repo: Repo, module: str, feature: str | None) -> list[str]:
    api = f"backend/modules/{module}/api.py"
    names = repo.stack.public_api(repo.root, module)
    out = ["Contracts"]
    if not (repo.root / api).exists():
        out.append(f"  {api}: missing")
    elif not names:
        out.append(f"  {api}: no public names yet")
    else:
        out.append(f"  {api}")
        width = max(len(str(n["signature"])) for n in names) + 4
        for n in names:
            where = ""
            if not n["sure"]:
                where = f"imported from {n['source']}"
            elif n["source"] != api:
                where = f"{n['source']}:{n['line']}"
            out.append(f"    {_cell(str(n['signature']), width)}{where}".rstrip())
    if feature:
        schemas = f"backend/modules/{module}/{feature}/schemas.py"
        if feature not in repo.features(module):
            out.append(f"  {schemas}   (no folder yet)")
        elif (repo.root / schemas).exists():
            out.append(f"  {schemas}   request and response shapes: change them, then make api")
        else:
            out.append(f"  {schemas}   (none: the feature has no request or response shapes)")
    return out


def _places(links: list[Any]) -> list[str]:
    """One `a.py:18, :44` per file, `(?)` after a file whose link is only a guess."""
    by: dict[tuple[str, bool], list[int]] = {}
    for link in links:
        by.setdefault((link.path, link.sure), []).append(link.line)
    parts = []
    for (path, sure), lines in sorted(by.items()):
        numbers = sorted(set(lines))
        text = f"{path}:{numbers[0]}" + "".join(f", :{n}" for n in numbers[1:])
        parts.append(text if sure else f"{text} (?)")
    return parts


def affected_blocks(repo: Repo, module: str, feature: str | None) -> list[Block]:
    root = repo.root
    blocks: list[Block] = []
    links = repo.links(module)
    by_name: dict[str, list[Any]] = {}
    for link in links:
        by_name.setdefault(link.name or "(a string)", []).append(link)
    width = max((len(name) for name in by_name), default=0) + 2
    rows = []
    for name, found in sorted(by_name.items()):
        for n, place in enumerate(_places(found)):
            rows.append(f"  {'callers' if n == 0 else '':<11}{_cell(name if n == 0 else '', width)}{place}")
    files = len({link.path for link in links})
    blocks.append(
        Block(
            rows,
            [f"  callers    {len(links)} uses of {len(by_name)} public names in {files} files"] if rows else [],
            f"{len(links)} callers",
        )
    )

    prefix = f"backend/modules/{module}/"
    mine = [e for e in repo.endpoints if e.file.startswith(prefix)]
    if feature:
        mine.sort(key=lambda e: (not e.file.startswith(f"{prefix}{feature}/"), e.path, e.method))
    width = max((len(f"{e.method} {e.path}") for e in mine), default=0) + 2
    rows = [f"  endpoint   {_cell(f'{e.method} {e.path}', width)}{e.file}:{e.line}" for e in mine]
    blocks.append(Block(rows, [f"  endpoints  {len(rows)}"] if rows else [], f"{len(rows)} endpoints"))

    ways = repo.ways(module)
    rows = []
    for way in ways:
        if way.kind == "event":
            senders = sorted({m for m in repo.modules for event, _, _ in _sent(repo, m) if event == way.name})
            rows.append(
                f"  event      hears {way.name}   sent by {', '.join(senders) or 'no module yet'}   "
                f"{way.file}:{way.line}"
            )
        else:
            rows.append(f"  {_cell(way.kind, 11)}{way.name}   {way.file}:{way.line}")
    for event, path, line in _sent(repo, module):
        hearers = sorted({m for m in repo.modules for w in repo.ways(m) if w.kind == "event" and w.name == event})
        rows.append(f"  event      sends {event}   heard by {', '.join(hearers) or 'no module yet'}   {path}:{line}")
    flows = sorted(p.relative_to(root).as_posix() for p in (root / "backend/modules" / module).rglob("workflow.py"))
    rows += [f"  flow       {path}" for path in flows]
    blocks.append(
        Block(
            rows,
            [f"  jobs, events, commands and flows  {len(rows)}"] if rows else [],
            f"{len(rows)} jobs, events and flows",
        )
    )

    screens = repo.stack.screens_of(root, module)
    rows = [f"  screens    make screens NAME=<screen> lists a screen's links ({', '.join(screens)})"] if screens else []
    blocks.append(Block(rows, rows, ""))

    tests = repo.stack.tests_of(root, module)
    if feature:
        tests.sort(key=lambda t: not t[0].startswith(f"{prefix}{feature}/"))
    rows = [f"  tests      {path} ({count} file{'' if count == 1 else 's'})" for path, count in tests]
    blocks.append(Block(rows, [f"  tests      {len(rows)} test folders"] if rows else [], f"{len(rows)} test folders"))

    mine_plans = [
        p for p in plans(root) if module in p["modules"] or any(f.startswith(f"{module}/") for f in p["features"])
    ]
    rows = [f'  plan       {p["path"]}   next: "{p["next"]}"' for p in mine_plans]
    blocks.append(Block(rows, [f"  plans      {len(rows)}"] if rows else [], f"{len(rows)} plans"))
    return blocks


def _sent(repo: Repo, module: str) -> list[tuple[str, str, int]]:
    return repo._get(f"sent:{module}", lambda: repo.stack.events_sent(repo.root, module))


def further_blocks(repo: Repo, module: str, others: dict[str, int]) -> list[Block]:
    root = repo.root
    blocks = []
    agents = f"backend/modules/{module}/AGENTS.md"
    if (root / agents).exists():
        blocks.append(Block([f"  {agents} (traps)"], [f"  {agents} (traps)"], ""))
    replaced = repo.replaced(module)
    if replaced:
        ids = ", ".join(d.id for d in replaced)
        blocks.append(
            Block(
                [f"  replaced decisions: {ids}"],
                [f"  replaced decisions: {len(replaced)}"],
                f"{len(replaced)} replaced decisions",
            )
        )
    if others:
        text = ", ".join(f"{f} {n}" for f, n in sorted(others.items()))
        blocks.append(
            Block(
                [f"  other features' decisions: {text} (make context MODULE={module} FEATURE=<name>)"],
                [f"  other features' decisions: {sum(others.values())}"],
                "",
            )
        )
    done = [p["path"] for p in plans(root, DONE_PLANS) if module in p["modules"]]
    if done:
        blocks.append(
            Block(
                [f"  finished plans: {', '.join(done)}"],
                [f"  finished plans: {len(done)}"],
                f"{len(done)} finished plans",
            )
        )
    return blocks


def module_view(repo: Repo, module: str, feature: str | None, everything: bool) -> list[str]:
    root = repo.root
    rules = repo.rules_for(module)
    count = additions(root, module)
    spec = SPEC.format(module=module)
    must = ["", "MUST READ"]
    must.append(
        f"Spec: {spec} (what it does today; {count} additions)"
        if count is not None
        else f"Spec: {spec} (missing: write it before the code)"
    )
    if rules:
        must.append(f"Rules ({len(rules)} for this module; {len(repo.rules['rules'])} repo-wide: docs/rules.md)")
        must += rule_lines(repo, module, rules)
    else:
        must.append(f"Rules: none name this module ({len(repo.rules['rules'])} repo-wide: docs/rules.md)")
    paths = [
        p.relative_to(root).as_posix()
        for p in sorted((root / "backend/modules" / module).rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    ]
    paths += [f"{s}/x" for s in repo.stack.screens_of(root, module)]
    must += kind_lines(repo, paths)
    must += exception_lines(repo, module)
    must += unresolved_lines(repo, module)
    decided, others = decision_lines(repo, module, feature, everything)
    must += decided
    must += contract_lines(repo, module, feature)
    flow = flow_line(repo, module)
    head = [header(repo, module), setup_line(root), *([flow] if flow else [])]
    tiers = [
        ("LIKELY AFFECTED", affected_blocks(repo, module, feature)),
        ("FURTHER READING", further_blocks(repo, module, others)),
    ]
    left = []
    if others and not everything:
        count, feats = sum(others.values()), len(others)
        left.append(f"{count} decision{'s' * (count != 1)} of {feats} other feature{'s' * (feats != 1)}")
    where = f"make context MODULE={module}" + (f" FEATURE={feature}" if feature else "") + " ALL=1"
    return fit(head, must, tiers, None if everything else VIEW_BUDGET, left, where)


# --- the impact report (T5) -------------------------------------------------------------------------------------------


def _generated(repo: Repo, path: str) -> bool:
    return any(
        fnmatch.fnmatchcase(path, g) or path.startswith(g.rstrip("*").rstrip("/") + "/") and g.endswith("/**")
        for g in repo.stack.generated(repo.root)
    )


def pr_limit(root: Path) -> tuple[int, str]:
    try:
        text = (root / FACTS).read_text(encoding="utf-8")
    except OSError:
        text = ""
    limits = text.split("## Limits", 1)[1].split("\n## ", 1)[0] if "## Limits" in text else ""
    m = re.search(r"(?i)PR size[^0-9\n]*([0-9][0-9,]*)", limits) or re.search(r"([0-9][0-9,]*) changed lines", limits)
    if m:
        return int(m.group(1).replace(",", "")), f"{FACTS} › Limits"
    return PR_LIMIT, f"the task skill's {PR_LIMIT}: {FACTS} › Limits names none"


def verify_level(repo: Repo, changed: list[Any], lines: int) -> tuple[str, list[str]]:
    """(make verify-fast | make verify | make verify-full, why) by section 08's ladder."""
    limit, source = pr_limit(repo.root)
    if lines > limit:
        return "make verify-full", [f"a big change: {lines} changed lines, over the limit of {limit} ({source})"]
    why = []
    paths = [c.path for c in changed] + [c.old_path for c in changed if c.old_path]
    shared = sorted(
        {
            p
            for p in paths
            if p.startswith(SHARED) or p in SHARED_FILES or re.fullmatch(r"backend/modules/[^/]+/api\.py", p)
        }
    )
    if shared:
        why.append(
            "shared code changed ("
            + ", ".join(shared[:3])
            + (f" +{len(shared) - 3} more" if len(shared) > 3 else "")
            + ")"
        )
    migrations = sorted(p for p in paths if re.fullmatch(r"backend/modules/[^/]+/migrations/(?!__init__)[^/]+\.py", p))
    if migrations:
        why.append("a migration changed (" + ", ".join(migrations[:3]) + ")")
    critical = sorted({m for p in paths if (m := repo.stack.module_of(repo.root, p)) in repo.layers["critical"]})
    if critical:
        why.append("a critical module changed (" + ", ".join(critical) + ")")
    if why:
        return "make verify", why
    return "make verify-fast", ["no shared code, no migration, no critical module, and a small change"]


def changed_report(repo: Repo, everything: bool) -> tuple[list[str], str, list[str]]:
    """(the report's lines, its header, the per-path entries the snapshot keeps)."""
    change = _load("change")
    root = repo.root
    if not change.is_repo(root):
        return ["Not a git repository: there is no change to report. Run it inside the repo."], "", []
    base = change.base(root)
    found = change.changes(root, base)
    head_sha = change.head(root)
    print_base = f"{base.sha[:7]} ({base.label})" if base.sha else base.label
    top = f"Base: {print_base} · Head: {head_sha[:7] or 'none'} · Change: {change.fingerprint(root, found)}"
    entries = change.entries(root, found)
    if not found and base.problem:  # not "nothing changed": the branch's own commits can't be seen
        return [top, "Context: not known", "", base.problem, CI_LINE], "", entries
    if not found:
        return [top, "Context: nothing changed", "", f"Nothing differs from {print_base}.", CI_LINE], top, entries
    generated = [c for c in found if _generated(repo, c.path)]
    listed = [c for c in found if c not in generated]
    lines = change.lines_changed(root, base, found, {c.path for c in generated})
    level, why = verify_level(repo, listed, lines)
    touched: list[str] = []
    for c in found:
        for path in (c.path, c.old_path):
            if path and (m := repo.stack.module_of(root, path)) and m not in touched:
                touched.append(m)
    touched.sort(key=lambda m: repo.modules.index(m) if m in repo.modules else len(repo.modules))
    summary = (
        ", ".join(f"{m} ({len(repo.rules_for(m))} rules, {len(repo.current(m))} decisions)" for m in touched)
        or "no module"
    )
    out_head = [top, f"Context: {summary} · {level.removeprefix('make ')}", *([base.problem] if base.problem else [])]

    # Changed files, by module
    groups: dict[str, list[str]] = {}
    for c in listed:
        module = (
            repo.stack.module_of(root, c.path)
            or (repo.stack.module_of(root, c.old_path) if c.old_path else None)
            or "other"
        )
        what = {"D": " (deleted)", "A": " (new)", "R": f" (renamed from {c.old_path})"}.get(c.status, "")
        groups.setdefault(module, []).append(f"{c.path}{what}")
    changed_lines = [
        f"CHANGED FILES ({len(listed)}" + (f"; {len(generated)} generated, counted, not listed)" if generated else ")")
    ]
    order = [m for m in touched if m in groups] + sorted(g for g in groups if g not in touched)
    width = max((len(f"{m} ({len(groups[m])})") for m in order), default=0) + 2
    for module in order:
        for n, path in enumerate(groups[module]):
            changed_lines.append(f"  {_cell(f'{module} ({len(groups[module])})' if n == 0 else '', width)}{path}")

    counted = [changed_lines[0]] + [f"  {m}: {len(groups[m])} file{'' if len(groups[m]) == 1 else 's'}" for m in order]
    files_block = Block(["", *changed_lines], ["", *counted], f"the names of {len(listed)} changed files")

    # Must read for the touched modules, and the kinds of change the diff shows
    must = ["", "MUST READ"]
    for module in touched:
        rules = repo.rules_for(module)
        must.append(f"{module}: {SPEC.format(module=module)}")
        if rules:
            must += rule_lines(repo, module, rules)
        must += [f"  {line}" for line in unresolved_lines(repo, module)]
        must += [f"  {line}" for line in exception_lines(repo, module, only_expired=True)]
        current = repo.current(module)
        must += (
            [f"  {line}" for line in [f"Decisions ({len(current)} current)", *[_one_line(d) for d in current]]]
            if current
            else []
        )
    kinds = kind_lines(repo, [c.path for c in found if c.status != "D"] + [c.path for c in found if c.status == "D"])
    must += kinds

    blocks: list[Block] = []
    # Removed or renamed public functions
    removed_rows: list[str] = []
    added_rows: list[str] = []
    changed_names: dict[str, set[str]] = {}
    for c in found:
        for path, gone in ((c.path, False), (c.old_path, True)):
            if not path or not re.fullmatch(r"backend/modules/[^/]+/api\.py", path):
                continue
            module = path.split("/")[2]
            old = change.old_text(root, base.sha, c.old_path or c.path) if c.status != "A" or gone else None
            before = _public_names(repo, old)
            after = (
                {}
                if (gone or c.status == "D")
                else {str(n["name"]): str(n["signature"]) for n in repo.stack.public_api(root, module)}
            )
            now_text = None if gone else _read(root / path)
            for name in sorted(set(before) - set(after)):
                users = [link for link in repo.links(module) if link.name == name]
                still = f"still called from {' · '.join(_places(users))}" if users else "no caller left"
                removed_rows.append(f"  {module}.{name} (removed): {still}")
            for name in sorted(set(after) - set(before)):
                added_rows.append(f"  {module}.{name} (added)")
            changed_names.setdefault(module, set()).update(
                n
                for n in set(before) & set(after)
                if _source(old, n) != _source(now_text, n) or (before[n] and before[n] != after[n])
            )
            changed_names[module].update(set(after) - set(before))
    # A public name api.py re-exports, changed or gone in the file that defines it (api.py itself untouched)
    by_path = {c.path: c for c in found} | {c.old_path: c for c in found if c.old_path}
    for module in touched:
        for n in repo.stack.public_api(root, module):
            home, real, name = str(n.get("home") or ""), str(n.get("real") or ""), str(n["name"])
            if not home:
                continue
            for path in (f"backend/{home.replace('.', '/')}.py", f"backend/{home.replace('.', '/')}/__init__.py"):
                c = by_path.get(path)
                if c is None:
                    continue
                here = path == c.path  # False: the path is a renamed file's old name, so nothing is there now
                old = change.old_text(root, base.sha, (c.old_path or path) if here else path)
                was = _source(old, real)
                if was is None:
                    continue
                now = _source(_read(root / path), real) if here and c.status != "D" else None
                if now is None:
                    users = [link for link in repo.links(module) if link.name == name]
                    still = f"still called from {' · '.join(_places(users))}" if users else "no caller left"
                    removed_rows.append(f"  {module}.{name} (its definition is gone from {path}): {still}")
                elif now != was:
                    changed_names.setdefault(module, set()).add(name)
    if removed_rows or added_rows:
        rows = removed_rows + added_rows
        blocks.append(
            Block(
                ["REMOVED OR RENAMED PUBLIC FUNCTIONS", *rows],
                ["REMOVED OR RENAMED PUBLIC FUNCTIONS", f"  {len(removed_rows)} removed, {len(added_rows)} added"],
                f"{len(rows)} removed or added public names",
            )
        )

    # Direct callers
    rows = []
    for module, names in sorted(changed_names.items()):
        for name in sorted(names):
            users = [link for link in repo.links(module) if link.name == name]
            if users:
                rows.append(f"  {module}.{name} (changed): {' · '.join(_places(users))}")
    for c in listed:
        gone = (
            [(c.path, "deleted")] if c.status == "D" else [(c.old_path, f"renamed to {c.path}")] if c.old_path else []
        )
        for path, how in gone:  # the file isn't there any more: whoever still imports it is broken
            if path.endswith(".py") and path.startswith("backend/") and not (root / path).exists():
                users = [u for u in repo.stack.importers_of(root, _dotted(path), repo.python_files) if u.path != c.path]
                if users:
                    rows.append(f"  {path} ({how}): still imported by {' · '.join(_places(users))}")
        if (
            c.status == "D"
            or not c.path.endswith(".py")
            or not c.path.startswith("backend/")
            or c.path.endswith("/api.py")
        ):
            continue
        users = [
            u
            for u in repo.stack.importers_of(root, _dotted(c.path), repo.python_files)
            if u.path != c.path and "/tests/" not in u.path
        ]
        if users:
            rows.append(f"  {c.path}: imported by {' · '.join(_places(users))}")
    if rows:
        blocks.append(
            Block(
                ["DIRECT CALLERS", *rows],
                ["DIRECT CALLERS", f"  {len(rows)} changed functions or files have callers"],
                f"{len(rows)} direct callers",
            )
        )

    # Potentially affected
    rows = []
    changed_set = {c.path for c in found}
    for module in touched:
        prefix = f"backend/modules/{module}/"
        for e in repo.endpoints:
            if e.file.startswith(prefix):
                rows.append(
                    f"  endpoint   {e.method} {e.path}   {e.file}:{e.line}"
                    + ("   (changed)" if e.file in changed_set else "")
                )
        for way in repo.ways(module):
            name = f"hears {way.name}" if way.kind == "event" else way.name
            rows.append(
                f"  {_cell(way.kind, 11)}{name}   {way.file}:{way.line}"
                + ("   (changed)" if way.file in changed_set else "")
            )
        for event, path, line in _sent(repo, module):
            hearers = sorted({m for m in repo.modules for w in repo.ways(m) if w.kind == "event" and w.name == event})
            rows.append(
                f"  event      sends {event}   heard by {', '.join(hearers) or 'no module yet'}   {path}:{line}"
            )
        if repo.stack.screens_of(root, module):
            rows.append(f"  screens    {module} has screens: make screens NAME=<screen> lists a screen's links")
    if any(c.path.endswith(("/schemas.py", "/endpoint.py")) or c.path == "backend/config/api.py" for c in found):
        rows.insert(0, "  run `make api`: a schemas.py or an endpoint changed, so the API client is out of date")
    if rows:
        blocks.append(
            Block(
                ["POTENTIALLY AFFECTED", *rows],
                ["POTENTIALLY AFFECTED", f"  {len(rows)} endpoints, jobs, events and screens"],
                f"{len(rows)} potentially affected ways in",
            )
        )

    # Relevant tests
    rows = []
    for module in touched:
        rows += [
            f"  {path} ({count} file{'' if count == 1 else 's'})" for path, count in repo.stack.tests_of(root, module)
        ]
    for c in listed:
        if c.status == "D" or not c.path.endswith(".py") or not c.path.startswith("backend/") or "/tests/" in c.path:
            continue
        for user in repo.stack.importers_of(root, _dotted(c.path), repo.python_files):
            if re.search(r"(^|/)test_[^/]*\.py$", user.path):
                rows.append(f"  {user.path} (imports {c.path})")
    for module in touched:
        for rule in repo.rules_for(module):
            slug = str(rule["id"]).lower().replace("-", "_")
            for path, _ in repo.rule_tests["tables"].get(slug, []):
                rows.append(f"  {path} ({rule['id']}'s table test)")
            rows += [f"  {p} ({rule['id']}'s planted test)" for p in rule["planted"]]
    rows = list(dict.fromkeys(rows))
    if rows:
        blocks.append(
            Block(
                ["RELEVANT TESTS", *rows],
                ["RELEVANT TESTS", f"  {len(rows)} test folders and files"],
                f"{len(rows)} relevant tests",
            )
        )

    verify = [
        "VERIFY WITH",
        f"  {level}: " + "; ".join(why),
        "  An urgent fix runs make verify-fast only, and the PR and the report say so.",
        f"  {CI_LINE}",
    ]
    for block in blocks:
        block.lines, block.counts = ["", *block.lines], ["", *block.counts]
    verify = ["", *verify]
    out = fit(
        out_head,
        must,
        [("", blocks), ("", [Block(verify, verify, "")])],
        None if everything else CHANGED_BUDGET,
        [],
        "make context CHANGED=1 ALL=1",
        [files_block],
        over_first=False,  # the header stays the first line: CHECK=1 and the reviewers compare it
    )
    return out, top, entries


def _dotted(path: str) -> str:
    """`backend/modules/orders/queries.py` -> `modules.orders.queries` (a package's `__init__.py`: the package)."""
    return ".".join(Path(path).with_suffix("").parts[1:]).removesuffix(".__init__")


def _read(path: Path) -> str | None:
    """A file's text, or None when it isn't there or can't be read."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _public_names(repo: Repo, text: str | None) -> dict[str, str]:
    """{name: signature} of an api.py's public names, read from its text (an old version); a name imported from
    another file has no signature here."""
    if text is None:
        return {}
    import ast

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    names: dict[str, str] = {}
    listed = None
    for node in tree.body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        value = getattr(node, "value", None)
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(
            value, ast.List | ast.Tuple
        ):
            listed = [e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names[node.name] = repo.stack._signature(node)
        elif isinstance(node, ast.ClassDef):
            names[node.name] = f"{node.name} (class)"
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names[alias.asname or alias.name] = ""  # defined elsewhere: its own file's change is listed
    if listed is not None:
        return {n: names.get(n, n) for n in listed}
    return {n: s for n, s in names.items() if not n.startswith("_")}


def _source(text: str | None, name: str) -> str | None:
    if text is None:
        return None
    import ast

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and node.name == name:
            return ast.get_source_segment(text, node)
    return None


def snapshot_paths(root: Path) -> tuple[Path, Path]:
    branch = _load("change").branch(root).replace("/", "-")
    base = root / LOGS / f"context-{branch}"
    return base.with_suffix(".txt"), base.with_suffix(".json")


def _linked(root: Path, *paths: Path) -> str | None:
    """The first of `.rekha`, `.rekha/logs` and `paths` that is a link, from the repo's top; None when none is."""
    for path in (root / ".rekha", root / LOGS, *paths):
        if path.is_symlink():
            return path.relative_to(root).as_posix()
    return None


def changed(repo: Repo, everything: bool) -> int:
    lines, top, entries = changed_report(repo, everything)
    body = "\n".join(plain(line) for line in lines) + "\n"
    if not top:  # no repository, or a base git can't find: nothing to bind a snapshot to
        print(body, end="")
        return 1
    text, data = snapshot_paths(repo.root)
    if link := _linked(repo.root, text, data):
        print(
            body + f"\nSnapshot: not written: {plain(link)} is a link, and the report is never written through "
            "one. Fix: remove the link (.rekha/logs/ is a plain, git-ignored folder), then run this again."
        )
        return 1
    text.parent.mkdir(parents=True, exist_ok=True)
    text.write_text(body, encoding="utf-8")
    record = {"header": top, "text_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "entries": entries}
    data.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(
        body
        + f"\nSnapshot: {text.relative_to(repo.root).as_posix()} (before calling the reviewers: make context CHECK=1)"
    )
    return 0


def check(repo: Repo) -> int:
    code, line = _check(repo)
    print(plain(line))
    return code


def _check(repo: Repo) -> tuple[int, str]:
    """(0 fresh | 1 stale, the one line the builder gives each reviewer)."""
    change = _load("change")
    root = repo.root
    text, data = snapshot_paths(root)
    again = "Fix: run make context CHANGED=1 again."
    if _linked(root, text, data) or not text.is_file():
        return 1, f"No snapshot for this branch ({text.relative_to(root).as_posix()}). Fix: run make context CHANGED=1."
    body = _read(text) or ""
    written = body.splitlines()[0] if body else ""
    base = change.base(root)
    found = change.changes(root, base)
    print_base = f"{base.sha[:7]} ({base.label})" if base.sha else base.label
    now = f"Base: {print_base} · Head: {change.head(root)[:7] or 'none'} · Change: {change.fingerprint(root, found)}"
    try:
        record = json.loads(data.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = None
    if not isinstance(record, dict):
        record = None
    if now == written:
        if record is None:
            return 1, f"snapshot stale: its record ({data.name}) is missing or doesn't read. {again}"
        if record.get("text_sha256") != hashlib.sha256(body.encode("utf-8")).hexdigest():
            return 1, f"snapshot stale: its text was edited after it was written. {again}"
        return 0, f"snapshot fresh · {now}"
    before = {e for e in (record or {}).get("entries", []) if isinstance(e, str)}
    after = set(change.entries(root, found))
    paths = {line.split("\t")[1] for line in before ^ after if "\t" in line}
    if record is None:
        count = "the change moved since it was written"
    elif paths:
        count = f"{len(paths)} file{'' if len(paths) == 1 else 's'} changed since it was written"
    else:
        count = "the commit moved since it was written (no file's content did)"
    return 1, f"snapshot stale: {count} · now: {now} · written: {written}. {again}"


# --- the command ------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="What applies to a module, a feature or the current change.")
    parser.add_argument("--module")
    parser.add_argument("--feature")
    parser.add_argument("--changed", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--today")
    parser.add_argument("--root", default=str(TOOLS.parent))
    args = parser.parse_args(argv)
    try:
        today = datetime.date.fromisoformat(args.today) if args.today else datetime.date.today()
    except ValueError:
        print(f"make context: TODAY={args.today} isn't a date. Fix: write it like 2027-03-02.", file=sys.stderr)
        return 2
    repo = Repo(Path(args.root).resolve(), today)
    if args.check:
        return check(repo)
    if args.changed:
        return changed(repo, args.all)
    if args.feature and not args.module:
        if "/" in args.feature:
            args.module, args.feature = args.feature.split("/", 1)
        else:
            print(
                "make context: FEATURE needs its MODULE. Fix: make context MODULE=<module> FEATURE=<feature>.",
                file=sys.stderr,
            )
            return 2
    if args.feature and args.feature.startswith(f"{args.module}/"):
        args.feature = args.feature.split("/", 1)[1]
    if not args.module:
        print("\n".join(plain(line) for line in module_list(repo)))
        return 0
    if args.module not in repo.modules:
        print(
            f'make context: there is no module "{args.module}". The modules: {", ".join(repo.modules)}.',
            file=sys.stderr,
        )
        return 2
    print("\n".join(plain(line) for line in module_view(repo, args.module, args.feature, args.all)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
