"""R100, the third review: the normal /rekha:health path runs a repo's own code, so it is taken only for a repo
this computer has a record of the owner setting up with Rekha. The record is kept outside every repo, by the
rekha CLI alone: `rekha render` and `rekha interview answer` make it, and `rekha health --mine <path>`, typed by
the owner at a terminal (an agent is refused). Each test here failed on 62cd01e and passes now."""

from __future__ import annotations

import json
import os
import pwd
from pathlib import Path

import pytest

from rekha import owned
from rekha.cli import main


def rekha_folder(tmp_path: Path, *, draft: bool = False, name: str = "shop") -> Path:
    repo = tmp_path / name
    (repo / ".rekha").mkdir(parents=True)
    (repo / ".rekha" / ("profile.draft.json" if draft else "profile.json")).write_text("{}\n", encoding="utf-8")
    return repo


def health(repo: Path, capsys) -> tuple[int, dict[str, object], str]:
    code = main(["health", "--repo", str(repo), "--json"])
    out, err = capsys.readouterr()
    return code, json.loads(out), err


def test_a_rekha_repo_nobody_recorded_here_never_takes_the_normal_path(tmp_path, capsys):
    code, data, _ = health(rekha_folder(tmp_path), capsys)
    assert code == 4 and data["kind"] == "rekha-setup" and data["setup"] == "profile" and data["mine"] is False
    message = str(data["message"])
    assert "health --mine" in message and "own terminal" in message and "make health" not in message
    assert Path(message.split(" health --mine")[0].split()[-1].strip("`'")).is_file(), message  # the command is there


def test_a_recorded_rekha_repo_takes_the_normal_path(tmp_path, capsys):
    repo = rekha_folder(tmp_path)
    owned.record(repo)
    code, data, _ = health(repo, capsys)
    assert code == 2 and data["mine"] is True and "make health" in str(data["message"])


def test_a_recorded_repo_found_from_a_folder_inside_it(tmp_path, capsys):
    repo = rekha_folder(tmp_path)
    (repo / ".git").mkdir()
    (repo / "src").mkdir()
    owned.record(repo)
    code, data, _ = health(repo / "src", capsys)
    assert code == 2 and data["mine"] is True


def test_a_moved_repo_is_not_the_one_recorded(tmp_path, capsys):
    repo = rekha_folder(tmp_path)
    owned.record(repo)
    moved = repo.rename(tmp_path / "moved")
    code, data, _ = health(moved, capsys)
    assert code == 4 and data["mine"] is False


def test_another_folder_at_the_recorded_path_is_not_the_one_recorded(tmp_path, capsys):
    repo = rekha_folder(tmp_path)
    owned.record(repo)
    repo.rename(tmp_path / "old")  # the old one is kept, so the new folder can't be given its number
    again = rekha_folder(tmp_path)
    code, data, _ = health(again, capsys)
    assert code == 4 and data["mine"] is False


def test_an_unfinished_interview_nobody_recorded_is_asked_the_same_way(tmp_path, capsys):
    code, data, _ = health(rekha_folder(tmp_path, draft=True), capsys)
    assert code == 4 and data["setup"] == "draft" and "/rekha:init" not in str(data["message"])


def test_a_recorded_unfinished_interview_is_sent_to_init(tmp_path, capsys):
    repo = rekha_folder(tmp_path, draft=True)
    owned.record(repo)
    code, data, _ = health(repo, capsys)
    assert code == 2 and data["setup"] == "draft" and "/rekha:init" in str(data["message"])


def test_a_record_that_cant_be_read_is_no_record(tmp_path, capsys):
    repo = rekha_folder(tmp_path)
    owned.config_home().mkdir(parents=True, exist_ok=True)
    (owned.config_home() / owned.RECORD).write_text("not json", encoding="utf-8")
    assert health(repo, capsys)[0] == 4
    owned.record(repo)
    assert health(repo, capsys)[0] == 2


