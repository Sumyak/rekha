"""`make new-migration MODULE=<m> DRY=1` prints the exact file the scaffold will write, and writes nothing.

The second hands-on try: an agent asked the owner's yes for `0001_inbound_message.py`, but the scaffold writes
`0001_initial.py`, so the yes (which must name the exact file, R056) would not have covered it. The preview
lets the ask name the real path before anything is written; the add-migration skill says to run it first."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.pack.conftest import load_tool
from tests.skills.render_helpers import repo_variants, skill_text

VARIANTS = repo_variants()

DJANGO_DRY_RUN = (
    "Migrations for 'billing':\n  backend/modules/billing/migrations/0001_initial.py\n    + Create model Charge\n"
)


def fake_repo(tmp_path: Path) -> Path:
    (tmp_path / "backend/modules/billing/migrations").mkdir(parents=True)
    (tmp_path / "architecture").mkdir()
    (tmp_path / "architecture/layers.toml").write_text('layers = [["billing"]]\ncritical = []\n')
    return tmp_path


def test_the_preview_names_the_file_and_writes_nothing(tmp_path, monkeypatch):
    tool = load_tool("tools/scaffold/new_migration.py")
    root = fake_repo(tmp_path)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=DJANGO_DRY_RUN, stderr="")

    monkeypatch.setattr(tool.subprocess, "run", fake_run)
    monkeypatch.setattr(tool, "module_names", lambda root: ["billing"])
    paths = tool.preview(root, "billing")
    assert paths == ["backend/modules/billing/migrations/0001_initial.py"]
    assert calls and "--dry-run" in calls[0] and "makemigrations" in calls[0]
    assert not list((root / "backend/modules/billing/migrations").iterdir())


def test_the_makefile_passes_dry_through(rendered):
    text = (rendered("full-high") / "Makefile").read_text()
    block = text[text.index("new-migration:") :].split("\n\n", 1)[0]
    assert "DRY" in block and "--dry-run" in block


def test_the_skill_asks_with_the_previewed_path():
    for variant in ("mid-medium", "full-high"):
        t = skill_text("add-migration", VARIANTS[variant])
        dry = t.index("DRY=1")
        assert dry < t.index("Ask the owner"), variant
        assert "exact path it prints" in t, variant
        assert "0002_<name>.py" not in t  # no made-up name for the ask to copy
