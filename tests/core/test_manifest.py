import json
import os

import pytest

from rekha.manifest import Drift, Entry, Manifest, ManifestError, sha256_bytes


def write(root, rel, data: bytes, mode=0o644):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, mode)
    return path


@pytest.fixture
def repo(tmp_path):
    m = Manifest()
    files = {
        "Makefile": (b"verify:\n", "owned", "644"),
        "tools/guard/hook.py": (b"print('x')\n", "owned", "755"),
        "AGENTS.md": (b"# Orders\n", "seeded", "644"),
    }
    for rel, (data, kind, mode) in files.items():
        write(tmp_path, rel, data, int(mode, 8))
        m.record(rel, kind, data, mode)
    data = b"skill\n"
    write(tmp_path, ".claude/skills/look/SKILL.md", data)
    m.record(
        ".claude/skills/look/SKILL.md",
        "vendored",
        data,
        "644",
        source="example.org/look-skill",
        commit="0123abc",
        license="Apache-2.0",
    )
    m.save(tmp_path)
    return tmp_path, m


def test_sha256_bytes():
    assert sha256_bytes(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_round_trip_is_stable(repo):
    root, m = repo
    first = (root / ".rekha/manifest.json").read_bytes()
    again = Manifest.load(root)
    assert again == m
    again.save(root)
    assert (root / ".rekha/manifest.json").read_bytes() == first


def test_file_format(repo):
    root, _ = repo
    text = (root / ".rekha/manifest.json").read_text()
    assert text.endswith("}\n") and not text.endswith("\n\n") and '\n  "files": {' in text
    data = json.loads(text)
    assert data["schema_version"] == 1
    assert list(data["files"]) == sorted(data["files"])
    assert data["files"]["Makefile"] == {"kind": "owned", "mode": "644", "sha256": sha256_bytes(b"verify:\n")}
    assert data["files"][".claude/skills/look/SKILL.md"]["license"] == "Apache-2.0"
    assert list(data["files"]["Makefile"]) == sorted(data["files"]["Makefile"])


def test_three_kinds_only():
    m = Manifest()
    with pytest.raises(ValueError):
        m.record("x", "borrowed", b"", "644")


def test_vendored_needs_source_commit_license():
    m = Manifest()
    with pytest.raises(ValueError, match="commit"):
        m.record("x", "vendored", b"", "644", source="example.org/x", license="MIT")
    with pytest.raises(ValueError, match="source"):
        m.record("x", "vendored", b"", "644", commit="abc", license="MIT")


def test_unknown_details_are_refused():
    with pytest.raises(ValueError, match="colour"):
        Manifest().record("x", "owned", b"", "644", colour="red")


@pytest.mark.parametrize("rel", ["../x", "/etc/x", "a\\b", "a//b", "./a", "", "a/", "a/../b", ".rekha/manifest.json"])
def test_paths_are_relative_posix_and_inside(rel):
    with pytest.raises(ValueError):
        Manifest().record(rel, "owned", b"", "644")


@pytest.mark.parametrize("mode", ["777", "64", "abc", "0644"])
def test_modes_are_644_or_755(mode):
    with pytest.raises(ValueError):
        Manifest().record("x", "owned", b"", mode)


def test_no_drift_when_untouched(repo):
    root, m = repo
    assert m.drift(root) == []


def test_drift_reports_changed_and_missing_owned_files(repo):
    root, m = repo
    (root / "Makefile").write_text("x")
    (root / "tools/guard/hook.py").unlink()
    assert m.drift(root) == [
        Drift("Makefile", "owned", "changed"),
        Drift("tools/guard/hook.py", "owned", "missing"),
    ]


def test_seeded_edits_are_not_drift(repo):
    root, m = repo
    (root / "AGENTS.md").write_text("ours")
    assert m.drift(root) == []
    (root / "AGENTS.md").unlink()
    assert m.drift(root) == []


def test_vendored_edits_are_drift(repo):
    root, m = repo
    (root / ".claude/skills/look/SKILL.md").write_text("changed")
    assert m.drift(root) == [Drift(".claude/skills/look/SKILL.md", "vendored", "changed")]


def test_mode_change_is_drift(repo):  # a hook losing its executable bit
    root, m = repo
    os.chmod(root / "tools/guard/hook.py", 0o644)
    assert m.drift(root) == [Drift("tools/guard/hook.py", "owned", "changed")]
    os.chmod(root / "tools/guard/hook.py", 0o755)
    os.chmod(root / "Makefile", 0o755)
    assert m.drift(root) == [Drift("Makefile", "owned", "changed")]


def test_group_write_bit_is_not_drift(repo):  # git keeps only the executable bit; umasks differ
    root, m = repo
    os.chmod(root / "Makefile", 0o664)
    assert m.drift(root) == []


def test_a_folder_where_a_file_was_is_drift(repo):
    root, m = repo
    (root / "Makefile").unlink()
    (root / "Makefile").mkdir()
    assert m.drift(root) == [Drift("Makefile", "owned", "missing")]


NEVER_WRITTEN = [
    ".rekha/profile.json",
    ".rekha/profile.draft.json",
    ".rekha/profile.draft.backup.json",
    ".rekha/Profile.json",  # the same file on a disk that ignores case
    ".REKHA/manifest.json",
    ".git/config",
    ".GIT/hooks/pre-push",
    ".Git/config",
    ".git./config",  # Windows drops trailing dots and spaces
    ".git /config",
    "vendor/tool/.git/config",
]


@pytest.mark.parametrize("rel", NEVER_WRITTEN)
def test_rekhas_own_files_and_gits_folder_are_never_recorded(rel):
    with pytest.raises(ValueError, match="never writes"):
        Manifest().record(rel, "owned", b"", "644")


@pytest.mark.parametrize("rel", ["a\nb", "a\x00b", "a\x7fb", "a\u200cb", ".g\u200cit/config", "a\u2028b"])
def test_paths_hold_no_control_or_invisible_characters(rel):
    with pytest.raises(ValueError, match="invisible"):
        Manifest().record(rel, "owned", b"", "644")


@pytest.mark.parametrize(
    "rel", [".gitignore", ".github/workflows/verify.yml", ".rekha/roles.toml", "docs/git/notes.md", "données/é.md"]
)
def test_ordinary_paths_are_recorded(rel):
    assert Manifest().record(rel, "owned", b"", "644").kind == "owned"


@pytest.mark.parametrize("rel", [".rekha/profile.json", ".git/config", "../x", "a\nb"])
def test_load_refuses_a_manifest_that_lists_a_path_rekha_never_writes(tmp_path, rel):
    entry = {"kind": "owned", "mode": "644", "sha256": sha256_bytes(b"")}
    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/manifest.json").write_text(json.dumps({"schema_version": 1, "files": {rel: entry}}))
    with pytest.raises(ManifestError, match="Fix: restore it from git, or delete it and re-render"):
        Manifest.load(tmp_path)


def test_the_manifest_is_an_ordinary_readable_file(repo):  # not 0600, which a container's user can't read
    root, m = repo
    m.save(root)
    assert (root / ".rekha/manifest.json").stat().st_mode & 0o777 == 0o644


def test_load_missing_manifest_is_empty(tmp_path):
    assert Manifest.load(tmp_path).files == {}


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"schema_version": 2, "files": {}}', '{"schema_version": 1, "files": {"x": {"kind": "borrowed"}}}'],
)
def test_load_refuses_a_manifest_it_cant_read(tmp_path, text):
    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/manifest.json").write_text(text)
    with pytest.raises(ManifestError):
        Manifest.load(tmp_path)


