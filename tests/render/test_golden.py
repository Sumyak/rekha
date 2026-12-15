"""Layer 1: golden renders. A fresh render of each sample is compared, file by file and byte for byte,
with its `evals/profiles/<name>/expected/` tree; `make golden` rewrites those trees.

The trees themselves are generated once, in stage 5, after every plan's files exist (plan 07 T2). Until
then `test_render_matches_golden` is an expected failure, and the comparison is proven here on small
hand-made trees."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

import rekha
from tests.render.golden import TreeDiff, compare_trees, render_to, update_tree
from tests.render.profiles import NAMES, expected, profile


def tree(root: Path, files: Mapping[str, str | bytes]) -> Path:
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())
    return root


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the golden trees are generated once, in stage 5, after every plan's files exist (plan 07 T2)",
)
@pytest.mark.parametrize("name", NAMES)
def test_render_matches_golden(name, tmp_path, update_golden):
    out = render_to(tmp_path / "render", profile(name))
    if update_golden:
        update_tree(out, expected(name))
    diff = compare_trees(out, expected(name))
    assert not diff, diff.message()


# --- the comparison, on hand-made trees ----------------------------------------------------------------


def test_identical_trees_have_no_diff(tmp_path):
    files = {"a.txt": "one\n", "dir/b.py": "x = 1\n", ".rekha/manifest.json": "{}\n"}
    diff = compare_trees(tree(tmp_path / "render", files), tree(tmp_path / "expected", files))
    assert not diff and (diff.missing, diff.extra, diff.changed) == ([], [], [])


def test_missing_extra_and_changed_are_told_apart(tmp_path):
    render = tree(
        tmp_path / "render", {"same": "s", "z/new.md": "n", "b/changed": "after", ".rekha/manifest.json": "2"}
    )
    golden = tree(
        tmp_path / "expected", {"same": "s", "a/gone.md": "g", "b/changed": "before", ".rekha/manifest.json": "1"}
    )
    diff = compare_trees(render, golden)
    assert diff.missing == ["a/gone.md"]  # the golden tree has it, the render doesn't
    assert diff.extra == ["z/new.md"]  # the render has it, the golden tree doesn't
    assert diff.changed == [".rekha/manifest.json", "b/changed"]  # dot-folders count: kinds and modes are golden


def test_paths_are_sorted_and_posix(tmp_path):
    names = ["b/2", "a/10", "a/9", "c", "a/b/c"]
    diff = compare_trees(tree(tmp_path / "render", dict.fromkeys(names, "x")), tmp_path / "expected")
    assert diff.extra == sorted(names) and all("\\" not in p for p in diff.extra)


def test_line_endings_are_compared_byte_for_byte(tmp_path):
    """A render is the same bytes on every machine: a CRLF file is a difference, never normalised away."""
    diff = compare_trees(tree(tmp_path / "render", {"f": "a\r\nb\r\n"}), tree(tmp_path / "expected", {"f": "a\nb\n"}))
    assert diff.changed == ["f"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_modes_on_disk_are_not_compared(tmp_path):
    """Modes come from the manifest (`expected/.rekha/manifest.json` is compared), not the disk: a render
    under umask 077 is the same render."""
    render = tree(tmp_path / "render", {"run.sh": "echo\n", "a.txt": "a\n"})
    golden = tree(tmp_path / "expected", {"run.sh": "echo\n", "a.txt": "a\n"})
    os.chmod(render / "run.sh", 0o700)
    os.chmod(render / "a.txt", 0o600)
    os.chmod(golden / "run.sh", 0o755)
    assert not compare_trees(render, golden)


def test_operating_system_leftovers_are_not_part_of_a_tree(tmp_path):
    render = tree(tmp_path / "render", {"a": "a", "tools/__pycache__/x.pyc": b"\0", ".DS_Store": b"\0"})
    golden = tree(tmp_path / "expected", {"a": "a", "docs/.DS_Store": b"\1"})
    assert not compare_trees(render, golden)


def test_a_missing_golden_tree_is_all_extra_and_says_how_to_make_it(tmp_path):
    diff = compare_trees(tree(tmp_path / "render", {"a": "a", "b": "b"}), tmp_path / "expected")
    assert diff.extra == ["a", "b"]
    assert "doesn't exist yet" in diff.message() and "make golden" in diff.message()


# --- the failure message --------------------------------------------------------------------------------


def test_golden_failure_message():
    m = TreeDiff(missing=["a"], extra=[], changed=[f"f{i}" for i in range(300)]).message()
    assert "301 files differ" in m and m.count("\n  ") <= 11 and "make golden" in m


def test_the_message_names_the_first_ten_paths_and_how_many_more():
    m = TreeDiff(missing=["a"], extra=["z"], changed=[f"f{i:03}" for i in range(20)]).message()
    listed = [line.split()[-1] for line in m.splitlines() if re.match(r"  (missing|extra|changed) ", line)]
    assert listed == ["a"] + [f"f{i:03}" for i in range(9)]
    assert "and 12 more" in m and "1 missing, 1 extra, 20 changed" in m


def test_the_message_shows_one_unified_diff(tmp_path):
    render = tree(tmp_path / "render", {"a.md": "one\ntwo\n", "b.md": "x\n", "c.md": "same\n"})
    golden = tree(tmp_path / "expected", {"a.md": "one\nTWO\n", "b.md": "y\n", "c.md": "same\n"})
    m = compare_trees(render, golden).message()
    assert m.count("--- ") == 1 and m.count("+++ ") == 1
    assert "--- expected/a.md" in m and "+++ render/a.md" in m
    assert "-TWO" in m and "+two" in m


def test_a_long_diff_is_cut(tmp_path):
    render = tree(tmp_path / "render", {"big": "".join(f"r{i}\n" for i in range(500))})
    golden = tree(tmp_path / "expected", {"big": "".join(f"e{i}\n" for i in range(500))})
    m = compare_trees(render, golden).message()
    assert len(m.splitlines()) < 100 and "diff cut" in m


def test_a_binary_file_is_named_not_diffed(tmp_path):
    render = tree(tmp_path / "render", {"logo.png": b"\x89PNG\x00\x01"})
    golden = tree(tmp_path / "expected", {"logo.png": b"\x89PNG\x00\x02"})
    m = compare_trees(render, golden).message()
    assert "logo.png" in m and "binary" in m and "--- " not in m


# --- updating the golden trees ---------------------------------------------------------------------------


def test_update_makes_the_golden_tree_the_render(tmp_path):
    render = tree(tmp_path / "render", {"keep": "new", "added/x": "x", ".rekha/manifest.json": "{}"})
    golden = tree(tmp_path / "golden" / "expected", {"keep": "old", "stale": "s"})
    update_tree(render, golden)
    assert not compare_trees(render, golden)
    assert not (golden / "stale").exists()


@pytest.mark.parametrize("target", ["somewhere-else", "expected/inner"])
def test_update_rewrites_only_an_expected_folder(tmp_path, target):
    render = tree(tmp_path / "render", {"a": "a"})
    other = tree(tmp_path / target, {"precious": "p"})
    with pytest.raises(ValueError, match="expected"):
        update_tree(render, other)
    assert (other / "precious").read_text() == "p"


def test_update_refuses_a_render_inside_the_golden_tree(tmp_path):
    golden = tree(tmp_path / "expected", {"a": "a"})
    with pytest.raises(ValueError, match="inside"):
        update_tree(golden / "sub", golden)
    assert (golden / "a").exists()


def test_update_golden_is_off_unless_asked(update_golden):
    assert update_golden is False


def test_make_golden_is_the_update_command():
    makefile = (rekha.ROOT / "Makefile").read_text()
    assert re.search(r"^golden:\n\tuv run pytest tests/render/test_golden.py --update-golden$", makefile, re.M)
    assert re.search(r"^\.PHONY:.*\bgolden\b", makefile, re.M)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/render/test_golden.py", "--update-golden", "--collect-only", "-q"],
        cwd=rekha.ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_golden_trees_are_never_converted_by_git():
    """`expected/` is compared byte for byte, so a checkout must not change its line endings."""
    done = subprocess.run(
        ["git", "check-attr", "text", "--", "evals/profiles/regulated-high/expected/AGENTS.md"],
        cwd=rekha.ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip().endswith(": text: unset"), done.stdout
