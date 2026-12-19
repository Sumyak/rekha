#!/usr/bin/env python3
"""Record a decided edit to a file Rekha owns (SQ10):

    python3 tools/guard/wrappers/accept_edit.py <path> --decision NNNN

For an `owned` entry in .rekha/manifest.json, it sets the entry's `sha256` and `mode` to the file as
it is now and adds `"decision": "NNNN"`, so `health` stops reporting the edit. Seeded files are the
team's already and vendored ones come from upstream, so both are refused, as is a file the manifest
doesn't list. Every use is logged (section 07). Standard library only: it doesn't import Rekha.

The decision quotes the owner and names the file on its `- What changed:` line (R034). One kind is
different (R052): the standing decision for Renovate's action pins (tools/guard/stack.toml
[action_pins], whose `- What changed:` names its `grant`). Under it, this records a file the stack lists
only on Renovate's branches, and only when the file differs from the version the manifest records by
moved action pins (guard/pins.py), nothing else; CI checks the same on the pull request. It is never a
yes for any other edit, even if it names the file. The other standing grants (R058, R063: versions of the
packages already listed, the Postgres image's digest) need nothing recorded: the manifest's hash of those
files leaves the versions and digests out (guard/pins.py `digest`), so a decision naming one is refused here.
The files `make rules` rebuilds from the profile (tools/checks/rules.json, docs/facts.md) are refused too.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard import pins  # noqa: E402
from guard.config import StandingGrant  # noqa: E402
from guard.decisions import names  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    MANIFEST,
    Parser,
    Use,
    clean_env,
    git,
    read_decision,
    read_json,
    refuse,
    standing_grants,
    standing_named,
    write_atomic,
)

SHA256 = re.compile(r"[0-9a-f]{64}")
HISTORY = 500  # commits looked back through for the version the manifest records
# Rebuilt from .rekha/profile.json by `make rules` (tools/rules.py, plan 08 T3): a hand edit there isn't
# kept, even under a decision, since the next `make rules` writes over it and the rules check fails on it.
FROM_PROFILE = ("tools/checks/rules.json", "docs/facts.md")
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


def run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return git(subprocess.run, root, *args)


def recorded_version(root: Path, rel: str, digest: str, form: str | None = None) -> str | None:
    """The text of `rel` the manifest's hash records, found in this branch's history, if it is there."""
    done = run_git(root, "rev-list", f"--max-count={HISTORY}", "HEAD", "--", rel)
    for rev in done.stdout.split() if done.returncode == 0 else []:
        shown = subprocess.run(
            ["git", "-C", str(root), "cat-file", "blob", f"{rev}:{rel}"],
            capture_output=True,
            timeout=20,
            check=False,
            env={**clean_env(), "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"},
        )
        if shown.returncode == 0 and pins.digest(shown.stdout, form) == digest:
            return shown.stdout.decode("utf-8", errors="surrogateescape")
    return None


def only_pins(root: Path, rel: str, grant: StandingGrant, decision: str, entry: dict) -> None:
    """Refuses unless the standing grant covers this edit: a listed file, on Renovate's branch, that
    differs from the recorded version only by moved action pins."""
    own = f"ask the owner in chat; if they say yes, record a decision that names {rel} and pass its id"
    if rel not in grant.files:
        listed = ", ".join(grant.files)
        refuse(f"decision {decision} is the standing grant for Renovate's action pins in {listed}, not {rel}", own)
    branch = run_git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if not branch.startswith(grant.branch_prefix):
        refuse(
            f"decision {decision} covers Renovate's pull requests only (branches {grant.branch_prefix}…), "
            f"and this is `{branch}`",
            own,
        )
    before = recorded_version(root, rel, entry["sha256"], entry.get("hash"))
    if before is None:
        refuse(
            f"the version of {rel} the manifest records isn't in this branch's history, so the change can't "
            "be shown to move only the action pins",
            own,
        )
    try:
        after = (root / rel).read_bytes().decode("utf-8", errors="surrogateescape")
    except OSError as e:
        refuse(f"{rel} can't be read ({type(e).__name__})", "restore it, then run this again")
    why = pins.other_change(before, after)
    if why is not None:
        refuse(
            f"decision {decision} covers only the action pins in {rel}, and the change does more: {why}",
            f"undo that part, or {own}",
        )


def main(argv: Sequence[str] | None = None, *, root: Path | None = None) -> int:
    with Use("accept_edit", argv, root) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        rel = relative(use.root, args.path)
        if rel in FROM_PROFILE:
            refuse(
                f"{rel} is rebuilt from .rekha/profile.json, so no decision can keep a hand edit of it",
                "undo the edit; to change what it says, change the profile with the owner, then run `make rules` "
                "(or render again)",
            )
        _, changed = read_decision(use.root, args.decision)
        named = standing_named(changed, standing_grants(use.root))
        for other in (g for g in named if g.kind != "action_pins"):
            refuse(
                f"decision {args.decision} is the standing grant for Renovate's "
                f"{pins.noun(other.kind, other.image)} (`{other.grant}`): nothing is recorded under it, since "
                f"the manifest's hash of {', '.join(other.files)} leaves those out (R063)",
                f"nothing to run for Renovate's change; for any other edit of {rel}, ask the owner in chat and "
                "record a decision that names it",
            )
        grant = named[0] if named else None
        standing = grant is not None
        if not standing and not names(changed, rel):
            refuse(
                f"decision {args.decision} doesn't say it covers {rel}, so it isn't the owner's yes for this",
                f"if this is what the owner said yes to, name {rel} on its `- What changed:` line, then run "
                "this again; if their yes was for something else, ask them in chat first",
            )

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
        digest = pins.digest(path.read_bytes(), entry.get("hash"))
        mode = "755" if path.stat().st_mode & stat.S_IXUSR else "644"
        if digest == entry["sha256"] and mode == entry.get("mode"):
            refuse(f"{rel} is unchanged since Rekha wrote it, so there's no edit to accept", "edit the file first")
        if standing and grant is not None:
            if mode != entry.get("mode"):
                refuse(f"decision {args.decision} covers only the action pins in {rel}, not its mode", "undo it")
            only_pins(use.root, rel, grant, args.decision, entry)

        files[rel] = {**entry, "sha256": digest, "mode": mode, "decision": args.decision}
        write_atomic(use.root / MANIFEST, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        use.result = "accepted"
        print(
            f"{rel}: the manifest now holds this edit, under decision {args.decision}. Commit .rekha/manifest.json too."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
