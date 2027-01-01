#!/usr/bin/env python3
"""Feature plans: one file for a feature that takes more than one PR (plan 08 T10, R046, R050, R069-R071).

    make plan NAME=cancel-order MODULES=orders,payments [FEATURES=orders/cancel_order] [TASK=212]
    make plan-clarify NAME=cancel-order [PR=236]   the open points: one batch of questions, or agent defaults
    make plan-resume [NAME=cancel-order]           where a fresh session starts: re-runs the evidence first
    make plan-done NAME=cancel-order               moves it to docs/plans/done/ once every item is finished
    python tools/plan.py check                     the shape of every plan and open handoff (the `plans` step)
    python tools/plan.py handoffs                  the open handoff notes

A plan holds ids, never copies: the decisions about its features are found by their own tags (`make
plan-resume` prints them), and an acceptance item is `passing` only with evidence (`test:` a test id, `e2e:`
a browser test, `file:` a file to read) that `make plan-resume` re-runs or names for a recheck by hand. Nothing
here writes a plan's `Last verified commit`: resume prints the line, and the agent puts it in the plan in the PR
that updates the rows. How to fill a plan in, and the one home of each kind of information:
docs/plans/README.md. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

sys.dont_write_bytecode = True  # no __pycache__ beside the scripts it loads
TOOLS = Path(__file__).resolve().parent
ACTIVE = "docs/plans/active"
DONE = "docs/plans/done"
HANDOFFS = "docs/handoffs"
FACTS = "docs/facts.md"
SPEC = "docs/spec/{module}.md"
VERIFY = "tools/verify.py"

HEADER = ("Task", "Status", "Modules", "Features", "Last verified commit", "Next step")
SECTIONS = ("Goal", "Acceptance", "Slices", "Open questions", "Notes")
ITEM_STATUS = ("not started", "failing", "passing", "dropped")
EVIDENCE = ("test", "e2e", "file", "pr", "decision")
PROOF = ("test", "e2e", "file")  # what can show an item passes; a PR only says where
QUESTION_COLUMNS = ("Id", "Kind", "Module", "Point", "Pick", "Files", "Status")
POINT_STATUS = ("open", "asked", "answered", "agent default")
APPROVAL_STATUS = re.compile(r"open|asked|refused|granted ([0-9]{4,})")
MAX_POINTS = 5  # R069: at most 5 open points per feature; approvals are never counted (R070 1c)
MAX_LINES = 120
MAX_NOTES = 20
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
MODULE = re.compile(r"[a-z][a-z0-9_]*")  # the profile's module-name grammar: never a path
FEATURE = re.compile(r"([a-z][a-z0-9_]*)/[a-z][a-z0-9_]*")
LAST = re.compile(r"none yet|[0-9a-f]{7,40} \(checked: [^;()]+; to recheck by hand: [^;()]+\)")
PLACEHOLDER = "(to write"
HANDOFF = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-.+\.md")
HANDOFF_LINES = ("Task", "Branch", "Status", "Next step")
RESULT = re.compile(r"^(passed|failed|not found) +(\S.*)$")  # a Vitest id has spaces in it
AGENTS_SECTION = "## Current behaviour set by agents"


def _load(name: str) -> ModuleType:
    """A sibling tool script (decision.py), loaded by its path."""
    key = f"rekha_plan_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, TOOLS / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


def say(text: object = "", *, err: bool = False) -> None:
    """Print, a line at a time, through context.py's `plain()`: a plan, a decision, a spec page or a handoff
    note is text anyone writes, so an escape, a carriage return or a reordering mark in it is shown written
    out (`\\x1b`), never acted on by the terminal."""
    plain = _load("context").plain
    for line in str(text).split("\n"):
        print(plain(line), file=sys.stderr if err else sys.stdout)


class Problem(NamedTuple):
    file: str
    line: int | None
    what: str
    fix: str

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{where}: {self.what.rstrip('.')}.\n  Fix: {self.fix.rstrip('.')}."


class Row(NamedTuple):
    line: int  # 1-based
    cells: list[str]


class Plan(NamedTuple):
    path: Path
    rel: str
    lines: list[str]
    header: dict[str, tuple[int, str]]  # key -> (line, value)
    sections: dict[str, tuple[int, int]]  # name -> (heading line index, end index), 0-based, end exclusive
    order: list[str]  # the `## ` headings as written

    def value(self, key: str) -> str:
        return self.header.get(key, (0, ""))[1]

    def items(self, key: str) -> list[str]:
        value = self.value(key)
        return [] if value.lower() in ("", "none") else [v.strip() for v in value.split(",") if v.strip()]

    def table(self, section: str) -> list[Row]:
        if section not in self.sections:
            return []
        start, end = self.sections[section]
        rows = []
        seen_header = False
        for i in range(start + 1, end):
            line = self.lines[i].strip()
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not seen_header:
                seen_header = True  # the column names
                continue
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            rows.append(Row(i + 1, cells))
        return rows

    def body(self, section: str) -> list[str]:
        if section not in self.sections:
            return []
        start, end = self.sections[section]
        return self.lines[start + 1 : end]


def read(path: Path, root: Path) -> Plan:
    lines = path.read_text(encoding="utf-8").splitlines()
    header: dict[str, tuple[int, str]] = {}
    for n, line in enumerate(lines[:12], start=1):
        m = re.match(r"^- ([A-Za-z ]+):(.*)$", line)
        if m and m.group(1) in HEADER and m.group(1) not in header:
            header[m.group(1)] = (n, m.group(2).strip())
    order: list[str] = []
    starts: list[tuple[str, int]] = []
    for i, line in enumerate(lines):
        if line.startswith("## "):
            order.append(line[3:].strip())
            starts.append((line[3:].strip(), i))
    sections: dict[str, tuple[int, int]] = {}
    for k, (name, i) in enumerate(starts):
        end = starts[k + 1][1] if k + 1 < len(starts) else len(lines)
        sections.setdefault(name, (i, end))
    return Plan(path, path.relative_to(root).as_posix(), lines, header, sections, order)


def evidence_items(cell: str) -> list[tuple[str, str]]:
    """`test: a.py::t · pr: 231` -> [("test", "a.py::t"), ("pr", "231")]."""
    out = []
    for part in cell.split("·"):
        part = part.strip()
        if part:
            kind, _, value = part.partition(":")
            out.append((kind.strip(), value.strip()))
    return out


# --- what the repo holds ------------------------------------------------------------------------------------


def module_names(root: Path) -> tuple[set[str], str] | None:
    """The modules in architecture/layers.toml, and the list to show; None when it can't be read. A name that
    isn't a module name (`../x`) is no module here, so `docs/spec/<module>.md` stays in docs/spec."""
    try:
        found = _load("decision").layer_names(root)
    except ValueError:
        return None
    if found is None:
        return None
    names = [m for m in found[0] if MODULE.fullmatch(m)]
    return set(names), ", ".join(names)


