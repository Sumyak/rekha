#!/usr/bin/env python3
"""Decision files: the next free id with its tag lines, the status each decision has, and the checks.

    python tools/decision.py new <short-name> --modules orders,payments [--feature orders/cancel_order]
        [--rules R-NEVER-7] [--supersedes 0098] [--title "Refund in full when a paid order is cancelled"]
    python tools/decision.py check [--fast]

`make decision NAME=refund-on-cancel MODULES=orders,payments` runs `new` (FEATURE=, RULES=, SUPERSEDES=,
TITLE= as above); a decision about the setup or a yes to something in docs/facts.md's "Ask first" is
`make decision NAME=<short-name> MODULES=repo`. The id counts the files in docs/decisions/ and, when the
ref exists, the ones on origin/main too, so two branches rarely take the same id. When they do, `check`
fails and the branch merged later renumbers its file.

A decision's status is never written in it: a newer decision's `- Supersedes:` line replaces it ("replaced
by 0147"), and the older file stays as it was (a merged decision never changes: `make verify` fails, R-MAP).
`check` (the `decisions` verify step, with `--fast`; `decision-modules` runs it whole at `make verify`) fails,
in the rules' message shape under R-MAP, on an id used twice, a
required line missing or empty, `repo` mixed with module names, or a `- Supersedes:` that doesn't name an
older decision here; without `--fast` also on a current decision naming a module that isn't in
architecture/layers.toml (nor under its `[renamed]` table). It also fails on what would be a decision, or a
`- Supersedes:` line, to the eye alone: a link, a file named almost like a decision, a line that looks like
`- Supersedes:` and isn't read as one. Nothing reads those , so the decision
they seem to replace would stay current,. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path
from typing import NamedTuple

FOLDER = "docs/decisions"
LAYERS = "architecture/layers.toml"
REGISTRY = "tools/checks/registry.py"
DECISION_ID = re.compile(r"[0-9]{4,}")  # so 10000 works
FILE = re.compile(rf"^({DECISION_ID.pattern})-[a-z0-9][a-z0-9-]*\.md$")
ID_IN_TEXT = re.compile(rf"(?<![0-9])({DECISION_ID.pattern})(?![0-9])")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MODULE = re.compile(r"[a-z][a-z0-9_]*")  # a module's name, as make new-module takes it
FEATURE = re.compile(r"[a-z][a-z0-9_]*/[a-z][a-z0-9_]*")  # module/feature
REPO = "repo"  # about the repo or an ask-first step, no module
TAG = re.compile(r"^- ([A-Za-z][A-Za-z' ]*):(.*)$")
SUPERSEDES = "- Supersedes:"  # the one spelling that is read, at the start of a line
# A line that isn't that and looks like it: another bullet, indent, letter case, spelling or markup, a colon
# that is missing or set apart, or the word then an id. Prose ("it supersedes the old split") is left alone.
NEAR_SUPERSEDES = re.compile(
    r"^[ \t]*(?:[-*+][ \t]*)?[*_`]*super[sc]e+d[a-z]*(?:[ \t]+by)?[*_`]*[ \t]*(?:[:\uff1a]|[0-9]{4})", re.IGNORECASE
)
LISTS = ("Modules", "Features", "Rules", "Supersedes")
# On "What changed": the decision that lets an address of the API read across organisations, and the one that opens an
# address to people who aren't signed in.
# At the start of a line or after a semicolon, so "no longer open to anyone: `x`" opens nothing.
ACROSS = re.compile(r"(?:^|;)[ \t]*reads across organisations: `([A-Za-z_][A-Za-z0-9_]*)`", re.MULTILINE)
OPEN = re.compile(r"(?:^|;)[ \t]*open to anyone: `([A-Za-z_][A-Za-z0-9_]*)`", re.MULTILINE)
REQUIRED = ("Date", "Modules", "The owner's words", "What changed")
WHAT = {
    "Date": "the day the owner decided, like 2026-12-20",
    "Modules": f"the modules it is about, from {LAYERS}, or `{REPO}` for one about the repo or an ask-first step",
    "The owner's words": "the owner's yes, quoted, on that line",
    "What changed": "what the decision changed: the files, the rules, the spec Addition",
}
NAME_FIX = "Fix: use a short name like payments-stay-inside: lower-case letters, digits and dashes."
RULE = "R-MAP"


class Decision(NamedTuple):  # a NamedTuple, not a dataclass: the file is loaded by path, outside sys.modules
    id: str
    title: str
    date: str
    modules: tuple[str, ...]
    features: tuple[str, ...]
    rules: tuple[str, ...]
    supersedes: tuple[str, ...]  # every id its `- Supersedes:` lines name
    words: str
    changed: str
    file: str  # docs/decisions/<id>-<name>.md
    lines: dict[str, int]  # the line each tag is first on
    items: dict[str, tuple[str, ...]]  # each list tag's items as written
    unread: tuple[tuple[int, str], ...]  # (line number, line) that looks like `- Supersedes:` and isn't read as it
    ref: str = ""  # "" for this checkout; the ref it was read from for a decision only main has (merged())


class Problem(NamedTuple):
    file: str
    line: int | None
    what: str
    fix: str

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        what, fix = self.what.rstrip("."), self.fix.rstrip(".")
        return f"{RULE} broken in {where}: {what}.\nFix: {fix}. Why: docs/rules.md#{RULE.lower()}"


# --- ids and files ------------------------------------------------------------------------------------------


def decision_id(name: str) -> int | None:
    """The id in a decision file's name (`0003-x.md` -> 3), or None for any other file."""
    m = FILE.fullmatch(name.rsplit("/", 1)[-1])
    return int(m.group(1)) if m else None


