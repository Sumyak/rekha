"""Layer 1: golden renders. A fresh render of each sample is compared, file by file and byte for byte,
with its `evals/profiles/<name>/expected/` tree; `make golden` rewrites those trees.

The trees themselves are generated once, in stage 5, after every plan's files exist (plan 07 T2). Until a
sample has its tree, `test_render_matches_golden` is an expected failure for that sample (and only for the
missing tree), and the comparison is proven here on small hand-made trees."""

from __future__ import annotations

import os
import re
import shutil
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


GOLDEN_LATER = "the golden trees are generated once, in stage 5, after every plan's files exist (plan 07 T2)"


@pytest.mark.parametrize("name", NAMES)
def test_render_matches_golden(name, tmp_path, update_golden):
    out = render_to(tmp_path / "render", profile(name))
    golden = expected(name)
    if update_golden:
        update_tree(out, golden)
    diff = compare_trees(out, golden)
    if not golden.is_dir():
        # Expected to fail only while this sample has no golden tree, and only after what can be checked is:
        # the render wrote a tree with its manifest, and the missing tree is the one difference. A failure
        # inside the render fails; once the tree exists the test is real, with no marker left to remove.
        assert ".rekha/manifest.json" in diff.extra and not diff.missing and not diff.changed, diff.message()
        pytest.xfail(GOLDEN_LATER)
    assert not diff, diff.message()


# --- the golden test itself, in a pytest of its own ------------------------------------------------------
# These run test_golden.py the way `make test` and `make golden` do, with every golden tree moved under
# tmp_path by a small plugin, so they never read or write evals/profiles.

OWN_PYTEST = "REKHA_GOLDEN_OWN_PYTEST"
runs_its_own_pytest = pytest.mark.skipif(
    os.environ.get(OWN_PYTEST) == "1", reason="already inside the golden test's own pytest"
)
GOLDEN_TEST = "tests/render/test_golden.py::test_render_matches_golden"
PLUGIN = """
from pathlib import Path

GOLDEN = Path({golden!r})


def pytest_collection_modifyitems(items):
    for item in items:
        item.module.expected = lambda name: GOLDEN / name / "expected"
        if {render_fails!r}:

            def render_to(out, profile_path):
                raise AssertionError("a check inside the render failed")

            item.module.render_to = render_to
"""


def own_pytest(tmp_path: Path, golden: Path, *args: str, render_fails: bool = False) -> str:
    """pytest on `args`, with each sample's golden tree at `golden/<name>/expected`; its output."""
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "golden_in_tmp.py").write_text(PLUGIN.format(golden=str(golden), render_fails=render_fails))
    path = os.pathsep.join(filter(None, [str(plugin), os.environ.get("PYTHONPATH")]))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", *args, "-p", "golden_in_tmp", "-q"],
        cwd=rekha.ROOT,
        env={**os.environ, OWN_PYTEST: "1", "PYTHONPATH": path},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout + done.stderr


@runs_its_own_pytest
def test_with_no_golden_tree_the_test_is_an_expected_failure_and_writes_nothing(tmp_path):
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST)
    assert "2 xfailed" in out and "failed" not in out.replace("xfailed", ""), out
    assert not (tmp_path / "golden").exists()  # without --update-golden nothing is written


@runs_its_own_pytest
def test_a_golden_tree_that_differs_fails_never_an_expected_failure(tmp_path):
    """Once a sample has its golden tree, a difference is a failure: nothing to remember to unmark."""
    for name in NAMES:
        tree(tmp_path / "golden" / name / "expected", {"AGENTS.md": "an older render\n"})
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST)
    assert "2 failed" in out and "xfailed" not in out, out


@runs_its_own_pytest
def test_a_failure_inside_the_render_is_never_taken_for_the_missing_tree(tmp_path):
    """The profile loader and the render have `assert`s of their own; their AssertionError is a failure."""
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST, render_fails=True)
    assert "2 failed" in out and "xfailed" not in out, out


