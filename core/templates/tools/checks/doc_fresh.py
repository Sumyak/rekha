"""The doc-fresh check: AGENTS.md stays short and true, the docs stay fresh, the repo matches its profile, and
every id a doc cites exists (section 05: R-MAP).

Each [[instance]] in tools/checks/doc_fresh.toml has a `kind`, and each kind has its own keys, targets, check
and planted example (plan 08 T3). An instance with no `kind` is `agents`, as before.

`agents`: for every AGENTS.md in the repo (the root one and each module's):
- it is under `max_lines` lines (100 by default);
- every `make <target>` it names in a code span is a target in the Makefile;
- every path it names in a code span exists, from the repo's root or from the AGENTS.md's own folder
  (a bare file name, like `manage.py`, may be anywhere); and every `modules.<name>...` it names is a
  module of the app;
- it has its CLAUDE.md beside it, which reads `@AGENTS.md`.
A code span holding `<`, `*`, `{`, `NNNN` or `...` is an example, not a path, and isn't looked up.
Docs past their `last_verified` limit (front matter `last_verified: YYYY-MM-DD`, older than the
instance's `days`) are printed on a whole run, not failed: `make health` reports them.
`stale(root, today, days)` lists them for tools/health. Keys: `max_lines`, `days`, `allow_missing` (paths a
later part of Rekha's setup writes; Rekha's own tests fail once they exist).

`render-fresh`: .rekha/profile.json is the profile the repo was last rendered from. Its hash (tools/rules.py's
`profile_sha256`: the never rules, the activated rows and the module seed aside, which `make rules` and the
never checks cover) is the one .rekha/manifest.json records. A profile edited without a render fails.

`references`: in the active product documents (every AGENTS.md, docs/facts.md, docs/rules.md, docs/spec/,
docs/plans/active/, and the skills and agents in .claude/ that aren't vendored), outside fenced code:
- every rule id (registry.RULE_ID; the family names R-NEVER and R-NEVER-n are allowed) is in
  tools/checks/rules.json;
- every decision id has its file in docs/decisions/. An id is read only where it is written as one:
  `decision NNNN`, `decisions NNNN, NNNN`, `Addition (NNNN)`, `Addition (<date>, NNNN)`, a
  `docs/decisions/NNNN-` path, and a `- Supersedes:` line; a year or a count is never an id;
- every link to an anchor of docs/facts.md or docs/rules.md is an anchor the file has on GitHub (a heading's, or
  the `<a name>` line above a rule's entry), and the root AGENTS.md names docs/facts.md.
History and research (docs/decisions/, docs/plans/done/, docs/handoffs/, docs/research/) are never read: they
may cite what is gone.

Every instance has `message` and `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import checklib
import registry
import stack
from report import Violation

CAPABILITY = "doc-fresh"
AGENTS = "AGENTS.md"
TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(?!=)", re.M)
MAKE = re.compile(r"(?:^|[\s(;&|])make\s+([a-z0-9][a-z0-9-]*)")
EXAMPLE = re.compile(r"[<>*{}]|\.\.\.|…|NNNN|\$")
EXTENSIONS = (
    ".md", ".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".toml", ".yml", ".yaml", ".txt", ".css", ".html", ".sql",
    ".lock", ".cfg", ".ini", ".sh",
)  # fmt: skip
FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
VERIFIED = re.compile(r"^last_verified:\s*(\d{4}-\d{2}-\d{2})\s*$", re.M)


KINDS = ("agents", "render-fresh", "references")


def kind(instance: dict[str, Any]) -> str:
    """The instance's kind: `agents` when it names none (the files written before plan 08 T3)."""
    value = instance.get("kind", "agents")
    if value not in KINDS:
        raise checklib.DataError(
            f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: `kind` is {value!r}. "
            f"Fix: use one of {', '.join(KINDS)}."
        )
    return value


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']} ({kind(instance)})"
    if kind(instance) != "agents":
        return
    for key in ("max_lines", "days"):
        value = instance.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise checklib.DataError(f"{where}: `{key}` must be a whole number above 0. Fix: set it.")
    checklib.strings(instance.get("allow_missing"), f"{where}: allow_missing")