def local_names(decisions_dir: Path) -> list[str]:
    if not decisions_dir.is_dir():
        return []
    return sorted(p.name for p in decisions_dir.iterdir() if p.is_file() and decision_id(p.name) is not None)


def links(decisions_dir: Path) -> list[str]:
    """Decision file names that are links: nothing reads a link (it could stand in for any file)."""
    if not decisions_dir.is_dir():
        return []
    return sorted(p.name for p in decisions_dir.iterdir() if p.is_symlink() and decision_id(p.name) is not None)


def misnamed(decisions_dir: Path) -> list[str]:
    """Files in the folder whose name starts with a digit and isn't a decision's (`0002-Take-Back.md`,
    `0002_take_back.md`, `002-x.md`): nothing reads them."""
    if not decisions_dir.is_dir():
        return []
    return sorted(
        p.name
        for p in decisions_dir.iterdir()
        if p.name[:1].isdigit() and decision_id(p.name) is None and (p.is_file() or p.is_symlink())
    )


def origin_main_names(root: Path) -> list[str]:
    """Decision files on origin/main, or [] without git, outside a repo, or before the first push."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-tree", "--name-only", "origin/main", f"{FOLDER}/"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return [line.rsplit("/", 1)[-1] for line in result.stdout.splitlines() if decision_id(line) is not None]


def known_names(root: Path) -> list[str]:
    """Every decision file name this repository knows of, on any branch: origin/main, every local branch, every
    remote branch it has fetched, and every checked-out worktree's folder (a decision written there and not yet
    committed counts). Two branches cut from main each take the next id from here, so they never both take
    0006. Without git, outside a repo or on any error the answer is just origin/main's."""
    names = set(origin_main_names(root))
    refs = _git(root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes")
    for ref in (refs or b"").decode("utf-8", errors="replace").split():
        listed = _git(root, "ls-tree", "--name-only", ref, f"{FOLDER}/")
        if listed:
            names |= {line.rsplit("/", 1)[-1] for line in listed.decode("utf-8", errors="replace").splitlines()}
    trees = _git(root, "worktree", "list", "--porcelain")
    for line in (trees or b"").decode("utf-8", errors="replace").splitlines():
        if line.startswith("worktree "):
            names |= set(local_names(Path(line.removeprefix("worktree ")) / FOLDER))
    return sorted(n for n in names if decision_id(n) is not None)


def rewritten(root: Path) -> list[str]:
    """Decision files that were on main where this branch left it and are changed or gone here. A decision that is
    merged is the record of what the owner said: a newer one replaces it, nothing rewrites it. Without git or a
    main there is nothing to compare with."""
    for main in ("refs/remotes/origin/main", "refs/heads/main"):
        base = _git(root, "merge-base", "HEAD", main)
        if base:
            break
    else:
        return []
    changed = ["diff", "--name-only", "--diff-filter=a", "--no-renames", "-z", base.decode().strip(), "--", FOLDER]
    found = _git(root, *changed)
    names = (found or b"").decode("utf-8", errors="replace").split("\0")
    return sorted(name for name in names if decision_id(name) is not None)


def next_id(decisions_dir: Path, also: Iterable[str] = ()) -> int:
    """One more than the highest id in the folder or in `also`; gaps are never refilled."""
    ids = [i for name in [*local_names(decisions_dir), *also] if (i := decision_id(name)) is not None]
    return max(ids, default=0) + 1


def duplicates(root: Path) -> dict[int, list[str]]:
    """Ids used by more than one file name, here or on origin/main."""
    names: dict[int, set[str]] = {}
    for name in [*local_names(root / FOLDER), *origin_main_names(root)]:
        number = decision_id(name)
        if number is not None:
            names.setdefault(number, set()).add(name)
    return {i: sorted(n) for i, n in sorted(names.items()) if len(n) > 1}


# --- what the repo names: its modules (architecture/layers.toml) and the rule id grammar ------------------------


def layer_names(root: Path) -> tuple[list[str], dict[str, str]] | None:
    """(the modules in architecture/layers.toml, its `[renamed]` table: old name -> new name), or None when
    the repo has no layer map. Raises ValueError when the file can't be read."""
    path = root / LAYERS
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ValueError(f"{LAYERS} can't be read ({type(e).__name__})") from e
    layers = data.get("layers")
    if not isinstance(layers, list):
        raise ValueError(f"{LAYERS} has no `layers` list")
    names = [m for layer in layers if isinstance(layer, list) for m in layer if isinstance(m, str)]
    renamed = data.get("renamed", {})
    renamed = {k: v for k, v in renamed.items() if isinstance(v, str)} if isinstance(renamed, dict) else {}
    return names, renamed


def rule_grammar(root: Path) -> re.Pattern[str] | None:
    """The rule id grammar: tools/checks/registry.py's RULE_ID, where the repo has it (written once)."""
    path = root / REGISTRY
    if not path.is_file():
        return None
    name = "rekha_rule_registry"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up here
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    grammar = getattr(module, "RULE_ID", None)
    return grammar if isinstance(grammar, re.Pattern) else None


def split(value: str | Sequence[str]) -> tuple[str, ...]:
    """`orders, payments` (or a list of such) -> ("orders", "payments"); blanks dropped."""
    parts = [value] if isinstance(value, str) else list(value)
    return tuple(item.strip() for part in parts for item in part.split(",") if item.strip())


# --- a new decision -------------------------------------------------------------------------------------------


def modules_fix(root: Path) -> str:
    try:
        found = layer_names(root)
    except ValueError:
        found = None
    names = ", ".join(found[0]) if found else f"(no {LAYERS} here)"
    return (
        f"Fix: make decision NAME=<short-name> MODULES=<names>, from {LAYERS}: {names}; "
        f"or MODULES={REPO} for a decision about the setup or a yes to something in docs/facts.md's Ask first."
    )


def check_tags(
    root: Path,
    modules: Sequence[str],
    features: Sequence[str],
    rules: Sequence[str],
    supersedes: Sequence[str],
) -> None:
    """Raise ValueError (its text names the value and says the fix) for a tag `new` can't write."""
    if not modules:
        raise ValueError(f"say which modules this decision is about. {modules_fix(root)}")
    for module in modules:
        if not MODULE.fullmatch(module):
            raise ValueError(f"`{module}` isn't a module's name. {modules_fix(root)}")
    if REPO in modules and len(modules) > 1:
        raise ValueError(
            f"`{REPO}` is for a decision about the repo, not one about modules ({', '.join(modules)}). "
            f"Fix: MODULES={REPO} alone, or the module names alone; write two decisions if it is both."
        )
    for feature in features:
        if not FEATURE.fullmatch(feature):
            raise ValueError(f"`{feature}` isn't a feature. Fix: FEATURE=<module>/<feature>, like orders/cancel_order.")
    grammar = rule_grammar(root)
    for rule in rules:
        if (grammar is not None and not grammar.fullmatch(rule)) or (grammar is None and len(rule.split()) != 1):
            raise ValueError(f"`{rule}` isn't a rule id. Fix: RULES=<ids from docs/rules.md>, like R-NEVER-7.")
    here = {name.split("-", 1)[0] for name in local_names(root / FOLDER)}
    for old in supersedes:
        if not DECISION_ID.fullmatch(old):
            raise ValueError(f"`{old}` isn't a decision id. Fix: SUPERSEDES=<ids>, four or more digits, like 0098.")
        if old not in here:
            raise ValueError(
                f"`{old}` isn't a decision here (no {FOLDER}/{old}-*.md). Fix: name an existing decision; if it "
                "is on another branch, merge origin/main first."
            )


def new_decision(
    root: Path,
    name: str,
    title: str | None,
    today: date,
    *,
    modules: Sequence[str],
    features: Sequence[str] = (),
    rules: Sequence[str] = (),
    supersedes: Sequence[str] = (),
) -> Path:
    """Write docs/decisions/NNNN-<name>.md with its tag lines and return its path. Never overwrites."""
    if not NAME.fullmatch(name):
        raise ValueError(f"`{name}` isn't a short name. {NAME_FIX}")
    modules, features, rules, supersedes = split(modules), split(features), split(rules), split(supersedes)
    check_tags(root, modules, features, rules, supersedes)
    folder = root / FOLDER
    number = next_id(folder, also=known_names(root))
    heading = " ".join((title or name.replace("-", " ").capitalize()).split())
    lines = [f"# {number:04d} · {heading}", f"- Date: {today.isoformat()}", f"- Modules: {', '.join(modules)}"]
    for tag, values in (("Features", features), ("Rules", rules), ("Supersedes", supersedes)):
        if values:
            lines.append(f"- {tag}: {', '.join(values)}")
    lines += ["- The owner's words: ", "- What changed: "]
    path = folder / f"{number:04d}-{name}.md"
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:  # "x": fails if the file exists
        f.write("\n".join(lines) + "\n")
    return path


# --- reading decisions, and their status ----------------------------------------------------------------------


def read(path: Path) -> Decision:
    """A decision file as its tags say. A tag line (`- Modules:` and the rest) counts wherever it is, at the
    start of a line; a list tag written on more than one line counts every line."""
    return parse(path.name, path.read_bytes())


def parse(name: str, data: bytes, ref: str = "") -> Decision:
    """read() for a decision's file name and bytes, wherever they come from (a ref of git, for merged())."""
    text = data.decode("utf-8", errors="replace")
    m = FILE.fullmatch(name)
    title = ""
    first: dict[str, int] = {}
    values: dict[str, list[str]] = {}
    changed: list[str] = []
    unread: list[tuple[int, str]] = []
    taking = False
    for n, line in enumerate(text.splitlines(), start=1):
        if not title and line.startswith("# "):
            title = line[2:].split("·", 1)[-1].strip()
        if not line.startswith(SUPERSEDES) and NEAR_SUPERSEDES.match(line):
            unread.append((n, line))
        tag = TAG.match(line)
        if tag:
            key, value = tag.group(1), tag.group(2).strip()
            first.setdefault(key, n)
            values.setdefault(key, []).append(value)
            taking = key == "What changed"
            if taking:
                changed.append(value)
        elif taking and (line[:1] in (" ", "\t") or not line.strip()):
            changed.append(line.strip())
        else:
            taking = False
    items = {key: split(values.get(key, [])) for key in LISTS}
    return Decision(
        id=m.group(1) if m else "",
        title=title,
        date=(values.get("Date") or [""])[0],
        modules=items["Modules"],
        features=items["Features"],
        rules=items["Rules"],
        supersedes=tuple(dict.fromkeys(ID_IN_TEXT.findall("\n".join(values.get("Supersedes", []))))),
        words=(values.get("The owner's words") or [""])[0],
        changed="\n".join(changed).strip(),
        file=f"{FOLDER}/{name}",
        lines=first,
        items=items,
        unread=tuple(unread),
        ref=ref,
    )


def load_all(root: Path) -> list[Decision]:
    """Every decision file in docs/decisions/, oldest id first."""
    folder = root / FOLDER
    names = sorted(local_names(folder), key=lambda n: (decision_id(n) or 0, n))
    return [read(folder / name) for name in names]


MAIN_REFS = ("refs/remotes/origin/main", "refs/heads/main")  # what is merged


def _git(root: Path, *args: str, stdin: bytes = b"") -> bytes | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args], input=stdin, capture_output=True, timeout=20, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def merged(root: Path) -> tuple[list[Decision], str | None]:
    """The decisions on origin/main and on the local main that this checkout doesn't have (by file name), and
    why none could be read (None when it read, or when there is no main to read). A branch cut before a newer
    decision merged still has to show the older one as replaced."""
    have = set(local_names(root / FOLDER))
    if _git(root, "rev-parse", "--is-inside-work-tree") is None:
        return [], None
    found: dict[str, Decision] = {}
    for ref in MAIN_REFS:
        if _git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}") is None:
            continue
        listed = _git(root, "ls-tree", "-z", ref, "--", f"{FOLDER}/")
        if listed is None:
            return (
                [],
                f"git couldn't list the decisions on {ref.removeprefix('refs/remotes/').removeprefix('refs/heads/')}",
            )
        short = ref.removeprefix("refs/remotes/").removeprefix("refs/heads/")
        for entry in listed.decode("utf-8", errors="surrogateescape").split("\0"):
            meta, _, path = entry.partition("\t")
            parts = meta.split(" ")
            name = path.rsplit("/", 1)[-1]
            if len(parts) != 3 or parts[1] != "blob" or decision_id(name) is None or name in have or name in found:
                continue
            data = _git(root, "cat-file", "blob", parts[2])
            if data is None:
                return [], f"git couldn't read {path} on {short}"
            found[name] = parse(name, data, short)
    return sorted(found.values(), key=lambda d: (int(d.id or 0), d.file)), None


