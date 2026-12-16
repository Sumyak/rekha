import subprocess
from pathlib import Path

import pytest

from rekha.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_version(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "rekha 0.1.0"


def test_unknown_command_is_usage_error():
    assert main(["nope"]) == 2


def test_no_command_is_usage_error():
    assert main([]) == 2


def test_shim_says_how_to_install_uv(tmp_path):
    r = subprocess.run(
        ["/bin/sh", str(ROOT / "bin/rekha"), "--version"],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0
    assert "uv" in r.stderr and "https://docs.astral.sh/uv/" in r.stderr


def test_shim_runs_the_cli():
    r = subprocess.run(["/bin/sh", str(ROOT / "bin/rekha"), "--version"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "rekha 0.1.0"


def test_shim_is_executable():
    assert (ROOT / "bin/rekha").stat().st_mode & 0o111


# --- `rekha identities` (plan 08 T0; SQ18, R054) ---------------------------------------------------------------

IDENTITY_ARGS = [
    "--owner-login", "shop-owner",
    "--owner-id", "4242",
    "--agent-login", "shop-agent",
    "--repository", "github.com/example-shop/shop",
]  # fmt: skip


def profile_in(tmp_path: Path, **extra) -> Path:
    from tests.helpers import load, write_json

    return write_json(tmp_path / ".rekha" / "profile.json", load("full-high.json") | extra)


def test_identities_writes_the_four_fields_and_nothing_else(tmp_path, capsys):
    import json

    path = profile_in(tmp_path)
    before = json.loads(path.read_text())
    assert main(["identities", "--profile", str(path), *IDENTITY_ARGS]) == 0
    after = json.loads(path.read_text())
    assert after.pop("identities") == {
        "owner_github_login": "shop-owner",
        "owner_github_id": 4242,
        "agent_github_login": "shop-agent",
        "repository": "github.com/example-shop/shop",
    }
    before.pop("identities", None)
    assert after == before and list(after) == list(before)  # every other key as it was, in its place
    assert "identities" in capsys.readouterr().out
    # run again with new values: the four are replaced, nothing else moves
    again = [a.replace("shop-agent", "shop-bot") for a in IDENTITY_ARGS]
    assert main(["identities", "--profile", str(path), *again]) == 0
    assert json.loads(path.read_text())["identities"]["agent_github_login"] == "shop-bot"


def test_identities_stay_where_they_are_or_take_their_place_in_the_key_order(tmp_path):
    """ "Every other key keeps its value and its place" needs the block's own place held too: replaced where it
    is, or added where the profile's key order puts it, never moved."""
    import json

    from rekha.profile import KEY_ORDER
    from tests.helpers import load, write_json

    data = load("full-high.json")
    data.pop("identities", None)
    middle = {}
    for key, value in data.items():
        middle[key] = value
        if key == "strictness":  # a profile someone reordered by hand
            middle["identities"] = {"owner_github_login": "old-owner"}
    path = write_json(tmp_path / "a" / ".rekha" / "profile.json", middle)
    assert main(["identities", "--profile", str(path), *IDENTITY_ARGS]) == 0
    after = json.loads(path.read_text())
    assert list(after) == list(middle) and after["identities"]["owner_github_login"] == "shop-owner"

    path = write_json(tmp_path / "b" / ".rekha" / "profile.json", data)  # no identities yet
    assert main(["identities", "--profile", str(path), *IDENTITY_ARGS]) == 0
    placed = list(json.loads(path.read_text()))
    assert [k for k in placed if k != "identities"] == list(data)
    assert [k for k in placed if k in KEY_ORDER] == [k for k in KEY_ORDER if k in placed], placed


@pytest.mark.parametrize(
    "change,problem",
    [
        (("--owner-login", "bad_login"), "owner_github_login"),
        (("--owner-id", "0"), "owner_github_id"),
        (("--owner-id", "abc"), "owner-id"),
        (("--agent-login", "a b"), "agent_github_login"),
        (("--repository", "https://github.com/example-shop/shop"), "repository"),
        (("--repository", "github.com/example-shop"), "repository"),
        (("--repository", "github.com/a/b/c"), "repository"),
    ],
)
def test_identities_refuses_a_bad_value_and_writes_nothing(tmp_path, capsys, change, problem):
    path = profile_in(tmp_path)
    before = path.read_bytes()
    args = list(IDENTITY_ARGS)
    args[args.index(change[0]) + 1] = change[1]
    assert main(["identities", "--profile", str(path), *args]) in (1, 2)
    assert problem in capsys.readouterr().err
    assert path.read_bytes() == before


def test_identities_needs_all_four(tmp_path, capsys):
    path = profile_in(tmp_path)
    assert main(["identities", "--profile", str(path), *IDENTITY_ARGS[:6]]) == 2
    assert "--repository" in capsys.readouterr().err


def test_identities_refuses_a_profile_with_other_problems(tmp_path, capsys):
    path = profile_in(tmp_path, strictness="low")  # strictness must equal B1
    before = path.read_bytes()
    assert main(["identities", "--profile", str(path), *IDENTITY_ARGS]) == 1
    assert "strictness" in capsys.readouterr().err and path.read_bytes() == before


@pytest.mark.xfail(
    strict=True,
    reason="needs the guard-tighten lane's G1 (branch v0-04c-guard-tighten) merged: `identities.repository` in "
    "core/profile.schema.json and `repository` in tools/guard/config.toml. Remove this mark when it is.",
)
@pytest.mark.parametrize("with_remote", [True, False])
def test_the_repository_reaches_the_guards_config(tmp_path, with_remote):
    import tomllib

    from rekha.render import render
    from tests.pack.conftest import write_profile

    path = write_profile(tmp_path / "repo" / ".rekha" / "profile.json", "full-high")
    if with_remote:
        assert main(["identities", "--profile", str(path), *IDENTITY_ARGS]) == 0
    render(path, tmp_path / "repo")
    config = tomllib.loads((tmp_path / "repo/tools/guard/config.toml").read_text())
    assert config["repository"] == ("github.com/example-shop/shop" if with_remote else "")
