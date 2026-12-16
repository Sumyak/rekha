#!/usr/bin/env python3
"""`make rules`: rebuild what the profile says about the rules (plan 08 T0 and T3).

    tools/rules.py sync      rebuild the never rows of tools/checks/rules.json (and the `## Never` block of
                             docs/facts.md, once that file is there) from .rekha/profile.json, and update their
                             hashes in .rekha/manifest.json
    tools/rules.py check     fail when `sync` would change anything, when an `activated` row isn't carried out
                             by the rule list, or when a rule active on main went back to pending here (the
                             `rules` verify step)
    tools/rules.py activate --rule R --target T --decision NNNN
                             make a pending rule active for one target (`make rule-activate`, plan 08 T9)

A rule's state has one home: the profile. A rule that waits for code (a module's table test, a model) lists
its targets in `waiting`; a target with an `activated` row in the profile is written. The rule is active when
nothing waits, or when at least one of its targets is activated; the checks then skip only the instances whose
target still waits.

`activate` is the one way from pending to active, all or nothing, in this order: the target is really written
(the model exists, or the module's table test is one pytest runs); the decision is current, quotes the owner
and names the rule, the target and the profile on its `- What changed:` line; the `activated` row goes into
the profile; the rule's planted test is written and its `- Planted violation:` line in docs/rules.md names it
(a never's fixed three lines are written here; a default rule's instance and planted test are the pack's own
files, so `rekha render` writes them, and refuses to start without `rekha` on PATH); `make rules` runs; the use
is logged to .rekha/logs/wrappers.jsonl as the guard's wrappers log theirs. A failure or a stop (Ctrl-C, the
session ending) after the row is written puts every file back; after a hard kill, running the command again with
the decision finishes it. Nothing turns a rule back: `check` compares the `activated` rows with main's (origin/main
and the local main, as the guard counts what is merged), and a row that is gone fails unless the rule (or the
target) is gone too and a current decision that isn't on that main yet names it on its `- Rules:` line: a decision
already merged was the yes for an earlier change (the one that switched the rule on, for one).

Rekha's render imports this file (the rows of rules.json, the never fingerprint, `top_nevers`), so the plugin
and the repo run the same code, and what `sync` writes is byte for byte what a render of the same profile
writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ".rekha/profile.json"
MANIFEST = ".rekha/manifest.json"
RULES_JSON = "tools/checks/rules.json"
FACTS = "docs/facts.md"
# The capabilities whose rules wait for code, and the parameter that names what they wait for. Rekha's
# core/capabilities.toml says the same with `target` (a Rekha test keeps the two equal).
TARGETS = {"rule-test": "module", "immutable-record": "table", "scoped-data": "models"}
KEYS = ("id", "slug", "text", "source", "state", "capabilities", "waiting", "fingerprint")
# The profile's keys in Rekha's order (rekha/profile.py KEY_ORDER; a Rekha test keeps the two equal): `activate`
# writes the profile as Rekha does.
PROFILE_KEYS = (
    "schema_version",
    "rekha_version",
    "pack",
    "adapters",
    "answers",
    "sources",
    "strictness",
    "nevers",
    "activated",
    "modules",
    "versions",
    "limits",
    "created",
    "identities",
)
RULES_MD = "docs/rules.md"
PLANTED = "backend/tests/rules/planted"
LOG_SCRIPT = "rule_activate"  # its name in .rekha/logs/wrappers.jsonl
# A decision's optional lines (plan 08 T1 adds them to `make decision`): the rules it is about, and the decisions it
# replaces. Read here until the guard reads `Supersedes` itself (plan 08 T1's `guard.decisions.replaced`).
RULES_LINE = re.compile(r"^- Rules:[ \t]*(.*)$", re.MULTILINE)
SUPERSEDES = "- Supersedes:"  # every such line counts, in any decision file (as the guard reads it, plan 08 T1)
DECISIONS = "docs/decisions"
MAIN_REFS = ("refs/remotes/origin/main", "refs/heads/main")


class RulesError(Exception):
    """Something this script can't work with. The message says what and how to fix it. `said` is what was
    done before it was found (`sync` rebuilds the never rows, then reports what it couldn't put right)."""

    def __init__(self, message: str, said: list[str] | None = None):
        super().__init__(message)
        self.said = said or []


# --- the shapes, shared with Rekha's render ------------------------------------------------------------------------


def slug(rule_id: str) -> str:
    """`R-NEVER-1` -> `r_never_1`."""
    return rule_id.lower().replace("-", "_")


def targets_of(capability: str, params: dict[str, Any]) -> list[str]:
    """What a check of `capability` with these parameters waits for: the module, the model or each model."""
    key = TARGETS.get(capability)
    if key is None or key not in params:
        return []
    value = params[key]
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def waiting_and_state(targets: list[str], activated: set[str]) -> tuple[list[str], str]:
    """The targets still waiting, and the state: pending only when there are targets and none is activated."""
    waiting = [t for t in targets if t not in activated]
    return waiting, "pending" if targets and len(waiting) == len(targets) else "active"


def activated_targets(activated: list[dict[str, Any]], rule_id: str) -> set[str]:
    return {str(a.get("target")) for a in activated if isinstance(a, dict) and a.get("rule") == rule_id}


def fingerprint(never: dict[str, Any]) -> str:
    """The SHA-256 of a never's id, text, capability, params and reason, as canonical JSON (sorted keys, no
    spaces, UTF-8). A data file's instance for the never carries it, so a changed never is seen (plan 08 T3)."""
    data = {
        "id": never["id"],
        "text": never["text"],
        "capability": never["capability"],
        "params": never.get("params") or {},
        "reason": never.get("reason"),
    }
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def row(
    rule_id: str,
    rule_slug: str,
    text: str,
    source: str,
    state: str,
    capabilities: list[str],
    waiting: list[str],
    rule_fingerprint: str | None,
) -> dict[str, Any]:
    """One entry of rules.json, keys in their fixed order."""
    values = (rule_id, rule_slug, text, source, state, list(capabilities), list(waiting), rule_fingerprint)
    return dict(zip(KEYS, values, strict=True))


def never_row(never: dict[str, Any], activated: list[dict[str, Any]]) -> dict[str, Any]:
    """The rules.json entry of one of the owner's nevers, from the profile alone."""
    capability = never["capability"]
    if capability == "prose-only":
        return row(never["id"], slug(never["id"]), never["text"], "never", "prose-only", [], [], fingerprint(never))
    targets = targets_of(capability, never.get("params") or {})
    waiting, state = waiting_and_state(targets, activated_targets(activated, never["id"]))
    return row(never["id"], slug(never["id"]), never["text"], "never", state, [capability], waiting, fingerprint(never))


def dumps(rows: list[dict[str, Any]]) -> str:
    """rules.json's text: two-space indent, Unicode as is (DEL escaped), one trailing newline."""
    return json.dumps(rows, ensure_ascii=False, indent=2).replace("\x7f", "\\u007f") + "\n"


def top_nevers(rules: list[dict[str, Any]], n: int = 5) -> list[dict[str, Any]]:
    """The rules to show first: the owner's nevers in id order (R-NEVER-2 before R-NEVER-10), then Rekha's
    defaults in table order, to fill up to `n`."""

    def number(rule: dict[str, Any]) -> int:
        tail = str(rule["id"]).rsplit("-", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    owners = sorted((r for r in rules if r.get("source") == "never"), key=number)
    defaults = [r for r in rules if r.get("source") != "never"]
    return (owners + defaults)[:n]


# --- make rules ----------------------------------------------------------------------------------------------------


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RulesError(f"{what} is missing. Fix: restore it from git.") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RulesError(f"{what} isn't valid JSON ({e}). Fix: restore it from git.") from None


def _is_never(entry: dict[str, Any]) -> bool:
    return entry.get("source") == "never" or str(entry.get("id", "")).startswith("R-NEVER-")


def _profile(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the nevers, the activated rows) of the profile, each checked for the shape this script reads. The full
    check is Rekha's (`rekha check profile`); this one only keeps a slip from ending in a traceback."""
    profile = _read_json(root / PROFILE, PROFILE)
    fix = f"Fix: correct it; `rekha check profile {PROFILE}` says what is wrong."
    if not isinstance(profile, dict):
        raise RulesError(f"{PROFILE} isn't shaped as Rekha writes it. {fix}")
    nevers, activated = profile.get("nevers", []), profile.get("activated", [])
    for key, value in (("nevers", nevers), ("activated", activated)):
        if not isinstance(value, list):
            raise RulesError(f"{PROFILE}: {key} must be a list. {fix}")
    for n, never in enumerate(nevers):
        ok = (
            isinstance(never, dict)
            and all(isinstance(never.get(key), str) and never[key] for key in ("id", "text", "capability"))
            and isinstance(never.get("params") or {}, dict)
        )
        if not ok:
            raise RulesError(
                f"{PROFILE}: nevers[{n}] needs an id, a text and a capability, and params as a table. {fix}"
            )
    for n, row in enumerate(activated):
        if not (isinstance(row, dict) and all(isinstance(row.get(key), str) for key in ("rule", "target"))):
            raise RulesError(f"{PROFILE}: activated[{n}] needs a rule and a target. {fix}")
    return nevers, activated


def rebuilt(root: Path) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """(rules.json's new text, its rows now, its rows after). Default rows stay as the render wrote them."""
    nevers, activated = _profile(root)
    now = _read_json(root / RULES_JSON, RULES_JSON)
    if not isinstance(now, list) or not all(isinstance(r, dict) for r in now):
        raise RulesError(f"{RULES_JSON} isn't shaped as Rekha writes it. Fix: restore it from git.")
    after = [r for r in now if not _is_never(r)] + [never_row(n, activated) for n in nevers]
    return dumps(after), now, after


def out_of_step(root: Path, rows: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(what, fix) for each `activated` row the rule list `rows` doesn't carry out. `sync` rebuilds a never's row,
    so a never's activation always shows. A default rule's row is the render's, and the profile's hash leaves
    `activated` out: without this, a default rule activated in the profile and not rendered since would stay
    pending, its check not running, with nothing to say so."""
    nevers, activated = _profile(root)
    never_by_id = {n["id"]: n for n in nevers}
    row_by_id = {r.get("id"): r for r in rows}
    found: list[tuple[str, str]] = []
    for a in activated:
        rule, target = a["rule"], a["target"]
        row = row_by_id.get(rule)
        if row is None:
            found.append(
                (f"{rule} is activated, and this repo has no such rule", "remove the row, or correct its rule")
            )
        elif rule in never_by_id:
            never = never_by_id[rule]
            targets = targets_of(never["capability"], never.get("params") or {})
            if target not in targets:
                waits = ", ".join(targets) or "nothing (it waits for no code)"
                found.append((f"{rule} waits for {waits}, not {target}", "correct the row's target, or remove it"))
        elif target in (row.get("waiting") or []):
            found.append(
                (
                    f"{rule}'s target {target} is activated, and {RULES_JSON} still has it waiting, so its check "
                    "doesn't run",
                    f"run `rekha render --profile {PROFILE}`: a default rule's row and planted test are the render's",
                )
            )
    return found


def _manifest(root: Path) -> dict[str, Any]:
    data = _read_json(root / MANIFEST, MANIFEST)
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise RulesError(f"{MANIFEST} isn't a manifest this script reads. Fix: restore it from git.")
    return data


def _hand_edited(root: Path, manifest: dict[str, Any]) -> bool:
    entry = manifest["files"].get(RULES_JSON)
    if not isinstance(entry, dict):
        raise RulesError(f"{MANIFEST} doesn't list {RULES_JSON}. Fix: run `rekha render --profile {PROFILE}`.")
    return hashlib.sha256((root / RULES_JSON).read_bytes()).hexdigest() != entry.get("sha256")


def _write(path: Path, text: str) -> None:
    """Write beside, then rename, keeping the file's mode."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _changes(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[str]:
    old = {r.get("id"): r for r in before if _is_never(r)}
    new = {r["id"]: r for r in after if _is_never(r)}
    lines = [f"{rid}: removed" for rid in old if rid not in new]
    for rid, entry in new.items():
        was = old.get(rid)
        if was is None:
            lines.append(f"{rid}: added ({entry['state']}), fingerprint {entry['fingerprint']}")
            continue
        what = [key for key in KEYS if key != "fingerprint" and was.get(key) != entry[key]]
        if was.get("fingerprint") != entry["fingerprint"]:
            what.append(f"fingerprint {entry['fingerprint']}")
        if what:
            lines.append(f"{rid}: " + ", ".join(what))
    return lines


def sync(root: Path = ROOT) -> list[str]:
    """`make rules`. Returns what it says; raises RulesError for anything it won't do."""
    manifest = _manifest(root)
    if _hand_edited(root, manifest):
        raise RulesError(
            f"{RULES_JSON} was changed by hand since Rekha or `make rules` wrote it, so nothing was written. "
            f"Fix: restore it (git checkout -- {RULES_JSON}), then run `make rules`; a rule's state lives in "
            f"{PROFILE}."
        )
    text, before, after = rebuilt(root)
    said: list[str] = []
    path = root / RULES_JSON
    if path.read_text(encoding="utf-8") == text:
        said.append(f"{RULES_JSON}: already up to date.")
    else:
        _write(path, text)
        entry = {k: v for k, v in manifest["files"][RULES_JSON].items() if k != "decision"}
        entry["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        manifest["files"][RULES_JSON] = entry
        _write(root / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        said.append(f"{RULES_JSON}: rebuilt from {PROFILE}.")
        said += [f"- {line}" for line in _changes(before, after)]
    if (root / FACTS).is_file():
        said.append(f"{FACTS}: its `## Never` block isn't rebuilt yet (plan 08 T3 adds that half).")
    else:
        said.append(f"{FACTS} isn't there yet, so its `## Never` block was skipped.")
    left = out_of_step(root, after)
    if left:
        lines = "\n".join(f"- {what}. Fix: {fix}." for what, fix in left)
        raise RulesError(f"{PROFILE} and {RULES_JSON} are still out of step:\n{lines}", said)
    back = went_back(root)
    if back:
        lines = "\n".join(f"- {what}. Fix: {fix}." for what, fix in back)
        raise RulesError(f"a rule active on main is pending here:\n{lines}", said)
    return said


def check(root: Path = ROOT) -> list[str]:
    """Problems, in section 05's shape; empty when `make rules` would change nothing."""
    where = f"R-MAP broken in {RULES_JSON}: "
    fix = f"Fix: run `make rules`, which rebuilds it from {PROFILE}. Why: docs/rules.md#r-map"
    if _hand_edited(root, _manifest(root)):
        return [
            f"{where}it was changed by hand; a rule's state lives in {PROFILE}.\n"
            f"Fix: restore it (git checkout -- {RULES_JSON}), then run `make rules`. Why: docs/rules.md#r-map"
        ]
    text, before, after = rebuilt(root)
    problems: list[str] = []
    if (root / RULES_JSON).read_text(encoding="utf-8") != text:
        named = ", ".join(line.split(":", 1)[0] for line in _changes(before, after)) or "its never rows"
        problems.append(f"{where}it doesn't match {PROFILE} ({named}).\n{fix}")
    for what, how in out_of_step(root, after) + went_back(root):
        problems.append(f"R-MAP broken in {PROFILE}: {what}.\nFix: {how}. Why: docs/rules.md#r-map")
    return problems


# --- no going back (plan 08 T9) ------------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def main_profiles(root: Path) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """((ref, its profile) for each main to compare with, the mains whose profile is there and can't be read).

    The mains are origin/main and the local main, as the guard counts what is merged. A local main that is
    behind origin/main (the usual state of a clone) is left out: origin/main says all it says, and later. A
    local main that is ahead of it, or apart from it, is compared too: a remote main that wasn't fetched since,
    or was pointed back, doesn't hide a rule the local one has active. No main at all, or none with a profile:
    nothing was merged that could go back.

    The profile read is the one at the commit this branch left that main at (their merge base). A branch can
    only take away what it started from: a rule switched on and merged since isn't one this branch turned back
    (merging main brings its row), and a lane that is merely behind isn't told to "restore" a row it never had.
    In CI the change is checked out merged with main, so that commit is main's tip. With no commit in common
    (an orphan branch), it is main's tip too."""
    refs = []
    for ref in MAIN_REFS:
        there = _git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
        if there is not None and there.returncode == 0:
            refs.append(ref)
    if len(refs) == 2:
        behind = _git(root, "merge-base", "--is-ancestor", refs[1], refs[0])
        if behind is not None and behind.returncode == 0:
            refs = refs[:1]
    found: list[tuple[str, dict[str, Any]]] = []
    unread: list[str] = []
    for ref in refs:
        base = _git(root, "merge-base", "HEAD", ref)
        at = base.stdout.strip() if base is not None and base.returncode == 0 and base.stdout.strip() else ref
        shown = _git(root, "show", f"{at}:{PROFILE}")
        if shown is None or shown.returncode != 0:
            # no profile on that main yet (before the first render was merged) is nothing to compare with; a
            # profile that is listed and can't be shown is a main this can't read, which is not the same
            listed = _git(root, "ls-tree", "--name-only", at, "--", PROFILE)
            if listed is None or listed.returncode != 0 or listed.stdout.strip():
                unread.append(ref)
            continue
        try:
            data = json.loads(shown.stdout)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            found.append((ref, data))
    return found, unread


def _decision_files(root: Path) -> list[tuple[str, str, str]]:
    """(id, file name, text) of every decision file in docs/decisions: plain files named `<id>-<name>.md`."""
    from guard.decisions import DECISION_FILE

    found: list[tuple[str, str, str]] = []
    folder = root / DECISIONS
    for path in sorted(folder.iterdir()) if folder.is_dir() and not folder.is_symlink() else []:
        m = DECISION_FILE.fullmatch(path.name)
        if m is None or path.is_symlink() or not path.is_file():
            continue
        try:
            found.append((m.group(1), path.name, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return found


def replaced(root: Path) -> dict[str, str]:
    """Each replaced decision -> the decisions that replace it ("0012", or "0012, 0015"). The guard's own reading
    (`guard.decisions.replaced`, plan 08 T1) once it has one. Until then the same reading, here: every
    `- Supersedes:` line of every decision file, whether or not that file quotes the owner yet, so a decision
    is never counted current here and replaced there."""
    import guard.decisions

    theirs = getattr(guard.decisions, "replaced", None)
    if theirs is not None:
        return dict(theirs(root))
    by: dict[str, set[str]] = {}
    for number, _, text in _decision_files(root):
        for line in text.splitlines():
            if line.startswith(SUPERSEDES):
                for old in re.findall(r"(?<![0-9])[0-9]{4,}(?![0-9])", line[len(SUPERSEDES) :]):
                    by.setdefault(old, set()).add(number)
    return {old: ", ".join(sorted(new, key=int)) for old, new in by.items()}


def retiring(root: Path) -> dict[str, list[tuple[str, str]]]:
    """rule -> (id, file name) of each current decision (it quotes the owner, and none replaces it) that names
    the rule on its `- Rules:` line."""
    from guard.decisions import OWNER_WORDS

    gone = replaced(root)
    out: dict[str, list[tuple[str, str]]] = {}
    for number, name, text in _decision_files(root):
        if number in gone or not OWNER_WORDS.search(text):
            continue
        for m in RULES_LINE.finditer(text):
            for rule in {part.strip() for part in re.split(r"[,\s]+", m.group(1)) if part.strip()}:
                out.setdefault(rule, []).append((number, name))
    return out


def _on(root: Path, ref: str, rel: str) -> bool:
    """Whether `ref` has the file. When git can't say, it counts as there: a decision is new only when main is
    seen not to have it."""
    done = _git(root, "cat-file", "-e", f"{ref}:{rel}")
    return done is None or done.returncode == 0


def _targets_here(root: Path, rule: str, nevers: list[dict[str, Any]], was_never: bool) -> list[str] | None:
    """What `rule` waits for in this tree (written or not): a never's from the profile, a default rule's from the
    check data files the render wrote. None when the rule isn't in this repo at all."""
    never = next((n for n in nevers if n["id"] == rule), None)
    if never is not None:
        return targets_of(never["capability"], never.get("params") or {})
    if was_never:  # the profile is a never's one home: gone from it is gone
        return None
    import tomllib

    found: list[str] = []
    listed = False
    for capability, key in TARGETS.items():
        path = root / "tools/checks" / f"{capability.replace('-', '_')}.toml"
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for instance in data.get("instance", []):
            if isinstance(instance, dict) and instance.get("rule") == rule:
                listed = True
                value = instance.get(key)
                found += [str(v) for v in value] if isinstance(value, list) else [str(value)] if value else []
    return found if listed else None


def went_back(root: Path) -> list[tuple[str, str]]:
    """(what, fix) for each target that was active on main and isn't here. A rule never goes back to pending: it
    may only leave, with the rule (or the target) gone from this tree and a current decision naming it that the
    main it was active on doesn't have yet (the yes arrives with the removal)."""
    mains, unread = main_profiles(root)
    found: list[tuple[str, str]] = [
        (
            f"main's {PROFILE} can't be read ({ref.removeprefix('refs/')}), so nothing says which rules were "
            "active on it",
            "fetch main again (git fetch origin main), or repair the repository (git fsck says what is missing); "
            "a rule's state on main is what this compares with",
        )
        for ref in unread
    ]
    if not any(isinstance(main.get("activated"), list) and main["activated"] for _, main in mains):
        return found
    nevers, activated = _profile(root)
    here = {(a["rule"], a["target"]) for a in activated}
    named = retiring(root)
    for ref, main in mains:
        rows = main.get("activated")
        before = (
            [r for r in rows if isinstance(r, dict) and isinstance(r.get("rule"), str)]
            if isinstance(rows, list)
            else []
        )
        main_nevers = main.get("nevers")
        was_never = (
            {n.get("id") for n in main_nevers if isinstance(n, dict)} if isinstance(main_nevers, list) else set()
        )
        for row in before:
            rule, target = row["rule"], str(row.get("target"))
            if (rule, target) in here:
                continue
            targets = _targets_here(root, rule, nevers, rule in was_never)
            if targets is not None and target in targets:
                problem = (
                    f"{rule} was active for {target} on main and is pending for it here",
                    f'restore its row in {PROFILE} ({{"rule": "{rule}", "target": "{target}", ...}} under '
                    '"activated"). To retire the rule, remove it with a decision that names it on its `- Rules:` line',
                )
            elif any(not _on(root, ref, f"{DECISIONS}/{name}") for _, name in named.get(rule, [])):
                continue  # gone, with a decision that arrives with the removal
            else:
                merged = ", ".join(number for number, _ in named.get(rule, []))
                why = (
                    f"the only decision that names it on its `- Rules:` line ({merged}) is already on main: it was "
                    "the yes for an earlier change"
                    if merged
                    else "no current decision names it on its `- Rules:` line"
                )
                problem = (
                    f"{rule} was active for {target} on main and is gone here, and {why}",
                    f"a rule leaves only with the owner's decision: record it (make decision, with RULES={rule}), "
                    f"or restore the rule and its row in {PROFILE}",
                )
            if problem not in found:
                found.append(problem)
    return found


# --- make rule-activate (plan 08 T9) -------------------------------------------------------------------------------

FIX_DECISION = (
    "ask the owner in chat (the rule, what it now applies to, and why), then record their yes with make decision, "
    "naming the rule, the target and .rekha/profile.json on its `- What changed:` line"
)
# Folders a snapshot leaves out: installed packages, caches and Rekha's logs (activate never writes there).
SNAPSHOT_SKIP = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
SNAPSHOT_SKIP_PATHS = {".rekha/logs", ".rekha/venvs"}


def _tools_on_path(root: Path) -> None:
    """The repo's own guard (tools/guard) and checks (tools/checks) importable, as their scripts import them."""
    for folder in (root / "tools/checks", root / "tools"):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))


def _snapshot(root: Path) -> tuple[dict[str, tuple[bytes, int]], set[str]]:
    """Every file (its bytes and mode) and folder of the tree, to put back if a step fails."""
    files: dict[str, tuple[bytes, int]] = {}
    folders: set[str] = set()
    for here, dirs, names in os.walk(root):
        rel_here = Path(here).relative_to(root).as_posix()
        dirs[:] = [
            d
            for d in dirs
            if d not in SNAPSHOT_SKIP and (Path(rel_here) / d).as_posix().removeprefix("./") not in SNAPSHOT_SKIP_PATHS
        ]
        for d in dirs:
            folders.add((Path(rel_here) / d).as_posix().removeprefix("./"))
        for name in names:
            path = Path(here) / name
            if path.is_symlink() or not path.is_file():
                continue
            files[path.relative_to(root).as_posix()] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return files, folders


def _restore(root: Path, kept: tuple[dict[str, tuple[bytes, int]], set[str]]) -> None:
    """Put the tree back as `_snapshot` saw it: changed files rewritten, new files and folders removed."""
    files, folders = kept
    now_files, now_folders = _snapshot(root)
    for rel in now_files.keys() - files.keys():
        (root / rel).unlink(missing_ok=True)
    for rel, (data, mode) in files.items():
        path = root / rel
        if now_files.get(rel) != (data, mode):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            os.chmod(path, mode)
    for rel in sorted(now_folders - folders, key=len, reverse=True):
        with contextlib.suppress(OSError):
            (root / rel).rmdir()


STOPS = tuple(getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name))


@contextlib.contextmanager
def _signals(handler: Any, also: tuple[int, ...] = ()) -> Any:
    """SIGTERM and SIGHUP (and `also`) handled by `handler` for as long as this is open. Outside the main thread
    Python doesn't allow it, and the handlers stay as they were."""
    kept: dict[int, Any] = {}
    try:
        for number in (*STOPS, *also):
            kept[number] = signal.signal(number, handler)
    except ValueError:
        pass
    try:
        yield
    finally:
        for number, old in kept.items():
            signal.signal(number, old)


def _stop(number: int, frame: Any) -> None:
    """A stop while the tree is half written ends the run as Ctrl-C does: by raising, so the tree is put back."""
    raise SystemExit(128 + number)


def _planted_tests(root: Path, rule: str) -> list[str]:
    """The planted tests that name `rule`, under backend/tests/rules/planted."""
    folder = root / PLANTED
    return sorted(
        p.relative_to(root).as_posix()
        for p in (folder.glob("*.py") if folder.is_dir() else [])
        if p.is_file() and f'"{rule}"' in p.read_text(encoding="utf-8", errors="replace")
    )


def _carried_out(root: Path, rule: str, target: str) -> bool:
    """Whether an `activated` row for (rule, target) has everything behind it: the rule list has the rule active
    and no longer waiting for the target, its planted test is written, and its entry's line names it. False is
    what a run cut short by a hard kill leaves (the row, written first, and nothing after it)."""
    rows = _read_json(root / RULES_JSON, RULES_JSON)
    row = (
        next((r for r in rows if isinstance(r, dict) and r.get("id") == rule), None) if isinstance(rows, list) else None
    )
    if row is None or row.get("state") != "active" or target in (row.get("waiting") or []):
        return False
    if not _planted_tests(root, rule):
        return False
    rules_md = root / RULES_MD
    lines = rules_md.read_text(encoding="utf-8").splitlines() if rules_md.is_file() else []
    span = _entry_span([line + "\n" for line in lines], rule)
    return span is not None and not any(lines[n].startswith("- Planted violation: pending") for n in range(*span))


def _entry_span(lines: list[str], rule: str) -> tuple[int, int] | None:
    """(the heading's index, the index after its last bullet) of `rule`'s entry in docs/rules.md."""
    start = next((n for n, line in enumerate(lines) if line.startswith(f"### {rule}: ")), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and lines[end].startswith("- "):
        end += 1
    return start, end


def _planted_line(text: str, rule: str, planted: list[str]) -> str | None:
    """docs/rules.md with `rule`'s `- Planted violation: pending (...)` line naming its planted tests (a line that
    names them already stays). None when the entry or its line isn't there."""
    lines = text.splitlines(keepends=True)
    span = _entry_span(lines, rule)
    if span is None:
        return None
    for n in range(*span):
        if lines[n].startswith("- Planted violation: "):
            if lines[n].startswith("- Planted violation: pending") and planted:
                lines[n] = f"- Planted violation: {', '.join(planted)}\n"
            return "".join(lines)
    return None


def _write_profile(root: Path, data: dict[str, Any]) -> None:
    ordered = {k: data[k] for k in PROFILE_KEYS if k in data}
    ordered |= {k: v for k, v in data.items() if k not in ordered}
    _write(root / PROFILE, json.dumps(ordered, indent=2, ensure_ascii=False) + "\n")


def _what_it_waits_for(root: Path, rule: str) -> tuple[str, list[str], bool]:
    """(its capability, every target it has, whether it is one of the owner's nevers) for a rule that waits for
    code. Refuses a rule this repo doesn't have and one that waits for none."""
    nevers, activated = _profile(root)
    never = next((n for n in nevers if n["id"] == rule), None)
    if never is not None:
        capability = never["capability"]
        return capability, targets_of(capability, never.get("params") or {}), True
    rows = _read_json(root / RULES_JSON, RULES_JSON)
    row = (
        next((r for r in rows if isinstance(r, dict) and r.get("id") == rule), None) if isinstance(rows, list) else None
    )
    if row is None:
        raise RulesError(
            f"{rule} isn't a rule of this repo ({PROFILE} has no such never and {RULES_JSON} no such rule). "
            f"Fix: name the rule as {RULES_MD} does."
        )
    capability = next((c for c in row.get("capabilities") or [] if c in TARGETS), "")
    targets = [str(t) for t in row.get("waiting") or []] + sorted(activated_targets(activated, rule))
    return capability, targets, False


def activate(root: Path, rule: str, target: str, decision: str | None) -> list[str]:
    """`make rule-activate`: the six steps, all or nothing. Returns what it says; raises RulesError for a refusal,
    with nothing written."""
    if not rule or not target:
        raise RulesError(
            "this needs the rule and what it now applies to. Fix: make rule-activate RULE=R-NEVER-3 TARGET=orders "
            "DECISION=0163."
        )
    capability, targets, is_never = _what_it_waits_for(root, rule)
    _, activated = _profile(root)
    done = activated_targets(activated, rule)
    if capability not in TARGETS or not targets:
        raise RulesError(
            f"{rule} waits for no code: it is active from the start, so there is nothing to switch on. "
            f"Fix: nothing to do; its check already runs."
        )
    # The row is there already. With everything behind it, there is nothing to do. With something missing, an
    # earlier run was cut short after writing the row (a hard kill): this run finishes it, decision first.
    again = target in done
    if again and _carried_out(root, rule, target):
        raise RulesError(f"{rule} is already active for {target}. Fix: nothing to do; its check already runs.")
    waiting = [t for t in targets if t not in done]
    if target not in targets:  # a never's are the profile's; a row can't name another
        raise RulesError(
            f"{rule} waits for {', '.join(waiting or targets) or 'nothing more'}, not {target}. "
            "Fix: name what it waits for as docs/rules.md's entry does."
        )

    # 1. the target is really written
    _tools_on_path(root)
    try:
        checklib = importlib.import_module("checklib")  # tools/checks/checklib.py
        runner = checklib.runner(capability)
    except Exception as e:  # noqa: BLE001  (a missing or broken check: said, not a traceback)
        raise RulesError(f"the {capability} check can't be loaded ({e}). Fix: restore tools/checks from git.") from None
    unwritten = getattr(runner, "unwritten", None)
    reason = unwritten(rule, target, root) if unwritten is not None else f"the {capability} check can't tell"
    if reason:
        raise RulesError(
            f"{rule} can't be switched on for {target} yet: {reason}. Fix: write it first (the rule's check runs "
            "on it from the moment it is active), then run this again."
        )

    # 2. the owner's decision: current, quoting them, naming the rule, the target and the profile
    from guard.wrappers._common import Refused, require_decision

    try:
        require_decision(root, decision, [rule, target, PROFILE], require_all=True)
    except Refused as e:
        raise RulesError(f"{e.message}. Fix: {e.fix}.") from None
    newer = replaced(root).get(str(decision))
    if newer:
        raise RulesError(f"decision {decision} was replaced by {newer}. Fix: cite {newer}, or ask the owner.")

    # what steps 4 and 5 need, before anything is written
    rules_md = root / RULES_MD
    if not rules_md.is_file() or _planted_line(rules_md.read_text(encoding="utf-8"), rule, []) is None:
        raise RulesError(
            f"{RULES_MD} has no entry for {rule} with its `- Planted violation:` line, so nothing was changed. "
            f"Fix: restore the entry (git checkout -- {RULES_MD}), then run this again."
        )
    rekha = shutil.which("rekha")
    if not is_never and rekha is None:
        raise RulesError(
            f"`rekha` isn't on PATH, so the render that writes {rule}'s check data and planted test can't run, and "
            "nothing was changed. Fix: run this in a Claude Code session with the Rekha plugin loaded (it puts "
            "`rekha` on PATH), or ask the owner to."
        )

    try:
        kept = _snapshot(root)
    except OSError as e:
        raise RulesError(
            f"a file of this repo can't be read ({type(e).__name__}: {e}), so nothing was changed. Fix: put that "
            "right, then run this again."
        ) from None
    said = [f"{rule} activated for {target}, with decision {decision}:"]
    try:
        with _signals(_stop):
            said += _write_activation(root, rule, target, decision, capability, is_never, again, rekha, checklib)
    except BaseException as e:  # a refusal, a failure, a bug or a stop: every file goes back
        with _signals(signal.SIG_IGN, also=(signal.SIGINT,)):  # a second stop doesn't cut the putting back short
            _restore(root, kept)
        if not isinstance(e, OSError | RulesError):
            raise
        what = e.args[0] if isinstance(e, RulesError) else f"{type(e).__name__}: {e}"
        raise RulesError(
            f"{rule} wasn't switched on, and nothing was changed: {what}. Fix: put that right, then run this again."
        ) from None
    return said


def _write_activation(
    root: Path,
    rule: str,
    target: str,
    decision: str | None,
    capability: str,
    is_never: bool,
    again: bool,
    rekha: str | None,
    checklib: Any,
) -> list[str]:
    """Steps 3 to 5 of `activate`, which puts the tree back if any of this raises. Returns what it says."""
    rules_md = root / RULES_MD
    said: list[str] = []
    # 3. the profile's `activated` row
    if again:
        said.append(f"- {PROFILE}: its `activated` row was there (an earlier run was cut short); the rest follows.")
    else:
        data = _read_json(root / PROFILE, PROFILE)
        data["activated"] = [*data.get("activated", []), {"rule": rule, "target": target, "decision": decision}]
        _write_profile(root, data)
        said.append(f"- {PROFILE}: its `activated` row.")
    # 4. the planted test and the entry's line
    if is_never:
        rel, text = checklib.planted_test(capability, rule)
        path = root / rel
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            _write(path, text)
        manifest = _manifest(root)
        manifest["files"][rel] = {
            "kind": "owned",
            "mode": "644",
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
        }
        _write(root / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        said.append(f"- {rel}: its planted test.")
    else:
        assert rekha is not None
        try:
            ran = subprocess.run(
                [rekha, "render", "--profile", PROFILE],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=900,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RulesError(f"`rekha render --profile {PROFILE}` couldn't run ({type(e).__name__})") from None
        if ran.returncode != 0:
            why = (ran.stderr or ran.stdout).strip().splitlines()
            raise RulesError(f"`rekha render --profile {PROFILE}` failed: {why[-1] if why else ran.returncode}")
        said.append(f"- `rekha render --profile {PROFILE}`: {rule}'s check data and planted test.")
    planted = _planted_tests(root, rule)
    if not planted:
        raise RulesError(f"no planted test for {rule} was written under {PLANTED}")
    text = _planted_line(rules_md.read_text(encoding="utf-8"), rule, planted)
    assert text is not None
    _write(rules_md, text)
    said.append(f"- {RULES_MD}: {rule}'s `- Planted violation:` line names {', '.join(planted)}.")
    # 5. make rules
    said += sync(root)
    return said


def log_use(root: Path, argv: list[str], decision: str | None, result: str) -> None:
    """6. The use, in .rekha/logs/wrappers.jsonl, as the guard's wrappers log theirs."""
    _tools_on_path(root)
    try:
        from guard.wrappers._common import log_use as log
    except ImportError as e:
        print(f"warning: the use couldn't be logged (the guard can't be loaded: {e})", file=sys.stderr)
        return
    log(root, LOG_SCRIPT, argv, decision, result)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(prog="tools/rules.py", description="Rebuild the rule list from the profile.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync", help="rebuild rules.json's never rows (make rules)")
    sub.add_parser("check", help="fail when make rules would change anything")
    act = sub.add_parser("activate", help="make a pending rule active (make rule-activate)")
    act.add_argument("--rule")
    act.add_argument("--target")
    act.add_argument("--decision")
    args = parser.parse_args(argv)
    if args.command == "activate":
        given = ["--rule", args.rule or "", "--target", args.target or "", "--decision", args.decision or ""]
        try:
            said = activate(root, args.rule or "", args.target or "", args.decision)
        except RulesError as e:
            log_use(root, given, args.decision, "refused")
            print(f"tools/rules.py activate: {e}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            log_use(root, given, args.decision, "stopped")
            print("tools/rules.py activate: stopped, and nothing was changed. Fix: run it again.", file=sys.stderr)
            return 130
        log_use(root, given, args.decision, "activated")
        print("\n".join(said))
        return 0
    try:
        if args.command == "sync":
            print("\n".join(sync(root)))
            return 0
        problems = check(root)
    except RulesError as e:
        if e.said:
            print("\n".join(e.said))
        print(f"tools/rules.py: {e}", file=sys.stderr)
        return 1
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
