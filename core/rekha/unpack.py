"""Puts Rekha's own tools where a repo runs them from.

A repo keeps the tools' code in one file, `.rekha/tools.pyz`, whose hash is in `.rekha/manifest.json`; this script is
that file's `__main__.py`. The unpacked copies under `tools/` are ignored by git (`tools/.gitignore`, written here), so
they stay out of the app's diffs, searches and reviews. The settings under `tools/` are files of their own.

    python -P .rekha/tools.pyz                            unpack
    python -P .rekha/tools.pyz tools/verify.py --fast     unpack, then run that tool

Standard library only, and it runs before anything is installed."""

from __future__ import annotations

import hashlib
import os
import sys
import zipfile
from pathlib import Path

ARCHIVE = ".rekha/tools.pyz"
LISTING = "tools/.gitignore"
HEAD = "# Rekha's own tools, unpacked from .rekha/tools.pyz by every `make` command. Never edit or commit them. sha256="


def listed(root: Path) -> tuple[str, list[str]]:
    """The hash of the archive the tools here were last unpacked from, and the files it wrote."""
    try:
        head, *lines = (root / LISTING).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError, ValueError):
        return "", []
    if not head.startswith(HEAD):
        return "", []
    names = [line[1:] for line in lines if line.startswith("/") and ".." not in line.split("/")]
    return head.removeprefix(HEAD), [f"tools/{name}" for name in names if f"tools/{name}" != LISTING]


def _write(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        part.write_bytes(data)
        part.chmod(mode)
        part.replace(path)  # two commands at once never see half a file
    except OSError:
        part.unlink(missing_ok=True)
        raise


def unpack(root: Path) -> list[str]:
    """Make the tools exactly the archive's, and take away those an older archive had. Returns the files that somebody
    had changed by hand, now put back."""
    if (root / "tools").is_symlink():
        raise SystemExit("tools is a link, so Rekha's tools could land outside this folder. Fix: remove the link.")
    archive = root / ARCHIVE
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    before, old = listed(root)
    names, changed = [], []
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.filename == "__main__.py":
                continue
            names.append(info.filename)
            path, data, mode = root / info.filename, z.read(info), info.external_attr >> 16 & 0o777
            there = path.is_file() and not path.is_symlink()
            if there and path.read_bytes() == data and bool(path.stat().st_mode & 0o100) == bool(mode & 0o100):
                continue
            if there and before == sha:
                changed.append(info.filename)
            _write(path, data, mode)
    for name in set(old) - set(names):
        (root / name).unlink(missing_ok=True)
    lines = [HEAD + sha, *(f"/{name.removeprefix('tools/')}" for name in sorted([*names, LISTING]))]
    text = "\n".join(lines) + "\n"
    listing = root / LISTING
    if not listing.is_file() or listing.read_text(encoding="utf-8", errors="replace") != text:
        _write(listing, text.encode(), 0o644)
    return changed


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[2]
    try:
        put_back = unpack(root)
    except OSError as e:  # a full disk, or a folder that can't be written to
        print(f"Rekha's tools can't be unpacked ({e}). Fix: put that right, then run it again.", file=sys.stderr)
        return 1
    for name in put_back:
        print(f"{name} was changed here. It is Rekha's own, so it was put back from {ARCHIVE}.", file=sys.stderr)
    if argv:
        alone = ["-E"] if sys.flags.ignore_environment else []
        os.execv(sys.executable, [sys.executable, "-P", *alone, str(root / argv[0]), *argv[1:]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
