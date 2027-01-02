#!/usr/bin/env python3
"""make new-feature MODULE=orders NAME=place_order: a feature folder inside a module (section 04's shape).

Writes backend/modules/<module>/<name>/ (endpoint.ts, service.ts, logic.ts, schemas.ts, tests/logic.test.ts, an
input-to-output table) and adds the feature's routes to config/app.ts.

`ENDPOINT=no` (`--no-endpoint`): a feature with no HTTP route, for rules other code calls through the module's api.ts.
No endpoint.ts, no schemas.ts and no routes: a route is a new way in, so add one only when the task asks for it.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
    APP_FILE,
    MODULES,
    RESERVED_FEATURES,
    ROOT,
    ROUTES_BEGIN,
    ROUTES_END,
    ScaffoldError,
    check_block,
    check_name,
    const,
    edit_block,
    fail,
    fill,
    module_names,
    say_pending_rules,
    shape_text,
    tidy,
    title,
    write_new,
)

ROUTE_FILES = {"endpoint.ts", "schemas.ts"}
FILES = [
    ("endpoint.ts", "endpoint.ts"),
    ("service.ts", "service.ts"),
    ("logic.ts", "logic.ts"),
    ("schemas.ts", "schemas.ts"),
    ("tests_logic.test.ts", "tests/logic.test.ts"),
]


def add_routes(root: Path, module: str, name: str) -> None:
    """The feature's line between the markers of config/app.ts, and its import beside the others."""
    path = root / APP_FILE
    text = path.read_text(encoding="utf-8")
    called = const(name)
    if f"routes as {called} }}" in text:  # another module has a feature of that name
        called = const(f"{module}_{name}")
    edit_block(root, APP_FILE, ROUTES_BEGIN, ROUTES_END, lambda lines: [
        *lines, f'  await app.register({called}, {{ prefix: "/api/{module}/{name}" }});'
    ])  # fmt: skip
    lines = path.read_text(encoding="utf-8").split("\n")
    last = max(n for n, line in enumerate(lines) if line.startswith("import ") or line.startswith('} from "'))
    lines.insert(last + 1, f'import {{ routes as {called} }} from "#{MODULES.name}/{module}/{name}/endpoint.ts";')
    path.write_text("\n".join(lines), encoding="utf-8")


def create(root: Path, module: str, name: str, *, endpoint: bool = True) -> list[Path]:
    """Write the feature folder and, with an endpoint, add its routes. Returns the files written."""
    if module not in module_names(root) or not (root / MODULES / module).is_dir():
        raise ScaffoldError(
            f"There's no module `{module}`. Fix: make it first with `make new-module NAME={module}`, "
            "or use one of the modules in architecture/layers.toml."
        )
    check_name(name, "feature", reserved=RESERVED_FEATURES)
    if (root / MODULES / module / name).exists():
        raise ScaffoldError(f"`{module}` already has a `{name}` folder. Fix: choose another name.")
    if endpoint:
        check_block(root, APP_FILE, ROUTES_BEGIN, ROUTES_END)  # before the first file is written
    tokens = {"MODULE": module, "FEATURE": name, "TITLE": title(name)}
    written = [
        write_new(root, MODULES / module / name / dest, fill(shape_text("feature", src), tokens))
        for src, dest in FILES
        if endpoint or dest not in ROUTE_FILES
    ]
    if endpoint:
        add_routes(root, module, name)
    tidy(root, [*written, root / APP_FILE])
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
        print(f"No route: call it through backend/modules/{args.module}/api.ts.")
    else:
        print(f"Its routes are added in backend/config/app.ts as /api/{args.module}/{args.name}.")
        say_pending_rules(
            ROOT, args.module, "the new route", f"it, like endpoint `GET /api/{args.module}/{args.name}`,"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
