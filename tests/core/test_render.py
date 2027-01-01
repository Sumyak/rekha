import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from rekha.context import CONTEXT_KEYS, build_context, check_dest
from rekha.manifest import AS_WRITTEN, Drift, Manifest, sha256_bytes
from rekha.pack import PackError, load_pack
from rekha.profile import ProfileError, load_profile
from rekha.render import OwnedDrift, RenderError, RenderResult, render
from rekha.templating import md_code, md_escape, one_line, slug, tojson, toml_str
from rekha.unpack import ARCHIVE, LISTING, listed
from tests.helpers import FIXTURES, load, write_json

PACK = FIXTURES / "packs" / "pack-mini"


def profile_file(tmp_path: Path, base: str = "full-high.json", name: str = "profile.json", **answers) -> Path:
    data = load(base)
    data["pack"] = "pack-mini"
    data["answers"].update(answers)
    if "B1" in answers:
        data["strictness"] = answers["B1"]
    return write_json(tmp_path / "profiles" / name, data)


def render_to(out: Path, profile: Path | None = None, root: Path = FIXTURES, **kw) -> Path:
    profile = profile or profile_file(out.parent / f"{out.name}-in")
    render(profile, out, rekha_root=root, **kw)
    return out


def tree(out: Path) -> dict[str, bytes]:
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file()}


def tree_hash(out: Path) -> str:
    h = hashlib.sha256()
    for rel, data in tree(out).items():
        mode = (out / rel).stat().st_mode & 0o111
        h.update(f"{rel}\0{mode}\0".encode() + data + b"\0")
    return h.hexdigest()


def all_text(out: Path) -> str:
    """Every rendered text file (no hashes: not the manifest's, nor the tools listing's)."""
    texts = (data for rel, data in tree(out).items() if not rel.startswith(".rekha/") and rel != LISTING)
    return "\n".join(data.decode("utf-8", "replace") for data in texts)


def copy_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FIXTURES / "packs", root / "packs")
    shutil.copytree(FIXTURES / "adapters", root / "adapters")
    return root


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text() + text)


# --- the basics ---------------------------------------------------------------------------------


def test_render_is_deterministic(tmp_path):
    profile = profile_file(tmp_path)
    a = render_to(tmp_path / "a", profile)
    b = render_to(tmp_path / "b", profile)
    assert tree_hash(a) == tree_hash(b)
    assert tree(a) == tree(b)


def test_render_is_the_same_under_any_hash_seed(tmp_path):
    """Two fresh processes with different hash seeds (set and dict-of-set order) give the same bytes."""
    profile = profile_file(tmp_path)
    code = (
        "import sys; from pathlib import Path; from rekha.render import render; "
        "render(Path(sys.argv[1]), Path(sys.argv[2]), rekha_root=Path(sys.argv[3]))"
    )
    for seed in ("1", "2"):
        subprocess.run(
            [sys.executable, "-c", code, str(profile), str(tmp_path / seed), str(FIXTURES)],
            check=True,
            env=os.environ | {"PYTHONHASHSEED": seed},
        )
    assert tree(tmp_path / "1") == tree(tmp_path / "2") and tree_hash(tmp_path / "1") == tree_hash(tmp_path / "2")
    assert len(tree(tmp_path / "1")) > 20


def test_result_lists_what_was_written(tmp_path):
    result = render(profile_file(tmp_path), tmp_path / "out", rekha_root=FIXTURES)
    assert isinstance(result, RenderResult)
    assert result.written == sorted(result.written) and "Makefile" in result.written
    assert (result.kept_seeded, result.removed, result.drift, result.kept_edited) == ([], [], [], [])


def test_when_false_skips_a_file(tmp_path):
    out = render_to(tmp_path / "high")
    assert (out / "backend/jobs.py").exists()
    low = render_to(tmp_path / "low", profile_file(tmp_path, "min-low.json"))
    assert not (low / "backend/jobs.py").exists()


def test_copy_is_byte_for_byte_and_j2_is_rendered(tmp_path):
    out = render_to(tmp_path / "out")
    assert (out / "assets/logo.bin").read_bytes() == (PACK / "templates/logo.bin").read_bytes()
    assert (out / "Makefile").read_text() == '# Rendered for pilot, on pack-mini.\nverify:\n\t@echo "verify pilot"\n'


def test_for_each_writes_one_file_per_item(tmp_path):
    out = render_to(tmp_path / "out")
    for module in ("reports", "orders", "payments"):
        assert (out / f"backend/modules/{module}/api.py").read_text() == f'"""The public API of {module}."""\n'


