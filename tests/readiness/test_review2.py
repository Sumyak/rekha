"""R100, the second independent review: work inside one check that had no bound, commands CI runs that were missed,
a `.git` that points nowhere, and path names Windows and macOS read as `.git`.

Each test here failed on 1e11a90 and passes now. The repos are made up.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import rekha.readiness as readiness
from rekha import ROOT
from rekha.pack import load_pack
from rekha.readiness import checks, files
from rekha.readiness.files import Folder, safe_path, tracked_files
from tests.readiness.test_review import WF, entry, ids, plant_index, repo_with, report_of, status, within

# --- MUST-FIX: no check does unbounded work --------------------------------------------------------------------------


def _bomb(root: Path, n: int) -> Path:
    """n files that each import all the others (and CLAUDE.md that imports them all): 25 of them, read five deep the
    way they were, is ten million reads."""
    root.mkdir()
    line = " ".join(f"@a{i}.md" for i in range(n)) + "\n" + "word " * 200 + "\n"
    (root / "CLAUDE.md").write_text(line, encoding="utf-8")
    for i in range(n):
        (root / f"a{i}.md").write_text(line, encoding="utf-8")
    return root


def test_an_import_bomb_reads_each_file_once(tmp_path, monkeypatch):
    folder = Folder(_bomb(tmp_path / "bomb", 25))
    reads: list[str] = []
    real = Folder.text

    def counted(self: Folder, rel: str) -> str | None:
        reads.append(rel)
        return real(self, rel)

    monkeypatch.setattr(Folder, "text", counted)
    with within(10):
        found = checks.instructions_text(folder, "CLAUDE.md")
    assert len(reads) <= 26 and len(found[0]) < 26 * 2000
    assert found[1] == {f"a{i}.md" for i in range(25)}


def test_an_import_bomb_is_scored_quickly(tmp_path):
    repo = _bomb(tmp_path / "bomb", 25)
    with within(20):
        report = report_of(repo)
    assert "guards.instructions" not in ids(report)


def test_imports_past_the_cap_are_couldnt_be_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "MAX_IMPORTED", 3)
    late = " ".join(f"@e{i}.md" for i in range(5)) + " @AGENTS.md\n"
    contents = {"CLAUDE.md": late, "AGENTS.md": "Run `make test`.\n"} | {f"e{i}.md": "x\n" for i in range(5)}
    assert status(tmp_path, "cap", contents, "guards.claude-reads") == "unknown"


def test_imported_text_past_the_cap_is_couldnt_be_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "MAX_IMPORT_TEXT", 1000)
    contents = {"CLAUDE.md": "@big.md\n", "big.md": "y " * 2000 + "@AGENTS.md\n", "AGENTS.md": "Run `make test`.\n"}
    assert status(tmp_path, "text", contents, "guards.claude-reads") == "unknown"


def test_a_deep_index_is_checked_quickly(tmp_path):
    """Paths 4 KiB long, two thousand folders deep: every folder above every file was a string of its own."""
    repo = tmp_path / "deep"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("Read `docs/x.md`.\n", encoding="utf-8")
    names = [b"AGENTS.md"] + [b"a/" * 2040 + b"%06d" % i for i in range(3000)]
    body, previous = b"", b""
    for name in names:
        same = len(os.path.commonprefix([previous, name]))
        body += entry(name[same:], version=4, strip=len(previous) - same)
        previous = name
    head = b"DIRC" + (4).to_bytes(4, "big") + len(names).to_bytes(4, "big")
    plant_index(repo, head + body + b"\0" * 20)
    folder = Folder(repo)
    assert len(folder.paths) == 3001
    with within(5):
        found = checks.paths(folder)
    assert [f.status for f in found] == ["fail"] and "docs/x.md" in found[0].what


@pytest.mark.parametrize("lines", [["a"] * 500_000, [f"a{i}" for i in range(200_000)]])
def test_a_huge_gitignore_is_read_quickly(tmp_path, lines):
    repo = tmp_path / "gi"
    repo.mkdir()
    (repo / ".gitignore").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text(" ".join(f"`d{i}/x.md`" for i in range(50)) + "\n", encoding="utf-8")
    folder = Folder(repo)
    with within(5):
        found = checks.paths(folder) + checks.env_ignored(folder)
    assert found and all(f.status in ("fail", "unknown") for f in found)


def test_a_megabyte_command_is_read_quickly():
    with within(3):
        for line in ["a " * 500_000, "a&&" * 330_000, "'" + "a" * 1_000_000]:
            assert checks.runs_tests(line) is False


def test_a_megabyte_run_line_is_couldnt_tell_quickly(tmp_path):
    wf = "on: pull_request\njobs:\n  b:\n    steps:\n      - run: pytest '" + "a" * 1_000_000 + "\n"
    folder = Folder(repo_with(tmp_path, "long", {WF: wf}))
    with within(3):
        found = checks.ci_tests(folder)
    assert [f.status for f in found] == ["unknown"]


def _stops_after(folder: Folder, monkeypatch, calls: int) -> list[int]:
    """Time runs out after `calls` questions; how many were asked comes back in the list."""
    asked = [0]

    def out_of_time() -> bool:
        asked[0] += 1
        return asked[0] > calls

    monkeypatch.setattr(folder, "out_of_time", out_of_time)
    return asked


def _workflow(run: str) -> str:
    return f"on: pull_request\njobs:\n  b:\n    steps:\n      - run: {run}\n"


MANY_WF = {f".github/workflows/w{i}.yml": _workflow("npm ci") for i in range(5)}
LOOPS = [
    (checks.ci_tests, MANY_WF | {".github/workflows/z.yml": _workflow("npm test")}),
    (checks.paths, {"AGENTS.md": " ".join(f"`d{i}/x.md`" for i in range(5)) + "\n"}),
    (checks.instructions, {"CLAUDE.md": " ".join(f"@e{i}.md" for i in range(5)) + "\n", "e4.md": "Run it.\n"}),
]


@pytest.mark.parametrize(("check", "contents"), LOOPS)
def test_a_check_stops_inside_its_loop_when_time_runs_out(tmp_path, monkeypatch, check, contents):
    folder = Folder(repo_with(tmp_path, "loop", contents))
    asked = _stops_after(folder, monkeypatch, 1)
    found = check(folder)
    assert asked[0] > 1, "the check never asked the time inside its loop"
    assert [f.status for f in found] == ["unknown"] and "time" in found[0].what


def test_a_pack_check_stops_inside_its_files_when_time_runs_out(tmp_path, monkeypatch):
    contents = {"manage.py": "", "frontend/package.json": "{}"}
    contents |= {f".github/workflows/w{i}.yml": "on: push\n" for i in range(5)}
    folder = Folder(repo_with(tmp_path, "pack", contents))
    pack = load_pack(ROOT, "django-react")
    asked = _stops_after(folder, monkeypatch, 1)
    found, results = readiness._pack_findings(folder, [pack])
    assert results[0].outcome == "unknown" and asked[0] > 1


def test_a_pack_pattern_reads_only_the_files_it_names(tmp_path, monkeypatch):
    """A `contains` over `.github/workflows/*` reads the workflows, not every file of the repo, and keeps no text."""
    contents = {f"src/f{i}.py": "x = 1\n" for i in range(50)} | {WF: "run: makemigrations --check\n"}
    folder = Folder(repo_with(tmp_path, "holds", contents))
    asked: list[str] = []
    real = Folder.data

    def data(self: Folder, rel: str, limit: int = files.MAX_READ) -> bytes | None:
        asked.append(rel)
        return real(self, rel, limit)

    monkeypatch.setattr(Folder, "data", data)
    assert readiness._holds(folder, ".github/workflows/*", "makemigrations --check") is True
    assert asked == [WF] and folder.cached() == 0


# --- SHOULD-FIX 3: the commands CI runs ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "python manage.py test",
        "./manage.py test",
        "python -m unittest",
        "pnpm --filter web test",
        "yarn workspace web test",
        "turbo run test",
        "nx test",
        "npx nx run-many -t test",
        "bundle exec rails test",
        "php artisan test",
        "hatch test",
        "vendor/bin/phpunit",
        ".venv/bin/pytest",
        "uv run --group dev pytest",
        "docker compose run web pytest",
        "docker compose run --rm web pytest",
        "bash scripts/test.sh",
        "./scripts/test.sh",
        "sh -c 'npm test'",
    ],
)
def test_a_command_that_runs_tests_is_seen(command):
    assert checks.runs_tests(command) is True


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ("./deploy.sh", "unknown"),  # it may run the tests: nobody can tell from here
        ("bundle exec rake", "unknown"),
        ("npm ci && npm run build", "fail"),
        ("npm run lint", "fail"),
        ("echo test", "fail"),
    ],
)
def test_a_step_nobody_can_read_is_couldnt_tell_not_fail(tmp_path, run, expected):
    wf = f"on: pull_request\njobs:\n  b:\n    steps:\n      - run: {run}\n"
    assert status(tmp_path, "ct", {WF: wf}, "verify.ci-tests") == expected


def test_a_block_with_an_indentation_number_is_read():
    assert checks.commands("steps:\n  - run: |2\n      pytest\n") == ["pytest"]


# --- minors: the `on:` key, a `.git` that points nowhere, Windows and macOS names ----------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\ufeffon: pull_request\n", {"pull_request"}),
        ("on: {\n  push: {},\n  pull_request: {}\n}\n", {"push", "pull_request"}),
        ("on: [push,\n  pull_request]\n", {"push", "pull_request"}),
        ("on: {push: {branches: [pull_request]}}\n", {"push"}),
        ("on: &t\n  pull_request:\n", {"pull_request"}),
        ("on: *t\n", None),
        ("on: {push: [\n", None),
    ],
)
def test_the_on_key_is_read_in_every_form_or_is_couldnt_tell(text, expected):
    assert checks.events(text) == expected


def test_an_on_key_nobody_can_read_is_couldnt_tell(tmp_path):
    assert status(tmp_path, "alias", {WF: "on: *t\njobs: {}\n"}, "guards.ci") == "unknown"


def test_a_git_file_that_points_nowhere_is_couldnt_be_checked(tmp_path):
    repo = tmp_path / "wt"
    repo.mkdir()
    (repo / ".git").write_text(f"gitdir: {tmp_path / 'gone'}\n", encoding="utf-8")
    (repo / "a.js").write_text("x\n", encoding="utf-8")
    tracked = tracked_files(repo)
    assert tracked.error is not None and "isn't there" in tracked.error


@pytest.mark.parametrize(
    "path",
    [
        ".git::$INDEX_ALLOCATION/config",
        ".git:foo/config",
        ".g\u200cit/config",
        "\u200c.git/config",
        ".git\u200d/config",
        ".GIT\ufeff/config",
        "GIT~1/config",
        "git~2/config",
        "sub/.git. . /x",
    ],
)
def test_a_name_windows_or_macos_reads_as_git_is_never_read(path):
    assert safe_path(path) is False


@pytest.mark.parametrize("path", [".gitignore", ".github/workflows/a.yml", "git~/x", "a/.gitkeep"])
def test_names_near_git_are_still_read(path):
    assert safe_path(path) is True


def test_the_deadline_is_not_a_claim_the_docs_make_without_bounds():
    """The design note says what stops at the time budget, and no longer that the score itself stops after 60 s."""
    note = (ROOT / "docs/plans/v0.1/readiness.md").read_text(encoding="utf-8")
    assert "stops after 60 s" not in note and "inside" in note.lower()
