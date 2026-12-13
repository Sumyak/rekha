#!/usr/bin/env python3
"""Maintainers only: vendor outside skills at a pinned commit.

  python tools/vendor.py fetch <name> --commit <sha> [--repo-dir DIR]
  python tools/vendor.py check

`fetch` copies the skill folder and its license file from a clone that is
already checked out at <sha> (it never runs anything from the clone) and
rewrites the lock entry. `check` recomputes each hash and fails on a change.
"""
import argparse
import hashlib
import re
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "adapters/claude/vendor"
LOCK = VENDOR / "vendor.lock.toml"
ALLOWED = {"Apache-2.0", "MIT"}
# Where each skill lives inside its source repo.
SOURCES = {
    "webapp-testing": {
        "source": "github.com/anthropics/skills",
        "folder": "skills/webapp-testing",
        "license": "Apache-2.0",
        "license_file": "LICENSE.txt",
    },
}


def tree_hash(folder: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).hexdigest().encode() + b"\n")
    return h.hexdigest()


def read_lock() -> list[dict]:
    return tomllib.loads(LOCK.read_text())["skill"] if LOCK.exists() else []


def write_lock(entries: list[dict]) -> None:
    out = ["# Written by tools/vendor.py. Do not edit by hand.\n"]
    for e in sorted(entries, key=lambda e: e["name"]):
        out.append("\n[[skill]]\n")
        for k in ("name", "source", "commit", "license", "license_file", "sha256"):
            out.append(f'{k} = "{e[k]}"\n')
    LOCK.write_text("".join(out))


def fetch(name: str, commit: str, repo_dir: Path) -> int:
    if name not in SOURCES:
        print(f"unknown skill {name}; known: {', '.join(SOURCES)}")
        return 2
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        print("--commit must be a full 40-character sha")
        return 2
    src = SOURCES[name]
    if src["license"] not in ALLOWED:
        print(f"license {src['license']} is not allowed")
        return 1
    folder = repo_dir / src["folder"]
    if not (folder / src["license_file"]).exists():
        print(f"{src['license_file']} missing in {folder}")
        return 1
    dest = VENDOR / name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(folder, dest, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    entries = [e for e in read_lock() if e["name"] != name]
    entries.append({"name": name, "source": src["source"], "commit": commit,
                    "license": src["license"], "license_file": src["license_file"],
                    "sha256": tree_hash(dest)})
    write_lock(entries)
    print(f"vendored {name} at {commit[:12]}")
    return 0


def check() -> int:
    bad = 0
    for e in read_lock():
        d = VENDOR / e["name"]
        if not d.is_dir():
            print(f"{e['name']}: folder missing"); bad += 1
        elif not (d / e["license_file"]).exists():
            print(f"{e['name']}: license file missing"); bad += 1
        elif tree_hash(d) != e["sha256"]:
            print(f"{e['name']}: files differ from the lock (changed after vendoring)"); bad += 1
    for d in sorted(p for p in VENDOR.iterdir() if p.is_dir()):
        if d.name not in {e["name"] for e in read_lock()}:
            print(f"{d.name}: vendored folder with no lock entry"); bad += 1
    return 1 if bad else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("name")
    f.add_argument("--commit", required=True)
    f.add_argument("--repo-dir", required=True, type=Path)
    sub.add_parser("check")
    a = p.parse_args()
    return fetch(a.name, a.commit, a.repo_dir) if a.cmd == "fetch" else check()


if __name__ == "__main__":
    sys.exit(main())
