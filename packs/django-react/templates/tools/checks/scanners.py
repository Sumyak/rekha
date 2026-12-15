#!/usr/bin/env python3
"""The scanners that come as one file from a GitHub release: gitleaks (R-SECRETS) and OSV-Scanner
(R-CVE), pinned with their sha256 in tools/checks/scanners/pins.toml.

    tools/checks/scanners.py install gitleaks [osv-scanner]   download, check the sha256, keep it
    tools/checks/scanners.py path gitleaks                    where the installed one is

They are kept outside the repo, shared by every worktree on the machine: in $REKHA_TOOLS_DIR, else
$XDG_CACHE_HOME/rekha/tools, else ~/.cache/rekha/tools, one folder per name, version and platform.
A check never downloads anything: a scanner that isn't installed stops it with the command that
installs it (`make setup`). The installed file's sha256 is checked against its pin every time it is
asked for, so a file swapped in that folder (or a folder $REKHA_TOOLS_DIR names) is refused, not run.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PINS = "tools/checks/scanners/pins.toml"
TIMEOUT_S = 300


class ScannerError(Exception):
    """A scanner can't be found or installed. The message says what to do."""


def pins(root: Path = ROOT) -> dict[str, Any]:
    path = root / PINS
    if not path.is_file():
        raise ScannerError(f"{PINS} is missing, so the scanners' pins are unknown. Fix: restore it from git.")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ScannerError(f"{PINS} isn't valid TOML ({e}). Fix: restore it from git.") from None


def this_platform() -> str:
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system(), platform.system().lower())
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine, machine)
    return f"{system}-{arch}"


def tools_dir() -> Path:
    if os.environ.get("REKHA_TOOLS_DIR"):
        return Path(os.environ["REKHA_TOOLS_DIR"]).expanduser()
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "rekha" / "tools"


def _pin(name: str, root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    table = pins(root).get(name)
    if not isinstance(table, dict) or not isinstance(table.get("version"), str):
        raise ScannerError(f"{PINS} has no pin for {name}. Fix: restore the file from git.")
    where = this_platform()
    build = table.get("platforms", {}).get(where)
    if isinstance(build, dict) and table.get("member") and not build.get("binary_sha256"):
        raise ScannerError(
            f"{PINS} pins {name}'s download for {where} but not the file inside it (binary_sha256). "
            "Fix: restore the file from git."
        )
    if not isinstance(build, dict) or not build.get("sha256") or not build.get("asset"):
        raise ScannerError(
            f"There's no pinned {name} build for this machine ({where}); the pins cover "
            f"{', '.join(sorted(table.get('platforms', {}))) or 'none'}. Fix: run the checks on one of those "
            "(a Linux container works), or add this platform's build and sha256 to the pins with a decision."
        )
    return table, build


def installed_path(name: str, root: Path = ROOT) -> Path:
    table, _ = _pin(name, root)
    return tools_dir() / f"{name}-{table['version']}-{this_platform()}" / name


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _pinned_sha256(table: dict[str, Any], build: dict[str, Any]) -> str:
    """The sha256 the file that runs must have: the download's own, or, when the download is an
    archive, that of the file taken out of it."""
    return build["binary_sha256"] if table.get("member") else build["sha256"]


def _is_there(found: Path) -> bool:
    return found.is_file() and os.access(found, os.X_OK)


def path(name: str, root: Path = ROOT) -> Path:
    """The installed scanner, its sha256 checked against the pin, or ScannerError saying what to do."""
    table, build = _pin(name, root)
    found = installed_path(name, root)
    if not _is_there(found):
        raise ScannerError(
            f"{name} {table['version']} isn't installed on this machine (looked in {found.parent}), so this check "
            f"can't run. Fix: run `make setup` (it downloads the pinned {name} and checks its sha256)."
        )
    digest, pinned = sha256_of(found), _pinned_sha256(table, build)
    if digest != pinned:
        raise ScannerError(
            f"The {name} in {found.parent} isn't the pinned build (its sha256 is {digest}, not {pinned}), so it "
            "wasn't run. Fix: run `make setup`, which installs the pinned one again; if it happens again, something "
            "on this machine is changing it: tell the owner."
        )
    return found


def install(name: str, root: Path = ROOT) -> Path:
    """Download the pinned build, check its sha256, and keep it. Nothing happens if the pinned build
    is there already; a file there that isn't it is replaced."""
    table, build = _pin(name, root)
    target = installed_path(name, root)
    pinned = _pinned_sha256(table, build)
    if _is_there(target) and sha256_of(target) == pinned:
        return target
    url = table["url"].format(version=table["version"], asset=build["asset"])
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        download = Path(tmp) / "download"
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response, download.open("wb") as out:
                shutil.copyfileobj(response, out)
        except (urllib.error.URLError, OSError) as e:
            raise ScannerError(
                f"Couldn't download {name} {table['version']} from {url} ({e}). "
                "Fix: installing it needs the network once; connect and run this again."
            ) from None
        digest = hashlib.sha256(download.read_bytes()).hexdigest()
        if digest != build["sha256"]:
            raise ScannerError(
                f"The {name} download's sha256 is {digest}, not the pinned {build['sha256']}, so it wasn't kept. "
                "Fix: try again later; if it stays different, the release changed: don't run it, tell the owner."
            )
        binary = Path(tmp) / name
        member = table.get("member")
        if member:
            with tarfile.open(download) as archive:
                try:
                    info = archive.getmember(member)
                except KeyError:
                    raise ScannerError(f"The {name} download has no `{member}` in it. Fix: tell the owner.") from None
                source = archive.extractfile(info) if info.isfile() else None
                if source is None:
                    raise ScannerError(f"`{member}` in the {name} download isn't a file. Fix: tell the owner.")
                binary.write_bytes(source.read())
        else:
            download.rename(binary)
        if sha256_of(binary) != pinned:
            raise ScannerError(
                f"`{member}` in the {name} download has sha256 {sha256_of(binary)}, not the pinned {pinned}, so it "
                "wasn't kept. Fix: tell the owner (the pins and the release disagree)."
            )
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        binary.replace(target)
    return target


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2 or args[0] not in ("install", "path"):
        print("Usage: tools/checks/scanners.py install|path NAME [NAME ...]", file=sys.stderr)
        return 2
    try:
        for name in args[1:]:
            if args[0] == "install":
                print(f"{name}: {install(name)}")
            else:
                print(path(name))
    except ScannerError as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