def test_capability_template_once_and_planted_per_rule(tmp_path):
    out = render_to(tmp_path / "out")
    assert (out / "tools/checks/banned_api.toml").exists()
    assert (out / "backend/tests/rules/planted/r_never_1.py").exists()
    checks = tomllib.loads((out / "tools/checks/banned_api.toml").read_text())
    assert [i["rule"] for i in checks["instance"]] == [
        "R-CLOCK",
        "R-ENV",
        "R-STAGE",
        "R-LINKS",
        "R-PURE",
        "R-TODO",
        "R-NEVER-1",
    ]
    for rule in ("r_clock", "r_env", "r_stage", "r_links", "r_pure", "r_todo"):
        assert (out / f"backend/tests/rules/planted/{rule}.py").exists()


def test_default_check_file_name_writes_dashes_as_underscores(tmp_path):  # overview, "files.toml"
    out = render_to(tmp_path / "out")
    names = {p.name for p in (out / "tools/checks").iterdir()}
    assert {"banned_api.toml", "generated_paths.toml", "scoped_data.toml"} <= names
    pack = load_pack(FIXTURES, "pack-mini")
    assert check_dest(pack, "banned-api") == "tools/checks/banned_api.toml"
    assert check_dest(pack, "generated-path") == "tools/checks/generated_paths.toml"  # the pack's own dest


def test_capability_dest_and_planted_dest_can_be_set(tmp_path):
    out = render_to(tmp_path / "out")
    assert (out / "tools/checks/generated_paths.toml").exists()
    assert (out / "tests/planted/r_gen_path.py").read_text() == "# Planted violation for R-GEN (generated-path).\n"


def test_capability_without_instances_writes_nothing(tmp_path):
    out = render_to(tmp_path / "out", profile_file(tmp_path, "min-low.json"))
    assert not (out / "tools/checks/scoped_data.toml").exists()  # no organisations, no R-TENANT
    assert (render_to(tmp_path / "high") / "tools/checks/scoped_data.toml").exists()


def test_pending_rules_get_no_planted_violation_yet(tmp_path):  # SQ7
    out = render_to(tmp_path / "out")
    assert not (out / "backend/tests/rules/planted/r_never_2.py").exists()
    assert not (out / "backend/tests/rules/planted/r_append.py").exists()


# --- owned, seeded, vendored --------------------------------------------------------------------


