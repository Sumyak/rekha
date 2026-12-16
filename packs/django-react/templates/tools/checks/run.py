#!/usr/bin/env python3
"""Run the repo's rule checks (section 05).

    tools/checks/run.py banned-api [--rule R-CLOCK] [FILE ...]   one capability's rules
    tools/checks/run.py all [FILE ...]                           every capability this repo checks
    tools/checks/run.py empty                                    every rule's paths still name files

FILEs limit what is looked at (a fast run passes the changed files); a changed data file, rule list
or layer map means everything is looked at. A rule that is pending or prose only isn't checked, except that a
model a rule waits for, once it is written, fails until `make rule-activate` switches the rule on.

Each capability `x-y` has its instances in tools/checks/x_y.toml and its runner in tools/checks/x_y.py:
    check(instances, files, root) -> list[Violation]   files: repo-relative paths, or None for all
    targets(instance) -> list[str]                     globs it looks at and allows; each must name files
    planted(instance, n, root) -> dict[str, str]       a breaking example (the planted tests write it)

A hook capability (generated-path, immutable-path, ask-gate: plan 04's hook enforces them) has no data file,
no `check` and no `targets`; its runner has HOOK_ONLY, `instances(rule_id, root)` and a `planted` that returns
tool calls (guardlib.py), which the planted tests send through the hook. Naming one here exits 2: nothing
is checked.

Exit codes: 0 nothing broken; 1 a rule is broken, each printed as section 05 writes it; 2 a usage or
data problem (the message says the fix). Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checklib  # noqa: E402
from report import Violation, format_violation  # noqa: E402

# A change to one of these can change any rule's result, so the whole repo is looked at.
EVERYTHING = ("tools/checks/**", "architecture/**", ".rekha/profile.json")


def capabilities(root: Path) -> list[str]:
    """Every capability with a data file, sorted. A data file whose runner is gone stops the run:
    its rules would otherwise go unchecked without a word."""
    folder = root / checklib.CHECKS
    found = []
    for path in sorted(folder.glob("*.toml")):
        capability = path.stem.replace("_", "-")
        if not checklib.has_runner(capability, root):
            raise checklib.DataError(
                f"{checklib.data_path(capability)} has rules, but their check "
                f"({checklib.CHECKS}/{checklib.module_name(capability)}.py) is missing, so nothing checks them. "
                "Fix: restore the check from git."
            )
        found.append(capability)
    return found


def active(capability: str, root: Path, rule: str | None = None) -> list[dict]:
    """The instances that run: an active rule's, less those whose target still waits (plan 08 T0)."""
    return checklib.active_instances(capability, root, rule)


def scope(files: list[str] | None) -> list[str] | None:
    if files is None or any(checklib.matches(f, EVERYTHING) for f in files):
        return None
    return files


def run_checks(names: list[str], files: list[str] | None, root: Path, rule: str | None = None) -> list[Violation]:
    found: list[Violation] = []
    # A model a rule waits for, now written: the rule is switched on with a decision, never silently (plan 08 T9).
    for rule_id, model, path, line in checklib.waiting_models(names, root, rule):
        found.append(
            Violation(
                rule_id,
                path,
                line,
                f"{rule_id} is waiting for `{model}`, and that model now exists",
                f"`make rule-activate RULE={rule_id} TARGET={model} DECISION=<id>` (the owner's decision first)",
            )
        )
    for capability in names:
        instances = active(capability, root, rule)
        if rule is not None and not instances:
            raise checklib.DataError(
                f"{rule} has no active instance in {checklib.data_path(capability)}. "
                "Fix: add its [[instance]] there (the add-check skill says how), or check that the rule is active "
                f"in {checklib.RULES_JSON}."
            )
        if instances:
            found += checklib.runner(capability).check(instances, scope(files), root)
    return sorted(set(found), key=Violation.sort_key)


def empty_rules(root: Path) -> list[Violation]:
    """Every active instance's target globs must still name files (section 05: no empty rules)."""
    files = checklib.all_files(root)
    found: list[Violation] = []
    for capability in capabilities(root):
        runner = checklib.runner(capability)
        for instance in active(capability, root):
            for pattern in runner.targets(instance):
                if not checklib.live(pattern, files):
                    found.append(
                        Violation(
                            instance["rule"],
                            checklib.data_path(capability),
                            None,
                            f"`{pattern}` matches no files",
                            "point the rule at where those files are now (a folder may have been renamed), "
                            "or remove the rule with a decision",
                        )
                    )
    return sorted(set(found), key=Violation.sort_key)


def main(argv: list[str] | None = None, root: Path = checklib.ROOT) -> int:
    parser = argparse.ArgumentParser(description="Run the repo's rule checks.")
    parser.add_argument("what", help="a capability (banned-api, boundary, ...), `all`, or `empty`")
    parser.add_argument("--rule", help="only this rule's instances (a capability only)")
    parser.add_argument("files", nargs="*", help="only these files (default: the whole repo)")
    args = parser.parse_args(argv)
    try:
        if args.what == "empty":
            found = empty_rules(root)
        elif args.what == "all":
            if args.rule:
                print("--rule goes with one capability, not `all`. Fix: name the capability.", file=sys.stderr)
                return 2
            found = run_checks(capabilities(root), checklib.rel_paths(args.files or None, root), root)
        else:
            if not checklib.has_runner(args.what, root):
                runners = sorted(p.stem.replace("_", "-") for p in (root / checklib.CHECKS).glob("*.py"))
                known = [r for r in runners if r not in ("checklib", "report", "run", "guardlib")]
                print(
                    f"This repo has no `{args.what}` check ({checklib.CHECKS}/{checklib.module_name(args.what)}.py). "
                    f"Fix: name one it has: {', '.join(known) or 'none yet'}, `all` or `empty`.",
                    file=sys.stderr,
                )
                return 2
            hook_only = getattr(checklib.runner(args.what), "HOOK_ONLY", None)
            if hook_only:
                print(
                    f"{args.what} rules aren't checked here, so nothing was checked: {hook_only}. "
                    "Fix: run the rule's planted test (uv run pytest backend/tests/rules/planted/<rule slug>.py), "
                    "which sends its example through the hook.",
                    file=sys.stderr,
                )
                return 2
            if not (root / checklib.data_path(args.what)).is_file():
                if args.rule:
                    print(
                        f"{args.rule} has no instance: {checklib.data_path(args.what)} doesn't exist. "
                        "Fix: add the rule's [[instance]] (the add-check skill says how).",
                        file=sys.stderr,
                    )
                    return 2
                print(f"No {args.what} rules at this repo's level ({checklib.data_path(args.what)} isn't there).")
                return 0
            found = run_checks([args.what], checklib.rel_paths(args.files or None, root), root, args.rule)
    except checklib.DataError as e:
        print(str(e), file=sys.stderr)
        return 2
    if found:
        print("\n\n".join(format_violation(v) for v in found))
        return 1
    print("No rule broken." if args.what != "empty" else "Every rule's paths name files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