def test_decision_is_kept(tmp_path):
    m = Manifest()
    m.record("Makefile", "owned", b"x", "644", decision="0004")
    m.save(tmp_path)
    assert Manifest.load(tmp_path).files["Makefile"] == Entry("owned", sha256_bytes(b"x"), "644", decision="0004")


def test_remove_and_get(repo):
    _, m = repo
    assert m.get("Makefile") is not None
    m.remove("Makefile")
    assert m.get("Makefile") is None and "Makefile" not in m.files


# --- plan 08 T0: the profile's hash (T3 says what it covers and adds render-fresh) ---------------------------------


def test_profile_sha256_round_trips(tmp_path):
    m = Manifest()
    m.record("Makefile", "owned", b"x", "644")
    m.profile_sha256 = "a" * 64
    m.save(tmp_path)
    data = json.loads((tmp_path / ".rekha/manifest.json").read_text())
    assert data["profile_sha256"] == "a" * 64 and list(data) == ["files", "profile_sha256", "schema_version"]
    again = Manifest.load(tmp_path)
    assert again.profile_sha256 == "a" * 64 and again == m
    assert Manifest().profile_sha256 is None and "profile_sha256" not in Manifest().dumps()


@pytest.mark.parametrize("value", ["abc", 7, "A" * 64, None])
def test_a_bad_profile_sha256_is_refused(tmp_path, value):
    (tmp_path / ".rekha").mkdir()
    text = json.dumps({"schema_version": 1, "files": {}, "profile_sha256": value})
    (tmp_path / ".rekha/manifest.json").write_text(text)
    with pytest.raises(ManifestError, match="profile_sha256"):
        Manifest.load(tmp_path)


def test_an_unknown_top_level_key_is_refused(tmp_path):
    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/manifest.json").write_text(json.dumps({"schema_version": 1, "files": {}, "colour": "red"}))
    with pytest.raises(ManifestError, match="colour") as refused:
        Manifest.load(tmp_path)
    # a newer Rekha may have written the key: "delete it and re-render" alone would be the wrong advice
    assert "update the Rekha plugin" in str(refused.value)


