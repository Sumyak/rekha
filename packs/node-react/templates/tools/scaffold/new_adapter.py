#!/usr/bin/env python3
"""make new-adapter MODULE=orders NAME=payment_provider: an outside service, with a real class and a fake.

Adds the class (and its fake) to the module's adapters.ts and a test that the fake works offline.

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
    add_to,
    camel,
    check_free,
    check_name,
    fail,
    fill,
    module_names,
    shape_text,
    text_bytes,
    tidy,
    title,
    write_new,
)


def create(root: Path, module: str, name: str) -> list[Path]:
    if module not in module_names(root) and module not in ("accounts", "ai"):
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")
    check_name(name, "adapter", reserved={"adapter"})
    path = root / MODULES / module / "adapters.ts"
    cls = camel(name)
    source = (
        path.read_text(encoding="utf-8")
        if path.is_file()
        else f"/** Outside services the {module} module talks to. */\n"
    )
    if f"class {cls} " in source:
        raise ScaffoldError(f"{module} already has an adapter called `{cls}`. Fix: choose another name.")
    test_rel = MODULES / module / "tests" / f"adapter_{name}.test.ts"
    check_free(root, [test_rel])  # before adapters.ts changes
    tokens = {"MODULE": module, "NAME": name, "CLASS": cls, "TITLE": title(name)}
    path.write_bytes(
        text_bytes(add_to(source, fill(shape_text("adapter", "adapter.ts"), tokens), ["Adapter", "NotSent"]))
    )
    test = write_new(root, test_rel, fill(shape_text("adapter", "adapter.test.ts"), tokens))
    tidy(root, [path, test])
    return [path, test]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add an outside-service adapter (real and fake) to a module.")
    parser.add_argument("module")
    parser.add_argument("name", help="the service, like payment_provider")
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
