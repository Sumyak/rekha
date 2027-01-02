"""Layer 1: golden renders. A fresh render of each sample is compared, file by file and byte for byte,
with its `evals/profiles/<name>/expected/` tree; `make golden` rewrites those trees.

The comparison itself is proven here on small hand-made trees."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

import rekha
from rekha.unpack import ARCHIVE
from tests.render.golden import TreeDiff, compare_trees, render_to, update_tree
from tests.render.profiles import NAMES, expected, profile


def tree(root: Path, files: Mapping[str, str | bytes]) -> Path:
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())
    return root


@pytest.mark.parametrize("name", NAMES)
def test_render_matches_golden(name, tmp_path, update_golden):
    out = render_to(tmp_path / "render", profile(name))
    golden = expected(name)
    if update_golden:
        update_tree(out, golden)
    diff = compare_trees(out, golden)
    assert not diff, diff.message()


OWN_PYTEST = "REKHA_GOLDEN_OWN_PYTEST"
runs_its_own_pytest = pytest.mark.skipif(
    os.environ.get(OWN_PYTEST) == "1", reason="already inside the golden test's own pytest"
)


# --- the golden trees, read as files -----------------------------------------------------------------------


def golden_files(name: str) -> dict[str, Path]:
    root = expected(name)
    assert root.is_dir(), f"{name} has no golden tree: run `make golden`"
    return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file() or p.is_symlink()}


@pytest.mark.parametrize("name", NAMES)
def test_every_golden_file_is_in_the_golden_manifest(name):
    """And the other way round, so a file can't drop out of one without the other."""
    files = golden_files(name)
    manifest = json.loads(files[".rekha/manifest.json"].read_text(encoding="utf-8"))["files"]
    assert set(files) | {ARCHIVE} == set(manifest) | {".rekha/manifest.json", ".rekha/profile.json"}


@pytest.mark.parametrize("name", NAMES)
def test_golden_trees_have_no_lockfile_no_license_and_no_devcontainer(name):
    """The install writes the lockfiles (SQ3), the license is the owner's to choose (SQ15), and the box is
    v0.1 (SQ9). NOTICE.md, which credits the outside work in the repo, is always there (SQ15)."""
    files = golden_files(name)
    assert not {"LICENSE", "uv.lock", "pnpm-lock.yaml", "package-lock.json"} & set(files)
    assert not [f for f in files if f.startswith(".devcontainer/")]
    assert "NOTICE.md" in files


@pytest.mark.parametrize("name", NAMES)
def test_golden_trees_hold_the_facts_page_and_rekhas_own_claude_md(name):
    files = golden_files(name)
    manifest = json.loads(files[".rekha/manifest.json"].read_text(encoding="utf-8"))["files"]
    assert "docs/facts.md" in files and manifest["CLAUDE.md"]["kind"] == "owned"


@runs_its_own_pytest
@pytest.mark.parametrize("name", NAMES)
def test_git_keeps_every_golden_file(name):
    """A rendered repo has a .gitignore of its own, and inside `expected/` git obeys it. A file it hides
    would be missing for the next person, whose golden test would fail with nothing changed."""
    files = golden_files(name)
    done = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(expected(name))],
        cwd=rekha.ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    prefix = expected(name).relative_to(rekha.ROOT).as_posix() + "/"
    assert set(files) - {f.removeprefix(prefix) for f in done.stdout.split("\0")} == set()


# The four home folders are made up, in the guard's and the health job's own tests, which every repo carries.
A_MACHINE = re.compile(
    rb"/Users/|/home/(?!(?:orders|owner|somebody|x)\b)[a-z]|/private/(?:tmp|var)/|/var/folders/|[A-Z]:\\Users"
)


@pytest.mark.parametrize("name", NAMES)
def test_golden_trees_name_no_machine(name):
    """They are public, and a path from the computer that rendered them would differ on the next one."""
    for rel, path in sorted(golden_files(name).items()):
        if path.is_dir():
            continue  # a link to a folder that is in the list itself
        for n, line in enumerate(path.read_bytes().splitlines(), 1):
            assert not A_MACHINE.search(line), f"{rel}:{n} holds a path on someone's computer: {line[:120]!r}"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
