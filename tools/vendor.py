#!/usr/bin/env python3
"""Maintainers only: vendor outside skills at a pinned commit.

  git clone --no-checkout https://<source> <dir>
  python tools/vendor.py fetch <name> --commit <sha> --repo-dir <dir>
  python tools/vendor.py check

`fetch` reads the skill from the git objects of <sha> itself, not from the
clone's working tree, so the files are exactly that commit's. A source names
either one folder, taken whole, or an include list: only the paths listed are
vendored, and every one of them must be Markdown or plain text (guidance only,
R026): no executable, no script, hook, data or binary file. It refuses a commit
the clone doesn't have, links, submodules, odd paths, a missing include path,
and a license file that isn't the declared license. It only runs git's plain
object reads (rev-parse, ls-tree, cat-file); nothing from the clone is ever
run. Then it rewrites the lock entry. `check` recomputes each hash and fails on
any change: an edited, added, removed or renamed file, a link, a missing or
wrong license, a vendored folder with no lock entry, or anything but Markdown
and plain text in a guidance-only tree.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "adapters/claude/vendor"
LOCK = VENDOR / "vendor.lock.toml"
ALLOWED = {"Apache-2.0", "MIT"}
# Text every license file of that kind carries.
LICENSE_MARKERS = {
    "Apache-2.0": ("Apache License", "Version 2.0"),
    "MIT": ("Permission is hereby granted, free of charge",),
}
# Plain files only: no links (120000) or submodules (160000).
MODES = {"100644": 0o644, "100755": 0o755}
# Guidance-only trees hold Markdown and plain text, nothing else.
GUIDANCE_SUFFIXES = {".md", ".txt"}
GUIDANCE_NAMES = {"LICENSE", "NOTICE", "COPYING"}
# Where each skill lives inside its source repo: one folder taken whole, or an include
# list ({vendored path: upstream path}; a trailing "/" takes that folder) of guidance only.
SOURCES = {
    "webapp-testing": {
        "source": "github.com/anthropics/skills",
        "folder": "skills/webapp-testing",
        "license": "Apache-2.0",
        "license_file": "LICENSE.txt",
    },
    # R026: the written guidance only. Its launcher, engine download, hooks and scripts
    # are left upstream. Taken from upstream's own build for a project's .claude folder.
    "impeccable": {
        "source": "github.com/pbakaus/impeccable",
        "license": "Apache-2.0",
        "license_file": "LICENSE",
        "include": {
            "SKILL.md": ".claude/skills/impeccable/SKILL.md",
            "reference/": ".claude/skills/impeccable/reference/",
            "agents/": ".claude/agents/",
            "LICENSE": "LICENSE",
            "NOTICE.md": "NOTICE.md",
        },
    },
}


def tree_hash(folder: Path) -> str:
    """Hash of the sorted file list and each file's contents. Refuses links."""
    h = hashlib.sha256()
    for f in sorted(folder.rglob("*")):
        if f.is_symlink():
            raise ValueError(f"{f.relative_to(folder)} is a link")
        if f.is_dir():
            continue
        if not f.is_file():
            raise ValueError(f"{f.relative_to(folder)} is not a plain file")
        h.update(f.relative_to(folder).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).hexdigest().encode() + b"\n")
    return h.hexdigest()


def guidance_problem(rel: str, executable: bool, data: bytes) -> str | None:
    """Why a file can't sit in a guidance-only tree, or None: Markdown and plain text only."""
    p = PurePosixPath(rel)
    if executable:
        return "is executable"
    if p.suffix.lower() not in GUIDANCE_SUFFIXES and not (p.suffix == "" and p.name in GUIDANCE_NAMES):
        return "is not Markdown or plain text"
    if b"\0" in data:
        return "is binary"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "is not UTF-8 text"
    if text.lstrip("\ufeff").startswith("#!"):
        return "starts with #!, so it is a script"
    return None


def guidance_problems(folder: Path) -> list[str]:
    out = []
    for f in sorted(folder.rglob("*")):
        if f.is_file():
            rel = f.relative_to(folder).as_posix()
            if why := guidance_problem(rel, bool(f.stat().st_mode & 0o111), f.read_bytes()):
                out.append(f"{rel} {why}")
    return out


def license_matches(text: str, license: str) -> bool:
    return license in LICENSE_MARKERS and all(m in text for m in LICENSE_MARKERS[license])


def read_lock() -> list[dict]:
    return tomllib.loads(LOCK.read_text())["skill"] if LOCK.exists() else []


def write_lock(entries: list[dict]) -> None:
    out = ["# Written by tools/vendor.py. Do not edit by hand.\n"]
    for e in sorted(entries, key=lambda e: e["name"]):
        out.append("\n[[skill]]\n")
        for k in ("name", "source", "commit", "license", "license_file", "sha256"):
            out.append(f'{k} = "{e[k]}"\n')
    LOCK.write_text("".join(out))