def replaced_by(decisions: Iterable[Decision]) -> dict[str, list[str]]:
    """{id: the decisions whose `- Supersedes:` names it}. Every line counts, even one `check` fails, so a
    decision a bad line names is never shown as current."""
    out: dict[str, set[str]] = {}
    for d in decisions:
        for old in d.supersedes:
            out.setdefault(old, set()).add(d.id)
    return {old: sorted(new, key=int) for old, new in out.items()}


def status(decisions: Iterable[Decision]) -> dict[str, str]:
    """{id: "current" | "replaced by 0147" | "replaced by 0147, 0160"}, derived from newer decisions."""
    decisions = list(decisions)
    replaced = replaced_by(decisions)
    out: dict[str, str] = {}
    for d in sorted(decisions, key=lambda d: int(d.id or 0)):
        by = replaced.get(d.id)
        out[d.id] = f"replaced by {', '.join(by)}" if by else "current"
    return out


def open_to_anyone(root: Path) -> dict[str, str]:
    """{operation id: decision id}: the API's addresses a current decision, with the owner's words, opens to people who
    aren't signed in: `- What changed: open to anyone: `take_payment_event`; ...`, one `open to anyone:` for each. The
    screen map's check (R-ROLES) and the back end's own test of its addresses let these through and no others."""
    return _said_yes_to(OPEN, root)


