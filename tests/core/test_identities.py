"""G1 (R054, the fourth review): `rekha identities` writes the project's repository, with the GitHub identities,
into .rekha/profile.json, where push.py's `repository` comes from (rendered to tools/guard/config.toml). All four
values every time (plan 08 T0's flags); `--from-origin` stands in for `--repository`. The four-field contract
itself (nothing else written, the block's place, a missing flag) is held in test_cli.py."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from rekha.cli import main
from rekha.profile import validate_profile
from tests.helpers import load

THE_OTHER_THREE = ["--owner-login", "shop-owner", "--owner-id", "4242", "--agent-login", "shop-agent"]


def profile_in(tmp_path: Path) -> Path:
    path = tmp_path / ".rekha" / "profile.json"
    path.parent.mkdir(parents=True)
    data = load("min-low.json")
    data.pop("identities", None)
    path.write_text(json.dumps(data, indent=2))
    return path


def identities(path: Path) -> dict:
    return json.loads(path.read_text()).get("identities", {})


def with_origin(tmp_path: Path, url: str) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", url], check=True)


def test_the_repository_is_written_and_the_profile_stays_valid(tmp_path, capsys):
    path = profile_in(tmp_path)
    args = ["identities", "--profile", str(path), *THE_OTHER_THREE, "--repository", "github.com/example/shop"]
    assert main(args) == 0
    assert identities(path) == {
        "owner_github_login": "shop-owner",
        "owner_github_id": 4242,
        "agent_github_login": "shop-agent",
        "repository": "github.com/example/shop",
    }
    assert validate_profile(json.loads(path.read_text())) == []
    assert "rekha render" in capsys.readouterr().out  # the guard's config.toml takes it on the next render


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/example/shop.git",
        "https://github.com/Example/shop",
        "git@github.com:example/shop.git",
        "ssh://git@github.com/example/shop.git",
    ],
)
def test_the_repository_can_come_from_origin(tmp_path, url):
    path = profile_in(tmp_path)
    with_origin(tmp_path, url)
    assert main(["identities", "--profile", str(path), *THE_OTHER_THREE, "--from-origin"]) == 0
    found = identities(path)
    assert found["repository"].casefold() == "github.com/example/shop"
    assert found["owner_github_login"] == "shop-owner" and found["agent_github_login"] == "shop-agent"


def test_an_origin_url_with_a_token_is_never_written_or_shown(tmp_path, capsys):
    path = profile_in(tmp_path)
    secret = "ghp_" + "x" * 36  # a made-up token
    with_origin(tmp_path, f"https://{secret}@github.com/example/shop.git")
    assert main(["identities", "--profile", str(path), *THE_OTHER_THREE, "--from-origin"]) == 0
    out = capsys.readouterr()
    assert identities(path)["repository"] == "github.com/example/shop"
    assert secret not in path.read_text() and secret not in out.out + out.err


@pytest.mark.parametrize("value", ["shop", "github.com/shop", "https://github.com/example/shop", "a b/c/d"])
def test_a_repository_that_isnt_host_owner_name_is_refused_with_the_fix(tmp_path, capsys, value):
    path = profile_in(tmp_path)
    before = path.read_text()
    assert main(["identities", "--profile", str(path), *THE_OTHER_THREE, "--repository", value]) == 1
    err = capsys.readouterr().err
    assert "identities.repository" in err and "<host>/<owner>/<name>" in err
    assert path.read_text() == before


def test_from_origin_with_no_origin_is_refused_and_writes_nothing(tmp_path, capsys):
    path = profile_in(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    before = path.read_text()
    assert main(["identities", "--profile", str(path), *THE_OTHER_THREE, "--from-origin"]) == 1
    err = capsys.readouterr().err
    assert "no `origin` remote" in err and "--repository" in err and "Traceback" not in err
    assert path.read_text() == before


def test_an_origin_that_isnt_a_repository_is_refused_and_writes_nothing(tmp_path, capsys):
    path = profile_in(tmp_path)
    with_origin(tmp_path, "/srv/git/shop.git")  # a local path: no host, no owner
    before = path.read_text()
    assert main(["identities", "--profile", str(path), *THE_OTHER_THREE, "--from-origin"]) == 1
    assert "<host>/<owner>/<name>" in capsys.readouterr().err
    assert path.read_text() == before


def test_the_repository_is_given_one_way_only(tmp_path, capsys):
    path = profile_in(tmp_path)
    with_origin(tmp_path, "https://github.com/example/shop.git")
    before = path.read_text()
    both = [*THE_OTHER_THREE, "--repository", "github.com/example/shop", "--from-origin"]
    assert main(["identities", "--profile", str(path), *both]) == 2
    assert "not allowed with" in capsys.readouterr().err
    assert path.read_text() == before