@pytest.mark.parametrize("name", NAMES)
def test_a_render_does_not_depend_on_the_machine(name, tmp_path, monkeypatch):
    """Another umask, time zone, language and starting folder: the same files, with the same bytes."""
    plain = render_to(tmp_path / "plain", profile(name))
    for variable, value in {"TZ": "Pacific/Kiritimati", "LC_ALL": "C", "LANG": "C", "HOME": str(tmp_path)}.items():
        monkeypatch.setenv(variable, value)
    monkeypatch.chdir(tmp_path)
    before = os.umask(0o077)
    try:
        other = render_to(tmp_path / "elsewhere" / "other", profile(name))
    finally:
        os.umask(before)
    diff = compare_trees(other, plain)
    assert not diff, diff.message()


BANNED_WORDS = "REKHA_BANNED_WORDS"


def holding(words: list[str], files: Mapping[str, Path]) -> list[str]:
    """`<path>: word <n>` for each file whose text or path has one of `words`, in any case. The word itself
    is never printed: the list is private, and a test's output may be public."""
    found = []
    for rel, path in sorted(files.items()):
        text = f"{rel}\n{path.read_bytes().decode('utf-8', 'replace')}"
        found += [
            f"{rel}: word {n}"
            for n, word in enumerate(words, 1)
            if re.search(rf"(?<![^\W_]){re.escape(word)}(?![^\W_])", text, re.IGNORECASE)
        ]
    return found


def test_a_banned_word_is_found_in_a_path_or_a_text_and_never_printed(tmp_path):
    root = tree(tmp_path, {"a.md": "by ACME\n", "acme_notes.md": "x\n", "b.md": "acmeology\n", "c.png": b"\xff\0"})
    found = holding(["other", "Acme"], {p.name: p for p in root.iterdir()})
    assert found == ["a.md: word 2", "acme_notes.md: word 2"]


@pytest.mark.skipif(
    not os.environ.get(BANNED_WORDS),
    reason=f"{BANNED_WORDS} isn't set: the maintainers' private list of names, separated by commas",
)
def test_no_banned_words():
    """Golden trees, fixtures and templates name no real product or person from the maintainers' list."""
    words = [w.strip() for w in os.environ[BANNED_WORDS].split(",") if w.strip()]
    folders = ("evals", "tests", "core", "packs", "adapters", "skills")
    files = {
        p.relative_to(rekha.ROOT).as_posix(): p
        for folder in folders
        for p in (rekha.ROOT / folder).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    assert words and holding(words, files) == []


# --- the golden test itself, in a pytest of its own ------------------------------------------------------
# These run test_golden.py the way `make test` and `make golden` do, with every golden tree moved under
# tmp_path by a small plugin, so they never read or write evals/profiles.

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
def test_with_no_golden_tree_the_test_fails_says_how_to_make_it_and_writes_nothing(tmp_path):
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST)
    assert f"{len(NAMES)} failed" in out and "doesn't exist yet" in out and "make golden" in out, out
    assert not (tmp_path / "golden").exists()  # without --update-golden nothing is written


@runs_its_own_pytest
def test_a_golden_tree_that_differs_fails_never_an_expected_failure(tmp_path):
    """Once a sample has its golden tree, a difference is a failure: nothing to remember to unmark."""
    for name in NAMES:
        tree(tmp_path / "golden" / name / "expected", {"AGENTS.md": "an older render\n"})
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST)
    assert f"{len(NAMES)} failed" in out and "xfailed" not in out, out


@runs_its_own_pytest
def test_a_failure_inside_the_render_is_never_taken_for_the_missing_tree(tmp_path):
    """The profile loader and the render have `assert`s of their own; their AssertionError is a failure."""
    out = own_pytest(tmp_path, tmp_path / "golden", GOLDEN_TEST, render_fails=True)
    assert f"{len(NAMES)} failed" in out and "xfailed" not in out, out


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
