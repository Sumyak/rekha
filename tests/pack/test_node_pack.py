"""The node-react pack as files: what it renders in each form an app can have, its names, and its scaffolds. What a
whole installed repo does is test_node_repo.py's and the sample run's (tests/samples, `node-high`)."""

from __future__ import annotations

import ast
import json
import re
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import rekha
from rekha import change
from rekha.pack import load_pack
from rekha.profile import load_profile
from rekha.render import render
from rekha.rules import resolve_rules
from tests.core.test_change import git, save
from tests.pack.conftest import run
from tests.pack.node_start import FORMS, MIGRATIONS, profile

PACK = rekha.ROOT / "packs/node-react"


def rendered_to(
    out: Path, name: str = "prototype-low", edit: Callable[[dict[str, Any]], None] | None = None, **answers: Any
) -> Path:
    data = profile(name, **answers)
    if edit is not None:
        edit(data)
    chosen = out / ".rekha/profile.json"
    chosen.parent.mkdir(parents=True)
    chosen.write_text(json.dumps(data))
    render(chosen, out)
    return out


@pytest.fixture(scope="module", params=FORMS)
def form(request, tmp_path_factory) -> tuple[str, Path]:
    return request.param, rendered_to(
        tmp_path_factory.mktemp(request.param) / "app", "prototype-low", None, **FORMS[request.param]
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    return rendered_to(tmp_path / "app", "regulated-high")


def test_each_form_gets_its_own_first_migration_and_modules(form):
    name, repo = form
    answers = FORMS[name]
    start = (repo / "backend/migrations/0001_start.sql").read_text()
    assert start == (MIGRATIONS / "start" / name / "0001_start.sql").read_text()
    assert ("app_organisation" in start) is answers["E3"]
    assert ("later_actions" in start) is answers["E4"] is (repo / "backend/modules/core/jobs.ts").is_file()
    assert ("ai_runs" in start) is answers["B4"] is (repo / "backend/modules/ai").is_dir()
    packages = json.loads((repo / "package.json").read_text())["dependencies"]
    assert ("pg-boss" in packages) is answers["E4"] and ("smol-toml" in packages) is answers["B4"]


def test_no_import_names_a_file_that_is_not_there(form):
    """In every form: a file left out with its answer must take what imports it along."""
    _, repo = form
    missing = []
    for path in (repo / "backend").rglob("*.ts"):
        for name in re.findall(r'^(?! \*|//).*(?:from|import) "([.#][^"]+)"', path.read_text(), re.M):
            base = repo / "backend" / name[1:] if name.startswith("#") else path.parent / name
            if not base.exists():
                missing.append(f"{path.relative_to(repo)}: {name}")
    assert missing == []


def test_every_file_that_keeps_a_rule_is_there_and_owned(repo):
    layout = tomllib.loads((PACK / "pack.toml").read_text())["layout"]
    kept = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    for rel in layout["guards"]:
        assert (repo / rel).is_file(), rel
        assert kept[rel]["kind"] == "owned", rel


def test_the_names_a_product_cannot_take_are_the_scaffolds_too():
    data = tomllib.loads((PACK / "pack.toml").read_text())
    tree = ast.parse((PACK / "templates/tools/scaffold/scaffold_common.py").read_text())
    said = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and "RESERVED" in node.targets[0].id:
            said[node.targets[0].id] = set(ast.literal_eval(node.value))
    assert said == {
        "RESERVED_MODULES": set(data["reserved_modules"]),
        "RESERVED_FEATURES": set(data["reserved_features"]),
    }


@pytest.mark.parametrize("name", ["regulated-high", "prototype-low"])
def test_a_node_repo_has_the_rules_a_django_one_has(name, tmp_path):
    """No capability is dropped, so no rule is: the same answers give the same rules, in the same state."""

    def rules(pack: str) -> dict[str, str]:
        chosen = tmp_path / f"{pack}.json"
        chosen.write_text(
            json.dumps(profile(name) | {"pack": pack, "versions": dict(load_pack(rekha.ROOT, pack).versions)})
        )
        return {r.id: r.state for r in resolve_rules(load_profile(chosen), load_pack(rekha.ROOT, pack))}

    assert rules("node-react") == rules("django-react")


def scaffold(repo: Path, script: str, *args: str) -> str:
    """The script, run as `make` runs it; what it printed."""
    unpacked = run(repo, "make", "-n", "context")  # the first `make` unpacks the tools
    assert unpacked.returncode == 0, unpacked.stderr
    done = run(repo, "python3", f"tools/scaffold/{script}", *args)
    return done.stdout if done.returncode == 0 else f"refused: {done.stdout}{done.stderr}"


def test_a_new_module_is_shaped_as_the_first_render_shapes_one(repo):
    """The scaffold and the render write the same files, so a module made later looks like the first ones."""
    scaffold(repo, "new_module.py", "payouts")
    mine = {
        p.relative_to(repo / "backend/modules/payouts").as_posix()
        for p in (repo / "backend/modules/payouts").rglob("*")
    }
    first = {
        p.relative_to(repo / "backend/modules/reports").as_posix()
        for p in (repo / "backend/modules/reports").rglob("*")
    }
    assert mine == first
    for rel in mine:
        ours, theirs = repo / "backend/modules/payouts" / rel, repo / "backend/modules/reports" / rel
        if ours.is_file():
            assert ours.read_text().replace("payouts", "reports").replace("Payouts", "Reports") == theirs.read_text(), (
                rel
            )
    assert "payouts" in (repo / "architecture/layers.toml").read_text()
    assert (repo / "docs/spec/payouts.md").is_file()


def test_a_scaffold_refuses_what_is_taken_and_writes_nothing(repo):
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file() and ".rekha" not in p.parts}
    for script, args, says in [
        ("new_module.py", ["core"], "already used"),
        ("new_module.py", ["orders"], "already"),
        ("new_module.py", ["node_modules"], "already used"),
        ("new_feature.py", ["orders", "tests"], "already used"),
        ("new_feature.py", ["nothing", "pay"], "no module"),
        ("new_adapter.py", ["orders", "Bad-Name"], "isn't a valid"),
        ("new_ai_job.py", ["nobody", "--next"], "no AI job"),
    ]:
        said = scaffold(repo, script, *args)
        assert said.startswith("refused: ") and says in said and "Fix:" in said, (script, args, said)
    made = [p for p in repo.rglob("*") if p.is_file() and p not in before and ".rekha" not in p.parts]
    assert [
        p for p in made if not p.relative_to(repo).as_posix().startswith("tools/") and "__pycache__" not in p.parts
    ] == []
    assert all(p.read_bytes() == was for p, was in before.items())


