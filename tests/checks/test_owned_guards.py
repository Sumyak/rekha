"""R032: the files that enforce organisation scoping and add-only records are owned, so changing them
needs the owner's recorded decision. A hand edit fails the repo's registry test (and the render
refuses to overwrite it); an edit recorded with a decision passes and survives a re-render."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from rekha.manifest import Manifest
from rekha.render import OwnedDrift, render
from tests.checks.helpers import copy_of, registry
from tests.pack.conftest import write_profile

SCOPING = "backend/modules/core/scoping.py"
APPEND_ONLY = "backend/modules/core/append_only.py"


def kinds(repo: Path) -> dict[str, str]:
    files = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    return {rel: entry["kind"] for rel, entry in files.items()}


def test_the_scoping_and_add_only_guards_are_owned(rendered):
    full = kinds(rendered("full-high"))
    assert full[SCOPING] == "owned" and full[APPEND_ONLY] == "owned"
    low = kinds(rendered("min-low"))  # no organisations (E3 no): no scoping, the add-only guard waits for a rule
    assert SCOPING not in low and low[APPEND_ONLY] == "owned"


@pytest.mark.parametrize("rel", [SCOPING, APPEND_ONLY])
def test_a_hand_edit_of_a_guard_fails_the_registry(tmp_path, rendered, rel):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = registry(repo)
    assert done.returncode == 0, done.stdout[-3000:]
    path = repo / rel
    path.write_text(path.read_text() + "\n# switched off for a moment\n")
    done = registry(repo)
    assert done.returncode == 1 and f"{rel} was changed" in done.stdout, done.stdout[-3000:]
    assert "accept_edit.py <path> --decision <id>" in done.stdout


def rendered_into(tmp_path: Path) -> tuple[Path, Path]:
    out = tmp_path / "repo"
    profile = write_profile(out / ".rekha/profile.json", "full-high")
    render(profile, out)
    return profile, out


def test_rerendering_keeps_an_accepted_edit_of_a_guard(tmp_path):
    profile, out = rendered_into(tmp_path)
    edited = (out / SCOPING).read_text() + "\n# the owner's decided change\n"
    (out / SCOPING).write_text(edited)
    with pytest.raises(OwnedDrift) as e:  # an edit nobody decided: the render won't overwrite it either
        render(profile, out)
    assert e.value.paths == [SCOPING]
    manifest = Manifest.load(out)  # what `accept_edit.py <path> --decision 0002` records
    manifest.record(SCOPING, "owned", edited.encode(), "644", decision="0002")
    manifest.save(out)
    done = registry(out)
    assert done.returncode == 0, done.stdout[-3000:]
    result = render(profile, out)
    assert result.kept_decided == [SCOPING] and (out / SCOPING).read_text() == edited


def test_a_guard_an_earlier_render_seeded_becomes_owned_unless_the_team_changed_it(tmp_path):
    profile, out = rendered_into(tmp_path)

    def as_seeded() -> None:
        manifest = Manifest.load(out)
        entry = manifest.get(APPEND_ONLY)
        assert entry is not None
        manifest.files[APPEND_ONLY] = dataclasses.replace(entry, kind="seeded")
        manifest.save(out)

    as_seeded()
    render(profile, out)
    assert kinds(out)[APPEND_ONLY] == "owned"
    as_seeded()
    (out / APPEND_ONLY).write_text("# the team's own version\n")
    with pytest.raises(OwnedDrift) as e:
        render(profile, out)
    assert e.value.paths == [APPEND_ONLY] and (out / APPEND_ONLY).read_text() == "# the team's own version\n"
