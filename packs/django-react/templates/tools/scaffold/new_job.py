#!/usr/bin/env python3
"""make new-job MODULE=orders NAME=send_reminders: a background job in the module's tasks.py.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
    MODULES,
    ROOT,
    ScaffoldError,
    add_import,
    check_free,
    check_name,
    fail,
    fill,
    module_names,
    shape_text,
    text_bytes,
    title,
    write_new,
)

IMPORT = "from modules.core.api import job"


def create(root: Path, module: str, name: str) -> list[Path]:
    if module not in [*module_names(root), "accounts"]:
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")
    check_name(name, "job", reserved=set())
    path = root / MODULES / module / "tasks.py"
    if not path.is_file():
        raise ScaffoldError(f"{module} has no tasks.py. Fix: add one (a docstring is enough), then run this again.")
    source = path.read_text(encoding="utf-8")
    if f"def {name}(" in source:
        raise ScaffoldError(f"{module}/tasks.py already has `{name}`. Fix: choose another name.")
    test_rel = MODULES / module / "tests" / f"test_job_{name}.py"
    check_free(root, [test_rel])  # before tasks.py changes
    tokens = {"MODULE": module, "NAME": name, "TITLE": title(name)}
    path.write_bytes(
        text_bytes(add_import(source.rstrip("\n"), IMPORT) + "\n" + fill(shape_text("job", "job.py"), tokens))
    )
    test = write_new(root, test_rel, fill(shape_text("job", "test_job.py"), tokens))
    return [path, test]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add a background job to a module.")
    parser.add_argument("module")
    parser.add_argument("name", help="the job, like send_reminders")
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.module, args.name)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
