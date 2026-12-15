"""G1 (R054, the fourth review): `rekha identities` writes the project's repository, and the GitHub identities,
into .rekha/profile.json, where push.py's `repository` comes from (rendered to tools/guard/config.toml)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from rekha.cli import main
from rekha.profile import validate_profile
from tests.helpers import load


def profile_in(tmp_path: Path) -> Path:
    path = tmp_path / ".rekha" / "profile.json"
    path.parent.mkdir(parents=True)
    data = load("min-low.json")
    data.pop("identities", None)
    path.write_text(json.dumps(data, indent=2))
    return path


def identities(path: Path) -> dict:
    return json.loads(path.read_text()).get("identities", {})


def test_the_repository_is_written_and_the_profile_stays_valid(tmp_path, capsys):
    path = profile_in(tmp_path)
    assert main(["identities", "--profile", str(path), "--repository", "github.com/example/shop"]) == 0
    assert identities(path) == {"repository": "github.com/example/shop"}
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
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", url], check=True)
    assert main(["identities", "--profile", str(path), "--from-origin"]) == 0
    assert identities(path)["repository"].casefold() == "github.com/example/shop"


def test_an_origin_url_with_a_token_is_never_written_or_shown(tmp_path, capsys):
    path = profile_in(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    secret = "ghp_" + "x" * 36  # a made-up token
    subprocess.run(
        ["git", "-C", str(tmp_path), "remote", "add", "origin", f"https://{secret}@github.com/example/shop.git"],
        check=True,
    )
    assert main(["identities", "--profile", str(path), "--from-origin"]) == 0
    out = capsys.readouterr()
    assert identities(path)["repository"] == "github.com/example/shop"
    assert secret not in path.read_text() and secret not in out.out + out.err


@pytest.mark.parametrize("value", ["shop", "github.com/shop", "https://github.com/example/shop", "a b/c/d"])
def test_a_repository_that_isnt_host_owner_name_is_refused_with_the_fix(tmp_path, capsys, value):
    path = profile_in(tmp_path)
    before = path.read_text()
    assert main(["identities", "--profile", str(path), "--repository", value]) != 0
    assert "<host>/<owner>/<name>" in capsys.readouterr().err
    assert path.read_text() == before


def test_the_other_identities_are_kept_and_can_be_set(tmp_path):
    path = profile_in(tmp_path)
    args = ["identities", "--profile", str(path), "--owner", "shop-owner", "--owner-id", "4242"]
    assert main([*args, "--agent", "shop-agent"]) == 0
    assert main(["identities", "--profile", str(path), "--repository", "github.com/example/shop"]) == 0
    assert identities(path) == {
        "owner_github_login": "shop-owner",
        "owner_github_id": 4242,
        "agent_github_login": "shop-agent",
        "repository": "github.com/example/shop",
    }


def test_nothing_to_set_is_a_usage_error(tmp_path):
    assert main(["identities", "--profile", str(profile_in(tmp_path))]) != 0