def across_organisations(root: Path) -> dict[str, str]:
    """The same for the addresses that may read every organisation's rows for somebody who is signed in, such as a head
    office's totals: `- What changed: reads across organisations: `get_earnings`; ...` (R-TENANT)."""
    return _said_yes_to(ACROSS, root)


def _said_yes_to(said: re.Pattern[str], root: Path) -> dict[str, str]:
    decisions = load_all(root)
    replaced = replaced_by(decisions)
    return {name: d.id for d in decisions if d.words and d.id not in replaced for name in said.findall(d.changed)}


# --- the checks -----------------------------------------------------------------------------------------------


def _required(d: Decision) -> list[Problem]:
    out: list[Problem] = []
    values = {"Date": d.date, "Modules": d.modules, "The owner's words": d.words, "What changed": d.changed}
    for tag in REQUIRED:
        line = d.lines.get(tag)
        if line is not None and values[tag]:
            continue
        state = "missing" if line is None else "empty"
        fix = (
            f"write {WHAT[tag]} on its `- {tag}:` line while it isn't merged; a merged one never changes, so "
            f"write one that says it in full: make decision NAME=<short-name> MODULES=<modules> SUPERSEDES={d.id}"
        )
        out.append(Problem(d.file, line, f"the `- {tag}:` line is {state}", fix))
    if REPO in d.modules and len(d.modules) > 1:
        what = f"`{REPO}` is mixed with module names ({', '.join(m for m in d.modules if m != REPO)})"
        fix = f"`- Modules: {REPO}` alone, for one about the repo or an ask-first step, or the module names alone"
        out.append(Problem(d.file, d.lines.get("Modules"), what, fix))
    return out


