import json
from pathlib import Path
from typing import Any

import pytest

import rekha
from rekha.cli import main
from tests.helpers import FIXTURES, load, write_json


@pytest.fixture(autouse=True)
def fixture_root(monkeypatch):
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)


def profile_in(repo: Path, **changes) -> Path:
    data = load("full-high.json") | {"pack": "pack-mini"} | changes
    return write_json(repo / ".rekha/profile.json", data)


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_render_cli_exit_codes(tmp_path, capsys):  # 0 ok; 1 invalid profile; 3 drift
    repo = tmp_path / "repo"
    profile = profile_in(repo)
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo))
    assert code == 0, err
    assert "Rendered" in out and (repo / "Makefile").exists()

    bad = write_json(tmp_path / "bad.json", load("full-high.json") | {"pack": "pack-mini", "strictness": "low"})
    code, out, err = run(capsys, "render", "--profile", str(bad), "--out", str(tmp_path / "x"))
    assert code == 1
    assert "strictness: `strictness` isn't a field this Rekha reads. Fix: Remove `strictness`." in err

    (repo / "Makefile").write_text("edited by hand\n")
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo))
    assert code == 3 and "Makefile" in err and "--overwrite-owned" in err
    assert (repo / "Makefile").read_text() == "edited by hand\n"

    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo), "--overwrite-owned")
    assert code == 0, err
    assert "Makefile" in out and (repo / "Makefile").read_text().startswith("# Rendered")


def test_render_cli_writes_next_to_the_profile_by_default(tmp_path, capsys, monkeypatch):
    repo = tmp_path / "repo"
    profile = profile_in(repo)
    monkeypatch.chdir(tmp_path)
    assert run(capsys, "render", "--profile", str(profile))[0] == 0
    assert (repo / "Makefile").exists() and not (tmp_path / "Makefile").exists()


def test_render_cli_elsewhere_defaults_to_the_current_folder(tmp_path, capsys, monkeypatch):
    profile = write_json(tmp_path / "profiles/p.json", load("min-low.json") | {"pack": "pack-mini"})
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.chdir(out)
    assert run(capsys, "render", "--profile", str(profile))[0] == 0
    assert (out / "Makefile").exists()


def test_render_cli_reports_removed_files(tmp_path, capsys):
    repo = tmp_path / "repo"
    run(capsys, "render", "--profile", str(profile_in(repo)))
    data: dict[str, Any] = load("full-high.json") | {"pack": "pack-mini"}
    data["answers"]["E4"] = False
    write_json(repo / ".rekha/profile.json", data)
    code, out, _ = run(capsys, "render", "--profile", str(repo / ".rekha/profile.json"))
    assert code == 0 and "Removed" in out and "backend/jobs.py" in out


def test_render_cli_problems_without_traceback(tmp_path, capsys):
    code, _, err = run(capsys, "render", "--profile", str(tmp_path / "nope.json"))
    assert code == 1 and "doesn't exist" in err and "Traceback" not in err
    data = load("full-high.json") | {"pack": "pack-mini", "adapters": ["nope"]}
    code, _, err = run(
        capsys, "render", "--profile", str(write_json(tmp_path / "p.json", data)), "--out", str(tmp_path / "o")
    )
    assert code == 1 and "adapter `nope`" in err


def test_render_cli_usage(capsys):
    assert run(capsys, "render")[0] == 2


def test_check_profile(tmp_path, capsys):
    good = write_json(tmp_path / "good.json", load("min-low.json"))
    code, out, _ = run(capsys, "check", "profile", str(good))
    assert code == 0 and "valid" in out
    bad = write_json(tmp_path / "bad.json", load("min-low.json") | {"schema_version": 2})
    code, out, err = run(capsys, "check", "profile", str(bad))
    assert code == 1 and "newer Rekha" in err
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert run(capsys, "check", "profile", str(broken))[0] == 1


def test_check_profile_draft(tmp_path, capsys):
    draft = write_json(tmp_path / "d.json", {"schema_version": 1, "answers": {"A1": "x"}})
    assert run(capsys, "check", "profile", str(draft))[0] == 1
    assert run(capsys, "check", "profile", str(draft), "--draft")[0] == 0


def test_check_usage(capsys):
    assert run(capsys, "check")[0] == 2
    assert run(capsys, "check", "profile")[0] == 2
    assert run(capsys, "check", "nope")[0] == 2


def test_render_output_lists_counts(tmp_path, capsys):
    repo = tmp_path / "repo"
    code, out, _ = run(capsys, "render", "--profile", str(profile_in(repo)))
    written = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    assert code == 0 and f"Rendered {len(written)} files" in out


def test_render_cli_says_which_kept_edits_were_kept_or_replaced(tmp_path, capsys):
    repo = tmp_path / "repo"
    profile = profile_in(repo)
    assert run(capsys, "render", "--profile", str(profile), "--out", str(repo))[0] == 0
    (repo / "Makefile").write_text("the team's\n")
    kept = "Kept (your own version):\n- Makefile"
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo), "--keep-edits")
    assert code == 0 and kept in out
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo))
    assert code == 0 and kept in out  # remembered: no flag needed the next time
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo), "--overwrite-owned")
    assert code == 0 and "Replaced (edited since Rekha wrote them):\n- Makefile" in out


def test_render_cli_on_a_profile_from_before_the_name_question(tmp_path, capsys):
    """R027: an older profile has no A0. The render says how to add the name and writes nothing."""
    repo = tmp_path / "repo"
    data: dict[str, Any] = load("full-high.json") | {"pack": "pack-mini"}
    del data["answers"]["A0"]
    profile = write_json(repo / ".rekha/profile.json", data)
    code, out, err = run(capsys, "render", "--profile", str(profile), "--out", str(repo))
    assert code == 1 and out == ""
    assert "nothing was written" in err and "Traceback" not in err
    assert "answers.A0: This is missing. Fix: Add the product's name" in err and '"A0": "' in err
    assert sorted(p.name for p in repo.iterdir()) == [".rekha"]


def test_render_records_no_folder_as_the_owners(tmp_path, capsys):
    """R100, third review: `rekha render` records nothing (rekha.owned): a repo's own tools render previews into
    folders of their own, and an agent could run it in any folder. The owner's interview records the folder."""
    from rekha import owned

    repo = tmp_path / "repo"
    assert run(capsys, "render", "--profile", str(profile_in(repo)))[0] == 0
    assert not owned.is_mine(repo)
