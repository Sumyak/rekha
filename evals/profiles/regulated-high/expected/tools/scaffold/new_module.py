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
.rekha/profile.json, `rekha render`, the same change in what the render leaves alone (docs/rules.md, the
team's file: the pure-logic rule's entry, which names the critical modules; an owned file the team edited with
a recorded decision, such as a check's data), the spec page's `Critical: yes` and its Addition line, and
`make rules`. What it changes in a file of the team's is only what a fresh render shows changing: the team's
own lines stay, and where the two meet it refuses instead of writing over either. A failure or a stop puts
every file back, and ends the render with it. The use is logged in .rekha/logs/wrappers.jsonl, as the guard's
wrappers log theirs.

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
import tomllib
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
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
MANIFEST = ".rekha/manifest.json"
RULES_MD = Path("docs/rules.md")
CRITICAL_LINE = re.compile(r"^critical = .*$", re.M)
CRITICAL_YES = "- Critical: yes. The owner named it a critical module, so its changes get extra review (AGENTS.md)."
ENTRY = re.compile(r"^### (\S+): ")  # a rule's entry in docs/rules.md
BULLET = re.compile(r"^(- [^:]+: )(.*)$")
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


def check_critical_line(root: Path, critical: list[str] | None = None) -> str:
    """The layer map's text, with a `critical = [...]` line that can be rewritten in place. With `critical` (the
    profile's answer today), also: the list says the same already, and it is on one line, so that replacing the
    line leaves a file that still reads."""
    text = (root / LAYERS_FILE).read_text(encoding="utf-8")
    if not CRITICAL_LINE.search(text):
        raise ScaffoldError(f"{LAYERS_FILE.as_posix()} has no `critical = [...]` line. Fix: restore it.")
    if critical is None:
        return text
    now = tomllib.loads(text).get("critical")
    if now != critical:
        raise ScaffoldError(
            f"the `critical` list in {LAYERS_FILE.as_posix()} ({now}) and answers.H1 in {PROFILE} ({critical}) "
            "don't match already, so adding to both would hide which one is right. Fix: put back the one that was "
            "edited by hand (git diff shows it), then run this again."
        )
    try:
        same = tomllib.loads(CRITICAL_LINE.sub(lambda _: critical_line(critical), text, count=1)).get("critical")
    except tomllib.TOMLDecodeError:
        same = None
    if same != critical:
        raise ScaffoldError(
            f"the `critical` list in {LAYERS_FILE.as_posix()} isn't written on one line, so it can't be rewritten "
            f"in place. Fix: write it as {critical_line(critical)}, then run this again."
        )
    return text


def critical_line(critical: list[str]) -> str:
    return "critical = " + json.dumps(critical, ensure_ascii=False)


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


def run_rekha(rules: ModuleType, rekha: str, profile: Path, cwd: Path) -> None:
    """`rekha render`, in a process group of its own that a stop or the timeout ends whole (tools/rules.py)."""
    try:
        done = rules._run_group([rekha, "render", "--profile", str(profile)], cwd, 900)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ScaffoldError(f"`rekha render` couldn't run ({type(e).__name__})") from None
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        raise ScaffoldError(f"`rekha render --profile {PROFILE}` refused:\n{said}")


def preview(rules: ModuleType, rekha: str, profile: dict[str, Any]) -> dict[str, bytes]:
    """Every file a fresh render of `profile` writes, rendered in a folder of its own. With the module critical
    it proves the render takes the profile before anything here is written; set beside the render of the
    profile as it is, it shows exactly what the change rewrites."""
    with tempfile.TemporaryDirectory(prefix="rekha-critical-") as folder:
        path = Path(folder) / PROFILE
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            run_rekha(rules, rekha, path, Path(folder))
        except ScaffoldError as e:
            raise ScaffoldError(f"{e}\nNothing was changed. Fix: put that right, then run this again.") from None
        return {rel: data for rel, (data, _) in rules._snapshot(Path(folder))[0].items()}


def entries(lines: list[str]) -> dict[str, tuple[int, int]]:
    """rule id -> (first line, the line after its last) of each entry: its anchor line, its `### <ID>: ` heading
    and everything under it, up to the next entry or heading (the blank lines before that left out). A heading
    inside fenced code isn't one."""
    heads: list[tuple[str, int, int]] = []
    stops: list[int] = []
    fenced = False
    for n, line in enumerate(lines):
        if line.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = ENTRY.match(line)
        if m:
            heads.append((m.group(1), n - 1 if n and lines[n - 1].startswith("<a name=") else n, n))
        elif re.match(r"#{1,6} ", line):
            stops.append(n)
    found: dict[str, tuple[int, int]] = {}
    for i, (rule, start, head) in enumerate(heads):
        following = heads[i + 1][1] if i + 1 < len(heads) else len(lines)
        end = min([following, *(n for n in stops if n > head)])
        while end > head + 1 and not lines[end - 1].strip():
            end -= 1
        found.setdefault(rule, (start, end))
    return found


def follow_rules_md(current: str, before: str, fresh: str) -> str:
    """docs/rules.md (the team's file) with the change a fresh render shows between the profile as it was
    (`before`) and with the module critical (`fresh`), and nothing else of the render's:
    - an entry only the fresh render has (the pure-logic rule's, with the first critical module) is added after
      the whole of the entry that comes before it there; an entry the team took out stays out;
    - in an entry both renders have, a bullet the change rewrites (the pure-logic rule's `- Capability:`, which
      names the critical modules) has the text the render wrote replaced, and what the team added on that line
      kept. Where the render's text isn't on the line, the line is the team's wording: it is neither written
      over nor left naming the old modules. This refuses, with the text to write."""
    lines, old, new = current.split("\n"), before.split("\n"), fresh.split("\n")
    was, want = entries(old), entries(new)
    order = list(want)
    for i, rule in enumerate(order):
        have = entries(lines)
        block = new[slice(*want[rule])]
        if rule not in was:
            if rule not in have:
                after = next((have[r][1] for r in reversed(order[:i]) if r in have), None)
                at = after if after is not None else len(lines)
                lines[at:at] = ["", *block] if after is not None else [*block, ""]
            continue
        old_block = old[slice(*was[rule])]
        if old_block == block or rule not in have or lines[slice(*have[rule])] == block:
            continue
        if len(old_block) != len(block):
            raise ScaffoldError(
                f"{RULES_MD.as_posix()}: {rule}'s entry changes with this, in a way that can't be carried into the "
                "team's own wording, and nothing was changed. Fix: write the entry as below, then run this again.\n"
                + "\n".join(block)
            )
        for a, b in zip(old_block, block, strict=True):
            if a == b:
                continue
            ma, mb = BULLET.match(a), BULLET.match(b)
            at = [n for n in range(*have[rule]) if ma and lines[n].startswith(ma.group(1))]
            if ma and mb and ma.group(1) == mb.group(1) and len(at) == 1:
                if mb.group(2) in lines[at[0]]:
                    continue  # it says so already
                if ma.group(2) in lines[at[0]]:
                    lines[at[0]] = lines[at[0]].replace(ma.group(2), mb.group(2), 1)
                    continue
            raise ScaffoldError(
                f"{RULES_MD.as_posix()}: {rule}'s `{b.split(': ', 1)[0]}:` line isn't as Rekha wrote it, so it is "
                "the team's wording: it wasn't written over, and nothing was changed. Fix: on that line, where it "
                f"names the rule's check, write: {b.split(': ', 1)[-1]} (keep your own words beside it), then run "
                "this again."
            )
    return "\n".join(lines)


def merge3(mine: bytes, base: bytes, theirs: bytes) -> bytes | None:
    """`mine` with the change from `base` to `theirs` carried in, by `git merge-file`; None where the two changed
    the same lines."""
    with tempfile.TemporaryDirectory(prefix="rekha-critical-") as folder:
        for name, data in (("mine", mine), ("base", base), ("theirs", theirs)):
            (Path(folder) / name).write_bytes(data)
        try:
            done = subprocess.run(
                ["git", "merge-file", "-p", "--", "mine", "base", "theirs"],
                cwd=folder,
                capture_output=True,
                timeout=120,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ScaffoldError(
                f"`git merge-file` couldn't run ({type(e).__name__}), so nothing was changed. Fix: put git on the "
                "PATH this runs with, then run this again."
            ) from None
    if done.returncode == 0:
        return done.stdout
    if 0 < done.returncode < 128:  # that many places where both changed the same lines
        return None
    said = done.stderr.decode("utf-8", errors="replace").strip()
    raise ScaffoldError(f"`git merge-file` failed ({said}), so nothing was changed. Fix: put that right.")


def decided_edits(
    root: Path, rules: ModuleType, before: dict[str, bytes], fresh: dict[str, bytes], decision: str
) -> dict[str, tuple[bytes, dict[str, Any]]]:
    """An owned file the team edited with a recorded decision is kept by every render as it is (a check's data
    with an instance added by hand, say), so the render alone would leave it saying the old thing. For each such
    file this change rewrites: {path: (what it becomes, its manifest entry)}: the team's file with the change a
    fresh render shows carried in, recorded under this change's decision; or, where the team's file is the
    render's own again, the render's file and entry. Refuses a file whose decided lines are the ones the change
    rewrites, and writes nothing here."""
    try:
        manifest = rules._manifest(root)
        fresh_files = json.loads(fresh[MANIFEST])["files"]
    except (rules.RulesError, KeyError, ValueError) as e:
        raise ScaffoldError(f"{MANIFEST} can't be read ({e}). Fix: restore it from git.") from None
    pins = importlib.import_module("guard.pins")  # tools/guard: how the manifest hashes a file
    out: dict[str, tuple[bytes, dict[str, Any]]] = {}
    for rel, data in fresh.items():
        entry = manifest["files"].get(rel)
        path = root / rel
        if rel not in before or before[rel] == data or not isinstance(entry, dict) or not path.is_file():
            continue
        if entry.get("kind") != "owned" or not entry.get("decision") or not isinstance(fresh_files.get(rel), dict):
            continue
        merged = merge3(path.read_bytes(), before[rel], data)
        if merged is None:
            raise ScaffoldError(
                f"{rel} holds an edit the team recorded with decision {entry['decision']}, on the same lines this "
                "change rewrites, so neither was written over the other and nothing was changed. Fix: compare it "
                f"with what a render writes (`rekha render --profile {PROFILE}` into an empty folder), make those "
                f"lines the render's again, record it (python3 tools/guard/wrappers/accept_edit.py {rel} "
                "--decision <id>, with the owner's decision for it), then run this again."
            )
        if merged == data:
            out[rel] = (merged, fresh_files[rel])
        else:
            out[rel] = (merged, {**entry, "sha256": pins.digest(merged, entry.get("hash")), "decision": decision})
    return out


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
    """The spec page says the module is critical, and when and by which decision it became so. Its `- Critical:`
    line is the one under "What it does" (as the render writes it); a line elsewhere that starts the same way,
    a rule's bullet say, is the team's and stays."""
    lines = text.rstrip("\n").split("\n")
    start = next((n for n, x in enumerate(lines) if x.strip() == "## What it does"), None)
    if start is not None:
        end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("## ")), len(lines))
        at = next((n for n in range(start + 1, end) if lines[n].startswith("- Critical: ")), None)
        if at is not None:
            lines[at] = CRITICAL_YES
            text = "\n".join(lines) + "\n"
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
    profile = read_profile(root)
    if name in profile["answers"].get("H1", []):
        raise ScaffoldError(f"`{name}` is already a critical module (answers.H1 in {PROFILE}). Fix: nothing to do.")
    check_critical_line(root, list(profile["answers"].get("H1", [])))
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
    # What a fresh render writes for the profile as it is and with the module critical: the difference is what
    # this change rewrites, and all of it that is carried into a file the render leaves alone.
    with rules._signals(rules._stop):  # a stop here ends the render too (it writes in a folder of its own)
        before, fresh = preview(rules, rekha, profile), preview(rules, rekha, after)
    rules_md = root / RULES_MD
    followed: str | None = None
    if rules_md.is_file() and RULES_MD.as_posix() in before and RULES_MD.as_posix() in fresh:
        old_page, new_page = (tree[RULES_MD.as_posix()].decode("utf-8") for tree in (before, fresh))
        followed = follow_rules_md(rules_md.read_text(encoding="utf-8"), old_page, new_page)
    kept_edits = decided_edits(root, rules, before, fresh, str(decision))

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
            text, line = check_critical_line(root), critical_line(after["answers"]["H1"])
            (root / LAYERS_FILE).write_text(CRITICAL_LINE.sub(lambda _: line, text, count=1), encoding="utf-8")
            rules._write_profile(root, after)
            run_rekha(rules, rekha, Path(PROFILE), root)
            if followed is not None:
                rules_md.write_text(followed, encoding="utf-8")
            if kept_edits:
                manifest = rules._manifest(root)
                for rel, (data, entry) in kept_edits.items():
                    (root / rel).write_bytes(data)
                    manifest["files"][rel] = entry
                rules._write(root / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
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
        if not isinstance(e, OSError | ScaffoldError | rules.RulesError):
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
        sys.path.append(str(root / "tools"))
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
        except SystemExit:  # the session ended (SIGTERM, SIGHUP): every file was put back, and the run is logged
            log_use(ROOT, given, args.decision, "stopped")
            raise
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
