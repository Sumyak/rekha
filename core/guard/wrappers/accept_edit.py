#!/usr/bin/env python3
"""Record a decided edit to a file Rekha owns (SQ10):

    python tools/guard/wrappers/accept_edit.py <path> --decision NNNN

For an `owned` entry in .rekha/manifest.json, it sets the entry's `sha256` and `mode` to the file as
it is now and adds `"decision": "NNNN"`, so `health` stops reporting the edit. Seeded files are the
team's already and vendored ones come from upstream, so both are refused, as is a file the manifest
doesn't list. Every use is logged (section 07). Standard library only: it doesn't import Rekha.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))

from guard.wrappers._common import (  # noqa: E402
    MANIFEST,
    Parser,
    Use,
    read_json,
    refuse,
    require_decision,
    write_atomic,
)

SHA256 = re.compile(r"[0-9a-f]{64}")
FIX_MANIFEST = "restore .rekha/manifest.json from git (git checkout -- .rekha/manifest.json), then run this again"

PARSER = Parser("accept_edit.py", "Record the owner's decision for an edit to a file Rekha owns.")
PARSER.add_argument("path", help="the edited file, relative to the repo")
PARSER.add_argument("--decision", required=True, help="the decision id that approved the edit")


def relative(root: Path, raw: str) -> str:
    """`raw` as a normal POSIX path inside the repo. Refuses anything else."""
    candidate = Path(raw)
    if candidate.is_absolute():
        try:
            candidate = candidate.relative_to(root)
        except ValueError:
            refuse(f"{raw} is outside the repo", "pass a path inside the repo, like tools/guard/config.toml")
    rel = PurePosixPath(os.path.normpath(candidate.as_posix())).as_posix()
    if rel in ("", ".") or rel.startswith("../") or rel == ".." or "\\" in raw:
        refuse(f"{raw} is outside the repo", "pass a path inside the repo, like tools/guard/config.toml")
    return rel


def main(argv: Sequence[str] | None = None, *, root: Path | None = None) -> int:
    with Use("accept_edit", argv, root) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        rel = relative(use.root, args.path)
        require_decision(use.root, args.decision, (rel,))

        data = read_json(use.root, MANIFEST, "manifest")
        files = data.get("files")
        if data.get("schema_version") != 1 or not isinstance(files, dict):
            refuse(f"{MANIFEST} isn't a manifest this wrapper reads (schema_version 1 with `files`)", FIX_MANIFEST)
        entry = files.get(rel)
        if not isinstance(entry, dict):
            refuse(f"{rel} isn't in {MANIFEST}, so it isn't Rekha's to accept", "nothing to do: the file is yours")
        kind = entry.get("kind")
        if kind != "owned":
            why = "it's the team's already" if kind == "seeded" else "it comes from upstream; update it there"
            refuse(f"{rel} is a {kind!s} file, not an owned one: {why}", "accept_edit is only for files Rekha owns")
        if not isinstance(entry.get("sha256"), str) or not SHA256.fullmatch(entry["sha256"]):
            refuse(f"{MANIFEST} has no usable hash for {rel}", FIX_MANIFEST)

        path = use.root / rel
        inside = path.resolve().is_relative_to(use.root.resolve())
        if not inside or path.is_symlink() or not path.is_file():
            refuse(
                f"{rel} isn't a plain file (missing, a folder or a link)",
                "restore it, edit it in place, then run this again",
            )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        mode = "755" if path.stat().st_mode & stat.S_IXUSR else "644"
        if digest == entry["sha256"] and mode == entry.get("mode"):
            refuse(f"{rel} is unchanged since Rekha wrote it, so there's no edit to accept", "edit the file first")

        files[rel] = {**entry, "sha256": digest, "mode": mode, "decision": args.decision}
        write_atomic(use.root / MANIFEST, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        use.result = "accepted"
        print(
            f"{rel}: the manifest now holds this edit, under decision {args.decision}. Commit .rekha/manifest.json too."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