def test_the_render_records_the_profile_hash_without_nevers_activated_and_modules(tmp_path):
    import hashlib

    from rekha.render import render
    from tests.helpers import FIXTURES, load, write_json

    data = load("full-high.json") | {"pack": "pack-mini"}
    path = write_json(tmp_path / "p.json", data)
    render(path, tmp_path / "out", rekha_root=FIXTURES)
    kept = {k: v for k, v in json.loads(path.read_text()).items() if k not in ("nevers", "activated", "modules")}
    canonical = json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert Manifest.load(tmp_path / "out").profile_sha256 == hashlib.sha256(canonical).hexdigest()


# --- plan 08 T3: the profile's hash is the one the repo's render-fresh check computes -------------------------------

# The owned files a never or an `activated` row may change without a re-render: `make rules` rebuilds the first two,
# and the never's check data, its planted test and the guard's entry are covered by the fingerprint, the derived
# compare and the registry test (plan 08 T3).
COVERED = ("tools/checks/", "backend/tests/rules/planted/", "tools/guard/config.toml", "docs/facts.md")


def owned_changes(before: dict, after: dict) -> list[str]:
    changed = []
    for dest in sorted(set(before) | set(after)):
        a, b = before.get(dest), after.get(dest)
        if (a is not None and a.kind != "owned") or (b is not None and b.kind != "owned"):
            continue
        if (a.data if a else None) != (b.data if b else None):
            changed.append(dest)
    return changed


def flips(data: dict) -> list[tuple[str, dict]]:
    """(the key, the profile with it changed) for every top-level key of a profile, and for each answer."""
    import copy

    out: list[tuple[str, dict]] = []

    def flip(key: str, edit) -> None:
        new = copy.deepcopy(data)
        edit(new)
        out.append((key, new))

    flip("rekha_version", lambda d: d.update(rekha_version="0.0.99"))
    flip("sources", lambda d: d.update(sources={"A1": "default"}))
    flip("strictness", lambda d: d.update(strictness="medium", answers=d["answers"] | {"B1": "medium"}))
    flip("versions", lambda d: d["versions"].update(django="4.2.0"))
    flip("limits", lambda d: d.update(limits={"question_budget": 7, "ci_rounds": 5}))
    flip("created", lambda d: d.update(created="2027-01-02"))
    flip(
        "identities",
        lambda d: d.update(
            identities={
                "owner_github_login": "shop-owner",
                "owner_github_id": 12,
                "agent_github_login": "shop-bot",
                "repository": "github.com/shop-owner/orders",
            }
        ),
    )
    flip(
        "nevers",
        lambda d: d["nevers"].append(
            {
                "id": f"R-NEVER-{len(d['nevers']) + 1}",
                "text": "Never promise a date",
                "capability": "prose-only",
                "reason": "wording",
            }
        ),
    )
    flip("nevers", lambda d: d["nevers"][0]["params"].update(pattern="pay_sdk"))
    flip("activated", lambda d: d.update(activated=[{"rule": "R-NEVER-3", "target": "orders", "decision": "0002"}]))
    flip("modules", lambda d: d["modules"].update(layers=[["reports"], ["orders", "payments", "stock"]]))
    flip("modules", lambda d: d["modules"].update(first_feature="take_order"))
    for qid, value in data["answers"].items():
        other = {True: False, False: True}.get(value) if isinstance(value, bool) else None
        if isinstance(value, str) and qid not in ("B1",):
            other = value + " changed" if qid in ("A0", "A1", "A3") else None
        if other is not None:
            flip(f"answers.{qid}", lambda d, q=qid, v=other: d["answers"].update({q: v}))
    return out


def test_every_profile_key_an_owned_file_reads_is_in_the_hash():
    """The split is proved, not trusted: a change to any key in the hash changes it; a change to a key left out
    (nevers, activated, modules) changes no owned file but the ones make rules and the never checks cover."""
    from rekha.shared import rules_tool
    from tests.render.planned import planned, profile_data

    tool = rules_tool()
    base = profile_data("full-high")
    before = planned(base)
    for key, data in flips(base):
        after = planned(data)
        changed = owned_changes(before, after)
        top = key.split(".", 1)[0]
        if top in tool.UNHASHED:
            assert tool.profile_sha256(data) == tool.profile_sha256(base), key
            uncovered = [c for c in changed if not c.startswith(COVERED)]
            assert not uncovered, f"{key} changes owned files the hash leaves out: {uncovered}"
        elif changed:
            assert tool.profile_sha256(data) != tool.profile_sha256(base), key
    # the flips reach what matters: owned files that read the strictness, the limits, the identities, an answer
    assert {"strictness", "limits", "identities", "answers.E4"} <= {
        k for k, d in flips(base) if owned_changes(before, planned(d))
    }


def test_the_render_and_the_repo_hash_the_profile_alike(tmp_path):
    from rekha.render import profile_sha256
    from rekha.shared import rules_tool
    from tests.helpers import load

    data = load("worst-case.json")
    assert profile_sha256(data) == rules_tool().profile_sha256(data)
    assert rules_tool().UNHASHED == ("nevers", "activated", "modules")
