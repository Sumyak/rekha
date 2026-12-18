#!/usr/bin/env python3
"""make new-module NAME=orders [ABOVE=accounts] [CRITICAL=1 DECISION=0012]: a new module in section 04's shape.

Writes backend/modules/<name>/ (api.py, models.py, adapters.py, AGENTS.md, CLAUDE.md = @AGENTS.md,
tasks.py if the product has background jobs), docs/spec/<name>.md, and adds the module to
architecture/layers.toml and to INSTALLED_APPS. The new module gets its own layer, directly
above ABOVE (default: directly above `accounts`, below the product's other modules), so it may
import ABOVE and everything below it, and nothing above it may be imported by it.

With CRITICAL=1 (plan 08 T16) the module is also a critical one, in one operation that is all or nothing. A
module that is already there is made critical the same way, with no files of its own written. First it checks
that it can finish, and writes nothing if not: the owner's decision is current, quotes them and names both the
module and .rekha/profile.json on its `- What changed:` line (the guard's `require_decision`, `require_all`);
`rekha` is on PATH (being critical changes files Rekha owns: docs/facts.md, the reviewers, the pure-logic
rule's check data and planted test); the profile with the module added renders. Then, together: the module
(as without CRITICAL), `critical` in architecture/layers.toml, `answers.H1` and `modules.layers` in
.rekha/profile.json, `rekha render`, the entries the render leaves to docs/rules.md (the team's file: the
pure-logic rule's entry, which names the critical modules), the spec page's `Critical: yes` and its Addition
line, and `make rules`. A failure or a stop puts every file back. The use is logged in
.rekha/logs/wrappers.jsonl, as the guard's wrappers log theirs.

Written by Rekha; standard library only (the repo's tools/rules.py and guard are loaded from the repo).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

from scaffold_common import (
    APPS_BEGIN,
    APPS_END,
    LAYERS_FILE,
    MODULES,
    RESERVED_MODULES,
    ROOT,
    SETTINGS_FILE,
    ScaffoldError,
    check_block,
    check_free,
    check_layers_line,
    check_name,
    edit_block,
    fail,
    fill,
    has_jobs,
    module_names,
    read_layers,
    shape_text,
    title,
    write_layers,
    write_new,
)

FILES = [
    ("__init__.py", "__init__.py"),
    ("api.py", "api.py"),
    ("models.py", "models.py"),
    ("adapters.py", "adapters.py"),
    ("AGENTS.md", "AGENTS.md"),
    ("CLAUDE.md", "CLAUDE.md"),
    ("migrations__init__.py", "migrations/__init__.py"),
    ("tests__init__.py", "tests/__init__.py"),
]
JOBS_FILE = ("tasks.py", "tasks.py")


def spec_page(name: str) -> Path:
    return Path("docs/spec") / f"{name}.md"


def layer_index_above(root: Path, above: str | None) -> int:
    """Where a new single-module layer goes: directly above `above` (default: above `accounts`)."""
    layers = read_layers(root)
    target = above or "accounts"
    for i, layer in enumerate(layers):
        if target in layer:
            return i
    raise ScaffoldError(
        f"There's no module `{target}` in architecture/layers.toml. Fix: use one of the listed modules."
    )


def create(root: Path, name: str, layer_index: int, today: str | None = None) -> list[Path]:
    """Write the module and register it. Returns the files written (the module's and the spec page)."""
    check_name(name, "module", reserved=RESERVED_MODULES)
    layers = read_layers(root)
    if any(name in layer for layer in layers) or (root / MODULES / name).exists():
        raise ScaffoldError(f"A module called `{name}` already exists. Fix: choose another name.")
    if not 0 <= layer_index < len(layers):
        raise ScaffoldError(f"Layer {layer_index} doesn't exist (there are {len(layers)}). Fix: use ABOVE=<a module>.")
    # Everything that could refuse is checked before the first file is written.
    check_layers_line(root)
    check_block(root, SETTINGS_FILE, APPS_BEGIN, APPS_END)
    files = [*FILES, *([JOBS_FILE] if has_jobs(root) else [])]
    check_free(root, [MODULES / name / dest for _, dest in files])
    tokens = {"NAME": name, "TITLE": title(name), "TODAY": today or date.today().isoformat()}
    written = [write_new(root, MODULES / name / dest, fill(shape_text("module", src), tokens)) for src, dest in files]
    spec = spec_page(name)
    if not (root / spec).exists():  # a spec page written first (the task flow's order) is kept as it is
        written.append(write_new(root, spec, fill(shape_text("module", "spec.md"), tokens)))
    layers.insert(layer_index, [name])
    write_layers(root, layers)
    below = layers[layer_index + 1][0]  # a layer always follows: the pack's own modules sit at the bottom

    def add(lines: list[str]) -> list[str]:
        entry = f'    "modules.{name}",'
        before = f'    "modules.{below}",'
        at = lines.index(before) if before in lines else len(lines)
        return [*lines[:at], entry, *lines[at:]]

    edit_block(root, SETTINGS_FILE, APPS_BEGIN, APPS_END, add)
    return written


# --- CRITICAL=1 (plan 08 T16) -------------------------------------------------------------------------------------

PROFILE = ".rekha/profile.json"
RULES_MD = Path("docs/rules.md")
CRITICAL_LINE = re.compile(r"^critical = .*$", re.M)
CRITICAL_YES = "- Critical: yes. The owner named it a critical module, so its changes get extra review (AGENTS.md)."
SPEC_CRITICAL = re.compile(r"^- Critical: .*$", re.M)
# The rule whose docs/rules.md entry names the critical modules on its `- Capability:` line.
PURE_RULE = "R-PURE"
LOG_SCRIPT = "new_module_critical"  # its name in .rekha/logs/wrappers.jsonl
NOT_RENDERED = (
    "Fix: run this in a Claude Code session with the Rekha plugin loaded (it puts `rekha` on PATH), or ask the owner to"
)


def repo_rules(root: Path) -> ModuleType:
    """The repo's tools/rules.py (`make rules`, and the snapshot and stop handling `make rule-activate` uses), with
    tools/ and tools/checks/ importable, as its own scripts import the guard."""
    path = root / "tools" / "rules.py"
    spec = importlib.util.spec_from_file_location("rekha_repo_rules", path)
    if not path.is_file() or spec is None or spec.loader is None:
        raise ScaffoldError("tools/rules.py is missing. Fix: restore it from git (Rekha's render writes it).")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._tools_on_path(root)
    return module


def read_profile(root: Path) -> dict[str, Any]:
    try:
        data = json.loads((root / PROFILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ScaffoldError(f"{PROFILE} can't be read ({type(e).__name__}). Fix: restore it from git.") from None
    if not (
        isinstance(data, dict)
        and isinstance(data.get("answers"), dict)
        and isinstance(data.get("modules"), dict)
        and isinstance(data["modules"].get("layers"), list)
    ):
        raise ScaffoldError(f"{PROFILE} has no `answers` or no `modules.layers`. Fix: restore it from git.")
    return data


def check_critical_line(root: Path) -> str:
    text = (root / LAYERS_FILE).read_text(encoding="utf-8")
    if not CRITICAL_LINE.search(text):
        raise ScaffoldError(f"{LAYERS_FILE.as_posix()} has no `critical = [...]` line. Fix: restore it.")
    return text


def with_critical(profile: dict[str, Any], name: str, layers: list[list[str]]) -> dict[str, Any]:
    """The profile with `name` critical: last in `answers.H1` (the owner's answer, `sources.H1` = owner), and in
    `modules.layers` where the live layer map puts it (beside a peer the profile lists, else in its own layer just
    above the next module below it that the profile lists), since the profile refuses an H1 module it doesn't list."""
    data = json.loads(json.dumps(profile))
    data["answers"]["H1"] = [*data["answers"].get("H1", []), name]
    data.setdefault("sources", {})["H1"] = "owner"
    rows: list[list[str]] = data["modules"]["layers"]
    listed = {m for row in rows for m in row}
    if name in listed:
        return data
    where = next(i for i, layer in enumerate(layers) if name in layer)
    peer = next((m for m in layers[where] if m in listed), None)
    if peer is not None:
        next(row for row in rows if peer in row).append(name)
        return data
    below = next((m for layer in layers[where + 1 :] for m in layer if m in listed), None)
    at = next(i for i, row in enumerate(rows) if below in row) if below is not None else len(rows)
    rows.insert(at, [name])
    return data


def owners_yes(root: Path, name: str, decision: str | None) -> None:
    """The guard's own reading: current, quoting the owner, naming the module and the profile both."""
    try:
        common = importlib.import_module("guard.wrappers._common")  # tools/guard, on the path from repo_rules
    except ImportError as e:
        raise ScaffoldError(f"the guard can't be loaded ({e}). Fix: restore tools/guard from git.") from None
    try:
        common.require_decision(root, decision, [name, PROFILE], require_all=True)
    except common.Refused as e:
        raise ScaffoldError(f"{e.message}. Fix: {e.fix}.") from None


def run_rekha(rekha: str, profile: Path, cwd: Path) -> None:
    try:
        done = subprocess.run(
            [rekha, "render", "--profile", str(profile)],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=900,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ScaffoldError(f"`rekha render` couldn't run ({type(e).__name__})") from None
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        raise ScaffoldError(f"`rekha render --profile {PROFILE}` refused:\n{said}")


def preview(rekha: str, profile: dict[str, Any]) -> str:
    """docs/rules.md as a fresh render of `profile` writes it, rendered in a folder of its own: it proves the render
    takes the profile before anything here is written, and gives the entries docs/rules.md (the team's) lacks."""
    with tempfile.TemporaryDirectory(prefix="rekha-critical-") as folder:
        path = Path(folder) / PROFILE
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            run_rekha(rekha, path, Path(folder))
        except ScaffoldError as e:
            raise ScaffoldError(f"{e}\nNothing was changed. Fix: put that right, then run this again.") from None
        return (Path(folder) / RULES_MD).read_text(encoding="utf-8")


def entries(lines: list[str]) -> dict[str, tuple[int, int]]:
    """rule id -> (first line, the line after its last bullet) of each entry: its anchor line, its `### <ID>: `
    heading and the bullets under it."""
    found: dict[str, tuple[int, int]] = {}
    for n, line in enumerate(lines):
        m = re.match(r"^### (\S+): ", line)
        if not m:
            continue
        start = n - 1 if n and lines[n - 1].startswith("<a name=") else n
        end = n + 1
        while end < len(lines) and lines[end].startswith("- "):
            end += 1
        found[m.group(1)] = (start, end)
    return found


def follow_rules_md(current: str, fresh: str) -> str:
    """docs/rules.md with what a fresh render has and it lacks: each missing entry, placed after the entry that
    comes before it in the fresh file, and the pure-logic rule's `- Capability:` line, which names the critical
    modules. Every other line stays the team's."""
    lines, new = current.split("\n"), fresh.split("\n")
    have, want = entries(lines), entries(new)
    pure, fresh_pure = have.get(PURE_RULE), want.get(PURE_RULE)
    if pure and fresh_pure:
        capability = next((line for line in new[slice(*fresh_pure)] if line.startswith("- Capability: ")), None)
        for n in range(*pure):
            if capability and lines[n].startswith("- Capability: "):
                lines[n] = capability
    order = list(want)
    for i, rule in enumerate(order):
        have = entries(lines)
        if rule in have:
            continue
        block = new[slice(*want[rule])]
        before = next((have[r][1] for r in reversed(order[:i]) if r in have), None)
        at = before if before is not None else len(lines)
        lines[at:at] = ["", *block] if before is not None else [*block, ""]
    return "\n".join(lines)


def add_to_section(text: str, heading: str, line: str) -> str | None:
    """`text` with `line` at the end of the `## heading` section, after a blank line; None without the heading."""
    lines = text.rstrip("\n").split("\n")
    start = next((n for n, x in enumerate(lines) if x.strip() == f"## {heading}"), None)
    if start is None:
        return None
    end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("## ")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    gap = [] if lines[end - 1].startswith("- ") else [""]
    lines[end:end] = [*gap, line]
    return "\n".join(lines) + "\n"


def follow_spec(text: str, today: str, decision: str) -> str:
    """The spec page says the module is critical, and when and by which decision it became so."""
    if SPEC_CRITICAL.search(text):
        text = SPEC_CRITICAL.sub(lambda _: CRITICAL_YES, text, count=1)
    else:
        text = add_to_section(text, "What it does", CRITICAL_YES) or text
    addition = f"- Addition ({today}, {decision}): a critical module from now on, with decision {decision}."
    return add_to_section(text, "Additions", addition) or text.rstrip("\n") + f"\n\n{addition}\n"


def make_critical(
    root: Path, name: str, above: str | None, decision: str | None, today: str | None = None
) -> tuple[list[Path], list[str]]:
    """CRITICAL=1: the module (new, or one already there) made critical everywhere at once. Returns the module's
    files written and what it says; raises ScaffoldError, with nothing changed, for a refusal or a failure."""
    today = today or date.today().isoformat()
    check_name(name, "module", reserved=RESERVED_MODULES)
    exists = name in module_names(root)
    if exists and above:
        raise ScaffoldError(
            f"`{name}` is already in architecture/layers.toml, and ABOVE places a new module. Fix: leave ABOVE out "
            "to make it critical where it is."
        )
    index = None if exists else layer_index_above(root, above)
    check_critical_line(root)
    profile = read_profile(root)
    if name in profile["answers"].get("H1", []):
        raise ScaffoldError(f"`{name}` is already a critical module (answers.H1 in {PROFILE}). Fix: nothing to do.")
    rules = repo_rules(root)
    owners_yes(root, name, decision)
    rekha = shutil.which("rekha")
    if rekha is None:
        raise ScaffoldError(
            "`rekha` isn't on PATH, so the render that makes the module critical in Rekha's own files (docs/facts.md, "
            f"the reviewers, the pure-logic rule) can't run, and nothing was changed. {NOT_RENDERED}"
        )
    layers = read_layers(root)
    if index is not None:
        layers.insert(index, [name])
    after = with_critical(profile, name, layers)
    fresh_rules = preview(rekha, after)

    try:
        kept = rules._snapshot(root)
    except OSError as e:
        raise ScaffoldError(
            f"a file of this repo can't be read ({type(e).__name__}: {e}), so nothing was changed. Fix: put that "
            "right, then run this again."
        ) from None
    said: list[str] = []
    written: list[Path] = []
    try:
        with rules._signals(rules._stop):
            if index is not None:
                written = create(root, name, index, today)
            text = check_critical_line(root)
            line = "critical = " + json.dumps(after["answers"]["H1"], ensure_ascii=False)
            (root / LAYERS_FILE).write_text(CRITICAL_LINE.sub(lambda _: line, text, count=1), encoding="utf-8")
            rules._write_profile(root, after)
            run_rekha(rekha, Path(PROFILE), root)
            rules_md = root / RULES_MD
            if rules_md.is_file():
                rules_md.write_text(follow_rules_md(rules_md.read_text(encoding="utf-8"), fresh_rules), "utf-8")
            spec = root / spec_page(name)
            if spec.is_file():
                spec.write_text(follow_spec(spec.read_text(encoding="utf-8"), today, str(decision)), "utf-8")
            try:
                said += rules.sync(root)
            except rules.RulesError as e:
                raise ScaffoldError(f"`make rules` refused: {e}") from None
    except BaseException as e:  # a refusal, a failure, a bug or a stop: every file goes back
        with rules._signals(signal.SIG_IGN, also=(signal.SIGINT,)):  # a second stop doesn't cut this short
            rules._restore(root, kept)
        if not isinstance(e, OSError | ScaffoldError):
            raise
        what = str(e) if isinstance(e, ScaffoldError) else f"{type(e).__name__}: {e}"
        raise ScaffoldError(
            f"`{name}` wasn't made critical, and nothing was changed: {what}\nFix: put that right, then run this again."
        ) from None
    now = rules._snapshot(root)[0]
    changed = sorted(rel for rel, data in now.items() if kept[0].get(rel) != data)
    own = {p.relative_to(root).as_posix() for p in written}
    return written, [
        f"`{name}` is a critical module now, with decision {decision}: its changes get extra review, and its rules "
        "live only in a pure logic.py. Changed with it:",
        *(f"- {rel}" for rel in changed if rel not in own),
        *(f"`make rules`: {line}" for line in said),
    ]


def log_use(root: Path, argv: list[str], decision: str | None, result: str) -> None:
    """The use, in .rekha/logs/wrappers.jsonl, as the guard's wrappers log theirs."""
    if str(root / "tools") not in sys.path:
        sys.path.insert(0, str(root / "tools"))
    try:
        common = importlib.import_module("guard.wrappers._common")
    except ImportError as e:
        print(f"warning: the use couldn't be logged (the guard can't be loaded: {e})", file=sys.stderr)
        return
    common.log_use(root, LOG_SCRIPT, argv, decision, result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a new module in the standard shape.")
    parser.add_argument("name", help="the module's name, like orders")
    parser.add_argument("--above", help="the module it sits directly above in the layer map (default: accounts)")
    parser.add_argument("--critical", action="store_true", help="a critical module, with the owner's decision")
    parser.add_argument("--decision", help="the owner's decision for --critical, naming the module and the profile")
    args = parser.parse_args(argv)
    if args.critical:
        given = [args.name, *(["--above", args.above] if args.above else []), "--decision", args.decision or ""]
        try:
            files, said = make_critical(ROOT, args.name, args.above, args.decision)
        except ScaffoldError as e:
            log_use(ROOT, given, args.decision, "refused")
            return fail(e)
        except KeyboardInterrupt:
            log_use(ROOT, given, args.decision, "stopped")
            print("new_module.py: stopped, and nothing was changed. Fix: run it again.", file=sys.stderr)
            return 130
        log_use(ROOT, given, args.decision, "made-critical")
        for path in files:
            print(f"wrote {path.relative_to(ROOT).as_posix()}")
        print("\n".join(said))
        print(
            f"Next: write docs/spec/{args.name}.md (its rules, each with an example), then `make verify`, which holds "
            "the profile, the layer map, the checks and the reviewers to the same answer."
        )
        return 0
    try:
        if args.decision:
            raise ScaffoldError(
                "DECISION is the owner's yes for CRITICAL=1, which isn't given. Fix: add CRITICAL=1 "
                f"(make new-module NAME={args.name} CRITICAL=1 DECISION={args.decision}), or leave DECISION out."
            )
        index = layer_index_above(ROOT, args.above)
        files = create(ROOT, args.name, index)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    if ROOT / spec_page(args.name) not in files:
        print(f"kept {spec_page(args.name).as_posix()} (it was already there)")
    print(
        f"The `{args.name}` module is in architecture/layers.toml and INSTALLED_APPS. "
        f"Next: write docs/spec/{args.name}.md, then `make new-feature MODULE={args.name} NAME=...`."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
