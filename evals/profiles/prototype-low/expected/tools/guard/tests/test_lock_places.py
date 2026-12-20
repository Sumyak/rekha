"""R086: where a lockfile takes its packages from. A pull request that points one at a place main doesn't use is
caught by main's ci.py, before `make setup` installs and runs what is there: a matching hash proves nothing then,
for the pull request wrote that too."""

from __future__ import annotations

from pathlib import Path

import pytest

from guard import lock_places
from guard.tests.test_ci import TESTS_BODY, _commit, _write, make_repo, repo, run_ci  # noqa: F401 - fixtures

UV = """\
version = 1

[[package]]
name = "django"
version = "5.2"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.pythonhosted.org/packages/a/django-5.2.tar.gz", hash = "sha256:aa", size = 1 }
wheels = [
    { url = "https://files.pythonhosted.org/packages/b/django-5.2-py3-none-any.whl", hash = "sha256:bb", size = 1 },
]

[[package]]
name = "shop"
version = "0.1.0"
source = { virtual = "." }
"""
WHEEL = "https://files.pythonhosted.org/packages/b/"
PNPM = """\
---
lockfileVersion: '9.0'

importers:

  .:
    configDependencies: {}

packages:

  '@scope/a@1.0.0(react@19.0.0)':
    resolution: {integrity: sha512-AAaa+/09==}
    engines: {node: '>=18', npm: ^9 || >=10}
    cpu: [arm64]

  b@1.0.0:
    resolution: {integrity: sha512-BBbb==}
"""
GOOD = "resolution: {integrity: sha512-BBbb==}"
EVIL = "https://evil.example"


def uv(before: str, after: str) -> set[str]:
    assert before in UV
    return lock_places.added("uv.lock", UV.encode(), UV.replace(before, after).encode())


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (WHEEL, f"{EVIL}/packages/b/"),
        (WHEEL, "https://files.pythonhosted.org@evil.example/b/"),
        (WHEEL, "https://files.pythonhosted.org.evil.example/b/"),
        (WHEEL, "https://files.pythonhosted.org\\\\@evil.example/b/"),
        (WHEEL, "http://files.pythonhosted.org/packages/b/"),
        (WHEEL, "https://files.pythonhosted.org:8443/packages/b/"),
        ('{ url = "' + WHEEL, '{ path = "' + "wheels/"),
        ("https://pypi.org/simple", "https://pypi.org/another"),
        ("https://pypi.org/simple", f"{EVIL}/simple"),
        ('{ registry = "https://pypi.org/simple" }', '{ git = "ssh://git@evil.example/django?rev=1#abc" }'),
        ('{ registry = "https://pypi.org/simple" }', '{ directory = "vendored/django" }'),
        ('{ virtual = "." }', '{ editable = "../elsewhere" }'),
        ("version = 1\n", f'version = 1\nmore = ["{EVIL}/x"]\n'),
        ("version = 1\n", "version = \n"),
    ],
)
def test_a_new_place_in_uv_lock_is_seen(before, after):
    assert uv(before, after)


def test_a_newer_version_from_the_same_places_is_nothing_new():
    assert uv("5.2", "5.2.1") == set()
    assert lock_places.added("uv.lock", None, UV.encode()) == set()  # the first lockfile: uv's own index
    theirs = UV.replace("https://pypi.org/simple", f"{EVIL}/simple")
    assert lock_places.added("uv.lock", theirs.encode(), theirs.replace("5.2", "6.0").encode()) == set()
    assert lock_places.added("uv.lock", UV.encode(), b"\xff\xfe") and lock_places.added("uv.lock", b"", None)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (GOOD, f"resolution: {{integrity: sha512-BBbb==, tarball: {EVIL}/b.tgz}}"),
        (GOOD, f"resolution: {{tarball: {EVIL}/b.tgz}}"),
        (GOOD, f"resolution: {{commit: abc, repo: {EVIL}/b.git, type: git}}"),
        (GOOD, "resolution: {commit: abc, repo: git@evil.example:b.git, type: git}"),
        (GOOD, "resolution: {directory: vendored/b, type: directory}"),
        (GOOD, f"resolution:\n      integrity: sha512-BBbb==\n      tarball: {EVIL}/b.tgz"),
        (GOOD, f"'resolution': {{tarball: {EVIL}/b.tgz}}"),
        (GOOD, f'"\\x72esolution": {{tarball: "{EVIL}/b.tgz"}}'),
        (GOOD, f"<<: {{resolution: {{tarball: {EVIL}/b.tgz}}}}"),
        (GOOD, "<<: *other"),
        (GOOD, "resolution: *other"),
        (GOOD, f"deprecated: gone\r    resolution: {{tarball: {EVIL}/b.tgz}}"),
        (GOOD, f"deprecated: gone\u2028    resolution: {{tarball: {EVIL}/b.tgz}}"),
        (GOOD, f"deprecated: &a {{resolution: {{tarball: {EVIL}/b.tgz}}}}"),
        (GOOD, f"deprecated: |-\n      gone\n    resolution: {{tarball: {EVIL}/b.tgz}}"),
        (GOOD, f"x: {{y: a'b, c: 'd}}\n    deprecated: |-\n      ', resolution: {{tarball: {EVIL}/b.tgz}}}}"),
        (GOOD, f'x: {{y: "\n    deprecated: |-\n      ", resolution: {{tarball: {EVIL}/b.tgz}}}}'),
        ("  b@1.0.0:", f"  b@{EVIL}/b.tgz:"),
        ("    configDependencies: {}", "    dependencies:\n      b:\n        version: link:../b"),
        ("    configDependencies: {}", "    dependencies:\n      b:\n        version: 'file:../b.tgz'"),
    ],
)
def test_a_new_place_in_pnpm_lock_is_seen(before, after):
    assert before in PNPM
    assert lock_places.added("pnpm-lock.yaml", PNPM.encode(), PNPM.replace(before, after).encode())