@runs_its_own_pytest
def test_make_golden_writes_both_trees_and_passes(tmp_path):
    """`make golden` (the whole file, --update-golden) exits 0 once the trees are written and match."""
    golden = tmp_path / "golden"
    out = own_pytest(tmp_path, golden, "tests/render/test_golden.py", "--update-golden")
    assert re.search(r"^\d+ passed", out.splitlines()[-1]) and "failed" not in out, out
    assert "xfailed" not in out, out  # the trees exist now, so the golden test really compared
    for name in NAMES:
        assert (golden / name / "expected" / ".rekha" / "manifest.json").is_file(), name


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


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="POSIX permissions, as a normal user")
def test_a_folder_that_cannot_be_read_is_an_error_never_an_empty_folder(tmp_path):
    render = tree(tmp_path / "render", {"a": "a", "locked/f": "the render"})
    golden = tree(tmp_path / "expected", {"a": "a", "locked/f": "the golden tree"})
    for root in (render, golden):
        os.chmod(root / "locked", 0)
    try:
        with pytest.raises(PermissionError):
            compare_trees(render, golden)
    finally:
        for root in (render, golden):
            os.chmod(root / "locked", 0o755)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks")
def test_a_symlink_is_compared_by_its_target_and_never_followed(tmp_path):
    render = tree(tmp_path / "render", {"docs/a.md": "a", "elsewhere/x": "inside the link"})
    golden = tree(tmp_path / "expected", {"docs/a.md": "a", "elsewhere/x": "inside the link"})
    (render / "docs" / "link").symlink_to("a.md")
    (golden / "docs" / "link").symlink_to("a.md")
    (render / "folder").symlink_to("elsewhere")
    (golden / "folder").symlink_to("elsewhere")
    assert not compare_trees(render, golden)  # `folder/x` is never listed: the link isn't followed
    (render / "only-here").symlink_to("elsewhere")
    assert compare_trees(render, golden).extra == ["only-here"]  # a link to a folder is still an entry
    (render / "only-here").unlink()
    (render / "docs" / "link").unlink()
    (render / "docs" / "link").symlink_to("b.md")
    assert compare_trees(render, golden).changed == ["docs/link"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks")
def test_a_symlink_never_equals_a_file_that_spells_its_target(tmp_path):
    render = tree(tmp_path / "render", {"t": "t"})
    (render / "l").symlink_to("t")
    golden = tree(tmp_path / "expected", {"t": "t", "l": "symlink -> t"})
    assert compare_trees(render, golden).changed == ["l"]


def test_a_file_where_the_golden_tree_has_a_folder_is_a_difference(tmp_path):
    diff = compare_trees(tree(tmp_path / "render", {"p": "x"}), tree(tmp_path / "expected", {"p/q": "x"}))
    assert (diff.missing, diff.extra) == (["p/q"], ["p"])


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


def test_update_refuses_a_golden_tree_inside_the_render(tmp_path):
    render = tree(tmp_path / "render", {"a": "a"})
    golden = tree(render / "expected", {"keep": "k"})
    with pytest.raises(ValueError, match="inside"):
        update_tree(render, golden)
    assert (golden / "keep").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks")
def test_update_never_follows_a_symlinked_golden_tree(tmp_path):
    render = tree(tmp_path / "render", {"a": "a"})
    elsewhere = tree(tmp_path / "elsewhere" / "expected", {"precious": "p"})
    link = tmp_path / "golden" / "expected"
    link.parent.mkdir()
    link.symlink_to(elsewhere)
    with pytest.raises(ValueError, match="symlink"):
        update_tree(render, link)
    assert (elsewhere / "precious").read_text() == "p"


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


def test_rekhas_own_format_and_lint_never_touch_a_golden_tree(tmp_path):
    """A golden tree holds a rendered repo's files byte for byte: `make fix` (ruff format, ruff check --fix)
    must not rewrite them, and `make lint` must not judge them by Rekha's own settings, even when the
    rendered repo brings a ruff config of its own."""
    shutil.copy(rekha.ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    tree(
        tmp_path,
        {
            "tools/ours.py": "x = 1\n",
            "evals/profiles/s/expected/backend/app.py": "x = {  'a':1 }\nimport os\n",
            "evals/profiles/s/expected/pyproject.toml": "[tool.ruff]\nline-length = 88\n",
        },
    )
    ruff = shutil.which("ruff", path=str(Path(sys.executable).parent))
    assert ruff, "ruff isn't installed next to this Python"
    listed = subprocess.run(
        [ruff, "check", "--show-files", "."], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert "ours.py" in listed.stdout and "/evals/profiles/" not in listed.stdout, listed.stdout
    formatted = subprocess.run(
        [ruff, "format", "--check", "."], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert formatted.returncode == 0, formatted.stdout + formatted.stderr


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
