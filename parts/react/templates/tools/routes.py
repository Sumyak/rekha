#!/usr/bin/env python3
"""The route tree, frontend/src/app/routeTree.gen.ts: write it, or check that it is what the router's plugin writes.

    tools/routes.py           let the plugin write it from the route files (a second or two; `make api` and
                              `make new-screen` do)
    tools/routes.py --check   build the frontend (into a temporary folder) and compare
                              frontend/src/app/routeTree.gen.ts with what the build wrote; exit 1 when they
                              differ. The committed file is put back, so a check never changes it.

The template copies the plugin's ordering, so a new version of the plugin, and a route added, deleted or merged in
by hand, show up in the check. To fix: run `make api` and commit the file. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TREE = ROOT / "frontend" / "src" / "app" / "routeTree.gen.ts"
# The plugin writes the file as soon as Vite has read its configuration, so nothing has to be built for it, and code
# that doesn't compile yet is no obstacle.
WRITE = 'import { resolveConfig } from "vite"; await resolveConfig({ logLevel: "error" }, "build");'


class RoutesError(Exception):
    """Something to tell the person in plain words, with its fix."""


def write(root: Path = ROOT, env: dict[str, str] | None = None) -> bool:
    """Let the router's plugin write the route tree; whether it changed. RoutesError when it can't."""
    tree = root / "frontend" / "src" / "app" / "routeTree.gen.ts"
    if not (root / "frontend" / "node_modules").is_dir():
        raise RoutesError(
            "The frontend isn't installed yet, so the route tree wasn't rewritten. "
            "Fix: run `make setup`, then `make api`."
        )
    before = tree.read_bytes() if tree.is_file() else None
    try:
        done = subprocess.run(
            ["pnpm", "--dir", "frontend", "exec", "node", "--input-type=module", "-e", WRITE],
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError:
        raise RoutesError("`pnpm` isn't installed. Fix: install it (see `make setup`), then run this again.") from None
    said = re.split(r"\n\s+at ", (done.stderr + done.stdout).strip())[0]  # without the trail into the plugin's code
    # The plugin only prints what is wrong with a route file (two files for one address), and leaves the tree as it was.
    if done.returncode != 0 or not tree.is_file() or re.search(r"\bError\b", done.stderr):
        raise RoutesError(f"The route tree wasn't rewritten:\n{said[:1500]}\nFix: put that right, then run `make api`.")
    return tree.read_bytes() != before


def check() -> int:
    if not (ROOT / "frontend" / "node_modules").is_dir():
        print("The frontend isn't installed. Fix: run `make setup`, then try again.", file=sys.stderr)
        return 2
    if not TREE.is_file():
        print(
            "frontend/src/app/routeTree.gen.ts is missing. Fix: run `make api`, then commit the file.",
            file=sys.stderr,
        )
        return 1
    before = TREE.read_text(encoding="utf-8")
    try:
        with tempfile.TemporaryDirectory() as out:
            done = subprocess.run(
                ["pnpm", "--dir", "frontend", "exec", "vite", "build", "--logLevel", "error", "--outDir", out],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
        after = TREE.read_text(encoding="utf-8") if TREE.exists() else ""
    except FileNotFoundError:
        print("`pnpm` isn't installed. Fix: install it (see `make setup`), then run this again.", file=sys.stderr)
        return 2
    finally:
        # Whatever happened, the committed file is put back. Other steps may be reading it, so only when it differs.
        if not TREE.exists() or TREE.read_text(encoding="utf-8") != before:
            TREE.write_text(before, encoding="utf-8")
    if done.returncode != 0:
        print("The frontend build failed, so the route tree couldn't be checked:", file=sys.stderr)
        print((done.stdout + done.stderr)[-1200:], file=sys.stderr)
        return 1
    if after == before:
        return 0
    diff = difflib.unified_diff(before.splitlines(), after.splitlines(), "committed", "built", lineterm="", n=1)
    print("frontend/src/app/routeTree.gen.ts is out of date:", file=sys.stderr)
    print("\n".join(list(diff)[:40]), file=sys.stderr)
    print("Fix: run `make api`, then commit the file.", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write or check the generated route tree.")
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 when it is out of date")
    if parser.parse_args(argv).check:
        return check()
    try:
        changed = write()
    except RoutesError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"{TREE.relative_to(ROOT).as_posix()}: {'written' if changed else 'already up to date'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