def test_seeded_file_is_never_touched_again(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    (out / "AGENTS.md").write_text("ours")
    result = render(profile, out, rekha_root=FIXTURES)
    assert (out / "AGENTS.md").read_text() == "ours"
    assert "AGENTS.md" in result.kept_seeded and "AGENTS.md" not in result.written


def test_deleted_seeded_file_is_not_recreated(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    (out / "docs/product.md").unlink()
    render(profile, out, rekha_root=FIXTURES)
    assert not (out / "docs/product.md").exists()
    assert Manifest.load(out).get("docs/product.md") is not None


def test_a_seeded_file_already_there_is_left_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "AGENTS.md").write_text("written before Rekha")
    result = render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert (out / "AGENTS.md").read_text() == "written before Rekha"
    assert "AGENTS.md" in result.kept_seeded and Manifest.load(out).get("AGENTS.md") is None


def test_edited_owned_file_stops_the_render(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    before = (out / ".rekha/manifest.json").read_bytes()
    (out / "Makefile").write_text("x")
    (out / "AGENTS.md").unlink()
    with pytest.raises(OwnedDrift) as e:
        render(profile, out, rekha_root=FIXTURES)
    assert e.value.paths == ["Makefile"]  # CLI exit 3; --overwrite-owned regenerates
    assert e.value.drift == [Drift("Makefile", "owned", "changed")]
    assert "--keep-edits" in str(e.value) and "--overwrite-owned" in str(e.value)  # both ways on
    assert (out / "Makefile").read_text() == "x" and (out / ".rekha/manifest.json").read_bytes() == before
    result = render(profile, out, rekha_root=FIXTURES, overwrite_owned=True)
    assert (out / "Makefile").read_text().startswith("# Rendered for pilot")
    assert result.drift == [Drift("Makefile", "owned", "changed")] and Manifest.load(out).drift(out) == []


def test_missing_owned_file_is_drift_too(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    (out / "Makefile").unlink()
    with pytest.raises(OwnedDrift) as e:
        render(profile, out, rekha_root=FIXTURES)
    assert e.value.drift == [Drift("Makefile", "owned", "missing")]


def test_a_tool_that_is_gone_or_changed_is_written_again_without_a_word(tmp_path):
    """Its home is the archive; what is under tools/ is a copy (tests/core/test_toolbox.py)."""
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    was = (out / "tools/run.sh").read_bytes()
    for change in (Path.unlink, lambda path: path.write_text("changed")):
        change(out / "tools/run.sh")
        assert render(profile, out, rekha_root=FIXTURES).drift == []
        assert (out / "tools/run.sh").read_bytes() == was


def test_a_file_of_the_teams_where_a_tool_goes_is_drift(tmp_path):
    out = tmp_path / "out"
    (out / "tools").mkdir(parents=True)
    (out / "tools/run.sh").write_text("the team's own\n")
    with pytest.raises(OwnedDrift) as e:
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert e.value.paths == ["tools/run.sh"] and (out / "tools/run.sh").read_text() == "the team's own\n"


def test_an_unrecorded_file_where_an_owned_file_goes_is_drift(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "Makefile").write_text("the team's own Makefile\n")
    with pytest.raises(OwnedDrift) as e:
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert e.value.paths == ["Makefile"]
    assert (out / "Makefile").read_text() == "the team's own Makefile\n"


def test_owned_file_no_longer_produced_is_removed_and_reported(tmp_path):  # SQ10
    out = render_to(tmp_path / "out")
    assert (out / "backend/jobs.py").exists()
    result = render(profile_file(tmp_path, name="no-jobs.json", E4=False), out, rekha_root=FIXTURES)
    assert result.removed == ["backend/jobs.py"]
    assert not (out / "backend/jobs.py").exists() and Manifest.load(out).get("backend/jobs.py") is None


def test_an_edited_owned_file_no_longer_produced_is_drift(tmp_path):
    out = render_to(tmp_path / "out")
    (out / "backend/jobs.py").write_text("JOBS = ['ours']\n")
    with pytest.raises(OwnedDrift):
        render(profile_file(tmp_path, name="no-jobs.json", E4=False), out, rekha_root=FIXTURES)
    assert (out / "backend/jobs.py").exists()


def kept_edit(tmp_path) -> tuple[Path, Path]:
    """A repo whose team edited an owned file and said to keep it: `rekha render --keep-edits`."""
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    (out / "Makefile").write_text("the team's\n")
    result = render(profile, out, rekha_root=FIXTURES, keep_edits=True)
    assert result.kept_edited == ["Makefile"] and "Makefile" not in result.written and result.drift == []
    return profile, out


def test_an_edit_the_team_keeps_stays_through_later_renders(tmp_path):  # SQ10
    profile, out = kept_edit(tmp_path)
    assert Manifest.load(out).get("Makefile").edited == "yes"  # type: ignore[union-attr]
    assert Manifest.load(out).drift(out) == []
    result = render(profile, out, rekha_root=FIXTURES)  # no flag this time: it is remembered
    assert (out / "Makefile").read_text() == "the team's\n" and result.kept_edited == ["Makefile"]
    assert "Makefile" not in result.written and result.drift == []
    result = render(profile, out, rekha_root=FIXTURES, overwrite_owned=True)
    assert (out / "Makefile").read_text().startswith("# Rendered")
    assert Manifest.load(out).get("Makefile").edited is None  # type: ignore[union-attr]
    # --overwrite-owned drops the kept edit too, so it says so: never a silent loss.
    assert result.drift == [Drift("Makefile", "owned", "changed")] and result.kept_edited == []


def test_a_kept_edit_that_matches_the_render_is_just_written(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    m = Manifest.load(out)
    m.record("Makefile", "owned", (out / "Makefile").read_bytes(), "644", edited="yes")
    m.save(out)
    result = render(profile, out, rekha_root=FIXTURES)
    assert result.kept_edited == [] and "Makefile" in result.written


def test_a_kept_edit_changed_again_is_drift(tmp_path):
    profile, out = kept_edit(tmp_path)
    (out / "Makefile").write_text("the team's, then edited again\n")
    with pytest.raises(OwnedDrift) as e:
        render(profile, out, rekha_root=FIXTURES)
    assert e.value.paths == ["Makefile"]


def test_keep_edits_never_keeps_an_outside_file_or_a_missing_one(tmp_path):
    profile = profile_file(tmp_path)
    out = render_to(tmp_path / "out", profile)
    (out / ".claude/skills/look/SKILL.md").write_text("changed")
    (out / "Makefile").unlink()
    with pytest.raises(OwnedDrift) as e:
        render(profile, out, rekha_root=FIXTURES, keep_edits=True)
    assert sorted(e.value.paths) == [".claude/skills/look/SKILL.md", "Makefile"]


def test_vendored_tree_is_copied_with_source_commit_license(tmp_path):
    out = render_to(tmp_path / "out")
    m = Manifest.load(out)
    for rel in ("SKILL.md", "LICENSE", "notes.md.j2"):
        entry = m.get(f".claude/skills/look/{rel}")
        assert entry is not None and entry.kind == "vendored"
        assert (entry.source, entry.commit, entry.license) == ("example.org/look-skill", "0123abc", "Apache-2.0")
    assert (out / ".claude/skills/look/notes.md.j2").read_text() == "Kept as is: {{ not rendered }}\n"
    (out / ".claude/skills/look/SKILL.md").write_text("changed")
    with pytest.raises(OwnedDrift):
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)


def test_a_single_vendored_file_is_never_rendered_either(tmp_path):
    """An outside file is copied as it is, whatever its name: its text is not Rekha's template."""
    root = copy_root(tmp_path)
    append(
        root / "adapters/claude/files.toml",
        '\n[[file]]\nsrc = "vendor/look/notes.md.j2"\ndest = ".claude/skills/notes.md.j2"\nkind = "vendored"\n'
        'source = "example.org/look-skill"\ncommit = "0123abc"\nlicense = "Apache-2.0"\n',
    )
    out = render_to(tmp_path / "out", root=root)
    assert (out / ".claude/skills/notes.md.j2").read_text() == "Kept as is: {{ not rendered }}\n"
    assert Manifest.load(out).get(".claude/skills/notes.md.j2").kind == "vendored"  # type: ignore[union-attr]


def test_manifest_lists_every_written_file_and_nothing_else(tmp_path):
    out = render_to(tmp_path / "out")
    files = set(tree(out)) - {".rekha/manifest.json", AS_WRITTEN, LISTING, *listed(out)[1]}
    m = Manifest.load(out)
    assert set(m.files) == files
    for rel, entry in m.files.items():
        assert entry.sha256 == sha256_bytes((out / rel).read_bytes())


def test_modes_are_applied_and_recorded(tmp_path):  # mode "755" -> executable, manifest.mode
    out = render_to(tmp_path / "out")
    assert os.access(out / "tools/run.sh", os.X_OK) and not os.access(out / "Makefile", os.X_OK)
    m = Manifest.load(out)
    assert m.get("Makefile").mode == "644"  # type: ignore[union-attr]


def test_files_end_with_one_newline_and_use_lf(tmp_path):
    out = render_to(tmp_path / "out")
    copied = {"assets/logo.bin", ARCHIVE, AS_WRITTEN}
    for rel, data in tree(out).items():
        if rel in copied or not data:  # an empty file holds a folder open
            continue
        assert b"\r" not in data, rel
        assert data.endswith(b"\n") and not data.endswith(b"\n\n"), rel


# --- owner text and safety ----------------------------------------------------------------------


def test_owner_text_is_data(tmp_path):
    text = 'Shops "R" us {{ 7*7 }}\n# not a heading `x` <b>\\'
    data = load("full-high.json")
    data["pack"] = "pack-mini"
    data["answers"]["A1"] = text
    data["answers"]["A3"] = "Order → packed {% raw %}'\"\t"
    data["nevers"][0]["text"] = 'Never "call" {{ 7*7 }}\nthe provider # outside'
    out = render_to(tmp_path / "out", write_json(tmp_path / "p.json", data))
    product = (out / "docs/product.md").read_text()
    assert "{{ 7*7 }}" in product and "us 49" not in all_text(out)
    assert "\n\\# not a heading \\`x\\` \\<b>\\\\" in product
    tomllib.loads((out / "tools/checks/banned_api.toml").read_text())  # still parses
    settings = tomllib.loads((out / "config/settings.toml").read_text())
    assert settings["product"] == text and settings["first_flow"] == data["answers"]["A3"]
    assert json.loads((out / "config/settings.json").read_text())["product"] == text


BAD_DESTS = [
    "../x",
    "/etc/x",
    "a/../../x",
    ".rekha/manifest.json",
    ".rekha/profile.json",
    ".rekha/Profile.json",
    ".git/hooks/pre-push",
    ".GIT/hooks/pre-push",
    "backend/.git/config",
    "a\\b",
    "a\nb",
    "a\x00b",
]


@pytest.mark.parametrize("dest", BAD_DESTS)
def test_dest_stays_inside_out_dir(tmp_path, dest):
    root = copy_root(tmp_path)
    append(
        root / "packs/pack-mini/files.toml", f'\n[[file]]\nsrc = "templates/jobs.py.j2"\ndest = {json.dumps(dest)}\n'
    )
    with pytest.raises(RenderError, match="dest"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert not (tmp_path / "x").exists() and not (tmp_path / "out").exists()


def test_a_changed_manifest_cant_make_the_render_delete_the_profile_or_gits_files(tmp_path):
    out = tmp_path / "out"
    profile = write_json(out / ".rekha/profile.json", load("full-high.json") | {"pack": "pack-mini"})
    render(profile, out, rekha_root=FIXTURES)
    (out / ".git").mkdir()
    (out / ".git/config").write_text("[core]\n")
    path = out / ".rekha/manifest.json"
    for rel in (".rekha/profile.json", ".git/config"):
        data = json.loads(path.read_text())
        data["files"][rel] = {"kind": "owned", "mode": "644", "sha256": sha256_bytes((out / rel).read_bytes())}
        path.write_text(json.dumps(data))
        with pytest.raises(RenderError, match="never writes"):
            render(profile, out, rekha_root=FIXTURES)
        assert (out / rel).exists()


def test_a_symlinked_parent_is_refused(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / "backend").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(RenderError, match="symlink"):
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert list(elsewhere.iterdir()) == [] and not (out / "Makefile").exists()


def test_a_symlinked_rekha_folder_is_refused(tmp_path):  # the manifest would be read and written outside
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / ".rekha").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(RenderError, match="symlink"):
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert list(elsewhere.iterdir()) == [] and not (out / "Makefile").exists()


def test_a_symlinked_file_is_refused(tmp_path):
    target = tmp_path / "secret.txt"
    target.write_text("keep")
    out = tmp_path / "out"
    out.mkdir()
    (out / "Makefile").symlink_to(target)
    with pytest.raises(RenderError, match="symlink"):
        render(profile_file(tmp_path), out, rekha_root=FIXTURES)
    assert target.read_text() == "keep"


def linked(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A root whose pack writes one link, the profile, and where it was rendered."""
    root = copy_root(tmp_path)
    pack = root / "packs/pack-mini"
    (pack / "templates/link").write_text("../there")
    append(pack / "files.toml", '\n[[file]]\nsrc = "templates/link"\ndest = "a/link"\nkind = "owned"\nmode = "link"\n')
    profile = profile_file(tmp_path)
    return root, profile, render_to(tmp_path / "out", profile, root)


def test_a_link_is_written_held_and_removed(tmp_path):
    root, profile, out = linked(tmp_path)
    link = out / "a/link"
    assert os.readlink(link) == "../there"
    assert Manifest.load(out).files["a/link"].mode == "link"
    render_to(out, profile, root)  # nothing to do, and no complaint about a symlink
    link.unlink()
    link.write_text("../there")  # git's stand-in, where a computer can't make links
    render_to(out, profile, root)
    link.unlink()
    link.symlink_to("../elsewhere")
    with pytest.raises(OwnedDrift):
        render_to(out, profile, root)
    render_to(out, profile, root, overwrite_owned=True)
    assert os.readlink(link) == "../there"
    edited = (root / "packs/pack-mini/files.toml").read_text().split('\n[[file]]\nsrc = "templates/link"')[0]
    (root / "packs/pack-mini/files.toml").write_text(edited)
    render_to(out, profile, root)
    assert not link.is_symlink() and not (out / "a").exists()


def test_a_folder_of_the_teams_where_a_link_goes_stops_the_render(tmp_path):
    root, profile, _ = linked(tmp_path)
    (tmp_path / "theirs/a/link").mkdir(parents=True)
    (tmp_path / "theirs/a/link/own.md").write_text("theirs")
    with pytest.raises(RenderError, match="move what is in it"):
        render_to(tmp_path / "theirs", profile, root)
    assert (tmp_path / "theirs/a/link/own.md").read_text() == "theirs"


def test_where_links_are_refused_gits_stand_in_is_written(tmp_path, monkeypatch):
    def refuse(self, target):
        raise OSError("no links here")

    monkeypatch.setattr(Path, "symlink_to", refuse)
    root, profile, out = linked(tmp_path)
    assert (out / "a/link").read_text() == "../there" and not (out / "a/link").is_symlink()
    render_to(out, profile, root)


def test_an_out_dir_reached_through_a_symlink_is_fine(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    render(profile_file(tmp_path), tmp_path / "link", rekha_root=FIXTURES)
    assert (real / "Makefile").exists()


def test_src_must_stay_inside_its_layer(tmp_path):
    root = copy_root(tmp_path)
    (tmp_path / "outside.txt").write_text("x")
    append(root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "../../../outside.txt"\ndest = "x.txt"\n')
    with pytest.raises(RenderError, match="outside"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


def test_same_dest_from_two_layers_is_an_error(tmp_path):
    root = copy_root(tmp_path)
    append(root / "adapters/claude/files.toml", '\n[[file]]\nsrc = "templates/CLAUDE.md"\ndest = "Makefile"\n')
    with pytest.raises(RenderError, match="Makefile.*pack pack-mini.*adapter claude"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert not (tmp_path / "out").exists()


def test_same_dest_twice_in_one_layer_is_an_error(tmp_path):
    root = copy_root(tmp_path)
    append(root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "templates/jobs.py.j2"\ndest = "Makefile"\n')
    with pytest.raises(RenderError, match="Makefile"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


def test_undefined_template_variable_is_an_error_naming_the_template(tmp_path):
    root = copy_root(tmp_path)
    (root / "packs/pack-mini/templates/broken.j2").write_text("line one\n{{ answers.Z9 }}\n")
    append(root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "templates/broken.j2"\ndest = "broken.txt"\n')
    with pytest.raises(RenderError, match=r"pack pack-mini: templates/broken.j2(:2)?: .*Z9"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert not (tmp_path / "out").exists()  # rendered to memory first: nothing written


def test_template_syntax_error_names_the_template_and_line(tmp_path):
    root = copy_root(tmp_path)
    (root / "packs/pack-mini/templates/broken.j2").write_text("ok\n{% if %}\n")
    append(root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "templates/broken.j2"\ndest = "broken.txt"\n')
    with pytest.raises(RenderError, match="templates/broken.j2:2"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


def test_templates_are_sandboxed(tmp_path):
    root = copy_root(tmp_path)
    (root / "packs/pack-mini/templates/broken.j2").write_text("{{ answers.__class__.__mro__ }}\n")
    append(root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "templates/broken.j2"\ndest = "broken.txt"\n')
    with pytest.raises(RenderError, match="broken.j2"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


@pytest.mark.parametrize(
    "entry,message",
    [
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\nkind = "borrowed"', "kind"),
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\nmode = "777"', "mode"),
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\ncolour = "red"', "colour"),
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\nwhen = "flags.nope"', "nope"),
        ('src = "templates/nope.j2"\ndest = "a.py"', "nope.j2"),
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\nkind = "vendored"', "source"),
        ('src = "templates/jobs.py.j2"\ndest = "a.py"\nfor_each = "answers.A1"', "list"),
    ],
)
def test_bad_files_toml_entries_are_refused(tmp_path, entry, message):
    root = copy_root(tmp_path)
    append(root / "packs/pack-mini/files.toml", f"\n[[file]]\n{entry}\n")
    with pytest.raises(RenderError, match=message):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


def test_a_profile_with_problems_stops_before_anything_is_written(tmp_path):
    data = load("full-high.json") | {"pack": "pack-mini", "strictness": "low"}
    with pytest.raises(ProfileError):
        render(write_json(tmp_path / "p.json", data), tmp_path / "out", rekha_root=FIXTURES)
    assert not (tmp_path / "out").exists()


def test_a_pack_without_a_check_an_owners_never_needs_stops_the_render(tmp_path):
    root = copy_root(tmp_path)
    path = root / "packs/pack-mini/pack.toml"
    path.write_text(path.read_text().replace("[capabilities.pii-guard]\n", ""))
    with pytest.raises(PackError, match="pii-guard"):
        render(profile_file(tmp_path, "all-nevers.json"), tmp_path / "out", rekha_root=root)


def test_unknown_adapter_or_pack(tmp_path):
    data = load("full-high.json") | {"pack": "pack-mini", "adapters": ["nope"]}
    with pytest.raises(RenderError, match="adapter `nope`"):
        render(write_json(tmp_path / "p.json", data), tmp_path / "out", rekha_root=FIXTURES)
    data["adapters"] = ["codex"]  # hooks with no guard to run would refuse every call
    with pytest.raises(RenderError, match="add `claude`"):
        render(write_json(tmp_path / "r.json", data), tmp_path / "out", rekha_root=FIXTURES)
    with pytest.raises(PackError, match="no pack `django-vue`"):
        render(write_json(tmp_path / "q.json", data | {"pack": "django-vue"}), tmp_path / "out", rekha_root=FIXTURES)


def test_the_plugin_has_an_empty_claude_adapter_and_core_files():
    import rekha

    assert tomllib.loads((rekha.ROOT / "adapters/claude/files.toml").read_text())["schema_version"] == 1
    assert tomllib.loads((rekha.CORE / "files.toml").read_text())["schema_version"] == 1


# --- the context --------------------------------------------------------------------------------


def test_context_has_exactly_the_overview_keys():
    ctx = build_context(load_profile_for("full-high.json"), load_pack(FIXTURES, "pack-mini"))
    assert (
        set(ctx)
        == set(CONTEXT_KEYS)
        == {
            "profile",
            "answers",
            "product_name",
            "flags",
            "roles",
            "modules",
            "rules",
            "checks_by_capability",
            "derived",
            "versions",
            "limits",
            "created",
            "top_nevers",  # plan 08 T0 (T3's ordering)
            "images",  # plan 08 T0: pack.toml [images]
            "layout",  # where the stack keeps things (rekha/layout.py)
            "capabilities",  # what the pack can check
            "commands",  # its make targets
            "unchecked",  # the standard rules it can't check, or only in part
        }
    )


def load_profile_for(name: str):
    return load_profile(FIXTURES / "profiles" / name)


def test_context_values():
    ctx = build_context(load_profile_for("full-high.json"), load_pack(FIXTURES, "pack-mini"))
    assert ctx["answers"]["E8"] == "github-issue" and ctx["answers"]["F3"] == "aa"  # defaults filled
    assert ctx["answers"]["B5"] == ["orders.Receipt"]
    assert ctx["roles"] == ["owner", "staff", "customer"]
    assert ctx["modules"] == {
        "layers": [["reports"], ["orders", "payments"]],
        "critical": ["orders", "payments"],
        "first": "orders",
        "first_feature": "place_order",
        "first_roles": ["staff", "customer"],  # the roles the first flow (A3) names
        "first_roles_from": "flow",  # review: said on the spec page (named, flow or all)
        "first_flow": [],  # modules the owner confirmed take part in the first flow (R070)
        "first_flow_hints": [],  # modules the flow's words mention: hints only
        "nevers": {  # each module's nevers, for its spec page (R067)
            "reports": [],
            "orders": [
                {"id": "R-NEVER-2", "text": "Never change an order after it is packed"},
                {"id": "R-NEVER-3", "text": "Never send an order reminder after 9 pm"},
            ],
            "payments": [{"id": "R-NEVER-1", "text": "Never call the payment provider outside payments"}],
        },
    }
    assert ctx["flags"]["has_jobs"] is True and ctx["created"] == "2026-12-14"
    never = next(r for r in ctx["rules"] if r["id"] == "R-NEVER-1")
    assert never["slug"] == "r_never_1" and never["planted"] == ["backend/tests/rules/planted/r_never_1.py"]
    assert never["check"] == "a pattern search, generated from the profile"
    assert [i["rule"]["id"] for i in ctx["checks_by_capability"]["immutable-record"]] == ["R-APPEND", "R-NEVER-2"]
    assert ctx["derived"]["dep"]["cooldown_days"] == 7
    assert list(ctx["checks_by_capability"]) == sorted(ctx["checks_by_capability"])
    json.dumps(ctx)  # plain data only


# --- filters ------------------------------------------------------------------------------------


def test_toml_str_round_trips_any_text():
    for text in ['a "b" \\ c', "line\nnext\ttab", "\x00\x1f\x7f", "{{ 7*7 }}", "émoji ✓", "'''"]:
        assert tomllib.loads(f"x = {toml_str(text)}")["x"] == text


def test_tojson_keeps_unicode():
    assert tojson({"a": "→ ✓ <b>"}) == '{"a": "→ ✓ <b>"}'


def test_md_escape_blocks_structure_but_keeps_words():
    assert md_escape("# heading") == "\\# heading"
    assert md_escape("> quote\n- item\n1. first\n---\n```") == "\\> quote\n\\- item\n\\1. first\n\\---\n\\`\\`\\`"
    assert md_escape("a | b <i>x</i> `c`") == "a \\| b \\<i>x\\</i> \\`c\\`"
    assert md_escape("7*7 and a_b") == "7*7 and a_b"
    assert md_escape("  # indented") == "  \\# indented"


LINE_BREAKS = ["\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "]


def test_md_escape_treats_every_line_break_as_one():
    for sep in LINE_BREAKS:
        assert md_escape(f"a{sep}# heading{sep}- item") == "a\n\\# heading\n\\- item", repr(sep)
    assert md_escape("[ref]: https://example.org") == "\\[ref]: https://example.org"  # else the line vanishes
    assert md_escape("see [1] and a[i]") == "see [1] and a[i]"


def test_one_line_and_md_code_stay_on_one_line():
    for sep in ["\n", *LINE_BREAKS]:
        assert one_line(f"  a {sep}{sep} b{sep}") == "a b", repr(sep)
        assert md_code(f"a{sep}b") == "`a b`", repr(sep)
        assert len(md_code(["x", f"a{sep}`b"]).splitlines()) == 1, repr(sep)
    assert one_line("two  spaces\tand a tab") == "two spaces and a tab"


def test_tojson_text_is_also_a_toml_value_and_a_python_literal():
    for text in ['a "b" \\ c', "line\nnext\ttab", "\x00\x1f\x7f", "{{ 7*7 }}", "émoji ✓", " \x85", "'" * 3]:
        assert json.loads(tojson(text)) == text
        assert tomllib.loads(f"x = {tojson([text])}")["x"] == [text]
        assert ast.literal_eval(tojson([text, {"k": text}])) == [text, {"k": text}]


def test_slug():
    assert slug("R-NEVER-1") == "r_never_1" and slug("Données clés") == "donnees_cles"


def test_the_render_context_has_the_product_name():  # R027
    ctx = build_context(load_profile_for("full-high.json"), load_pack(FIXTURES, "pack-mini"))
    assert ctx["product_name"] == "Corner Shop Orders" == ctx["answers"]["A0"]


# --- plan 08 T0: entries may carry `role`; an entry a later task builds says which ---------------------------------


def test_an_entry_may_carry_a_role(tmp_path):
    root = copy_root(tmp_path)
    append(
        root / "packs/pack-mini/files.toml",
        '\n[[file]]\nsrc = "templates/jobs.py.j2"\ndest = "a.py"\nrole = "product"\n',
    )
    append(
        root / "packs/pack-mini/files.toml",
        '\n[[file]]\nsrc = "templates/jobs.py.j2"\ndest = "b.py"\nrole = "instruction"\n',
    )
    render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert (tmp_path / "out/a.py").is_file() and (tmp_path / "out/b.py").is_file()
    append(
        root / "packs/pack-mini/files.toml",
        '\n[[file]]\nsrc = "templates/jobs.py.j2"\ndest = "c.py"\nrole = "secret"\n',
    )
    with pytest.raises(RenderError, match="role"):
        render(profile_file(tmp_path), tmp_path / "out2", rekha_root=root)


def test_an_entry_a_later_task_builds_is_skipped_until_its_source_is_there(tmp_path):
    root = copy_root(tmp_path)
    append(
        root / "packs/pack-mini/files.toml",
        '\n[[file]]\nsrc = "templates/later.py"\ndest = "later.py"\nbuilt_by = "plan 08 T4"\n'
        '\n[[tree]]\nsrc = "later"\ndest = "tools/later"\nbuilt_by = "plan 06 T1"\n',
    )
    render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert not (tmp_path / "out/later.py").exists() and not (tmp_path / "out/tools/later").exists()
    (root / "packs/pack-mini/templates/later.py").write_text("x = 1\n")
    (root / "packs/pack-mini/later").mkdir()
    (root / "packs/pack-mini/later/run.py").write_text("y = 2\n")
    render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    assert (tmp_path / "out/later.py").read_text() == "x = 1\n" and (tmp_path / "out/tools/later/run.py").is_file()
    append(
        root / "packs/pack-mini/files.toml", '\n[[file]]\nsrc = "templates/nope.py"\ndest = "n.py"\nbuilt_by = "soon"\n'
    )
    with pytest.raises(RenderError, match="built_by"):  # it names a plan's task, so the stubs check can list it
        render(profile_file(tmp_path), tmp_path / "out3", rekha_root=root)


def test_every_registered_file_is_built():
    """The end of v0: the sample run's `stubs` step proves no Make target is a placeholder, and no `files.toml` entry
    waits for a later task (`built_by`), since a render skips such an entry without a word. Plan 09 moved to v0.1
    (R064), so none of its files is registered."""
    import rekha
    from tests.pack.conftest import built_later

    assert built_later() == set()
    for layer in ("core", "packs/django-react", "adapters/claude"):
        text = (rekha.ROOT / layer / "files.toml").read_text()
        assert not any(word in text for word in ("prod_reader", "prod_queries", "prod_views", "prodread")), layer


def test_a_registered_source_under_the_other_spelling_is_an_error_not_a_skip(tmp_path):
    """`x.py` registered and `x.py.j2` written (or the reverse) would be skipped for good, with nothing said."""
    root = copy_root(tmp_path)
    append(
        root / "packs/pack-mini/files.toml",
        '\n[[file]]\nsrc = "templates/later.py"\ndest = "later.py"\nbuilt_by = "plan 08 T4"\n'
        '\n[[file]]\nsrc = "templates/soon.md.j2"\ndest = "soon.md"\nbuilt_by = "plan 08 T2"\n',
    )
    (root / "packs/pack-mini/templates/later.py.j2").write_text("x = 1\n")
    with pytest.raises(RenderError, match=r"later\.py\.j2"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)
    (root / "packs/pack-mini/templates/later.py.j2").unlink()
    (root / "packs/pack-mini/templates/soon.md").write_text("soon\n")
    with pytest.raises(RenderError, match=r"soon\.md"):
        render(profile_file(tmp_path), tmp_path / "out", rekha_root=root)


def test_the_shared_scripts_are_rendered(tmp_path):
    import rekha

    core = tomllib.loads((rekha.CORE / "files.toml").read_text())
    rules = next(e for e in core["file"] if e["dest"] == "tools/rules.py")
    assert (rules["kind"], rules["mode"], "built_by" in rules) == ("owned", "755", False)
    pack = tomllib.loads((rekha.ROOT / "packs/django-react/files.toml").read_text())
    stack = next(e for e in pack["file"] if e["dest"] == "tools/context_stack.py")
    assert stack["kind"] == "owned" and "built_by" not in stack
