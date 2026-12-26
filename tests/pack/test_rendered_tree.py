"""Every rendered file is well-formed, for both fixture profiles and an odd one (six roles,
multi-word names), checked without installing anything: Python compiles, passes ruff's lint and
format with the repo's own settings, TOML and JSON parse, and every make target expands. A template
that only breaks for some answers (a Jinja block that leaves an unused import, a role name that
isn't an identifier) fails here, not in the slow sample run."""

import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from rekha.render import render
from tests.pack.conftest import SIX_ROLES, make_targets, write_profile


@pytest.fixture(params=["min-low", "full-high", "odd"])
def any_repo(request, rendered, odd) -> Path:
    return odd if request.param == "odd" else rendered(request.param)


def files(repo: Path, suffix: str) -> list[Path]:
    return [p for p in repo.rglob(f"*{suffix}") if ".venv" not in p.parts and "node_modules" not in p.parts]


def test_python_compiles(any_repo):
    for path in files(any_repo, ".py"):
        compile(path.read_text(), str(path), "exec")


def test_python_passes_ruff_with_the_repos_own_settings(any_repo):
    for args in (["check"], ["format", "--check"]):
        done = subprocess.run(
            [sys.executable, "-m", "ruff", *args, "--no-cache", "."], cwd=any_repo, text=True, capture_output=True
        )
        assert done.returncode == 0, done.stdout + done.stderr


def test_the_tools_pass_the_type_check(any_repo):
    """The repo's own `make verify` leaves them out: they are Rekha's, so they are checked here."""
    settings = {
        "include": ["tools"],
        "pythonVersion": "3.13",
        "typeCheckingMode": "standard",
        "extraPaths": ["backend"],
    }
    (any_repo / "pyrightconfig.json").write_text(json.dumps(settings))
    try:
        cmd = [sys.executable, "-m", "pyright", "--pythonpath", sys.executable]
        done = subprocess.run(cmd, cwd=any_repo, text=True, capture_output=True)
    finally:
        (any_repo / "pyrightconfig.json").unlink()
    assert done.returncode == 0, done.stdout


def test_toml_and_json_parse(any_repo):
    for path in files(any_repo, ".toml"):
        tomllib.loads(path.read_text())
    for path in files(any_repo, ".json"):
        json.loads(path.read_text())


def test_every_make_target_expands(any_repo):
    # plan 08 T0's targets take MODULES, KIND, STEPS, RULE, TARGET and DECISION too; decision-ask takes ID
    vars_ = ["NAME=x", "MODULE=x", "ROLES=a", "ECO=pypi", "MODULES=x", "KIND=later", "RULE=R-X", "TARGET=x"]
    vars_ += ["STEPS=x.y", "DECISION=0001", "ID=0001", "PR=12"]
    for target in make_targets(any_repo):
        done = subprocess.run(["make", "-n", target, *vars_], cwd=any_repo, text=True, capture_output=True)
        assert done.returncode == 0, (target, done.stderr)


def test_six_roles_give_six_enum_members_and_six_screen_lists(odd):
    roles = (odd / "backend/modules/accounts/roles.py").read_text()
    members = re.findall(r"^    ([A-Z0-9_]+) = \"([a-z0-9_]+)\"$", roles, re.M)
    assert members == [(r.upper(), r) for r in SIX_ROLES]
    assert list(json.loads((odd / "backend/modules/accounts/role_screens.json").read_text())) == SIX_ROLES
    tree = ast.parse(roles)
    assert any(isinstance(n, ast.ClassDef) and n.name == "Role" for n in tree.body)


def test_multi_word_modules_are_registered_everywhere(odd):
    settings = (odd / "backend/config/settings/base.py").read_text()
    for name in ("reports", "orders", "payments", "order_items", "stock_levels"):
        assert f'"modules.{name}",' in settings
        assert (odd / f"backend/modules/{name}/api.py").is_file() and (odd / f"docs/spec/{name}.md").is_file()
    api = (odd / "backend/config/api.py").read_text()
    assert 'api.add_router("/order_items/place_order", "modules.order_items.place_order.endpoint.router")' in api


def test_every_repo_carries_the_notices_for_the_outside_work_in_it(any_repo):
    """SQ15: NOTICE.md is always rendered, and it credits exactly the skills copied into this repo."""
    assert (any_repo / "NOTICE.md").is_file()
    notice = (any_repo / "NOTICE.md").read_text()
    manifest = json.loads((any_repo / ".rekha/manifest.json").read_text())["files"]
    assert manifest["NOTICE.md"]["kind"] == "owned"  # it names the commits Rekha copied, so Rekha keeps it right
    copied = {p.split("/")[2] for p, f in manifest.items() if f["kind"] == "vendored"}
    assert set(re.findall(r"^- Copied unchanged into `\.claude/skills/([^/`]+)/`", notice, re.M)) == copied
    for path in re.findall(r"`(\.claude/skills/[^`<]+)`", notice):
        assert (any_repo / path).exists(), f"NOTICE.md names {path}, which isn't in the repo"
    assert "\n\n\n" not in notice and notice.endswith("\n")


def test_a_teams_own_notices_are_never_drift(tmp_path):
    """NOTICE.md is Rekha's, and a line added to it is a hand edit. It says where a team writes its own instead."""
    out = tmp_path / "repo"
    path = write_profile(out / ".rekha" / "profile.json", "min-low")
    render(path, out)
    assert "`THIRD_PARTY_NOTICES.md`, beside it, which Rekha never touches" in (out / "NOTICE.md").read_text()
    (out / "THIRD_PARTY_NOTICES.md").write_text("# Ours\n")
    again = render(path, out)
    assert again.drift == [] and again.removed == []
    assert (out / "THIRD_PARTY_NOTICES.md").read_text() == "# Ours\n"