def _supersedes(d: Decision, ids: dict[int, str]) -> list[Problem]:
    """`ids`: each decision's number -> its id as its file name writes it."""
    out: list[Problem] = []
    for n, text in d.unread:  # reads like `- Supersedes:` but isn't it: nothing would read it
        shown = " ".join(text.split())
        shown = shown if len(shown) <= 60 else shown[:57] + "..."
        what = f"`{shown}` isn't read as a `- Supersedes:` line, so the decisions it names stay current"
        fix = (
            "write `- Supersedes: <ids>` at the very start of a line: a dash, one space, that spelling and "
            "capital, then the colon"
        )
        out.append(Problem(d.file, n, what, fix))
    line = d.lines.get("Supersedes")
    for item in d.items.get("Supersedes", ()):
        if not DECISION_ID.fullmatch(item):
            what = f"`- Supersedes:` names `{item}`, which isn't a decision id"
            fix = "write the ids only, comma-separated, like `- Supersedes: 0098, 0120`"
        elif int(item) in ids and ids[int(item)] != item:  # an id is matched as written
            what = f"`- Supersedes:` names {item}, and that decision is written {ids[int(item)]}, so it stays current"
            fix = f"write the id as its file name has it: {ids[int(item)]}"
        elif int(item) not in ids:
            what = f"`- Supersedes:` names {item}, and no decision here has that id"
            fix = "name an existing, older decision; if it is on another branch, merge origin/main first"
        elif int(item) == int(d.id):
            what = f"`- Supersedes:` names {item}, the decision itself"
            fix = "name the older decision this one replaces"
        elif int(item) > int(d.id):
            what = f"`- Supersedes:` names {item}, a newer decision: ids only point backwards"
            fix = f"name an older decision; if {item} replaces this one, its own `- Supersedes:` line says {d.id}"
        else:
            continue
        out.append(Problem(d.file, line, what, fix))
    return out