def git(repo: Path, *args: str) -> bytes:
    """Plain object reads only: no pager, hooks, filters or fsmonitor."""
    return subprocess.run(
        ["git", "--no-pager", "--literal-pathspecs", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        check=True, capture_output=True,
    ).stdout


def list_commit_files(repo: Path, commit: str, folder: str) -> list[tuple[str, str, str]]:
    """(path inside the folder, mode, blob id) for every entry under folder at commit."""
    out = []
    for rec in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", folder + "/").split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        rel = path.decode()[len(folder) + 1:]
        parts = PurePosixPath(rel).parts
        if mode not in MODES or kind != "blob":
            raise ValueError(f"{rel}: {kind} with mode {mode}; only plain files are vendored")
        if not parts or rel.startswith("/") or any(p in ("", ".", "..", ".git") for p in parts):
            raise ValueError(f"{rel!r}: path not allowed")
        out.append((rel, mode, oid))
    return out


def list_included_files(repo: Path, commit: str, include: dict[str, str]) -> list[tuple[str, str, str]]:
    """(vendored path, mode, blob id) for each path the include list names, and only those."""
    out = []
    for dest, upstream in include.items():
        if dest.endswith("/") != upstream.endswith("/"):
            raise ValueError(f"{dest!r} and {upstream!r}: a folder ends with / on both sides")
        if upstream.endswith("/"):
            found = list_commit_files(repo, commit, upstream.rstrip("/"))
            if not found:
                raise ValueError(f"{upstream} is empty or missing at {commit[:12]}")
            out += [(dest + rel, mode, oid) for rel, mode, oid in found]
            continue
        rec = git(repo, "ls-tree", "-z", "--full-tree", commit, "--", upstream).split(b"\0")[0]
        if not rec:
            raise ValueError(f"{upstream} is missing at {commit[:12]}")
        meta, path = rec.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        if path.decode() != upstream or mode not in MODES or kind != "blob":
            raise ValueError(f"{upstream}: {kind} with mode {mode}; name a folder with a trailing /")
        out.append((dest, mode, oid))
    seen = set()
    for rel, _, _ in out:
        parts = PurePosixPath(rel).parts
        if not parts or rel.startswith("/") or any(p in ("", ".", "..", ".git") for p in parts):
            raise ValueError(f"{rel!r}: path not allowed")
        if rel in seen:
            raise ValueError(f"{rel} is included twice")
        seen.add(rel)
    return out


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
    try:
        resolved = git(repo_dir, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").decode().strip()
    except subprocess.CalledProcessError:
        resolved = ""
    if resolved != commit:
        print(f"commit {commit} is not in {repo_dir}; fetch it there first")
        return 1
    where = src.get("folder", "the include list")
    try:
        if "include" in src:
            entries = list_included_files(repo_dir, commit, src["include"])
        else:
            entries = list_commit_files(repo_dir, commit, src["folder"])
    except ValueError as e:
        print(f"refused: {e}")
        return 1
    if not entries:
        print(f"{where} is empty or missing at {commit[:12]}")
        return 1
    blobs = {rel: git(repo_dir, "cat-file", "blob", oid) for rel, _, oid in entries}
    if "include" in src:
        bad = [f"{rel} {why}" for rel, mode, _ in entries
               if (why := guidance_problem(rel, mode != "100644", blobs[rel]))]
        if bad:
            print(f"refused: {name} is guidance only (Markdown and plain text):")
            print("\n".join(f"  {b}" for b in bad))
            return 1
    lic = blobs.get(src["license_file"])
    if lic is None:
        print(f"{src['license_file']} missing in {where} at {commit[:12]}")
        return 1
    if not license_matches(lic.decode(errors="replace"), src["license"]):
        print(f"{src['license_file']} is not a {src['license']} license")
        return 1
    VENDOR.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=VENDOR, prefix=f".{name}-"))
    dest = VENDOR / name
    try:
        for rel, mode, _ in entries:
            f = tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(blobs[rel])
            os.chmod(f, MODES[mode])
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    lock = [e for e in read_lock() if e["name"] != name]
    lock.append({"name": name, "source": src["source"], "commit": commit,
                 "license": src["license"], "license_file": src["license_file"],
                 "sha256": tree_hash(dest)})
    write_lock(lock)
    print(f"vendored {name} at {commit[:12]}")
    return 0


def entry_problem(e: dict) -> str | None:
    d = VENDOR / e["name"]
    lic = d / e["license_file"]
    if not re.fullmatch(r"[0-9a-f]{40}", e["commit"]) or e["license"] not in ALLOWED:
        return "lock entry needs a full commit and an allowed license"
    if not d.is_dir() or d.is_symlink():
        return "folder missing"
    if not lic.is_file() or lic.is_symlink():
        return "license file missing"
    if not license_matches(lic.read_text(errors="replace"), e["license"]):
        return f"{e['license_file']} is not a {e['license']} license"
    try:
        if tree_hash(d) != e["sha256"]:
            return "files differ from the lock (changed after vendoring)"
    except ValueError as err:
        return str(err)
    if "include" in SOURCES.get(e["name"], {}) and (bad := guidance_problems(d)):
        return "guidance only, but holds " + "; ".join(bad)
    return None


def check() -> int:
    lock = read_lock()
    problems = [f"{e['name']}: {p}" for e in lock if (p := entry_problem(e))]
    locked = {e["name"] for e in lock}
    problems += [f"{d.name}: vendored folder with no lock entry"
                 for d in sorted(VENDOR.iterdir()) if d.is_dir() and d.name not in locked]
    for p in problems:
        print(p)
    return 1 if problems else 0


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