def test_a_job_is_not_named_as_something_its_file_uses(repo):
    tasks = repo / "backend/modules/orders/tasks.ts"
    tasks.write_text('import { job, log } from "#modules/core/api.ts";\n')
    assert "already has a `log`" in scaffold(repo, "new_job.py", "orders", "log")
    assert tasks.read_text().count("\n") == 1


def test_a_new_ai_job_is_written_in_typescript(repo):
    scaffold(repo, "new_ai_job.py", "summarise_order")
    scaffold(repo, "new_ai_job.py", "summarise_order", "--next")
    answers = repo / "backend/modules/ai/answers"
    one, two = (answers / f"summarise_order_v{n}.ts" for n in (1, 2))
    assert "`summarise_order` v1 answers" in one.read_text()
    assert two.read_text() == one.read_text().replace("` v1 ", "` v2 ")


def test_the_same_holes_are_closed_as_on_django():
    """Its pnpm settings move the packages the Django pack's do, and two of its own."""
    django, node = (
        re.findall(
            r'^  "(.+)": [\d.]+$', (rekha.ROOT / f"packs/{p}/templates/pnpm-workspace.yaml.j2").read_text(), re.M
        )
        for p in ("django-react", "node-react")
    )
    assert node == [*django, "glob@14", "@esbuild-kit/core-utils>esbuild"]


@pytest.mark.parametrize(
    ("question", "gone", "listed"),
    [
        ("E3", "organisations", ["1: imports scoped of modules/core, which goes", "3: uses organisationId"]),
        ("E4", "later_actions", ["2: imports later of modules/core, which goes"]),
        ("B4", "ai_runs", []),
    ],
)
def test_a_changed_answer_leaves_the_migrations_and_their_record_alone(tmp_path, question, gone, listed):
    """`schema.json` is what the next `make new-migration` compares with: it stays what the database has."""
    repo = rendered_to(tmp_path / "app", "node-high", lambda data: data.update(rekha_version=rekha.__version__))
    path, record = "backend/modules/orders/mine.ts", repo / "backend/migrations/schema.json"
    (repo / path).write_text(
        'import { scoped } from "#modules/core/api.ts";\nimport { later } from "#modules/core/api.ts";\n'
        "export const mine = (o: { organisationId: string }) => o.organisationId;\n"
    )
    git(repo, "init", "-qb", "main")
    save(repo)
    before = record.read_bytes()
    found = change.preview(repo / ".rekha/profile.json", question, "No")
    assert "backend/migrations/schema.json" not in found.merged and record.read_bytes() == before
    assert gone in found.dropped
    assert [str(p).removeprefix(f"{path}:") for p in found.by_hand] == listed
