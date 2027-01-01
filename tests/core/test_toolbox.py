"""`.rekha/tools.pyz`: Rekha's own tools as one file in the repo, unpacked where the commands run them from."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from rekha import toolbox, unpack
from tests.render.golden import render_to
from tests.render.profiles import NAMES, profile

SAY = b"import sys\nprint('said', *sys.argv[1:])\nraise SystemExit(3)\n"
FILES = {"tools/say.py": (SAY, "755"), "tools/checks/lib.py": (b"A = 1\n", "644")}


def put(root: Path, files: dict[str, tuple[bytes, str]]) -> None:
    (root / ".rekha").mkdir(exist_ok=True)
    (root / unpack.ARCHIVE).write_bytes(toolbox.build(files))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    put(root, FILES)
    return root


def run(root: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-P", unpack.ARCHIVE, *argv], cwd=root, capture_output=True, text=True, check=False
    )


def test_what_goes_in_the_archive_is_the_tools_code_and_never_a_setting():
    assert toolbox.packed("tools/verify.py", "owned") and toolbox.packed("tools/scaffold/shapes/a.py.tmpl", "owned")
    assert not toolbox.packed("tools/verify_steps.toml", "owned") and not toolbox.packed("tools/a/rules.json", "owned")
    assert not toolbox.packed("tools/ours.py", "seeded") and not toolbox.packed("backend/tools/x.py", "owned")


def test_the_archive_is_the_same_bytes_whatever_the_order():
    assert toolbox.build(FILES) == toolbox.build(dict(reversed(FILES.items())))


def test_it_unpacks_then_runs_the_tool_with_its_arguments_and_exit_code(repo):
    done = run(repo, "tools/say.py", "--fast", "a b")
    assert (done.returncode, done.stdout, done.stderr) == (3, "said --fast a b\n", "")
    assert (repo / "tools/checks/lib.py").read_bytes() == b"A = 1\n"
    assert stat.S_IMODE((repo / "tools/say.py").stat().st_mode) == 0o755


def test_git_sees_the_teams_own_files_in_tools_and_none_of_rekhas(repo):
    assert run(repo).returncode == 0
    (repo / "tools/ours.py").write_text("")
    (repo / "tools/checks/lib.toml").write_text("")
    subprocess.run(["git", "init", "-q", "."], cwd=repo, check=True)
    done = subprocess.run(
        ["git", "ls-files", "-o", "--exclude-standard"], cwd=repo, capture_output=True, text=True, check=True
    )
    assert done.stdout.split() == [unpack.ARCHIVE, "tools/checks/lib.toml", "tools/ours.py"]


def test_a_tool_changed_by_hand_is_put_back_and_said(repo):
    run(repo)
    (repo / "tools/say.py").write_text("print('mine')\n")
    done = run(repo, "tools/say.py")
    assert done.stdout == "said\n" and "tools/say.py was changed here. It is Rekha's own" in done.stderr
    assert run(repo).stderr == ""


def test_a_deleted_tool_and_a_link_in_its_place_are_written_again(repo, tmp_path):
    run(repo)
    (repo / "tools/checks/lib.py").unlink()
    (repo / "tools/say.py").unlink()
    other = tmp_path / "other.py"
    other.write_text("kept\n")
    os.symlink(other, repo / "tools/say.py")
    assert run(repo).returncode == 0
    assert other.read_text() == "kept\n" and not (repo / "tools/say.py").is_symlink()
    assert (repo / "tools/checks/lib.py").is_file()


def test_a_new_version_takes_away_what_it_no_longer_has_and_says_nothing(repo):
    run(repo)
    (repo / "tools/ours.py").write_text("ours\n")
    put(repo, {"tools/say.py": (SAY + b"# newer\n", "755")})
    assert run(repo).stderr == ""
    assert (repo / "tools/say.py").read_bytes().endswith(b"# newer\n")
    assert not (repo / "tools/checks/lib.py").exists() and (repo / "tools/ours.py").is_file()


def test_the_listing_never_leads_outside_tools(repo):
    run(repo)
    (repo / "README.md").write_text("the shop\n")
    with (repo / unpack.LISTING).open("a") as listing:
        listing.write("/../README.md\n")
    put(repo, {"tools/say.py": (SAY, "755")})
    assert run(repo).returncode == 0 and (repo / "README.md").is_file()


def test_a_tools_folder_that_is_a_link_is_refused(repo, tmp_path):
    away = tmp_path / "away"
    away.mkdir()
    os.symlink(away, repo / "tools")
    done = run(repo)
    assert done.returncode == 1 and "tools is a link" in done.stderr and not list(away.iterdir())


def test_a_render_keeps_the_tools_in_one_owned_file(tmp_path):
    rendered = render_to(tmp_path / "shop", profile(NAMES[0]))
    files = json.loads((rendered / ".rekha/manifest.json").read_text())["files"]
    assert files[unpack.ARCHIVE]["kind"] == "owned"
    assert not [rel for rel in files if rel.startswith("tools/") and not rel.endswith(toolbox.SETTINGS)]
    assert (rendered / "tools/verify.py").is_file() and not (rendered / "tools/health/tests").exists()


def test_a_full_disk_is_said_in_one_line_and_leaves_no_half_file(repo, monkeypatch, capsys):
    def full(self, data):
        self.touch()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(unpack, "__file__", str(repo / unpack.ARCHIVE / "__main__.py"))
    monkeypatch.setattr(Path, "write_bytes", full)
    assert unpack.main(["tools/say.py"]) == 1
    said = capsys.readouterr().err
    assert "No space left on device" in said and "Fix:" in said and len(said.splitlines()) == 1
    assert [p for p in (repo / "tools").rglob("*") if p.is_file()] == []
