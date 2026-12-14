"""Plan 03 T3: the boundary check (R-LAYERS, R-AI's import half and the owner's "never import across a
line" rules), built from architecture/layers.toml, and the rendered test that keeps the layer map,
the module folders, INSTALLED_APPS, the contracts and the frontend's zones in step. The checks need
import-linter and the frontend's ESLint, so most run in an installed repo (the sample tests)."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, in_repo, planting
from tests.pack.conftest import load_tool, render_variant

DATA = "tools/checks/boundary.toml"
NEVER = {
    "id": "R-NEVER-5",
    "text": "Reports never import payments",
    "capability": "boundary",
    "params": {"from": "reports", "to": "payments"},
}


def instances(repo: Path) -> list[dict]:
    return tomllib.loads((repo / DATA).read_text())["instance"]


def broken(done, rule: str) -> list[str]:
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def boundary_check(repo: Path, *args: str):
    return in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "boundary", *args)


# --- the data and the contracts (no installs) -------------------------------------------------------------


def test_full_high_has_the_layer_and_provider_rules(rendered):
    kinds = [(i["rule"], i["kind"]) for i in instances(rendered("full-high"))]
    assert kinds == [
        ("R-LAYERS", "layers"),
        ("R-LAYERS", "public-api"),
        ("R-LAYERS", "frontend"),
        ("R-LAYERS", "barrel"),
        ("R-AI", "providers"),
    ]
    providers = instances(rendered("full-high"))[-1]["packages"]
    assert "anthropic" in providers and "openai" in providers and "google" not in providers


def test_r_layers_absent_at_low_but_layers_toml_still_written(rendered):
    repo = rendered("min-low")
    assert not (repo / DATA).exists() and not (repo / "backend/tests/rules/planted/r_layers.py").exists()
    assert tomllib.loads((repo / "architecture/layers.toml").read_text())["layers"] == [
        ["stock"],
        ["accounts"],
        ["core"],
    ]
    assert (repo / "backend/tests/architecture/test_layers_match.py").is_file()


def test_the_contracts_come_from_layers_toml_not_the_profile(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    layers = repo / "architecture/layers.toml"
    layers.write_text(layers.read_text().replace('[["reports"], ', '[["reports"], ["billing"], '))
    (repo / "backend/modules/billing").mkdir()
    (repo / "backend/modules/billing/__init__.py").write_text("")
    tool = load_tool("tools/checks/boundary.py")
    config = tool.contracts([{"rule": "R-LAYERS", "kind": "layers"}], repo)
    assert "    reports\n    billing\n    orders | payments\n    accounts\n    ai\n    core\n" in config
    assert json.loads((repo / ".rekha/profile.json").read_text())["modules"]["layers"][0] == ["reports"]


def test_public_api_lets_config_name_endpoints_and_leaves_migrations_alone(rendered):
    tool = load_tool("tools/checks/boundary.py")
    config = tool.contracts([{"rule": "R-LAYERS", "kind": "public-api"}], rendered("full-high"))
    for ignore in (
        "modules.** -> modules.*.api",
        "config.** -> modules.*.api",
        "config.** -> modules.**.endpoint",
        "modules.*.migrations.** -> modules.**",
    ):
        assert f"    {ignore}\n" in config, ignore


def test_a_boundary_never_forbids_its_two_modules(tmp_path):
    repo = render_variant(tmp_path, "never", lambda d: d["nevers"].append(NEVER), profile="full-high")
    [mine] = [i for i in instances(repo) if i["rule"] == "R-NEVER-5"]
    assert (mine["kind"], mine["from"], mine["to"]) == ("never", "reports", "payments")
    tool = load_tool("tools/checks/boundary.py")
    config = tool.contracts([mine], repo)
    assert "source_modules =\n    modules.reports\nforbidden_modules =\n    modules.payments\n" in config
    assert tool.planted(mine, 1, repo) == {
        "backend/modules/reports/_planted_r_never_5_1.py": "from modules.payments import api\n"
    }
    assert (repo / "backend/tests/rules/planted/r_never_5.py").is_file()
    assert "### R-NEVER-5: Reports never import payments" in (repo / "docs/rules.md").read_text()


def test_planted_examples_break_the_rule_they_belong_to(rendered):
    repo = rendered("full-high")
    tool = load_tool("tools/checks/boundary.py")
    examples = [tool.planted(i, n, repo) for n, i in enumerate(instances(repo), 1)]
    assert examples == [
        {"backend/modules/core/_planted_r_layers_1.py": "from modules.reports import api\n"},
        {"backend/modules/reports/_planted_r_layers_2.py": "from modules.core import adapters\n"},
        {"frontend/src/features/_planted_r_layers_3/planted.ts": 'import "../place_order/logic";\n'},
        {"frontend/src/features/_planted_r_layers_4/index.ts": "export {};\n"},
        {"backend/modules/reports/_planted_r_ai_5.py": "import anthropic\n"},
    ]


# --- in an installed repo ----------------------------------------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-LAYERS", "R-AI"])
def test_planted_violation_is_caught(installed, rule):
    repo = installed("full-high")
    test = f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py"
    done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
def test_clean_tree_has_no_violations_and_the_layer_map_test_passes(installed):
    repo = installed("full-high")
    done = boundary_check(repo)
    assert done.returncode == 0 and done.stdout == "No rule broken.\n", done.stdout + done.stderr
    done = in_repo(repo, "uv", "run", "pytest", "backend/tests/architecture", "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "6 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
def test_low_has_no_boundary_rules_but_keeps_the_layer_map_test(installed):
    repo = installed("min-low")
    done = boundary_check(repo)
    assert done.returncode == 0 and "No boundary rules at this repo's level" in done.stdout, done.stdout + done.stderr
    done = in_repo(repo, "uv", "run", "pytest", "backend/tests/architecture", "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "6 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
@pytest.mark.parametrize(
    ("rule", "files"),
    [
        ("R-LAYERS", {"backend/modules/accounts/_planted.py": "from modules.orders import api\n"}),  # upward
        ("R-LAYERS", {"backend/modules/orders/_planted.py": "from modules.payments.models import Payment\n"}),
        ("R-LAYERS", {"backend/modules/reports/_planted.py": "from modules.accounts.models import User\n"}),
        ("R-LAYERS", {"frontend/src/features/zz_other/_planted.ts": 'import "../place_order/logic";\n'}),
        ("R-LAYERS", {"frontend/src/shared/_planted.ts": 'import "../app/nav";\n'}),
        ("R-LAYERS", {"frontend/src/shared/zz/index.ts": "export {};\n"}),
        ("R-AI", {"backend/modules/orders/_planted.py": "import anthropic\n"}),
        ("R-AI", {"backend/config/_planted.py": "from openai import OpenAI\n"}),
    ],
)
def test_the_plans_examples_are_caught(installed, rule, files):
    repo = installed("full-high")
    with planting(repo, files):
        done = boundary_check(repo, "--rule", rule, *files)
    expected = [p if p.endswith("/index.ts") else f"{p}:1" for p in files]  # a barrel is the whole file
    assert done.returncode == 1 and sorted(set(broken(done, rule))) == expected, done.stdout + done.stderr


@pytest.mark.sample
def test_what_the_rules_allow(installed):
    repo = installed("full-high")
    files = {
        "backend/modules/ai/_planted_ok.py": "import anthropic\n",
        "backend/modules/reports/_planted_ok.py": "from modules.orders import api\nfrom modules.core.api import now\n",
        "backend/modules/orders/_planted_ok.py": (
            "from modules.orders import models\nfrom modules.accounts import api\n"
        ),
        "backend/config/_planted_ok.py": "from modules.accounts.api import Role\n",
        "frontend/src/features/place_order/_planted_ok.ts": 'import "../../shared/links";\nimport "./logic";\n',
        "frontend/src/app/_planted_ok.ts": 'import "../features/place_order/logic";\n',
    }
    with planting(repo, files):
        done = boundary_check(repo, *files)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.sample
def test_a_never_is_checked_on_its_own(installed):
    """The never forbids reports -> payments, while reports may still import orders (a lower layer)."""
    repo = installed("full-high")
    data = repo / DATA
    before = data.read_text()
    files = {
        "backend/modules/reports/_planted_a.py": "from modules.payments import api\n",
        "backend/modules/reports/_planted_b.py": "from modules.orders import api\n",
    }
    try:
        data.write_text(
            before + '\n[[instance]]\nrule = "R-NEVER-9"\nkind = "never"\nfrom = "reports"\nto = "payments"\n'
            'message = "`reports` imports `payments`"\nfix = "remove the import"\n'
        )
        with planting(repo, files):
            done = boundary_check(repo, "--rule", "R-NEVER-9", *files)
    finally:
        data.write_text(before)
    assert done.returncode == 1 and broken(done, "R-NEVER-9") == ["backend/modules/reports/_planted_a.py:1"], (
        done.stdout + done.stderr
    )


@contextmanager
def restored(repo: Path):
    """Put every file back as it was, and remove new files and folders, after a test that runs a scaffold."""
    skip = {".venv", "node_modules"}

    def tree() -> tuple[dict[Path, bytes], set[Path]]:
        files, folders = {}, set()
        for path in repo.rglob("*"):
            if skip & set(path.relative_to(repo).parts):
                continue
            if path.is_dir():
                folders.add(path)
            elif path.is_file():
                files[path] = path.read_bytes()
        return files, folders

    files, folders = tree()
    try:
        yield
    finally:
        now_files, now_folders = tree()
        for path in sorted(now_folders - folders):
            if path.parent in folders and path.exists():
                shutil.rmtree(path)
        for path in now_files.keys() - files.keys():
            path.unlink(missing_ok=True)
        for path, data in files.items():
            if now_files.get(path) != data:
                path.write_bytes(data)


@pytest.mark.sample
def test_layers_match_fails_when_a_module_is_added_to_one_side_only(installed):
    repo = installed("full-high")
    with planting(repo, {"backend/modules/rogue/__init__.py": ""}):
        check = boundary_check(repo)
        test = in_repo(repo, "uv", "run", "pytest", "backend/tests/architecture", "-q", "-p", "no:cacheprovider")
    assert check.returncode == 1 and "R-LAYERS broken in architecture/layers.toml: the module `rogue`" in check.stdout
    assert test.returncode == 1 and "test_every_module_folder_is_in_the_layer_map_and_the_reverse" in test.stdout


@pytest.mark.sample
def test_new_module_scaffold_keeps_all_three_in_step(installed):
    repo = installed("full-high")
    with restored(repo):
        made = in_repo(repo, "make", "new-module", "NAME=billing", "ABOVE=orders")
        assert made.returncode == 0, made.stdout + made.stderr
        assert re.search(
            r'\["reports"\], \["billing"\], \["orders", "payments"\]', (repo / "architecture/layers.toml").read_text()
        )
        check = boundary_check(repo)
        test = in_repo(repo, "uv", "run", "pytest", "backend/tests/architecture", "-q", "-p", "no:cacheprovider")
        up = {"backend/modules/billing/_planted_up.py": "from modules.reports import api\n"}
        with planting(repo, up):
            caught = boundary_check(repo, "--rule", "R-LAYERS", *up)
    assert check.returncode == 0, check.stdout + check.stderr
    assert test.returncode == 0 and "6 passed" in test.stdout, test.stdout[-3000:]
    assert broken(caught, "R-LAYERS") == ["backend/modules/billing/_planted_up.py:1"], caught.stdout + caught.stderr
    assert not (repo / "backend/modules/billing").exists()
