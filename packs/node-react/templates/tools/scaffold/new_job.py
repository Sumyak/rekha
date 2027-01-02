#!/usr/bin/env python3
"""make new-job MODULE=orders NAME=send_reminders [CRON="0 6 * * *"]: a background job in the module's tasks.ts; with
CRON, one the worker queues itself at those times.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
    MODULES,
    ROOT,
    ScaffoldError,
    add_to,
    check_free,
    check_name,
    const,
    fail,
    fill,
    module_names,
    say_pending_rules,
    shape_text,
    text_bytes,
    tidy,
    title,
    write_new,
)

CRON = re.compile(r"[0-9*,/a-zA-Z-]+( [0-9*,/a-zA-Z-]+){4}")  # minute, hour, day, month, weekday


def create(root: Path, module: str, name: str, cron: str = "") -> list[Path]:
    if module not in [*module_names(root), "accounts"]:
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")
    check_name(name, "job", reserved={"job", "scheduled"})
    if cron and not CRON.fullmatch(cron):
        raise ScaffoldError(f'`{cron}` isn\'t a cron line. Fix: write its five parts, like CRON="0 6 * * *" for 6:00.')
    path = root / MODULES / module / "tasks.ts"
    source = (
        path.read_text(encoding="utf-8") if path.is_file() else f"/** Background jobs for the {module} module. */\n"
    )
    if f'"{module}.{name}"' in source:
        raise ScaffoldError(f"{module}/tasks.ts already has `{name}`. Fix: choose another name.")
    if re.search(rf"\b(?:const|function) {const(name)}\b|import (?:type )?\{{[^}}]*\b{const(name)}\b", source):
        raise ScaffoldError(f"{module}/tasks.ts already has a `{const(name)}`. Fix: choose another name.")
    test_rel = MODULES / module / "tests" / f"job_{name}.test.ts"
    check_free(root, [test_rel])  # before tasks.ts changes
    tokens = {"MODULE": module, "NAME": name, "CONST": const(name), "TITLE": title(name), "CRON": cron}
    shape, helper = ("scheduled_job", "scheduled") if cron else ("job", "job")
    path.write_bytes(text_bytes(add_to(source, fill(shape_text(shape, "job.ts"), tokens), [helper])))
    test = write_new(root, test_rel, fill(shape_text(shape, "job.test.ts"), tokens))
    tidy(root, [path, test])
    return [path, test]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add a background job to a module.")
    parser.add_argument("module")
    parser.add_argument("name", help="the job, like send_reminders")
    parser.add_argument("--cron", default="", help='when the worker queues it itself, like "0 6 * * *"')
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.module, args.name, args.cron.strip())
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print("Its test starts red: write what the job must do there first.")
    say_pending_rules(ROOT, args.module, "the new job", f"job `{args.module}.{args.name}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