def _modules(d: Decision, names: set[str], renamed: dict[str, str]) -> list[Problem]:
    out: list[Problem] = []
    for module in d.modules:
        if module == REPO or module in names or module in renamed:
            continue
        what = f"`- Modules:` names `{module}`, which isn't a module in {LAYERS}"
        fix = (
            f"add the module (make new-module NAME={module}); if it was renamed, add "
            f'`{module} = "<its new name>"` under `[renamed]` in {LAYERS}; if the decision no longer applies, '
            "write one that supersedes it"
        )
        out.append(Problem(d.file, d.lines.get("Modules"), what, fix))
    return out


def problems(root: Path, *, fast: bool) -> list[Problem]:
    """What `check` fails on. `fast` (the fast verify level) leaves out the module names."""
    out: list[Problem] = []
    for number, files in duplicates(root).items():
        what = f"id {number:04d} is used by {', '.join(files)}"
        fix = (
            "the branch merged later renumbers its file: "
            "`make decision NAME=<short-name> MODULES=<modules>`, move "
            "the text there, delete the old file, and update the places that cite the old id"
        )
        out.append(Problem(f"{FOLDER}/{files[-1]}", None, what, fix))
    for file in rewritten(root):
        fix = (
            f"put it back (git checkout main -- {file}), and record the change as a decision of its own: make "
            f"decision NAME=<short-name> MODULES=<modules> SUPERSEDES={file.rsplit('/', 1)[-1].split('-', 1)[0]}"
        )
        out.append(Problem(file, None, "a decision that is on main changed or is gone", fix))
    linked = set(links(root / FOLDER))
    for name in sorted(linked):
        what = "a decision file is a link, which nothing reads"
        out.append(Problem(f"{FOLDER}/{name}", None, what, "make it a plain file with the decision's text"))
    for name in misnamed(root / FOLDER):
        what = (
            "this file isn't named like a decision (`<id>-<short-name>.md`: four or more digits, a dash, then "
            "lower-case letters, digits and dashes), so nothing reads it"
        )
        fix = (
            "give it a decision's name (make decision NAME=<short-name> MODULES=<modules> writes one), or move "
            f"it out of {FOLDER}/ if it isn't a decision"
        )
        out.append(Problem(f"{FOLDER}/{name}", None, what, fix))
    decisions = [d for d in load_all(root) if d.file.rsplit("/", 1)[-1] not in linked]
    ids = {int(d.id): d.id for d in decisions}
    current = {d.id for d in decisions} - set(replaced_by(decisions))
    layers: tuple[list[str], dict[str, str]] | None = None
    if not fast:
        try:
            layers = layer_names(root)
        except ValueError as e:
            out.append(Problem(LAYERS, None, f"{e}, so the decisions' modules can't be checked", f"fix {LAYERS}"))
    for d in decisions:
        if d.id in current:
            out += _required(d)
            if layers is not None:
                out += _modules(d, set(layers[0]), layers[1])
        out += _supersedes(d, ids)
    return out