def targets(instance: dict[str, Any]) -> list[str]:
    """What each kind looks at, for `run.py empty`: the AGENTS.md files; nothing a glob names for the profile
    (it lives under .rekha/, which no check walks); the root AGENTS.md for the references."""
    validate(instance)
    return [] if kind(instance) == "render-fresh" else [AGENTS]


# --- AGENTS.md -------------------------------------------------------------------------------------------------------


def make_targets(root: Path) -> set[str]:
    path = root / "Makefile"
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    return set(TARGET.findall(text))


def _looks_like_path(text: str) -> bool:
    if " " in text or EXAMPLE.search(text) or text.startswith(("-", "http:", "https:", "@")):
        return False
    return "/" in text or text.endswith(EXTENSIONS)


def _imported(text: str, root: Path) -> str:
    """`#modules/orders/api.ts` as the path that the `imports` of the root package.json give it; anything else as it
    is."""
    path = root / "package.json"
    if not text.startswith("#") or not path.is_file():
        return text
    for name, where in json.loads(path.read_text(encoding="utf-8")).get("imports", {}).items():
        if name.endswith("*") and text.startswith(name[:-1]) and isinstance(where, str):
            return where.replace("*", text[len(name) - 1 :])
    return text


def _exists(text: str, folder: Path, root: Path, names: set[str], beside: list[str]) -> bool:
    """Whether a path named in AGENTS.md is there: from the repo's root or the AGENTS.md's folder; a
    bare file name also in a folder named on the same line (`tools/x/`: `a.py`, `b.py`), or anywhere."""
    rel = _imported(text, root).rstrip("/").removeprefix("./")
    if (root / rel).exists() or (folder / rel).exists():
        return True
    if "/" in rel:
        return False
    return rel in names or any((root / f / rel).exists() for f in beside)


def _allowed(text: str, allowed: set[str], beside: list[str]) -> bool:
    """A path a later part of Rekha's setup writes: listed in `allow_missing`, or inside a folder that is."""
    rel = text.rstrip("/").removeprefix("./")
    folders = {a.rstrip("/") for a in allowed}
    if rel in folders or any(rel.startswith(f + "/") for f in folders):
        return True
    return "/" not in rel and any(f.rstrip("/") in folders for f in beside)


def _module_exists(dotted: str, root: Path) -> bool:
    """`modules.accounts.api` exists when the module's folder does, and its api file in it (a
    function or class named after it isn't looked up)."""
    parts = dotted.split(".")
    path = (root / stack.MODULES).parent
    for i, part in enumerate(parts):
        if (path / part).is_dir():
            path = path / part
        elif any((path / f"{part}.{ending}").is_file() for ending in ("py", "ts")):
            return True
        else:
            return i >= 3  # modules.<name>.<file> was found; what follows is a name inside it
    return True