def test_what_pnpm_writes_of_itself_is_nothing_new():
    more = """\

  c-resolution@2.0.0:
    resolution: {integrity: sha512-CCcc==}
    deprecated: This isn't kept; see https://example.org/why, or use the "new" one {really}
    hasBin: true

  d@2.0.0:
    resolution: {integrity: sha512-DDdd==}
    deprecated: |-
      Gone.

      See https://example.org/resolution: the end
    peerDependencies:
      react: '*'
      '@types/react': ^18.0.0 || ^19.0.0
    os: ['!win32', linux]
"""
    assert lock_places.added("pnpm-lock.yaml", PNPM.encode(), (PNPM + more).encode()) == set()
    assert lock_places.added("pnpm-lock.yaml", None, PNPM.encode()) == set()
    tarball = PNPM.replace(GOOD, "resolution: {integrity: sha512-BBbb==, tarball: https://npm.example/b.tgz}")
    assert lock_places.added("pnpm-lock.yaml", tarball.encode(), tarball.replace("b.tgz", "c.tgz").encode()) == set()


@pytest.fixture
def locked(repo: Path, capsys) -> Path:  # noqa: F811
    from guard.tests.helpers import git

    git(repo, "switch", "-q", "main")
    _write(repo, "uv.lock", UV)
    _commit(repo, "the lockfile")
    git(repo, "switch", "-q", "-C", "work")
    return repo


@pytest.mark.parametrize("rel", ["uv.lock", "UV.lock", "tools/mine/uv.lock"])
def test_ci_refuses_a_place_main_doesnt_use_and_says_it(rel, locked, capsys):
    (locked / "uv.lock").unlink() if rel == "UV.lock" else None
    _write(locked, rel, UV.replace(WHEEL, f"{EVIL}/b/"))
    _commit(locked, "newer")
    code, out, _ = run_ci(locked, TESTS_BODY.format(tests="None"), capsys=capsys)
    assert code == 1 and "R-LOCK broken in " in out and EVIL in out and "make add-dep" in out


def test_a_newer_version_passes_ci_and_a_link_doesnt(locked, capsys):
    _write(locked, "uv.lock", UV.replace("5.2", "5.2.1"))
    _commit(locked, "newer")
    assert run_ci(locked, TESTS_BODY.format(tests="None"), capsys=capsys)[0] == 0
    (locked / "uv.lock").unlink()
    (locked / "uv.lock").symlink_to("other.lock")
    _commit(locked, "a link")
    assert "R-LOCK broken in " in run_ci(locked, TESTS_BODY.format(tests="None"), capsys=capsys)[1]


def test_a_decision_the_pull_request_adds_may_name_the_place(locked, capsys):
    _write(locked, "uv.lock", UV.replace("https://pypi.org/simple", f"{EVIL}/simple"))
    text = '# 0009 · Ours\n- Date: 2026-12-20\n- The owner\'s words: "yes"\n- What changed: packages from {}\n'
    for named, code in (("there", 1), (f"{EVIL}/simpler", 1), (f"`{EVIL}/simple`", 0)):
        _write(locked, "docs/decisions/0009-ours.md", text.format(named))
        _commit(locked, "ours")
        body = TESTS_BODY.format(tests="None").replace("## Decision\nNone", "## Decision\n0009")
        assert run_ci(locked, body, capsys=capsys)[0] == code, named
