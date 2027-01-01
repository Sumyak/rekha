"""`rekha upgrade`: a repo an older Rekha set up, brought up to this one (section 02).

The older Rekha is made here: a repo of today's in which some files are said to have been written another way."""

from __future__ import annotations

import json
import os
import shutil
import signal
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

import rekha
from rekha import ROOT, change, upgrade, written
from rekha.cli import main
from rekha.manifest import AS_WRITTEN, Entry, Manifest, sha256_bytes
from rekha.render import RenderError, render
from tests.core.test_change import edit, files, git, profile, save

STYLES = "frontend/src/styles/app.css"
AGENTS = "AGENTS.md"
TABS = "frontend/src/app/shell/Tabs.tsx"
MAKEFILE = "Makefile"
PNPM = "pnpm-workspace.yaml"
CLEANUP = ".claude/skills/cleanup/SKILL.md"
GONE = "docs/old-page.md"
SKILLS = ".agents/skills"


@pytest.fixture(scope="module")
def todays(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("todays") / "repo"
    (repo / ".rekha").mkdir(parents=True)
    shutil.copy(ROOT / "evals/profiles/regulated-high/profile.json", profile(repo))
    data = json.loads(profile(repo).read_text("utf-8")) | {"rekha_version": rekha.__version__}
    profile(repo).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
    render(profile(repo), repo)
    return repo


@pytest.fixture
def older(todays, tmp_path) -> Path:
    """A repo from Rekha 0.1.0: some lines were other ones, one page is gone since, and one skill is new."""
    repo = tmp_path / "repo"
    shutil.copytree(todays, repo, symlinks=True)
    was(repo, STYLES, lambda t: t.replace("}", "  /* 0.1 */\n}", 1))
    was(repo, AGENTS, lambda t: t.replace("\n## ", "\nAn old line.\n\n## ", 1))
    was(repo, TABS, lambda t: "// 0.1\n" + t)
    was(repo, MAKEFILE, lambda t: "# 0.1\n" + t)
    was(repo, GONE, lambda _: "Old.\n")
    was(repo, CLEANUP, lambda _: None)
    manifest = Manifest.load(repo)
    manifest.rekha_version = None
    manifest.save(repo)
    data = json.loads(profile(repo).read_text("utf-8")) | {"rekha_version": "0.1.0"}
    profile(repo).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
    git(repo, "init", "-qb", "main")
    save(repo)
    git(repo, "switch", "-qc", "upgrade-rekha")
    return repo


def was(repo: Path, path: str, text) -> None:
    """Rekha had written this file another way; None: it didn't write it."""
    manifest, file = Manifest.load(repo), repo / path
    new = text(file.read_text("utf-8") if file.exists() else "")
    if new is None:
        file.unlink()
        manifest.remove(path)
    else:
        file.write_text(new, "utf-8")
        entry = manifest.get(path) or Entry("seeded", "0" * 64, "644")
        manifest.files[path] = replace(entry, sha256=sha256_bytes(new.encode()))
    manifest.save(repo)
    written.after_render(repo, manifest, {}, {})


def apply(repo: Path, **options) -> upgrade.Upgraded:
    return upgrade.apply(profile(repo), **options)


def same_as(todays: Path, repo: Path) -> None:
    now, wanted = files(repo), {p: t for p, t in files_of(todays).items()}
    for name in (".rekha/manifest.json", AS_WRITTEN):  # byte for byte too
        assert (repo / name).read_bytes() == (todays / name).read_bytes(), name
    assert now == wanted


def files_of(folder: Path) -> dict[str, str]:
    manifest = Manifest.load(folder)
    names = [*manifest.files, ".rekha/manifest.json", ".rekha/profile.json", AS_WRITTEN]
    return {n: (folder / n).read_bytes().decode("utf-8", "replace") for n in sorted(names) if (folder / n).is_file()}


def test_a_repo_nobody_worked_in_becomes_todays(older, todays):
    done = apply(older)
    assert done.upgrade.by_hand == [] and done.places is None
    assert done.plan and "`SensitiveModel`" in (older / done.plan).read_text()  # the one thing no command can do
    (older / done.plan).unlink()
    assert (done.upgrade.before, done.upgrade.after) == ("0.1.0", rekha.__version__)
    assert done.upgrade.created == [CLEANUP] and done.upgrade.deleted == [GONE]
    same_as(todays, older)
    save(older)
    assert upgrade.preview(profile(older)).same and apply(older).upgrade.same


def test_without_apply_nothing_is_written(older, capsys):
    before = files(older)
    assert main(["upgrade", "--profile", str(profile(older))]) == 0
    said = capsys.readouterr().out
    assert f"Rekha 0.1.0 -> {rekha.__version__}" in said and "What changes for you:" in said
    assert "Nothing was written." in said and MAKEFILE in said
    assert files(older) == before and git(older, "status", "--porcelain") == ""


def test_the_teams_changes_stay_and_what_cant_be_placed_is_listed_whole(older, capsys):
    edit(older, AGENTS, "\n## ", "\n## Ours\n\nOur words.\n\n## ")
    edit(older, TABS, "// 0.1\n", "// 0.1, and ours\n")
    (older / GONE).write_text("Old, and ours.\n")
    save(older)
    assert main(["upgrade", "--profile", str(profile(older)), "--apply"]) == 0
    said, now = capsys.readouterr().out, files(older)
    assert "Our words." in now[AGENTS] and "An old line." not in now[AGENTS]
    assert now[TABS].startswith("// 0.1, and ours\n") and now[GONE] == "Old, and ours.\n"
    assert f"{TABS}:1: take out `// 0.1`" in said and f"{GONE}: {upgrade.NO_LONGER}" in said
    full = (older / ".git/rekha-upgrade.diff").read_text("utf-8")
    assert full.startswith(f"=== {TABS}:1\n-// 0.1\n=== {TABS}, all that")
    assert str(older / ".git/rekha-upgrade.diff") in said
    plan = now[f"docs/plans/active/upgrade-{rekha.__version__.replace('.', '-')}.md"]
    assert TABS in plan and "2 places in 2 files changed by hand to fit Rekha" in plan
    save(older)
    assert upgrade.preview(profile(older)).same  # listed once: from now on the place is the team's


def test_the_first_lines_come_from_git_where_the_repo_kept_no_copy(older, todays):
    """A repo of Rekha 0.1 has no as-written.zip; its first commit has each file as it was written."""
    (older / AS_WRITTEN).unlink()
    save(older)
    edit(older, AGENTS, "\n## ", "\n## Ours\n\nOur words.\n\n## ")
    (older / STYLES).write_text((older / STYLES).read_text() + "/* ours */\n")
    save(older)
    done = apply(older)
    assert "Our words." in (older / AGENTS).read_text() and "An old line." not in (older / AGENTS).read_text()
    assert [p.path for p in done.upgrade.by_hand] == []
    assert (older / AS_WRITTEN).read_bytes() == (todays / AS_WRITTEN).read_bytes()


def test_a_file_whose_first_lines_nobody_knows_is_compared_whole(older):
    (older / AS_WRITTEN).unlink()
    edit(older, AGENTS, "\n## ", "\nOurs.\n\n## ")
    shutil.rmtree(older / ".git")  # changed before the first commit, as a setup's product page is
    git(older, "init", "-qb", "main")
    save(older)
    git(older, "switch", "-qc", "upgrade-rekha")
    before = (older / AGENTS).read_text()
    done = apply(older)
    assert [str(p) for p in done.upgrade.by_hand] == [f"{AGENTS}: {upgrade.UNKNOWN}"]
    assert (older / AGENTS).read_text() == before
    assert done.places and "-An old line." in done.places.read_text()


def test_an_edit_in_a_file_of_rekhas_needs_a_word_and_then_stays(older):
    (older / MAKEFILE).write_text((older / MAKEFILE).read_text() + "\nours:\n\ttrue\n")
    save(older)
    before = files(older)
    with pytest.raises(change.ChangeError, match="Makefile was changed by hand.*--keep-edits"):
        apply(older)
    assert files(older) == before
    apply(older, keep_edits=True)
    now = (older / MAKEFILE).read_text()
    assert now.endswith("\nours:\n\ttrue\n") and not now.startswith("# 0.1")
    entry = Manifest.load(older).files[MAKEFILE]
    assert entry.edited == "yes" and entry.sha256 == sha256_bytes(now.encode())
    save(older)
    assert upgrade.preview(profile(older)).same
    render(profile(older), older)  # and every later render keeps it
    assert (older / MAKEFILE).read_text() == now


def test_the_teams_own_version_gets_what_is_new(older):
    """Made its own before the upgrade, with `rekha render --keep-edits` of the Rekha that wrote it."""
    first = (older / MAKEFILE).read_bytes()
    mine = first + b"\nours:\n\ttrue\n"
    (older / MAKEFILE).write_bytes(mine)
    manifest = Manifest.load(older)
    manifest.files[MAKEFILE] = replace(manifest.files[MAKEFILE], sha256=sha256_bytes(mine), edited="yes")
    manifest.save(older)
    written.record(older, {MAKEFILE: first})
    save(older)
    done = apply(older)
    now = (older / MAKEFILE).read_bytes()
    assert now == mine.removeprefix(b"# 0.1\n") and done.upgrade.by_hand == []


def test_the_lockfile_is_made_again_for_a_settings_file_of_the_teams(older):
    """Rekha moved a package in `overrides`, and the team had named a package of theirs in the same file: the merge
    brought the override in, and `make setup` stopped at the lockfile that didn't know it."""
    was(older, PNPM, lambda t: t.replace("overrides:\n", 'overrides:\n  "old@1.0.0": 1.0.1\n'))
    save(older)
    (older / PNPM).write_text((older / PNPM).read_text() + "\n# ours\n")
    save(older)
    done = apply(older, keep_edits=True).upgrade
    assert PNPM in done.carried and "old@1.0.0" not in (older / PNPM).read_text()
    assert "`pnpm install --lockfile-only`, `make setup`" in upgrade.next_steps(done, upgrade.LAST)


def test_keep_edits_keeps_what_rekha_had_written(todays, tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(todays, repo, symlinks=True)
    first = (repo / MAKEFILE).read_bytes()
    (repo / MAKEFILE).write_bytes(first + b"# ours\n")
    render(profile(repo), repo, keep_edits=True)
    render(profile(repo), repo)
    assert written.load(repo)[MAKEFILE] == first


def test_a_file_of_the_teams_that_is_rekhas_now(older):
    """Seeded by the older Rekha, owned by this one: an edit in it makes it the team's own version."""
    for path in (MAKEFILE, "renovate.json", "tools/verify_steps.toml"):
        manifest = Manifest.load(older)
        manifest.files[path] = replace(manifest.files[path], kind="seeded")
        manifest.save(older)
    edit(older, "renovate.json", "{", '{\n  "ours": true,')
    (older / "tools/verify_steps.toml").unlink()
    save(older)
    apply(older)
    manifest = Manifest.load(older)
    assert manifest.files[MAKEFILE].kind == "owned" and not (older / MAKEFILE).read_text().startswith("# 0.1")
    assert MAKEFILE not in written.load(older)  # nobody's lines but Rekha's
    assert manifest.files["renovate.json"].edited == "yes" and '"ours"' in (older / "renovate.json").read_text()
    assert (older / "tools/verify_steps.toml").is_file()


def test_a_version_the_team_has_updated_itself_is_no_work(older):
    was(older, "pyproject.toml", lambda t: t.replace('"django==', '"django==4.').replace('"pytest==', '"pytest==8.'))
    save(older)
    edit(older, "pyproject.toml", '"django==4.', '"django==99.')
    edit(older, "pyproject.toml", '"pytest==8.', '"pytest==1.')
    save(older)
    listed = [str(p) for p in apply(older).upgrade.by_hand]
    assert len(listed) == 1 and "pytest==" in listed[0] and "django" not in listed[0]
    assert '"django==99.' in (older / "pyproject.toml").read_text()


def test_a_module_the_team_added_is_left_alone(older):
    data = json.loads(profile(older).read_text())
    data["modules"]["layers"][0].append("gifts")
    profile(older).write_text(json.dumps(data))
    (older / "backend/modules/gifts").mkdir()
    (older / "backend/modules/gifts/api.py").write_text("OURS = 1\n")
    save(older)
    done = apply(older)
    assert [p for p in [*done.upgrade.created, *(b.path for b in done.upgrade.by_hand)] if "gifts" in p] == []
    assert (older / "backend/modules/gifts/api.py").read_text() == "OURS = 1\n"


def test_migrations(older):
    """One Rekha rewrote stays, and a new one that lands beside the team's own is said to need a third."""
    first, files_0001 = "backend/modules/accounts/migrations/0001_initial.py", "backend/modules/core/files/migrations"
    was(older, first, lambda t: t + "# 0.1\n")
    was(older, f"{files_0001}/0001_initial.py", lambda _: None)
    (older / files_0001 / "0001_ours.py").write_text("")
    save(older)
    done = apply(older)
    assert (older / first).read_text().endswith("# 0.1\n") and (older / files_0001 / "0001_initial.py").exists()
    work = " ".join(change.left(done.upgrade))
    assert "make new-migration MODULE=<name>, for accounts" in work and "--merge files" in work


def test_other_versions_are_refused(older, todays, tmp_path, monkeypatch):
    with pytest.raises(RenderError, match="/rekha:upgrade"):
        render(profile(older), older)
    with pytest.raises(change.ChangeError, match="/rekha:upgrade"):
        change.preview(profile(older), "B4", "No")
    repo = tmp_path / "other"
    shutil.copytree(todays, repo, symlinks=True)
    monkeypatch.setattr(rekha, "__version__", "0.1.9")
    with pytest.raises(change.ChangeError, match="update the Rekha plugin"):
        upgrade.preview(profile(repo))
    with pytest.raises(RenderError, match="update the Rekha plugin"):
        render(profile(repo), repo)


def test_a_repo_it_cant_bring_up_to_date_is_told_so(older):
    manifest = Manifest.load(older)
    manifest.remove(".rekha/tools.pyz")
    manifest.save(older)
    with pytest.raises(change.ChangeError, match="too old"):
        upgrade.preview(profile(older))
    (older / ".rekha/manifest.json").unlink()
    with pytest.raises(change.ChangeError, match="isn't a repo Rekha has written"):
        upgrade.preview(profile(older))


def test_only_on_a_branch_with_nothing_open(older):
    (older / "new.txt").write_text("x")
    with pytest.raises(change.ChangeError, match="isn't committed"):
        apply(older)
    (older / "new.txt").unlink()
    git(older, "switch", "-q", "main")
    with pytest.raises(change.ChangeError, match="An upgrade goes through a pull request.*switch -c upgrade-rekha"):
        apply(older)


def test_a_failure_on_the_way_leaves_every_file_as_it_was(older, monkeypatch):
    def stop(*_args: object, **_kwargs: object) -> None:
        raise OSError("no room")

    edit(older, TABS, "// 0.1\n", "// ours\n")
    save(older)
    before = files(older)
    monkeypatch.setattr(upgrade, "write_plan", stop)
    with pytest.raises(change.ChangeError, match="every file is as it was before"):
        apply(older)
    assert files(older) == before and git(older, "status", "--porcelain") == ""


def test_a_question_that_is_new_or_gone(older):
    data = json.loads(profile(older).read_text())
    del data["answers"]["F3"], data["sources"]["F3"]
    del data["answers"]["A1"], data["sources"]["A1"]
    data["answers"]["Z9"], data["sources"]["Z9"] = "x", "owner"
    profile(older).write_text(json.dumps(data))
    save(older)
    with pytest.raises(change.ChangeError, match=r"A1 \(.*--answer A1="):
        upgrade.preview(profile(older))
    found = upgrade.preview(profile(older), answers={"A1": "Orders for a shop."})
    assert found.data["answers"]["A1"] == "Orders for a shop." and "Z9" not in found.data["answers"]
    assert any(a.startswith("F3 (") and "ask the owner" in a for a in found.answers)
    assert "Z9 is no longer asked, and its answer goes" in found.answers
    with pytest.raises(change.ChangeError, match="has its answer already"):
        upgrade.preview(profile(older), answers={"A1": "x", "B4": "No"})


def test_the_notes_of_each_version_read(older):
    """Each has lines for a person, its expressions work, and this version has one."""
    versions = [v for v, _ in upgrade.release_notes()]
    assert versions == sorted(versions) and upgrade.version_number(rekha.__version__) in versions
    for _, said in upgrade.release_notes():
        assert said["schema_version"] == 1 and said["change"]
        for note in said["change"]:
            assert set(note) <= {"says", "when", "work"} and note["says"].endswith(".")
            upgrade.truth(
                note.get("when", "true"),
                {"answers": {}} if "when" not in note else {"answers": {"B4": True, "E4": True}},
            )
    # This repo's answers meet every condition, so it hears all of them.
    every = [note["says"] for _, said in upgrade.release_notes() for note in said["change"]]
    assert len(upgrade.preview(profile(older)).notes) == len(every)


def test_the_whole_change_of_a_file_is_there_for_the_lines_around_a_place(older):
    edit(older, TABS, "// 0.1\n", "// 0.1, and ours\n")
    save(older)
    full = (apply(older).places or Path()).read_text("utf-8")
    assert f"=== {TABS}, all that Rekha changes in it\n--- Rekha 0.1.0\n+++ Rekha {rekha.__version__}\n" in full


def test_a_tool_that_is_read_by_default_since_comes_along(older):
    data = json.loads(profile(older).read_text())
    every = data["adapters"]
    profile(older).write_text(json.dumps(data | {"adapters": every[:1]}))
    save(older)
    assert upgrade.preview(profile(older)).data["adapters"] == every


def test_a_copy_that_cant_be_read_is_no_copy(older):
    """Git's history answers then; and a file that isn't one of Rekha's own making is never unpacked."""
    data = (older / AS_WRITTEN).read_bytes()
    at = data.index(b"PK\x01\x02") + 10  # how the first file is packed, in the list at the end
    for how in (99, zipfile.ZIP_DEFLATED):
        (older / AS_WRITTEN).write_bytes(data[:at] + bytes([how]) + data[at + 1 :])
        assert written.load(older) == {}
    edit(older, AGENTS, "\n## ", "\n## Ours\n\nOur words.\n\n## ")
    save(older)
    assert upgrade.preview(profile(older)).merged.keys() >= {AGENTS}


def test_a_file_rekha_no_longer_writes_and_the_team_changed_becomes_theirs(older):
    manifest = Manifest.load(older)
    manifest.files[GONE] = replace(manifest.files[GONE], kind="owned")
    manifest.save(older)
    (older / GONE).write_text("Old, and ours.\n")
    save(older)
    done = apply(older, keep_edits=True)
    assert f"{GONE}: {upgrade.NO_LONGER}" in map(str, done.upgrade.by_hand)
    assert (older / GONE).read_text() == "Old, and ours.\n" and GONE not in Manifest.load(older).files


def test_a_file_of_rekhas_that_stays_the_teams_is_named(older):
    (older / MAKEFILE).write_text((older / MAKEFILE).read_text() + "\nours:\n\ttrue\n")
    save(older)
    said = "\n".join(upgrade.page(upgrade.preview(profile(older), keep_edits=True)))
    assert f"yours stay, with what is new in them:\n- {MAKEFILE}" in said


def test_what_a_moved_file_needs_is_there_in_full(older):
    (older / TABS).rename(older / "frontend/src/app/Moved.tsx")
    save(older)
    done = apply(older)
    assert [p.path for p in done.upgrade.by_hand] == [TABS] and done.places
    assert "-// 0.1\n" in done.places.read_text()


def test_a_clone_of_the_last_commit_says_what_it_lacks(older, tmp_path):
    (older / AS_WRITTEN).unlink()
    save(older)
    edit(older, AGENTS, "\n## ", "\nOurs.\n\n## ")
    save(older)
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{older}", "short")
    with pytest.raises(change.ChangeError, match="git fetch --unshallow"):
        upgrade.preview(profile(tmp_path / "short"))


def test_told_to_stop_on_the_way_it_puts_every_file_back(older, monkeypatch):
    before, listened = files(older), signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(upgrade, "write_plan", lambda *_a, **_k: os.kill(os.getpid(), signal.SIGTERM))
    with pytest.raises(change.ChangeError, match="told to stop.*|every file is as it was"):
        apply(older)
    assert files(older) == before and signal.getsignal(signal.SIGTERM) is listened


def before_the_others(repo: Path) -> None:
    """As the Rekha that knew only Claude Code left it: no link to the skills."""
    (repo / SKILLS).unlink()
    manifest = Manifest.load(repo)
    manifest.remove(SKILLS)
    manifest.save(repo)
    save(repo)


def test_the_link_to_the_skills_comes_and_goes_whole(older, monkeypatch):
    before_the_others(older)
    with monkeypatch.context() as broken:
        broken.setattr(upgrade, "write_plan", lambda *_a, **_k: [][0])
        with pytest.raises(change.ChangeError, match="every file is as it was"):
            apply(older)
    assert not (older / SKILLS).is_symlink() and git(older, "status", "--porcelain") == ""
    apply(older)
    assert (older / SKILLS / "cleanup/SKILL.md").is_file() and (older / SKILLS).is_symlink()


def test_a_folder_of_the_teams_where_the_link_goes_is_said_first(older):
    before_the_others(older)
    (older / SKILLS / "ours").mkdir(parents=True)
    (older / SKILLS / "ours/SKILL.md").write_text("Ours.\n")
    save(older)
    with pytest.raises(change.ChangeError, match=r"\.agents/skills is a folder of yours.*\(\.claude/skills\)"):
        upgrade.preview(profile(older))


def test_a_manifest_left_at_the_older_version_is_work(todays, tmp_path):
    """A merge that took the older side of it: a render refuses the repo, so the upgrade has to put it right."""
    repo = tmp_path / "repo"
    shutil.copytree(todays, repo, symlinks=True)
    manifest = Manifest.load(repo)
    manifest.rekha_version = "0.1.0"
    manifest.save(repo)
    git(repo, "init", "-qb", "upgrade-rekha")
    save(repo)
    done = apply(repo)
    assert not done.upgrade.same and done.plan
    (repo / done.plan).unlink()
    render(profile(repo), repo)
    same_as(todays, repo)
