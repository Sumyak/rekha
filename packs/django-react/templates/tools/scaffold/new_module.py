#!/usr/bin/env python3
"""make new-module NAME=orders [ABOVE=accounts]: a new module in section 04's shape.

Writes backend/modules/<name>/ (api.py, models.py, adapters.py, AGENTS.md, CLAUDE.md = @AGENTS.md,
tasks.py if the product has background jobs), docs/spec/<name>.md, and adds the module to
architecture/layers.toml and to INSTALLED_APPS. The new module gets its own layer, directly
above ABOVE (default: directly above `accounts`, below the product's other modules), so it may
import ABOVE and everything below it, and nothing above it may be imported by it.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from scaffold_common import (
    APPS_BEGIN,
    APPS_END,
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a new module in the standard shape.")
    parser.add_argument("name", help="the module's name, like orders")
    parser.add_argument("--above", help="the module it sits directly above in the layer map (default: accounts)")
    args = parser.parse_args(argv)
    try:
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
