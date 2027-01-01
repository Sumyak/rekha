#!/usr/bin/env python3
"""Does each rule still catch what it is for? Every rule's check is given an example that breaks it, in a scratch copy
of the settings in a temporary folder, and must report it there and nothing else.

    tools/checks/prove.py [R-NEVER-1 ...]

Run it after a rule's check changes. Exit codes: 0 every rule caught its example; 1 one didn't. Written by Rekha;
standard library only."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import against_main  # noqa: E402
import checklib  # noqa: E402
import run  # noqa: E402


def _write(root: Path, path: str, text: str | None) -> None:
    file = root / path
    if text is None:
        file.unlink(missing_ok=True)
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    who = ["-c", "user.name=prove", "-c", "user.email=prove@localhost", "-c", "commit.gpgsign=false"]
    if against_main.git(root, *who, *args) is None:
        raise checklib.DataError(f"git {args[0]} failed in a temporary folder. Fix: check that git works here.")


def caught(capability: str, instance: dict, n: int, root: Path) -> str | None:
    """None when the check reports the example; else what went wrong."""
    runner = checklib.runner(capability)
    example = runner.planted(instance, n, root)
    for path, (before, after) in example.items():
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp).resolve()
            shutil.copytree(root / checklib.CHECKS, scratch / checklib.CHECKS, ignore=shutil.ignore_patterns("*.pyc"))
            _git(scratch, "init", "-q", "-b", "main")
            _write(scratch, path, before)
            _git(scratch, "add", "-A")
            _git(scratch, "commit", "-q", "--no-verify", "-m", "before")
            if early := runner.check([instance], None, scratch):
                if not all(v.warn for v in early):
                    return f"it reports {early[0].path} before anything changed"
            against_main.of.cache_clear()
            _write(scratch, path, after)
            found = [v for v in runner.check([instance], None, scratch) if v.path == path]
            against_main.of.cache_clear()
            if len(found) != 1:
                return f"its example in {path} gave {len(found)} reports, not one"
    return None


def main(argv: list[str], root: Path = checklib.ROOT) -> int:
    wrong, proven = [], []
    try:
        for capability in run.capabilities(root):
            for n, instance in enumerate(run.active(capability, root), 1):
                if argv and instance["rule"] not in argv:
                    continue
                why = caught(capability, instance, n, root)
                (wrong if why else proven).append(f"{instance['rule']} ({capability})" + (f": {why}" if why else ""))
    except checklib.DataError as e:
        print(str(e), file=sys.stderr)
        return 1
    if wrong:
        print("These checks don't catch what they are for:\n" + "\n".join(wrong))
        return 1
    print(f"Each check caught its example: {', '.join(proven) or 'there are none'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