def decision_ids(root: Path) -> dict[str, str]:
    """Every decision id here, and on main (a decision merged after this branch was cut counts too), with what
    its `- What changed:` line names ("" when it can't be read)."""
    decision = _load("decision")
    found = {m.group(1): "" for n in decision.local_names(root / decision.FOLDER) if (m := decision.FILE.fullmatch(n))}
    merged, _ = decision.merged(root)
    for d in [*decision.load_all(root), *merged]:
        found[d.id] = found.get(d.id) or d.changed
    return found


SCRIPTS = (".test.ts", ".test.tsx", ".test.js", ".test.mjs")
# A comment or a string, whole, or the start of a test that runs: `test(`, `it.only(`, `test.each([...])(`.
JS_TEST = re.compile(
    r"""(?P<skip>//[^\n]*|/\*.*?\*/)|(?<![\w.$])(?:test|it)(?P<how>(?:\.\w+)*)(?:\((?P<table>\[[^()]*\])\))?\(\s*"""
    r"""(?P<q>["'`])(?P<name>(?:\\.|(?!(?P=q)).)+)(?P=q)|(?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)""",
    re.S,
)


def _js_tests(text: str) -> list[str]:
    """The names of the tests a file of JavaScript or TypeScript runs, as written there."""
    found = [m for m in JS_TEST.finditer(text) if m["name"] and not re.search(r"\.(?:skip|todo)\b", m["how"])]
    return [re.sub(r"\\(.)", r"\1", m["name"]) for m in found]


