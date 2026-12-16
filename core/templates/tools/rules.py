#!/usr/bin/env python3
"""`make rules`: rebuild what the profile says about the rules (plan 08 T0 and T3).

    tools/rules.py sync      rebuild the never rows of tools/checks/rules.json (and the `## Never` block of
                             docs/facts.md, once that file is there) from .rekha/profile.json, and update their
                             hashes in .rekha/manifest.json
    tools/rules.py check     fail when `sync` would change anything, or when an `activated` row isn't carried out
                             by the rule list (the `rules` verify step)
    tools/rules.py activate  make a pending rule active (plan 08 T9 builds it)

A rule's state has one home: the profile. A rule that waits for code (a module's table test, a model) lists
its targets in `waiting`; a target with an `activated` row in the profile is written. The rule is active when
nothing waits, or when at least one of its targets is activated; the checks then skip only the instances whose
target still waits.

Rekha's render imports this file (the rows of rules.json, the never fingerprint, `top_nevers`), so the plugin
and the repo run the same code, and what `sync` writes is byte for byte what a render of the same profile
writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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
    for what, how in out_of_step(root, after):
        problems.append(f"R-MAP broken in {PROFILE}: {what}.\nFix: {how}. Why: docs/rules.md#r-map")
    return problems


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
        print("make rule-activate: not built yet (plan 08 T9).", file=sys.stderr)
        return 2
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
