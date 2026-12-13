"""Vendored outside skills: pinned, licensed, credited, unchanged (plan 05 T1)."""
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "adapters/claude/vendor"
LOCK = tomllib.loads((VENDOR / "vendor.lock.toml").read_text())["skill"]
NOTICE = (ROOT / "packs/django-react/templates/NOTICE.md.j2").read_text()
FILES = tomllib.loads((ROOT / "adapters/claude/files.toml").read_text())


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / args[0]), *args[1:]], capture_output=True, text=True)


def test_vendored_tree_matches_lock():
    r = run("tools/vendor.py", "check")
    assert r.returncode == 0, r.stdout + r.stderr


def test_check_fails_when_a_vendored_file_changes():
    f = VENDOR / "webapp-testing" / "SKILL.md"
    original = f.read_bytes()
    try:
        f.write_bytes(original + b"\nextra line\n")
        assert run("tools/vendor.py", "check").returncode != 0
    finally:
        f.write_bytes(original)


def test_lock_entries_are_pinned_commits_with_allowed_licenses():
    assert LOCK
    for s in LOCK:
        assert re.fullmatch(r"[0-9a-f]{40}", s["commit"])
        assert s["license"] in {"Apache-2.0", "MIT"}
        assert re.fullmatch(r"[0-9a-f]{64}", s["sha256"])


def test_license_and_notice():
    for s in LOCK:
        assert (VENDOR / s["name"] / s["license_file"]).exists()
        assert s["source"] in NOTICE and s["commit"][:12] in NOTICE


def test_webapp_testing_is_vendored_from_the_named_source():
    s = {x["name"]: x for x in LOCK}["webapp-testing"]
    assert s["source"] == "github.com/anthropics/skills"
    assert s["license"] == "Apache-2.0" and s["license_file"] == "LICENSE.txt"


def test_files_toml_lists_each_vendored_tree_as_vendored():
    trees = {t["dest"]: t for t in FILES["tree"]}
    for s in LOCK:
        t = trees[f".claude/skills/{s['name']}"]
        assert t["kind"] == "vendored" and t["when"] == "flags.has_ui"
        assert t["src"] == f"vendor/{s['name']}"


def test_review_file_names_each_commit():
    text = (VENDOR / "REVIEW.md").read_text()
    for s in LOCK:
        assert s["commit"] in text
    assert re.search(r"\d{4}-\d{2}-\d{2}", text)
    assert "Read by" in text and "Found" in text


def test_review_file_records_the_withheld_skill():
    text = (VENDOR / "REVIEW.md").read_text()
    assert "impeccable" in text.lower() and "NOT vendored" in text
