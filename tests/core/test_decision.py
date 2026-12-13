"""`tools/decision.py`, copied into every rendered repo: `make decision` and the duplicate-id check
(section 13, SQ19)."""

import ast
import importlib.util
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

import rekha

SCRIPT = rekha.CORE / "templates" / "tools" / "decision.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rekha_decision_tool", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def decision() -> ModuleType:
    return load_script()


def dir_with(tmp_path: Path, *names: str) -> Path:
    d = tmp_path / "docs" / "decisions"
    d.mkdir(parents=True)
    for name in names:
        (d / name).write_text(f"# {name}\n")
    return d


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def test_first_id_is_0001_and_file_matches_section_13(decision, tmp_path):
    p = decision.new_decision(tmp_path, "payments-stay-inside", None, date(2026, 12, 20))
    assert p == tmp_path / "docs/decisions/0001-payments-stay-inside.md"
    assert p.read_text().splitlines()[:4] == [
        "# 0001 · Payments stay inside",
        "- Date: 2026-12-20",
        "- The owner's words: ",
        "- What changed: ",
    ]


def test_a_given_title_is_used_on_one_line(decision, tmp_path):
    p = decision.new_decision(tmp_path, "receipts", "Receipts are\nnever edited", date(2026, 12, 20))
    assert p.read_text().splitlines()[0] == "# 0001 · Receipts are never edited"


def test_next_id_skips_gaps_upward(decision, tmp_path):
    assert decision.next_id(dir_with(tmp_path, "0001-a.md", "0007-b.md", "README.md")) == 8


def test_next_id_in_a_missing_folder_is_1(decision, tmp_path):
    assert decision.next_id(tmp_path / "docs" / "decisions") == 1


def test_ids_on_origin_main_count_too(decision, tmp_path):  # SQ19
    d = dir_with(tmp_path, "0001-a.md")
    assert decision.next_id(d, also=["docs/decisions/0009-x.md"]) == 10
    assert decision.next_id(d, also=["0009-x.md", "README.md"]) == 10


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_new_reads_ids_from_origin_main(decision, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.org")
    git(repo, "config", "user.name", "Test")
    dir_with(repo, "0009-other-branch.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a decision on main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "-b", "task", "HEAD~0")
    git(repo, "rm", "-q", "docs/decisions/0009-other-branch.md")  # this branch doesn't have it
    p = decision.new_decision(repo, "add-receipts", None, date(2026, 12, 20))
    assert p.name == "0010-add-receipts.md"


def test_works_without_git(decision, tmp_path, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(decision.subprocess, "run", no_git)
    dir_with(tmp_path, "0002-a.md")
    assert decision.new_decision(tmp_path, "b", None, date(2026, 12, 20)).name == "0003-b.md"
    assert decision.main(["check", "--root", str(tmp_path)]) == 0


@pytest.mark.parametrize("name", ["Payments", "pay ments", "-pay", "pay_ments", "../x", "", "pay/x", "pay\n"])
def test_name_must_be_a_slug(decision, tmp_path, capsys, name):
    assert decision.main(["new", "--root", str(tmp_path), "--", name]) == 2
    err = capsys.readouterr().err
    assert "Fix:" in err and "payments-stay-inside" in err
    assert not (tmp_path / "docs").exists()
    with pytest.raises(ValueError):
        decision.new_decision(tmp_path, name, None, date(2026, 12, 20))


def test_cli_new_prints_the_path(decision, tmp_path, capsys):
    code = decision.main(["new", "receipts", "--title", "Receipts stay", "--root", str(tmp_path)])
    assert code == 0
    assert capsys.readouterr().out.strip() == "docs/decisions/0001-receipts.md"
    assert (tmp_path / "docs/decisions/0001-receipts.md").read_text().startswith("# 0001 · Receipts stay\n")


def test_check_fails_on_duplicate_ids(decision, tmp_path, capsys):
    dir_with(tmp_path, "0001-a.md", "0003-b.md", "0003-c.md")
    assert decision.main(["check", "--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "0003" in err and "0003-b.md" in err and "0003-c.md" in err and "Fix:" in err


def test_check_counts_origin_main(decision, tmp_path, capsys, monkeypatch):
    dir_with(tmp_path, "0001-a.md", "0002-mine.md")
    monkeypatch.setattr(decision, "origin_main_names", lambda root: ["0001-a.md", "0002-theirs.md"])
    assert decision.main(["check", "--root", str(tmp_path)]) == 1
    assert "0002-mine.md" in capsys.readouterr().err


def test_check_passes_when_ids_are_unique(decision, tmp_path, capsys):
    dir_with(tmp_path, "0001-a.md", "0002-b.md")
    assert decision.main(["check", "--root", str(tmp_path)]) == 0
    assert "2 decisions" in capsys.readouterr().out


def test_existing_file_is_never_overwritten(decision, tmp_path, monkeypatch):
    d = dir_with(tmp_path, "0001-a.md")
    monkeypatch.setattr(decision, "next_id", lambda decisions_dir, also=(): 1)
    with pytest.raises(FileExistsError):
        decision.new_decision(tmp_path, "a", None, date(2026, 12, 20))
    assert (d / "0001-a.md").read_text() == "# 0001-a.md\n"


def test_script_uses_the_standard_library_only():
    tree = ast.parse(SCRIPT.read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert names and names <= set(sys.stdlib_module_names) | {"__future__"}


def test_script_runs_as_a_program(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "new", "first-step"], cwd=tmp_path, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "docs/decisions/0001-first-step.md"
