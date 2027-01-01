"""`.rekha/as-written.zip`: the team's files as Rekha last wrote them (section 02).

A file the team owns is never rewritten, so once they have changed it nobody can tell their lines from Rekha's. A
change that reaches such a file (`rekha change`, `rekha upgrade`) needs the lines as they were, and the Rekha that
wrote them is often gone by then, or out of a cloud session's reach. So they are kept in the repo: one file,
uncompressed, the same bytes on every computer.

It holds the seeded files, and under each owned file the team made its own, Rekha's. What a seeded file holds is
proved by its hash in the manifest. A repo from before this file (Rekha 0.1) gets them from its own git history."""

from __future__ import annotations

import io
import re
import subprocess
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from rekha import toolbox
from rekha.fsutil import atomic_write_bytes
from rekha.manifest import AS_WRITTEN as PATH
from rekha.manifest import Manifest, sha256_bytes


def load(repo: Path) -> dict[str, bytes]:
    """Nothing where there is no such file, or none that can be read: the hashes and git's history still answer."""
    path = repo / PATH
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        with zipfile.ZipFile(path) as z:
            if any(info.compress_type != zipfile.ZIP_STORED for info in z.infolist()):
                return {}  # not one that Rekha wrote
            return {info.filename: z.read(info) for info in z.infolist()}
    except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile):
        return {}


def save(repo: Path, files: Mapping[str, bytes]) -> None:
    data = toolbox.archive((name, body, "644") for name, body in sorted(files.items()))
    path = repo / PATH
    if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
        atomic_write_bytes(path, data)


def after_render(repo: Path, manifest: Manifest, planned: Mapping[str, bytes], given: Mapping[str, bytes]) -> None:
    """Keep the file true once a render has written `planned`. `given`: what Rekha had written in the owned files the
    team makes its own with this render."""
    before = load(repo)
    files: dict[str, bytes] = {}
    for rel, entry in manifest.files.items():
        if entry.edited:
            if (data := given.get(rel, before.get(rel))) is not None:
                files[rel] = data
        elif entry.kind == "seeded":
            for data in (planned.get(rel), before.get(rel), _on_disk(repo / rel)):
                if data is not None and sha256_bytes(data) == entry.sha256:
                    files[rel] = data
                    break
    save(repo, files)


def originals(repo: Path, manifest: Manifest, paths: Iterable[str]) -> dict[str, bytes]:
    """What Rekha last wrote in each of these files, for those where it can be known."""
    kept = load(repo)
    out: dict[str, bytes] = {}
    wanted: dict[str, str] = {}
    for rel in paths:
        entry = manifest.get(rel)
        if entry is None:
            continue
        if entry.edited:  # its hash is the team's version's
            if rel in kept:
                out[rel] = kept[rel]
            continue
        found = (d for d in (_on_disk(repo / rel), kept.get(rel)) if d is not None and sha256_bytes(d) == entry.sha256)
        if (data := next(found, None)) is not None:
            out[rel] = data
        else:
            wanted[rel] = entry.sha256
    return out | from_history(repo, wanted)


def record(repo: Path, bases: Mapping[str, bytes]) -> None:
    """From now on, these are what Rekha last wrote in the team's files (and under the team's own versions)."""
    if not bases:
        return
    manifest, files = Manifest.load(repo), load(repo)
    for rel, data in bases.items():
        entry = manifest.get(rel)
        if entry is None or entry.kind != "seeded" and not entry.edited:
            continue  # Rekha's own, as the render wrote it
        if not entry.edited:
            manifest.files[rel] = replace(entry, sha256=sha256_bytes(data))
        files[rel] = data
    manifest.save(repo)
    save(repo, files)


def from_history(repo: Path, wanted: Mapping[str, str]) -> dict[str, bytes]:
    """Each path's version with the hash `wanted` gives, from the commits before this one."""
    if not wanted:
        return {}
    args = ("log", "--format=", "--raw", "-z", "--no-abbrev", "--no-renames", "HEAD", "--", *sorted(wanted))
    log = _git(repo, "--literal-pathspecs", *args)
    blobs: dict[str, list[str]] = {}
    for m in re.finditer(rb":\d+ \d+ ([0-9a-f]+) ([0-9a-f]+) [A-Z]\d*\0([^\0]+)\0", log):
        rel = m[3].decode("utf-8", "replace")
        blobs.setdefault(rel, []).extend(x for x in (m[1].decode(), m[2].decode()) if x.strip("0"))
    ids = list(dict.fromkeys(x for found in blobs.values() for x in found))
    held = _blobs(repo, ids)
    out = {}
    for rel, sha in wanted.items():
        for blob in blobs.get(rel, []):
            if blob in held and sha256_bytes(held[blob]) == sha:
                out[rel] = held[blob]
                break
    return out


def _blobs(repo: Path, ids: list[str]) -> dict[str, bytes]:
    if not ids:
        return {}
    stream = io.BytesIO(_git(repo, "cat-file", "--batch", given="\n".join(ids).encode() + b"\n"))
    out = {}
    while head := stream.readline().split():
        if len(head) == 3:  # else `<id> missing`: a shallow clone
            out[head[0].decode()] = stream.read(int(head[2]))
            stream.read(1)
    return out


def _git(repo: Path, *args: str, given: bytes = b"") -> bytes:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], input=given, capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def _on_disk(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() and not path.is_symlink() else None