def agents_problems(
    rel: str, root: Path, instance: dict[str, Any], names: set[str], make: set[str]
) -> list[tuple[int | None, str, str]]:
    """(line, what, fix) for one AGENTS.md."""
    path = root / rel
    folder = path.parent
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    out: list[tuple[int | None, str, str]] = []
    if len(lines) >= instance["max_lines"]:
        out.append(
            (
                None,
                f"it is {len(lines)} lines long; an AGENTS.md stays under {instance['max_lines']}",
                "move detail into docs/ and point to it from one line here",
            )
        )
    allowed = set(checklib.strings(instance.get("allow_missing"), "allow_missing"))
    for number, line in enumerate(lines, 1):
        try:
            spans = registry.code_spans(line, number)
        except registry.RegistryError:
            spans = []
        beside = [c.strip() for _, _, c in spans if c.strip().endswith("/") and _looks_like_path(c.strip())]
        for _, _, content in spans:
            content = content.strip()
            for target in MAKE.findall(content):
                if target not in make:
                    out.append(
                        (number, f"`make {target}` isn't a target in the Makefile", "name a target the Makefile has")
                    )
            if content.startswith("make ") or _allowed(content, allowed, beside):
                continue
            if re.fullmatch(r"modules(?:\.[a-z_][a-z0-9_]*)+", content):
                if not _module_exists(content, root):
                    out.append(
                        (number, f"`{content}` isn't a module in {stack.MODULES}/", "name the module as it is now")
                    )
            elif _looks_like_path(content) and not _exists(content, folder, root, names, beside):
                out.append(
                    (
                        number,
                        f"`{content}` names a path that doesn't exist",
                        "point it at where the file is now, or remove it",
                    )
                )
    stub = folder / "CLAUDE.md"
    if not stub.is_file() or "@AGENTS.md" not in stub.read_text(encoding="utf-8", errors="replace"):
        out.append(
            (
                None,
                f"there's no {(Path(rel).parent / 'CLAUDE.md').as_posix()} reading `@AGENTS.md` beside it",
                "add a CLAUDE.md beside it holding the one line `@AGENTS.md`",
            )
        )
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """Every instance, by its kind. Each kind reads the whole repo on every run: a renamed file an AGENTS.md
    names is anywhere, and a removed rule or decision leaves the doc that cites it unchanged."""
    for instance in instances:
        validate(instance)
    found: list[Violation] = []
    every: list[str] | None = None
    for instance in instances:
        which = kind(instance)
        if which == "agents":
            every = every if every is not None else checklib.all_files(root)
            problems = _agents(instance, root, every)
            if files is None:
                _say_stale(root, instance["days"])
        elif which == "render-fresh":
            problems = render_fresh_problems(root)
        else:
            problems = references_problems(root)
        for rel, line, what, fix in problems:
            found.append(Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", fix))
    return found


def _agents(instance: dict[str, Any], root: Path, every: list[str]) -> list[tuple[str, int | None, str, str]]:
    agents = [f for f in every if f == AGENTS or f.endswith("/" + AGENTS)]
    names = {f.rsplit("/", 1)[-1] for f in every}
    make = make_targets(root)
    return [
        (rel, line, what, fix)
        for rel in agents
        for line, what, fix in agents_problems(rel, root, instance, names, make)
    ]


# --- render-fresh ------------------------------------------------------------------------------------------------

PROFILE = ".rekha/profile.json"
MANIFEST = ".rekha/manifest.json"
RENDER = f"rekha render --profile {PROFILE}"


def rules_tool(root: Path) -> ModuleType:
    """The repo's tools/rules.py, which holds the profile's hash (the render computes it with the same file)."""
    path = root / "tools" / "rules.py"
    spec = importlib.util.spec_from_file_location("rekha_repo_rules", path)
    if not path.is_file() or spec is None or spec.loader is None:
        raise checklib.DataError("tools/rules.py is missing. Fix: run this through `make`, which puts it back.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_fresh_problems(root: Path) -> list[tuple[str, int | None, str, str]]:
    """(path, line, what, fix) when the profile isn't the one the repo was rendered from."""
    try:
        profile = json.loads((root / PROFILE).read_text(encoding="utf-8"))
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        return [(PROFILE, None, f"{Path(e.filename).name} is missing", "restore it from git")]
    except (OSError, ValueError) as e:
        return [(PROFILE, None, f"the profile or the manifest can't be read ({e})", "restore it from git")]
    recorded = manifest.get("profile_sha256") if isinstance(manifest, dict) else None
    if not isinstance(profile, dict) or not isinstance(recorded, str):
        return [
            (
                PROFILE,
                None,
                f"{MANIFEST} doesn't record which profile the repo was rendered from",
                f"run `{RENDER}`, which records it",
            )
        ]
    if rules_tool(root).profile_sha256(profile) != recorded:
        return [
            (
                PROFILE,
                None,
                "it was changed after the last render, so the repo's rules, checks and docs follow an older one",
                f"run `{RENDER}` (an owner's answer changes through a render; a never through the add-check skill "
                "and `make rules`)",
            )
        ]
    return []


# --- references --------------------------------------------------------------------------------------------------

ACTIVE_FILES = ("docs/facts.md", "docs/rules.md")
ACTIVE_FOLDERS = ("docs/spec/", "docs/plans/active/", ".claude/skills/", ".claude/agents/")
FAMILIES = {"R-NEVER", "R-NEVER-N"}  # the owner's rules as a family, not one rule
RULE_REF = re.compile(rf"(?<![A-Za-z0-9_-])({registry.RULE_ID.pattern})(?![A-Za-z0-9_])")
NUMBER = checklib.DECISION_ID.pattern
DECISION_REFS = (
    re.compile(rf"\b[Dd]ecision ({NUMBER})\b"),
    re.compile(rf"\b[Dd]ecisions ((?:{NUMBER})(?:(?:, | and |, and )(?:{NUMBER}))*)\b"),
    re.compile(rf"\bAddition \(({NUMBER})\)"),
    re.compile(rf"\bAddition \([^()]*?, ({NUMBER})\)"),
    re.compile(rf"\bdocs/decisions/({NUMBER})-"),
    re.compile(r"^\s*- Supersedes:(.*)$"),
)
ENTRY_HEAD = re.compile(rf"^### ({registry.RULE_ID.pattern}): ")
ANCHOR_REF = re.compile(r"\b(docs/(?:facts|rules)\.md)#([A-Za-z0-9_-]+)")
FENCE = re.compile(r"^ {0,3}(```|~~~)")


def active_documents(root: Path) -> list[str]:
    """The product documents an agent reads as true now, sorted; a vendored skill aside."""
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError, AttributeError):
        manifest = {}
    vendored = {rel for rel, e in manifest.items() if isinstance(e, dict) and e.get("kind") == "vendored"}
    out = []
    for rel in checklib.all_files(root):
        if rel in vendored or not rel.endswith(".md"):
            continue
        if rel == AGENTS or rel.endswith("/" + AGENTS) or rel in ACTIVE_FILES or rel.startswith(ACTIVE_FOLDERS):
            out.append(rel)
    return out


def _decisions(root: Path) -> set[str]:
    folder = root / "docs" / "decisions"
    found = set()
    for path in folder.iterdir() if folder.is_dir() else []:
        m = re.match(rf"({NUMBER})-.*\.md$", path.name)
        if m and path.is_file():
            found.add(m.group(1))
    return found


def _rule_ids(root: Path) -> set[str]:
    try:
        return {r["id"] for r in checklib.load_rules(root)}
    except checklib.DataError:
        return set()


def cited_decisions(line: str) -> list[str]:
    """The decision ids a line cites in one of the canonical forms."""
    found: list[str] = []
    for pattern in DECISION_REFS:
        for m in pattern.finditer(line):
            found += re.findall(rf"(?<![0-9]){NUMBER}(?![0-9])", m.group(1))
    return list(dict.fromkeys(found))


def references_problems(root: Path) -> list[tuple[str, int | None, str, str]]:
    """(path, line, what, fix) for each id or anchor an active document cites that doesn't exist."""
    rules = _rule_ids(root)
    decisions = _decisions(root)
    targets = {
        rel: rules_tool(root).anchors((root / rel).read_text(encoding="utf-8")) if (root / rel).is_file() else set()
        for rel in ("docs/facts.md", "docs/rules.md")
    }
    out: list[tuple[str, int | None, str, str]] = []
    for rel in active_documents(root):
        fence = False
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if FENCE.match(line):
                fence = not fence
                continue
            if fence:
                continue
            entry = ENTRY_HEAD.match(line) if rel == "docs/rules.md" else None
            if entry and entry.group(1) not in rules and entry.group(1) not in FAMILIES:
                # A render that drops a rule (an answer changed) leaves its entry in the team's
                # docs/rules.md: one finding for the entry, which is what to remove.
                out.append(
                    (
                        rel,
                        number,
                        f"it has an entry for {entry.group(1)}, which isn't a rule of this repo "
                        "(tools/checks/rules.json)",
                        "remove the entry (its anchor line, its heading and its bullets), or, if the rule should "
                        "stay, ask the owner: a rule comes back through the profile",
                    )
                )
                continue
            for rule in dict.fromkeys(m.group(1) for m in RULE_REF.finditer(line)):
                if rule not in rules and rule not in FAMILIES:
                    out.append(
                        (
                            rel,
                            number,
                            f"it cites {rule}, which isn't a rule of this repo (tools/checks/rules.json)",
                            'cite a rule this repo has, or describe it in words ("the append-only rule in '
                            'docs/rules.md, if this repo has one")',
                        )
                    )
            for decision in cited_decisions(line):
                if decision not in decisions:
                    out.append(
                        (
                            rel,
                            number,
                            f"it cites decision {decision}, which has no file in docs/decisions/",
                            "cite the decision by its number as docs/decisions/ has it",
                        )
                    )
            for target, name in ANCHOR_REF.findall(line):
                if name not in targets[target]:
                    out.append(
                        (
                            rel,
                            number,
                            f"it links to {target}#{name}, which {target} has no heading or anchor for",
                            f"link to one of {target}'s headings (a rule's entry is {target}#<its id, lower case>)",
                        )
                    )
    agents = root / AGENTS
    if agents.is_file() and "docs/facts.md" not in agents.read_text(encoding="utf-8", errors="replace"):
        out.append(
            (
                AGENTS,
                None,
                "it doesn't name docs/facts.md, where who decides, who merges, ask-first and the never list are",
                "add the line that points to docs/facts.md",
            )
        )
    return out


# --- stale docs -------------------------------------------------------------------------------------------------------


def last_verified(path: Path) -> datetime.date | None:
    m = FRONT.match(path.read_text(encoding="utf-8", errors="replace"))
    found = VERIFIED.search(m.group(1)) if m else None
    if found is None:
        return None
    try:
        return datetime.date.fromisoformat(found.group(1))
    except ValueError:
        return None


def stale(root: Path, today: datetime.date, days: int) -> list[Path]:
    """Docs (Markdown with `last_verified` front matter) last verified more than `days` days before
    `today`, sorted. For tools/health."""
    out = []
    for rel in checklib.all_files(root):
        if not rel.endswith(".md"):
            continue
        when = last_verified(root / rel)
        if when is not None and (today - when).days > days:
            out.append(root / rel)
    return out


def _say_stale(root: Path, days: int) -> None:
    old = stale(root, datetime.date.today(), days)
    if old:
        listed = ", ".join(p.relative_to(root).as_posix() for p in old)
        print(
            f"R-MAP: {len(old)} doc(s) not verified in {days} days: {listed}. Read each against the code, "
            "then set its last_verified date. (Reported, not failed.)",
            file=sys.stderr,
        )


# --- the planted example -------------------------------------------------------------------------------------------


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A breaking example for one instance, at a path of its own. `agents`: a module's AGENTS.md that has grown
    long, names a path and a make target that don't exist, and has no CLAUDE.md beside it (new files).
    `render-fresh`: the profile with an answer changed and no render after it. `references`: docs/facts.md
    citing a rule, a decision and an anchor that don't exist. The last two change a file that is there, so the
    harness plants them in a copy of the repo (`harness.in_copy`), never in the working tree."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    which = kind(instance)
    if which == "render-fresh":
        profile = json.loads((root / PROFILE).read_text(encoding="utf-8"))
        profile["created"] = "1999-01-01" if profile.get("created") != "1999-01-01" else "1999-01-02"
        return {PROFILE: json.dumps(profile, indent=2, ensure_ascii=False) + "\n"}
    if which == "references":
        facts = (root / "docs/facts.md").read_text(encoding="utf-8")
        return {
            "docs/facts.md": facts
            + "Planted: R-PLANTED-MISSING, decision 99999, and `docs/facts.md"
            + "#planted-missing`.\n"
        }
    filler = [f"- Note {i}." for i in range(instance["max_lines"])]
    return {
        f"{stack.MODULES}/core/{tag}_long/AGENTS.md": "\n".join(["# planted", "", *filler]) + "\n",
        f"{stack.MODULES}/core/{tag}_wrong/AGENTS.md": (
            "# planted\n\n- The rules are in `docs/planted-missing.md`; run `make planted-target` first.\n"
            "- Import only from `modules.planted_missing.api`.\n"
        ),
    }