# --- the command line -----------------------------------------------------------------------------------------


def _new(args: argparse.Namespace, root: Path) -> int:
    modules = split(args.modules or "")
    try:
        path = new_decision(
            root,
            args.name,
            args.title,
            date.today(),
            modules=modules,
            features=split(args.feature or ""),
            rules=split(args.rules or ""),
            supersedes=split(args.supersedes or ""),
        )
    except ValueError as e:
        print(f"decision.py: {e}", file=sys.stderr)
        return 2
    except FileExistsError as e:
        print(f"decision.py: {e.filename} already exists, so nothing was written. Fix: run it again.", file=sys.stderr)
        return 1
    try:
        found = layer_names(root)
    except ValueError:
        found = None
    known = {*found[0], *found[1]} if found is not None else set()
    for module in modules if found is not None else ():
        if module != REPO and module not in known:
            print(
                f"decision.py: `{module}` isn't in {LAYERS} yet: make new-module NAME={module} adds it "
                "(make verify fails until it is there).",
                file=sys.stderr,
            )
    print(path.relative_to(root).as_posix())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="decision.py", description="Decision files, their ids and tags.")
    parser.add_argument("--root", type=Path, default=Path("."), help="the repo (default: this folder)")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="write the next decision file and print its path")
    new.add_argument("name", help="a short name, like payments-stay-inside")
    new.add_argument("--modules", help=f"the modules it is about, comma-separated, or {REPO}")
    new.add_argument("--feature", help="module/feature, comma-separated")
    new.add_argument("--rules", help="rule ids, comma-separated")
    new.add_argument("--supersedes", help="the ids of the decisions it replaces, comma-separated")
    new.add_argument("--title", help="the heading (default: from the name)")
    new.add_argument("--root", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    check = sub.add_parser("check", help="fail on an id used twice or a decision file the checks don't pass")
    check.add_argument("--fast", action="store_true", help="leave out the module names (the fast verify level)")
    check.add_argument("--root", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root: Path = args.root

    if args.command == "new":
        return _new(args, root)

    found = problems(root, fast=args.fast)
    for problem in found:
        print(problem, file=sys.stderr)
    if found:
        return 1
    count = len(local_names(root / FOLDER))
    print(f"{count} decisions, no id used twice, each one tagged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