AGENT = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "AI_AGENT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CURSOR_AGENT",
    "GROK_SESSION_ID",
    "GEMINI_CLI",
)


@pytest.fixture
def owner_at_a_terminal(monkeypatch):
    for name in AGENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(owned, "at_terminal", lambda: True)


def test_the_owner_records_their_repo_at_a_terminal(tmp_path, capsys, owner_at_a_terminal):
    repo = rekha_folder(tmp_path)
    assert main(["health", "--mine", str(repo)]) == 0
    assert "recorded" in capsys.readouterr().out.lower()
    assert health(repo, capsys)[0] == 2


@pytest.mark.parametrize("name", AGENT)
def test_an_agent_cant_record_a_repo(tmp_path, capsys, owner_at_a_terminal, monkeypatch, name):
    monkeypatch.setenv(name, "1")
    repo = rekha_folder(tmp_path)
    assert main(["health", "--mine", str(repo)]) == 2
    assert "agent" in capsys.readouterr().err
    assert health(repo, capsys)[0] == 4


def test_recording_needs_a_person_at_a_terminal(tmp_path, capsys, owner_at_a_terminal, monkeypatch):
    monkeypatch.setattr(owned, "at_terminal", lambda: False)
    repo = rekha_folder(tmp_path)
    assert main(["health", "--mine", str(repo)]) == 2
    assert "terminal" in capsys.readouterr().err
    assert health(repo, capsys)[0] == 4


def test_only_a_rekha_folder_can_be_recorded(tmp_path, capsys, owner_at_a_terminal):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert main(["health", "--mine", str(plain)]) == 2
    assert "profile" in capsys.readouterr().err


def test_the_record_is_kept_where_no_variable_can_move_it(tmp_path, monkeypatch):
    monkeypatch.undo()  # the real place, not the tests' own
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert owned.config_home() == Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "rekha"


def test_an_interview_answer_records_its_folder(tmp_path, monkeypatch, capsys):
    import rekha
    from tests.helpers import FIXTURES

    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    monkeypatch.chdir(tmp_path)
    assert main(["interview", "answer", "A1", "An ordering tool for small shops", "--pack", "pack-mini"]) == 0
    capsys.readouterr()
    assert owned.is_mine(tmp_path)


def test_an_interview_beside_a_profile_records_nothing(tmp_path, monkeypatch, capsys):
    """A repo that arrives with a profile can't be made the owner's by answering a question in it."""
    import rekha
    from tests.helpers import FIXTURES

    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    repo = rekha_folder(tmp_path)
    monkeypatch.chdir(repo)
    assert main(["interview", "answer", "A1", "An ordering tool for small shops", "--pack", "pack-mini"]) != 0
    capsys.readouterr()
    assert not owned.is_mine(repo)


def test_a_test_run_never_writes_the_home_folders_record(tmp_path, monkeypatch):
    """Programs a test starts inherit PYTEST_CURRENT_TEST: with the record still the home folder's, nothing is
    written (it can only stop a record, never make one)."""
    monkeypatch.undo()
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "a test")
    target = owned.config_home() / owned.RECORD
    before = target.read_bytes() if target.exists() else None
    owned.record(rekha_folder(tmp_path))
    assert (target.read_bytes() if target.exists() else None) == before
    assert not owned.is_mine(tmp_path / "shop")


def test_records_of_folders_that_are_gone_are_dropped(tmp_path):
    gone = rekha_folder(tmp_path, name="gone")
    owned.record(gone)
    (gone / ".rekha/profile.json").unlink()
    (gone / ".rekha").rmdir()
    gone.rmdir()
    owned.record(rekha_folder(tmp_path))
    text = (owned.config_home() / owned.RECORD).read_text(encoding="utf-8")
    assert str(gone) not in text.replace(os.path.realpath(tmp_path), str(tmp_path))
