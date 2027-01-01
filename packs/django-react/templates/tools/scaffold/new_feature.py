#!/usr/bin/env python3
"""make new-feature MODULE=orders NAME=place_order: a feature folder inside a module (section 04's shape).

Writes backend/modules/<module>/<name>/ (endpoint.py, service.py, logic.py, schemas.py,
tests/test_logic.py, an input-to-output table) and adds the feature's router to config/api.py.

`ENDPOINT=no` (`--no-endpoint`): a feature with no HTTP route, for rules other code calls through the
module's api.py. No endpoint.py, no schemas.py and no router: a route is a new way in, so add one only
when the task asks for it.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
    API_FILE,
    MODULES,
    RESERVED_FEATURES,
    ROOT,
    ROUTERS_BEGIN,
    ROUTERS_END,
    ScaffoldError,
    check_block,
    check_name,
    edit_block,
    fail,
    fill,
    module_names,
    say_pending_rules,
    shape_text,
    title,
    write_new,
)

ROUTE_FILES = {"endpoint.py", "schemas.py"}
FILES = [
    ("__init__.py", "__init__.py"),
    ("endpoint.py", "endpoint.py"),
    ("service.py", "service.py"),
    ("logic.py", "logic.py"),
    ("schemas.py", "schemas.py"),
    ("tests__init__.py", "tests/__init__.py"),
    ("tests_test_logic.py", "tests/test_logic.py"),
]


def create(root: Path, module: str, name: str, *, endpoint: bool = True) -> list[Path]:
    """Write the feature folder and, with an endpoint, register its router. Returns the files written."""
    if module not in module_names(root) or not (root / MODULES / module).is_dir():
        raise ScaffoldError(
            f"There's no module `{module}`. Fix: make it first with `make new-module NAME={module}`, "
            "or use one of the modules in architecture/layers.toml."
        )
    check_name(name, "feature", reserved=RESERVED_FEATURES)
    if (root / MODULES / module / name).exists():
        raise ScaffoldError(f"`{module}` already has a `{name}` folder. Fix: choose another name.")
    if endpoint:
        check_block(root, API_FILE, ROUTERS_BEGIN, ROUTERS_END)  # before the first file is written
    tokens = {"MODULE": module, "FEATURE": name, "TITLE": title(name)}
    written = [
        write_new(root, MODULES / module / name / dest, fill(shape_text("feature", src), tokens))
        for src, dest in FILES
        if endpoint or dest not in ROUTE_FILES
    ]
    if endpoint:
        args = (f'"/{module}/{name}"', f'"modules.{module}.{name}.endpoint.router"')
        line = f"api.add_router({', '.join(args)})"
        # One line when it fits ruff's 120; else one argument a line with a trailing comma, which ruff keeps.
        added = [line] if len(line) <= 120 else ["api.add_router(", *[f"    {a}," for a in args], ")"]
        edit_block(root, API_FILE, ROUTERS_BEGIN, ROUTERS_END, lambda lines: [*lines, *added])
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a new feature folder in the standard shape.")
    parser.add_argument("module", help="the module it belongs to, like orders")
    parser.add_argument("name", help="the feature's name, like place_order")
    parser.add_argument("--no-endpoint", action="store_true", help="no HTTP route: rules other code calls")
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.module, args.name, endpoint=not args.no_endpoint)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    if args.no_endpoint:
        print(f"No route: call it through backend/modules/{args.module}/api.py.")
    else:
        print(f"Its router is added in backend/config/api.py as /api/{args.module}/{args.name}.")
        say_pending_rules(
            ROOT, args.module, "the new route", f"it, like endpoint `GET /api/{args.module}/{args.name}`,"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