def test_exists(root: Path, node_id: str) -> bool:
    """Whether a test id names a test that is written, found by reading the file (never by running it): a pytest id
    (`path.py::test`, `path.py::Class::test`, with or without `[case]`), or `path.test.ts::the test's own words`."""
    path, sep, rest = node_id.partition("::")
    if (
        not sep
        or not rest
        or not path.endswith((".py", *SCRIPTS))
        or path.startswith(("/", "-"))
        or ".." in Path(path).parts
    ):
        return False
    if path.endswith(SCRIPTS):
        try:
            said = _js_tests((root / path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return False
        return any(rest == text or rest.endswith(f" > {text}") for text in said)
    try:
        tree = ast.parse((root / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return False
    names = [n.split("[", 1)[0] for n in rest.split("::")]
    body: list[ast.stmt] = tree.body
    for name in names[:-1]:
        cls = next((s for s in body if isinstance(s, ast.ClassDef) and s.name == name), None)
        if cls is None:
            return False
        body = cls.body
    return any(isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == names[-1] for s in body)


# --- the shape check -----------------------------------------------------------------------------------------


def problems_in(plan: Plan, root: Path, *, decisions: dict[str, str] | None = None) -> list[Problem]:
    out: list[Problem] = []
    rel = plan.rel

    def bad(line: int | None, what: str, fix: str) -> None:
        out.append(Problem(rel, line, what, fix))

    lines = plan.lines
    if not lines or not lines[0].startswith("# Plan: ") or not lines[0][8:].strip():
        bad(1, "the first line isn't `# Plan: <what the feature does>`", "start the file with that title")
    for k, key in enumerate(HEADER):
        want = k + 2
        if key not in plan.header:
            bad(
                want,
                f"the header line `- {key}:` is missing",
                f"add it as line {want}, in the order {', '.join(HEADER)}",
            )
        elif plan.header[key][0] != want:
            bad(
                plan.header[key][0],
                f"`- {key}:` is out of order",
                f"the header lines are, in order: {', '.join(HEADER)}",
            )
    status = plan.value("Status")
    if "Status" in plan.header and status not in ("active", "paused"):
        bad(
            plan.header["Status"][0],
            f"`Status: {status}` under {ACTIVE}/: a plan here is `active` or `paused`",
            "finish it with `make plan-done NAME=<name>`, or set active or paused",
        )
    if "Next step" in plan.header and not plan.value("Next step"):
        bad(
            plan.header["Next step"][0],
            "`Next step` is empty",
            "write the one next thing to do, so a fresh session can start",
        )
    last = plan.value("Last verified commit")
    if "Last verified commit" in plan.header and not LAST.fullmatch(last):
        bad(
            plan.header["Last verified commit"][0],
            f"`Last verified commit: {last}` isn't `none yet` or the line `make plan-resume` prints",
            "copy the line `make plan-resume` printed, like `3f2a9c1 (checked: A1; to recheck by hand: none)`",
        )
    known = module_names(root)
    if known is None:
        bad(None, "architecture/layers.toml can't be read, so the modules can't be checked", "fix that file first")
    modules = plan.items("Modules")
    if "Modules" in plan.header and not modules:
        bad(plan.header["Modules"][0], "`Modules` names no module", "name the modules it changes, the owning one first")
    for m in modules:
        if known is not None and m not in known[0]:
            bad(
                plan.header["Modules"][0],
                f"`{m}` isn't a module",
                f"use names from architecture/layers.toml: {known[1]}",
            )
    for f in plan.items("Features"):
        m = FEATURE.fullmatch(f)
        if m is None:
            bad(plan.header["Features"][0], f"`{f}` isn't module/feature", "write it like orders/cancel_order")
        elif known is not None and m.group(1) not in known[0]:
            bad(plan.header["Features"][0], f"`{f}`: `{m.group(1)}` isn't a module", f"use a module from: {known[1]}")
    headings = [h for h in plan.order if h in SECTIONS]
    if headings != list(SECTIONS) or len(plan.order) != len(SECTIONS):
        bad(
            None,
            f"the sections are {', '.join(plan.order) or 'missing'}",
            f"use these `## ` sections, once each, in this order: {', '.join(SECTIONS)}",
        )
    for n, line in enumerate(lines, start=1):
        if PLACEHOLDER in line:
            section = next((s for s, (a, b) in plan.sections.items() if a < n - 1 < b), "the header")
            bad(n, f"{section} still holds a `{PLACEHOLDER} …)` placeholder", "write it, or drop the row")
    if len(lines) > MAX_LINES:
        bad(None, f"the file is {len(lines)} lines, past {MAX_LINES}", "shorten the notes, or split the feature")
    notes = [line for line in plan.body("Notes") if line.strip()]
    if len(notes) > MAX_NOTES:
        bad(
            None,
            f"Notes are {len(notes)} lines, past {MAX_NOTES}",
            "keep what the next session needs; the rest goes in the PRs",
        )
    out += _acceptance(plan, root, decisions)
    out += _questions(plan, root, decisions)
    return out


def _acceptance(plan: Plan, root: Path, decisions: dict[str, str] | None) -> list[Problem]:
    out: list[Problem] = []

    def bad(line: int, what: str, fix: str) -> None:
        out.append(Problem(plan.rel, line, what, fix))

    seen: set[str] = set()
    for row in plan.table("Acceptance"):
        if len(row.cells) != 4:
            bad(row.line, "an acceptance row doesn't have 4 cells", "write | Id | Item | Status | Evidence |")
            continue
        rid, _, status, cell = row.cells
        if not re.fullmatch(r"A[0-9]+", rid):
            bad(row.line, "an acceptance row has no id like A1", "number the rows A1, A2, …")
        elif rid in seen:
            bad(row.line, f"{rid} is used twice", "give each row its own id")
        seen.add(rid)
        if status not in ITEM_STATUS:
            bad(row.line, f"{rid}: `{status}` isn't a status", f"use one of {', '.join(ITEM_STATUS)}")
        items = evidence_items(cell)
        for kind, value in items:
            if kind not in EVIDENCE or not value:
                bad(
                    row.line,
                    f"{rid}: `{kind}: {value}` isn't evidence",
                    f"write kind: value, apart with ·; kinds: {', '.join(EVIDENCE)}",
                )
            elif kind == "test" and not test_exists(root, value):
                bad(
                    row.line,
                    f"{rid}: the test `{value}` doesn't exist",
                    "name a written test, path/to/test_x.py::test_y",
                )
        if status == "passing" and not any(kind in PROOF for kind, _ in items):
            bad(
                row.line,
                f"{rid} is passing with no evidence",
                "add `test: <test id>`, `e2e: <file>` or `file: <path>`",
            )
        if status == "dropped":
            ids = [value for kind, value in items if kind == "decision"]
            if not ids:
                bad(
                    row.line,
                    f"{rid} is dropped without a decision",
                    "drop it only on the owner's word: `decision: <id>`",
                )
            for value in ids:
                decisions = decision_ids(root) if decisions is None else decisions
                if value not in decisions:
                    bad(row.line, f"{rid}: decision {value} doesn't exist", "name a decision in docs/decisions/")
    return out


def _questions(plan: Plan, root: Path, decisions: dict[str, str] | None) -> list[Problem]:
    out: list[Problem] = []

    def bad(line: int | None, what: str, fix: str) -> None:
        out.append(Problem(plan.rel, line, what, fix))

    modules = plan.items("Modules")
    owner = modules[0] if modules else ""
    known = module_names(root)
    points = 0
    purposes: set[str] = set()
    for row in plan.table("Open questions"):
        if len(row.cells) != len(QUESTION_COLUMNS):
            bad(row.line, "an open-question row doesn't have 7 cells", "write | " + " | ".join(QUESTION_COLUMNS) + " |")
            continue
        qid, kind, module, point, pick, files, status = row.cells
        if not re.fullmatch(r"Q[0-9]+", qid):
            bad(row.line, "an open question has no id like Q1", "number them Q1, Q2, …")
        if known is not None and module not in known[0]:
            bad(row.line, f"{qid}: `{module}` isn't a module", f"use one of: {known[1]}")
        if not point:
            bad(row.line, f"{qid} has no point", "say what is open, in plain words")
        if kind in ("gap", "purpose"):
            points += 1
            if not pick:
                bad(row.line, f"{qid} has no pick", "every open point carries your recommendation")
            if status not in POINT_STATUS:
                bad(row.line, f"{qid}: `{status}` isn't a status", f"use one of {', '.join(POINT_STATUS)}")
            if kind == "purpose" and module != owner:
                bad(
                    row.line,
                    f"{qid}: only the module that owns the plan (the first in Modules) gets a purpose point",
                    f"drop it: {module}'s purpose doesn't decide who owns this work, so it raises no question",
                )
            elif (
                kind == "purpose"
                and status in ("open", "asked")  # once answered or defaulted, the page holds the answer
                and known is not None
                and module in known[0]
                and not _unknown(purpose(root, module))
            ):
                bad(
                    row.line,
                    f"{qid}: {SPEC.format(module=module)} already says `Purpose: {purpose(root, module)}`",
                    "drop it: the spec page answers it, so it is no question, and no default may write over it",
                )
            elif kind == "purpose" and module in purposes:
                bad(row.line, f"{qid}: {module} has a purpose point already", "keep one")
            if kind == "purpose":
                purposes.add(module)
        elif kind == "approval":
            if not files:
                bad(row.line, f"{qid}: an approval names no files", "name the exact files (or command) the yes covers")
            m = APPROVAL_STATUS.fullmatch(status)
            if m is None:
                bad(
                    row.line,
                    f"{qid}: an approval can't be `{status}`: it is never defaulted or inferred",
                    "use open, asked, refused or `granted <decision id>`",
                )
            elif m.group(1):
                decisions = decision_ids(root) if decisions is None else decisions
                if m.group(1) not in decisions:
                    bad(row.line, f"{qid}: decision {m.group(1)} doesn't exist", "name the decision with the yes")
                else:  # R071 3: a yes covers only the files it names; any other decision's id is an inferred yes
                    unnamed = [f for f in _files(files) if f not in decisions[m.group(1)]]
                    if unnamed:
                        bad(
                            row.line,
                            f"{qid}: decision {m.group(1)} doesn't name {', '.join(unnamed)} on `- What changed:`",
                            "a yes is bound to its exact files: name the decision whose `- What changed:` lists them",
                        )
        else:
            bad(row.line, f"{qid}: `{kind}` isn't a kind", "use gap, purpose or approval")
    if points > MAX_POINTS:
        bad(
            None,
            f"{points} open points, past {MAX_POINTS} (approvals aren't counted)",
            f"keep the {MAX_POINTS} that matter most; the rest take your pick, listed under Defaulted in the PR",
        )
    return out


def _files(cell: str) -> list[str]:
    """An approval's files (or command), apart with commas or ` · `."""
    return [f.strip() for f in re.split(r",|·", cell) if f.strip()]


def handoff_problems(root: Path) -> list[Problem]:
    """An open handoff note starts with its four lines; a done one is history and isn't read."""
    out: list[Problem] = []
    folder = root / HANDOFFS
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if not HANDOFF.fullmatch(path.name):
            continue
        rel = path.relative_to(root).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
        if any(re.fullmatch(r"- Status:\s*done", line.strip()) for line in lines[:4]):
            continue
        for k, key in enumerate(HANDOFF_LINES):
            line = lines[k] if k < len(lines) else ""
            m = re.match(rf"^- {key}:(.*)$", line)
            if m is None or not m.group(1).strip():
                out.append(
                    Problem(
                        rel,
                        k + 1,
                        f"line {k + 1} isn't `- {key}: …`",
                        "start a handoff note with `- Task:`, `- Branch:`, `- Status: open` (or done), `- Next step:`",
                    )
                )
                break
            if key == "Status" and m.group(1).strip() not in ("open", "done"):
                out.append(Problem(rel, k + 1, "`Status` is open or done", "write one of them"))
                break
    return out


def open_handoffs(root: Path) -> list[tuple[str, str]]:
    folder = root / HANDOFFS
    out = []
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        lines = path.read_text(encoding="utf-8").splitlines()
        if any(re.fullmatch(r"- Status:\s*open", line.strip()) for line in lines[:4]):
            nxt = next((line.split(":", 1)[1].strip() for line in lines[:4] if line.startswith("- Next step:")), "")
            out.append((path.relative_to(root).as_posix(), nxt))
    return out


def in_docs(root: Path, path: Path) -> bool:
    """Whether writing `path` stays in this repo's docs/: not a link, and no linked folder above it leads out."""
    return not path.is_symlink() and path.resolve().is_relative_to(root.resolve() / "docs")


def active_plans(root: Path) -> list[Path]:
    folder = root / ACTIVE
    return sorted(folder.glob("*.md")) if folder.is_dir() else []


def check(root: Path) -> int:
    decisions = None
    found: list[Problem] = []
    for path in active_plans(root):
        found += problems_in(read(path, root), root, decisions=decisions)
    found += handoff_problems(root)
    for p in found:
        say(p, err=True)
    if found:
        say(
            f"\n{len(found)} problem(s) in the plans and handoff notes. How to write them: docs/plans/README.md",
            err=True,
        )
        return 1
    say(f"plans: {len(active_plans(root))} active, shape ok; open handoffs ok")
    return 0


# --- make plan --------------------------------------------------------------------------------------------------


def new(root: Path, name: str, modules: str | None, features: str | None, task: str | None) -> int:
    if not NAME.fullmatch(name):
        say(
            f"`{name}` isn't a short name. Fix: use lower-case letters, digits and dashes, like cancel-order.",
            err=True,
        )
        return 2
    for folder in (ACTIVE, DONE):
        if (root / folder / f"{name}.md").exists():
            say(
                f"{folder}/{name}.md is there already. Fix: pick another name, or `make plan-resume NAME={name}`.",
                err=True,
            )
            return 2
    known = module_names(root)
    if known is None:
        say("architecture/layers.toml can't be read. Fix: that file first.", err=True)
        return 2
    mods = [m.strip() for m in (modules or "").split(",") if m.strip()]
    if not mods:
        say(
            f"--modules is missing. Fix: name the modules it changes, the owning one first: {known[1]}.",
            err=True,
        )
        return 2
    wrong = [m for m in mods if m not in known[0]]
    if wrong:
        say(
            f"{', '.join(wrong)} isn't a module. Fix: use names from architecture/layers.toml: {known[1]}.",
            err=True,
        )
        return 2
    feats = [f.strip() for f in (features or "").split(",") if f.strip()]
    for f in feats:
        m = FEATURE.fullmatch(f)
        if m is None:
            say(f"`{f}` isn't module/feature. Fix: write it like orders/cancel_order.", err=True)
            return 2
        if m.group(1) not in known[0]:
            say(f"`{f}`: {m.group(1)} isn't a module. Fix: use a module from: {known[1]}.", err=True)
            return 2
    task_line = (f"#{task}" if task.isdigit() else task.strip()) if task and task.strip() else "none"
    text = "\n".join(
        [
            f"# Plan: {name.replace('-', ' ')}",
            f"- Task: {task_line}",
            "- Status: active",
            f"- Modules: {', '.join(mods)}",
            f"- Features: {', '.join(feats) if feats else 'none'}",
            "- Last verified commit: none yet",
            f"- Next step: write the goal, the acceptance and the open points, then `make plan-clarify NAME={name}`.",
            "",
            "## Goal",
            "(to write: one or two sentences, in the owner's words)",
            "",
            "## Acceptance",
            "| Id | Item | Status | Evidence |",
            "|---|---|---|---|",
            "| A1 | (to write: one checkable item a row) | not started | |",
            "",
            "## Slices",
            "| # | Slice | Covers | Status | PR |",
            "|---|---|---|---|---|",
            "| 1 | (to write: one PR a row) | A1 | not started | |",
            "",
            "## Open questions",
            "| " + " | ".join(QUESTION_COLUMNS) + " |",
            "|" + "---|" * len(QUESTION_COLUMNS),
            "",
            "## Notes",
            "",
        ]
    )
    path = root / ACTIVE / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    say(f"Wrote {ACTIVE}/{name}.md. Fill it in as docs/plans/README.md says, then `make plan-clarify NAME={name}`.")
    return 0


# --- make plan-resume -------------------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _pick(root: Path, name: str | None) -> Path | int:
    plans = active_plans(root)
    if name is None:
        if not plans:
            say(f"No active plan in {ACTIVE}/. Open handoff notes: `make context`.")
            return 0
        if len(plans) > 1:
            names = ", ".join(p.stem for p in plans)
            say(f"{len(plans)} active plans: {names}. Fix: make plan-resume NAME=<one of them>.", err=True)
            return 2
        return plans[0]
    path = root / ACTIVE / f"{name}.md"
    if not NAME.fullmatch(name) or not path.is_file():
        names = ", ".join(p.stem for p in plans) or "none"
        say(f"No active plan called `{name}`. The active ones: {names}.", err=True)
        return 2
    return path


def _decisions(root: Path, plan: Plan) -> list[str]:
    """The current decisions about the plan's features, in full; then the module-wide ones (no Features line)
    about its modules, one line each. A decision only main has counts."""
    decision = _load("decision")
    merged, why = decision.merged(root)
    every = decision.load_all(root) + merged
    status = decision.status(every)
    current = [d for d in every if status.get(d.id) == "current"]
    feats, mods = set(plan.items("Features")), set(plan.items("Modules"))
    full = [d for d in current if feats & set(d.features)]
    wide = [d for d in current if not d.features and mods & set(d.modules) and d not in full]
    out = [f"Decisions about {', '.join(sorted(feats)) or 'its features'} (current, in full):"]
    for d in full:
        try:
            text = (root / d.file).read_text(encoding="utf-8") if not d.ref else ""
        except OSError:
            text = ""
        if not text and d.ref:
            text = _git(root, "show", f"{d.ref}:{d.file}") or ""
        out += [f"--- {d.file}{f' (on {d.ref})' if d.ref else ''}", text.rstrip("\n")]
    if not full:
        out.append("  none")
    out.append(f"Module-wide decisions about {', '.join(sorted(mods))} (current; no Features line):")
    out += [f"  {d.id} · {d.title}   {d.file}" for d in wide] or ["  none"]
    if why:
        out.append(f"  ({why}: the decisions merged on main aren't counted)")
    return out


def _baseline(root: Path, value: str) -> tuple[str | None, list[str]]:
    if value == "none yet" or not value:
        return None, ["No last verified commit yet: the evidence run below is the baseline."]
    sha = value.split(" ", 1)[0]
    if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
        return None, [f"`{sha}` isn't a commit id: no diff; the evidence run below is the baseline."]
    if _git(root, "rev-parse", "--is-inside-work-tree") is None:
        return None, [
            f"git can't read this folder, so there is no diff since {sha}: the evidence run below is the baseline."
        ]
    if _git(root, "cat-file", "-e", f"{sha}^{{commit}}") is not None:
        return sha, []
    shallow = (_git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true"
    why = "this clone is shallow" if shallow else "the branch was squash-merged, or its commits were rewritten"
    return None, [
        f"The last verified commit {sha} isn't in this repository ({why}): no diff; "
        "the evidence run below is the baseline."
    ]


def _run_evidence(root: Path, ids: list[str]) -> tuple[dict[str, str], list[str]]:
    """{id: passed | failed | not found} from tools/verify.py --evidence, and what else it said."""
    found = dict.fromkeys(ids, "not found")
    if not ids:
        return found, []
    if not (root / VERIFY).is_file():
        return found, [f"{VERIFY} isn't there, so no test could run: every claimed test is not found."]
    try:
        done = subprocess.run(
            [sys.executable, "-P", VERIFY, "--evidence", *ids], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError as e:
        return found, [f"{VERIFY} couldn't run: {e}"]
    said, told = [], {}
    for line in done.stdout.splitlines():  # the runner's result lines are on its stdout; the first for an id counts
        m = RESULT.match(line)
        if m and m.group(2) in found and m.group(2) not in told:
            told[m.group(2)] = m.group(1)
        elif line.strip():
            said.append(line)
    said += [line for line in done.stderr.splitlines() if line.strip()]
    found |= told
    if done.returncode != 0 and all(v == "passed" for v in found.values()):
        # the runner exits 0 only when every id passed: a run that says passed and exits otherwise proved nothing
        found = dict.fromkeys(ids, "not found")
        said.append(f"{VERIFY} exited {done.returncode} while every line said passed, so none counts.")
    return found, said


def resume(root: Path, name: str | None) -> int:
    picked = _pick(root, name)
    if isinstance(picked, int):
        return picked
    plan = read(picked, root)
    shape = problems_in(plan, root)
    say("\n".join(plan.lines[:7]))
    say()
    say("\n".join(_decisions(root, plan)))
    asked = [r for r in plan.table("Open questions") if len(r.cells) == 7 and r.cells[6] in ("open", "asked")]
    say("\nOpen questions:" + ("" if asked else " none"))
    for r in asked:
        say(f"  {r.cells[0]} ({r.cells[1]}, {r.cells[6]}): {r.cells[3]} Pick: {r.cells[4]}")
    say()
    sha, said = _baseline(root, plan.value("Last verified commit"))
    for line in said:
        say(line)
    if sha is not None:
        stat = _git(root, "diff", "--stat", sha) or ""
        say(f"Changed since {sha}:" + ("\n" + stat.rstrip() if stat.strip() else " nothing"))
    rows = [r for r in plan.table("Acceptance") if len(r.cells) == 4]
    claimed = [
        (r.cells[0], v) for r in rows if r.cells[2] == "passing" for k, v in evidence_items(r.cells[3]) if k == "test"
    ]
    present = list(dict.fromkeys(v for _, v in claimed if test_exists(root, v)))
    before = _git(root, "status", "--porcelain", "--untracked-files=normal")
    results, extra = _run_evidence(root, present)
    verified, recheck, failed, pending = [], [], [], []
    for r in rows:
        rid, _, status, cell = r.cells
        items = evidence_items(cell)
        if status == "passing":
            tests = [v for k, v in items if k == "test"]
            bad = [(v, results.get(v, "not found")) for v in tests if results.get(v, "not found") != "passed"]
            by_hand = [f"{k}: {v}" + (": run make e2e" if k == "e2e" else "") for k, v in items if k in ("e2e", "file")]
            if bad:
                said = ", ".join(v.rsplit("::", 1)[-1] + ": " + why for v, why in bad)
                failed.append(f"{rid} ({said})")
            elif not tests and not by_hand:  # a `pr:`, a `decision:`, nothing, or a kind it doesn't know
                failed.append(f"{rid} (no test, e2e or file evidence)")
            elif by_hand:
                lead = "its tests passed; " if tests else ""
                recheck.append(f"{rid} ({lead}{' · '.join(by_hand)})")
            else:
                verified.append(rid)
        elif status != "dropped":  # not started, failing, or a status the shape check refuses
            pending.append(rid)
    say()
    say("Verified automatically: " + (", ".join(verified) or "none"))
    say("Requires recheck (not run here): " + (" · ".join(recheck) or "none"))
    say("Failed: " + (" · ".join(failed) + "   <- claimed passing" if failed else "none"))
    say("Pending: " + (", ".join(pending) or "none"))
    if failed and extra:
        say("\nThe evidence run said:\n" + "\n".join(f"  {line}" for line in extra))
    first = failed[0].split(" ", 1)[0] if failed else (pending[0] if pending else None)
    say()
    say(
        f"Continue from: {first}"
        if first
        else f"Continue from: nothing. Every item is passing or dropped: `make plan-done NAME={picked.stem}`."
    )
    clean = _git(root, "status", "--porcelain", "--untracked-files=normal")
    head = (_git(root, "rev-parse", "--short", "HEAD") or "").strip()
    by_hand = ", ".join(x.split(" ", 1)[0] for x in recheck) or "none"
    for p in shape:
        say(p, err=True)
    if failed:
        say(f"No baseline line to record: {', '.join(x.split(' ', 1)[0] for x in failed)} failed.")
    elif shape:
        say(f"No baseline line to record: the plan fails its shape check ({len(shape)} problem(s), above).")
    elif clean is None or before is None or not head:
        say("No baseline line to record: git can't say this tree is committed.")
    elif clean.strip() or before.strip():
        say("No baseline line to record: the tree has uncommitted changes. Commit them, then run this again.")
    else:
        say("Put this line in the plan, in the PR that updates its rows:")
        say(f"- Last verified commit: {head} (checked: {', '.join(verified) or 'none'}; to recheck by hand: {by_hand})")
    return 1 if failed or shape else 0


# --- make plan-done ---------------------------------------------------------------------------------------------


def done(root: Path, name: str) -> int:
    path = root / ACTIVE / f"{name}.md"
    if not NAME.fullmatch(name) or not path.is_file():
        say(f"No active plan called `{name}`.", err=True)
        return 2
    target = root / DONE / f"{name}.md"
    if not in_docs(root, path) or not in_docs(root, target):
        say(f"{ACTIVE}/{name}.md or {DONE}/ is a link out of docs/. Fix: make it a plain file there.", err=True)
        return 2
    plan = read(path, root)
    left = [
        r.cells[0] for r in plan.table("Acceptance") if len(r.cells) == 4 and r.cells[2] not in ("passing", "dropped")
    ]
    if left:
        say(
            f"Not done: {', '.join(left)} isn't passing or dropped. Fix: finish them, or drop one on a decision.",
            err=True,
        )
        return 1
    if target.exists():
        say(f"{DONE}/{name}.md is there already. Fix: rename one of the two.", err=True)
        return 2
    lines = list(plan.lines)
    if "Status" in plan.header:
        lines[plan.header["Status"][0] - 1] = "- Status: done"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.unlink()
    say(f"Moved to {DONE}/{name}.md. Commit it with the PR that finished the last item.")
    return 0


# --- make plan-clarify (R069, R070, R071) -----------------------------------------------------------------------


def _section(text: str, heading: str) -> str:
    part = text.split(f"\n## {heading}\n", 1)
    return part[1].split("\n## ", 1)[0] if len(part) == 2 else ""


def facts_mode(root: Path) -> str:
    """`ask` or `decide` from docs/facts.md; raises ValueError (its text says why) when it can't be read."""
    try:
        text = "\n" + (root / FACTS).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"{FACTS} isn't there") from None
    decides = _section(text, "Decides")
    m = re.search(r"Spec gaps that add or change behaviour: (ask|decide)\b", decides)
    if m is None:
        raise ValueError(f"{FACTS} › Decides doesn't say whether to ask or decide")
    return m.group(1)


def purpose(root: Path, module: str) -> str:
    """The `Purpose:` line of a module's spec page ("" when there is none)."""
    if not MODULE.fullmatch(module):
        return ""
    try:
        text = (root / SPEC.format(module=module)).read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^Purpose:[ \t]*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def _unknown(value: str) -> bool:
    return value.strip().rstrip(".").lower() in ("", "unknown")


def _write_default(root: Path, module: str, line: str, new_purpose: str | None) -> None:
    path = root / SPEC.format(module=module)
    text = path.read_text(encoding="utf-8")
    if new_purpose is not None:  # only an unknown purpose: the owner's own line is never written over
        text = re.sub(
            r"^Purpose:[ \t]*(?:unknown\.?)?[ \t]*$",
            lambda _: f"Purpose: {new_purpose}",
            text,
            count=1,
            flags=re.MULTILINE | re.IGNORECASE,
        )
    if AGENTS_SECTION not in text:
        text = text.rstrip("\n") + f"\n\n{AGENTS_SECTION}\n\nNone yet.\n"
    head, rest = text.split(AGENTS_SECTION, 1)
    body, sep, tail = rest.partition("\n## ")
    if "\nNone yet.\n" in body:
        body = body.replace("\nNone yet.\n", f"\n{line}\n", 1)
    else:
        body = body.rstrip("\n") + f"\n{line}\n\n"
    path.write_text(head + AGENTS_SECTION + body + sep + tail, encoding="utf-8")


def clarify(root: Path, name: str, pr: str | None, today: datetime.date) -> int:
    path = root / ACTIVE / f"{name}.md"
    if not NAME.fullmatch(name) or not path.is_file():
        say(f"No active plan called `{name}`. Fix: `make plan NAME={name} MODULES=…` first.", err=True)
        return 2
    if not in_docs(root, path):
        say(f"{ACTIVE}/{name}.md is a link out of docs/. Fix: make it a plain file there.", err=True)
        return 2
    try:
        how = facts_mode(root)
    except ValueError as e:
        say(
            f"{e}, so the clarify step can't tell whether to ask or decide. Fix: re-render ({FACTS} › Decides).",
            err=True,
        )
        return 2
    plan = read(path, root)
    found = problems_in(plan, root)
    if found:
        for p in found:
            say(p, err=True)
        return 1
    # R070 3d: an unknown purpose is raised by the agent, as a `purpose` row, only when it blocks choosing the
    # module that owns the work; the check bounds it (the owning module, an unknown purpose, one of the 5). It is
    # never demanded here: every render writes `Purpose: unknown`, and asking each time would be a question
    # nothing needed.
    rows = plan.table("Open questions")
    points = [r for r in rows if r.cells[1] in ("gap", "purpose") and r.cells[6] == "open"]
    approvals = [r for r in rows if r.cells[1] == "approval" and r.cells[6] == "open"]
    if not points and not approvals:
        say("Nothing open to clarify: every point is asked, answered or an agent default, and every approval asked.")
        return 0
    if how == "decide" and points and not (pr and pr.isdigit()):
        say(
            "Under decide each pick goes on its spec page with its PR. Fix: open the draft PR, then PR=<its number>.",
            err=True,
        )
        return 2
    if how == "decide":
        pages = {SPEC.format(module=r.cells[2]) for r in points}
        linked = sorted(page for page in pages if not in_docs(root, root / page))
        if linked:
            say(f"{', '.join(linked)}: a link out of docs/, so no default is written. Fix: a plain file.", err=True)
            return 2
    status: dict[int, str] = {}
    if points and how == "ask":
        say(f"Questions for the owner, in one message (at most {MAX_POINTS}, each with my pick; {FACTS} says ask):")
        for k, r in enumerate(points, start=1):
            say(f"{k}. {r.cells[3]} My pick: {r.cells[4]}")
            status[r.line] = "asked"
        say("While you wait, build what is already clear. Set each row to `answered` with the owner's reply.")
    elif points:
        picks = []
        for r in points:
            module, pick = r.cells[2], r.cells[4]
            said = f"Purpose: {pick}" if r.cells[1] == "purpose" else pick
            line = f"- Current behaviour (agent default, {today.isoformat()}, PR #{pr}): {said}"
            _write_default(root, module, line, pick if r.cells[1] == "purpose" else None)
            status[r.line] = "agent default"
            picks.append(f'- {r.cells[3]} {said} ({SPEC.format(module=module)}: "{line[2:]}")')
        say(f"Decided as agent defaults ({FACTS} › Decides says decide), each on its spec page. For the PR body:\n")
        say("## Picks made for you\n")
        say("\n".join(picks))
    if approvals:
        say()
        say("Approvals: the ask-first actions this feature needs, asked once, now, apart from any question.")
        say("Never defaulted and never counted in the open points. Ask the owner in one message:\n")
        for k, r in enumerate(approvals, start=1):
            say(f"{k}. {r.cells[3]} ({r.cells[0]}) My pick: {r.cells[4]}. Files: {r.cells[5]}")
            status[r.line] = "asked"
        say(
            "\nA yes covers only the files named. Then `make decision NAME=<short-name> MODULES=repo` quotes the "
            "owner's words, with those files on `- What changed:`, and each row says `granted <decision id>`."
        )
    lines = list(plan.lines)
    for line_no, value in status.items():
        cells = plan.lines[line_no - 1].strip().strip("|").split("|")
        cells = [c.strip() for c in cells]
        cells[6] = value
        lines[line_no - 1] = "| " + " | ".join(cells) + " |"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


# --- the command line -------------------------------------------------------------------------------------------


def handoffs(root: Path) -> int:
    notes = open_handoffs(root)
    if not notes:
        say(f"No open handoff notes in {HANDOFFS}/.")
        return 0
    for rel, nxt in notes:
        say(f"{rel}   next: {nxt or '(none written)'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Feature plans: the file, the shape check, resume, clarify, done.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("new", help="write docs/plans/active/<name>.md")
    p.add_argument("name")
    p.add_argument("--modules")
    p.add_argument("--features")
    p.add_argument("--task")
    p = sub.add_parser("resume", help="where a fresh session starts")
    p.add_argument("name", nargs="?")
    p = sub.add_parser("done", help="move a finished plan to docs/plans/done/")
    p.add_argument("name")
    p = sub.add_parser("clarify", help="the open points: one batch of questions, or agent defaults")
    p.add_argument("name")
    p.add_argument("--pr")
    p.add_argument("--today", help="the date for an agent default, like 2027-02-10 (default: today)")
    sub.add_parser("check", help="the shape of every active plan and open handoff note")
    sub.add_parser("handoffs", help="the open handoff notes")
    args = parser.parse_args(argv)
    root = TOOLS.parent
    if args.command == "new":
        return new(root, args.name, args.modules, args.features, args.task)
    if args.command == "resume":
        return resume(root, args.name)
    if args.command == "done":
        return done(root, args.name)
    if args.command == "clarify":
        try:
            today = datetime.date.fromisoformat(args.today) if args.today else datetime.date.today()
        except ValueError:
            say(f"--today {args.today} isn't a date. Fix: write it like 2027-02-10.", err=True)
            return 2
        return clarify(root, args.name, args.pr, today)
    if args.command == "handoffs":
        return handoffs(root)
    return check(root)


if __name__ == "__main__":
    raise SystemExit(main())
