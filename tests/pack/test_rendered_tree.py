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
from tests.helpers import load
from tests.pack.conftest import make_targets, pack_versions

SIX_ROLES = ["shop_owner", "staff", "customer", "driver2", "area_manager", "auditor"]


@pytest.fixture(scope="module")
def odd(tmp_path_factory) -> Path:
    data = load("full-high.json")
    data["answers"]["A2"] = SIX_ROLES
    data["modules"] = {  # the fixture's nevers name orders and payments, so they stay
        "layers": [["reports"], ["orders", "payments"], ["order_items", "stock_levels"]],
        "first": "order_items",
        "first_feature": "place_order",
    }
    data["versions"] = pack_versions()
    out = tmp_path_factory.mktemp("odd") / "shop (odd) 2"
    (out / ".rekha").mkdir(parents=True)
    (out / ".rekha/profile.json").write_text(json.dumps(data))
    render(out / ".rekha/profile.json", out)
    return out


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


def test_toml_and_json_parse(any_repo):
    for path in files(any_repo, ".toml"):
        tomllib.loads(path.read_text())
    for path in files(any_repo, ".json"):
        json.loads(path.read_text())


def test_every_make_target_expands(any_repo):
    vars_ = ["NAME=x", "MODULE=x", "ROLES=a", "ECO=pypi"]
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
