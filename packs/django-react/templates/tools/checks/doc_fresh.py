"""The doc-fresh check: AGENTS.md stays short and true, and the docs stay fresh (section 05: R-MAP).

For every AGENTS.md in the repo (the root one and each module's):
- it is under `max_lines` lines (100 by default);
- every `make <target>` it names in a code span is a target in the Makefile;
- every path it names in a code span exists, from the repo's root or from the AGENTS.md's own folder
  (a bare file name, like `manage.py`, may be anywhere); and every `modules.<name>...` it names is a
  module of backend/;
- it has its CLAUDE.md beside it, which reads `@AGENTS.md`.
A code span holding `<`, `*`, `{`, `NNNN` or `...` is an example, not a path, and isn't looked up.

Docs past their `last_verified` limit (front matter `last_verified: YYYY-MM-DD`, older than the
instance's `days`) are printed on a whole run, not failed: `make health` reports them.
`stale(root, today, days)` lists them for tools/health.

The [[instance]] in tools/checks/doc_fresh.toml: `max_lines`, `days`, `allow_missing` (paths a later
part of Rekha's setup writes; Rekha's own tests fail once they exist), `message`, `fix`.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path
from typing import Any

import checklib
import registry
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


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    for key in ("max_lines", "days"):
        value = instance.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise checklib.DataError(f"{where}: `{key}` must be a whole number above 0. Fix: set it.")
    checklib.strings(instance.get("allow_missing"), f"{where}: allow_missing")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [AGENTS]


# --- AGENTS.md -------------------------------------------------------------------------------------------------------


def make_targets(root: Path) -> set[str]:
    path = root / "Makefile"
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    return set(TARGET.findall(text))


def _looks_like_path(text: str) -> bool:
    if " " in text or EXAMPLE.search(text) or text.startswith(("-", "http:", "https:", "@")):
        return False
    return "/" in text or text.endswith(EXTENSIONS)


def _exists(text: str, folder: Path, root: Path, names: set[str], beside: list[str]) -> bool:
    """Whether a path named in AGENTS.md is there: from the repo's root or the AGENTS.md's folder; a
    bare file name also in a folder named on the same line (`tools/x/`: `a.py`, `b.py`), or anywhere."""
    rel = text.rstrip("/").removeprefix("./")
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
    """`modules.accounts.api` exists when backend/modules/accounts does, and api.py in it (a
    function or class named after it isn't looked up)."""
    parts = dotted.split(".")
    path = root / "backend"
    for i, part in enumerate(parts):
        if (path / part).is_dir():
            path = path / part
        elif (path / f"{part}.py").is_file():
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
                    out.append((number, f"`{content}` isn't a module in backend/", "name the module as it is now"))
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
    """Every AGENTS.md is read on every run (a renamed file it names is anywhere in the repo)."""
    for instance in instances:
        validate(instance)
    every = checklib.all_files(root)
    agents = [f for f in every if f == AGENTS or f.endswith("/" + AGENTS)]
    names = {f.rsplit("/", 1)[-1] for f in every}
    make = make_targets(root)
    found: list[Violation] = []
    for instance in instances:
        for rel in agents:
            for line, what, fix in agents_problems(rel, root, instance, names, make):
                found.append(Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", fix))
        if files is None:
            _say_stale(root, instance["days"])
    return found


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
    """A module's AGENTS.md that has grown long, names a path and a make target that don't exist, and
    has no CLAUDE.md beside it."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    filler = [f"- Note {i}." for i in range(instance["max_lines"])]
    return {
        f"backend/modules/core/{tag}_long/AGENTS.md": "\n".join(["# planted", "", *filler]) + "\n",
        f"backend/modules/core/{tag}_wrong/AGENTS.md": (
            "# planted\n\n- The rules are in `docs/planted-missing.md`; run `make planted-target` first.\n"
            "- Import only from `modules.planted_missing.api`.\n"
        ),
    }
