import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers import load
from tests.pack.conftest import compose_down, load_tool, make_setup, run, sample_folder_name

PROFILES = ["min-low", "full-high"]
MODULE_FILES = {"api.py", "models.py", "adapters.py", "AGENTS.md", "CLAUDE.md"}
FEATURE_FILES = {"endpoint.py", "service.py", "logic.py", "schemas.py", "tests/test_logic.py"}


def product_modules(name: str) -> list[str]:
    return [m for layer in load(f"{name}.json")["modules"]["layers"] for m in layer]


def snapshot(root: Path, rel: str) -> dict[str, bytes]:
    base = root / rel
    if base.is_file():
        return {rel: base.read_bytes()}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(base.rglob("*")) if p.is_file()}


@pytest.fixture
def copy(tmp_path, rendered):
    """A copy of a rendered repo to scaffold into."""

    def make(name: str) -> Path:
        dest = tmp_path / sample_folder_name(name)
        shutil.copytree(
            rendered(name), dest, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist")
        )
        return dest

    return make


def scaffold(repo: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, f"tools/scaffold/{script}", *args], cwd=repo, text=True, capture_output=True)


def set_layers(repo: Path, layers: list[list[str]]) -> None:
    path = repo / "architecture/layers.toml"
    path.write_text(re.sub(r"^layers = .*$", lambda _: "layers = " + json.dumps(layers), path.read_text(), flags=re.M))


def strip_module(repo: Path, module: str) -> None:
    """Take a product module out as if it had never been made: its files, its spec, its registration."""
    shutil.rmtree(repo / "backend/modules" / module)
    (repo / f"docs/spec/{module}.md").unlink()
    base = repo / "backend/config/settings/base.py"
    base.write_text(base.read_text().replace(f'    "modules.{module}",\n', ""))
    layers = [[m for m in layer if m != module] for layer in tomllib_layers(repo)]
    set_layers(repo, [layer for layer in layers if layer])


@pytest.mark.parametrize("name", PROFILES)
def test_rendered_modules_equal_scaffolded_modules(name, copy, rendered):
    """Strip every product module out of a rendered repo, make them again with `new-module`, compare byte for byte.
    The spec page isn't compared: the render fills it from the interview (R067), `new-module` writes it blank;
    tests/pack/test_spec_pages.py checks the two have the same sections."""
    repo = copy(name)
    profile = load(f"{name}.json")
    feature = profile["modules"]["first_feature"]
    modules = product_modules(name)
    original = {m: snapshot(rendered(name), f"backend/modules/{m}") for m in modules}
    for m in modules:
        strip_module(repo, m)
    new_module = load_tool("tools/scaffold/new_module.py")
    for m in reversed(modules):  # bottom to top: each new layer goes just above `accounts`, below the last one made
        index = tomllib_layers(repo).index(["accounts"])
        new_module.create(repo, m, index, today=profile["created"])
    for m, files in original.items():
        own = {k: v for k, v in files.items() if f"/{feature}/" not in k}  # the first feature isn't the module's shape
        assert snapshot(repo, f"backend/modules/{m}") == own, m
        assert (repo / f"docs/spec/{m}.md").is_file(), m


def test_scaffolding_a_single_module_layer_restores_layers_toml_and_installed_apps_exactly(copy):
    repo = copy("min-low")
    layers_before = (repo / "architecture/layers.toml").read_text()
    apps_before = (repo / "backend/config/settings/base.py").read_text()
    strip_module(repo, "stock")
    assert (repo / "architecture/layers.toml").read_text() != layers_before
    load_tool("tools/scaffold/new_module.py").create(repo, "stock", 0, today=load("min-low.json")["created"])
    assert (repo / "architecture/layers.toml").read_text() == layers_before
    assert (repo / "backend/config/settings/base.py").read_text() == apps_before


def test_a_scaffolded_module_is_registered_above_the_one_it_names(copy):
    repo = copy("full-high")
    done = scaffold(repo, "new_module.py", "billing", "--above", "orders")
    assert done.returncode == 0, done.stderr
    layers = tomllib_layers(repo)
    assert layers.index(["billing"]) == layers.index(["orders", "payments"]) - 1
    settings = (repo / "backend/config/settings/base.py").read_text()
    assert settings.index('"modules.billing",') < settings.index('"modules.orders",')
    assert (repo / "docs/spec/billing.md").is_file() and (repo / "backend/modules/billing/tasks.py").is_file()


def tomllib_layers(repo: Path) -> list[list[str]]:
    import tomllib

    return tomllib.loads((repo / "architecture/layers.toml").read_text())["layers"]


def test_a_module_with_no_above_goes_just_above_accounts(copy):
    repo = copy("min-low")
    assert scaffold(repo, "new_module.py", "billing").returncode == 0
    assert tomllib_layers(repo) == [["stock"], ["billing"], ["accounts"], ["core"]]
    assert not (repo / "backend/modules/billing/tasks.py").exists()  # no background jobs in this product


@pytest.mark.parametrize("name", PROFILES)
def test_module_shape_matches_section_04(name, rendered):
    repo = rendered(name)
    for module in product_modules(name):
        files = {p.name for p in (repo / "backend/modules" / module).iterdir()}
        assert MODULE_FILES <= files and {"migrations", "tests"} <= files
        assert ((repo / "backend/modules" / module / "tasks.py").exists()) == (name == "full-high")


@pytest.mark.parametrize("name", PROFILES)
def test_feature_shape_matches_section_04(name, rendered):
    profile = load(f"{name}.json")["modules"]
    repo = rendered(name)
    root = repo / "backend/modules" / profile["first"] / profile["first_feature"]
    for rel in FEATURE_FILES:
        assert (root / rel).is_file(), rel
    assert "router = Router(" in (root / "endpoint.py").read_text()
    api = (repo / "backend/config/api.py").read_text()
    module, feature = profile["first"], profile["first_feature"]
    assert f'api.add_router("/{module}/{feature}", "modules.{module}.{feature}.endpoint.router")' in api
    table = (root / "tests/test_logic.py").read_text()
    assert "CASES" in table and "parametrize" in table  # an input -> output table


def test_every_agents_md_has_its_claude_stub(repo):
    agents = [p for p in repo.rglob("AGENTS.md") if ".venv" not in p.parts]
    assert agents
    for p in agents:
        # Plan 08 T2: the root one also imports docs/facts.md; every module's is exactly the AGENTS.md import.
        want = "@AGENTS.md\n@docs/facts.md\n" if p.parent == repo else "@AGENTS.md\n"
        assert (p.parent / "CLAUDE.md").read_text() == want, p


@pytest.mark.parametrize("name", PROFILES)
def test_modules_have_the_test_packages_for_rules_and_architecture(name, rendered):
    for rel in ("tests/__init__.py", "tests/rules/__init__.py", "tests/architecture/__init__.py"):
        assert (rendered(name) / "backend" / rel).is_file()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["Bad"], "valid module name"),
        (["1x"], "valid module name"),
        (["for"], "Python keyword"),
        (["core"], "framework or by Rekha"),
        (["sessions"], "framework or by Rekha"),
        (["accounts"], "framework or by Rekha"),
        (["stock"], "already exists"),
        (["x", "--above", "nowhere"], "no module `nowhere`"),
    ],
)
def test_new_module_refuses_bad_or_taken_names(copy, args, message):
    repo = copy("min-low")
    before = (repo / "architecture/layers.toml").read_text()
    done = scaffold(repo, "new_module.py", *args)
    assert done.returncode == 2, done.stdout
    assert message in done.stderr and "Fix:" in done.stderr
    assert (repo / "architecture/layers.toml").read_text() == before  # nothing half-written
    assert "Traceback" not in done.stderr


def test_new_feature_writes_the_shape_and_registers_the_router(copy):
    repo = copy("min-low")
    assert scaffold(repo, "new_feature.py", "stock", "adjust_count").returncode == 0
    root = repo / "backend/modules/stock/adjust_count"
    assert {p.relative_to(root).as_posix() for p in root.rglob("*.py")} >= {
        "endpoint.py",
        "service.py",
        "logic.py",
        "schemas.py",
    }
    api = (repo / "backend/config/api.py").read_text()
    assert api.index('"/stock/adjust_count"') < api.index("# routers:end")
    again = scaffold(repo, "new_feature.py", "stock", "adjust_count")
    assert again.returncode == 2 and "already has" in again.stderr


def test_a_feature_without_an_endpoint_adds_no_route(copy):
    """The second try: a pure rule got an HTTP route it didn't want (a new way in), and the agent deleted the
    files. `make new-feature ... ENDPOINT=no` writes the logic, the service and the table test, and no route."""
    repo = copy("min-low")
    before = (repo / "backend/config/api.py").read_text()
    done = scaffold(repo, "new_feature.py", "stock", "grade_count", "--no-endpoint")
    assert done.returncode == 0, done.stderr
    root = repo / "backend/modules/stock/grade_count"
    assert {p.relative_to(root).as_posix() for p in root.rglob("*.py")} == {
        "__init__.py",
        "service.py",
        "logic.py",
        "tests/__init__.py",
        "tests/test_logic.py",
    }
    assert (repo / "backend/config/api.py").read_text() == before
    assert "/api/stock" not in done.stdout and "No route" in done.stdout
    makefile = (repo / "Makefile").read_text()
    recipe = makefile.split("\nnew-feature:", 1)[1].split("\n\n", 1)[0]
    assert "ENDPOINT" in recipe and "--no-endpoint" in recipe


def test_skills_say_when_a_feature_has_no_endpoint():
    from tests.skills.render_helpers import repo_variants, skill_text

    variants = repo_variants()
    for name in ("task", "add-module"):
        t = skill_text(name, variants["full-high"])
        assert "ENDPOINT=no" in t, name


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["nope", "x"], "no module `nope`"),
        (["stock", "tests"], "framework or by Rekha|already used"),
        (["stock", "Bad"], "valid feature name"),
    ],
)
def test_new_feature_refuses_bad_names(copy, args, message):
    done = scaffold(copy("min-low"), "new_feature.py", *args)
    assert done.returncode == 2 and re.search(message, done.stderr) and "Fix:" in done.stderr


def test_new_adapter_adds_the_class_its_fake_and_a_test(copy):
    repo = copy("min-low")
    assert scaffold(repo, "new_adapter.py", "stock", "label_printer").returncode == 0
    source = (repo / "backend/modules/stock/adapters.py").read_text()
    assert "from modules.core.api import Adapter" in source
    assert "class LabelPrinterAdapter(Adapter):" in source and "class FakeLabelPrinterAdapter(" in source
    ast.parse(source)
    assert (repo / "backend/modules/stock/tests/test_adapter_label_printer.py").is_file()
    assert scaffold(repo, "new_adapter.py", "stock", "label_printer").returncode == 2  # taken
    assert scaffold(repo, "new_adapter.py", "stock", "second").returncode == 0
    assert source.count("from modules.core.api import Adapter") == 1


def test_new_job_and_tasks_py_only_with_e4(rendered, copy):
    assert not (rendered("min-low") / "tools/scaffold/new_job.py").exists()
    assert (rendered("full-high") / "tools/scaffold/new_job.py").exists()
    repo = copy("full-high")
    assert scaffold(repo, "new_job.py", "orders", "send_reminders").returncode == 0
    source = (repo / "backend/modules/orders/tasks.py").read_text()
    assert "from modules.core.api import job" in source and "@job()\ndef send_reminders() -> None:" in source
    assert (repo / "backend/modules/orders/tests/test_job_send_reminders.py").is_file()
    assert scaffold(repo, "new_job.py", "orders", "send_reminders").returncode == 2


def test_ai_module_only_with_b4(rendered, copy):
    low, high = rendered("min-low"), rendered("full-high")
    assert not (low / "backend/modules/ai").exists() and not (low / "tools/scaffold/new_ai_job.py").exists()
    ai = high / "backend/modules/ai"
    for rel in ("api.py", "adapters.py", "live.toml", "AGENTS.md", "CLAUDE.md", "prompts", "eval_cases", "evals"):
        assert (ai / rel).exists(), rel
    assert "modules.ai" in (high / "backend/config/settings/base.py").read_text()
    assert "modules.ai" not in (low / "backend/config/settings/base.py").read_text()
    repo = copy("full-high")
    assert scaffold(repo, "new_ai_job.py", "summarise_order").returncode == 0
    assert (repo / "backend/modules/ai/prompts/summarise_order/v1.md").is_file()
    cases = json.loads((repo / "backend/modules/ai/eval_cases/summarise_order.json").read_text())
    assert cases["job"] == "summarise_order" and cases["cases"] == []
    assert scaffold(repo, "new_ai_job.py", "summarise_order").returncode == 2
    assert "summarise_order" not in (repo / "backend/modules/ai/live.toml").read_text()  # not live until evaluated


def test_only_ai_api_names_a_provider_package(repo):
    # The AI module is the only place a provider package may be imported; here nobody does yet.
    for path in (repo / "backend").rglob("*.py"):
        text = path.read_text()
        assert not re.search(r"^\s*(import|from)\s+(anthropic|openai|google\.genai|vertexai)\b", text, re.M), path


def test_scaffold_files_are_stdlib_only(repo):
    for path in (repo / "tools/scaffold").glob("*.py"):
        tree = ast.parse(path.read_text())
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert mods <= set(sys.stdlib_module_names) | {"scaffold_common", "worktree_env", "screens"}, (path, mods)


@pytest.mark.sample
@pytest.mark.parametrize("name", PROFILES)
def test_scaffold_then_verify_passes(name, copy):
    repo = copy(name)
    try:
        make_setup(repo)
        steps = [
            ["make", "new-module", "NAME=billing"],
            ["make", "new-feature", "MODULE=billing", "NAME=charge_card"],
            ["make", "new-adapter", "MODULE=billing", "NAME=card_gateway"],
        ]
        if name == "full-high":
            steps += [
                ["make", "new-job", "MODULE=billing", "NAME=send_receipts"],
                ["make", "new-ai-job", "NAME=summarise_order"],
            ]
        for step in steps:
            done = run(repo, *step)
            assert done.returncode == 0, (step, done.stdout, done.stderr)
        # With organisations (E3), a module's model is scoped to one (R-TENANT).
        scoped = (repo / "backend/modules/core/scoping.py").exists()
        base = "ScopedModel" if scoped else "models.Model"
        imports = "from django.db import models\n" + ("\nfrom modules.core.api import ScopedModel\n" if scoped else "")
        models = repo / "backend/modules/billing/models.py"
        models.write_text(
            models.read_text() + f"\n{imports}\n\nclass Charge({base}):\n    cents = models.IntegerField()\n"
        )
        # The preview names the exact file and writes nothing; the scaffold then writes that file (try 2).
        done = run(repo, "make", "new-migration", "MODULE=billing", "DRY=1")
        assert done.returncode == 0, done.stdout + done.stderr
        [previewed] = re.findall(r"^would write (\S+)$", done.stdout, re.M)
        assert not list((repo / "backend/modules/billing/migrations").glob("0001_*.py"))
        done = run(repo, "make", "new-migration", "MODULE=billing")
        assert done.returncode == 0, done.stdout + done.stderr
        assert [
            p.relative_to(repo).as_posix() for p in (repo / "backend/modules/billing/migrations").glob("0001_*.py")
        ] == [previewed]
        done = run(repo, "make", "verify", timeout=900)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1500:]
    finally:
        compose_down(repo)


def tree(repo: Path) -> dict[str, bytes]:
    return {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file() and ".venv" not in p.parts and "__pycache__" not in p.parts
    }


def unmark(repo: Path, rel: str, marker: str) -> None:
    path = repo / rel
    path.write_text(path.read_text().replace(marker, "# (marker removed)"))


@pytest.mark.parametrize(
    ("profile", "args", "block"),
    [
        # Each scaffold, refused by something it finds only after it has checked the name: it must
        # say the fix and leave every file as it was, so running it again after the fix works.
        (
            "min-low",
            ["new_module.py", "refunds"],
            lambda r: unmark(r, "backend/config/settings/base.py", "# modules:end"),
        ),
        (
            "min-low",
            ["new_feature.py", "stock", "recount"],
            lambda r: unmark(r, "backend/config/api.py", "# routers:end"),
        ),
        (
            "min-low",
            ["new_adapter.py", "stock", "printer"],
            lambda r: (r / "backend/modules/stock/tests/test_adapter_printer.py").write_text("# mine\n"),
        ),
        (
            "full-high",
            ["new_job.py", "orders", "send_receipts"],
            lambda r: (r / "backend/modules/orders/tests/test_job_send_receipts.py").write_text("# mine\n"),
        ),
        (
            "full-high",
            ["new_ai_job.py", "summarise"],
            lambda r: (r / "backend/modules/ai/eval_cases/summarise.json").write_text("{}\n"),
        ),
    ],
)
def test_a_scaffold_that_refuses_writes_nothing(copy, profile, args, block):
    repo = copy(profile)
    block(repo)
    before = tree(repo)
    done = scaffold(repo, *args)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "Fix:" in done.stderr and "Traceback" not in done.stderr
    assert tree(repo) == before


def test_new_module_keeps_a_spec_page_written_first(copy):
    repo = copy("min-low")
    page = repo / "docs/spec/refunds.md"
    page.write_text("# Refunds\n\nWritten before the module, as the task flow asks.\n")
    done = scaffold(repo, "new_module.py", "refunds")
    assert done.returncode == 0, done.stderr
    assert page.read_text() == "# Refunds\n\nWritten before the module, as the task flow asks.\n"
    assert "kept docs/spec/refunds.md" in done.stdout
    assert ["refunds"] in tomllib_layers(repo) and (repo / "backend/modules/refunds/api.py").is_file()


@pytest.mark.parametrize("name", PROFILES)
def test_rendered_first_feature_equals_a_scaffolded_one(name, copy, rendered):
    """Take the first feature out of a rendered repo, make it again with `new-feature`, compare byte for byte."""
    m = load(f"{name}.json")["modules"]
    module, feature = m["first"], m["first_feature"]
    repo = copy(name)
    folder = f"backend/modules/{module}/{feature}"
    original = snapshot(rendered(name), folder)
    api = repo / "backend/config/api.py"
    api_before = api.read_text()
    shutil.rmtree(repo / folder)
    api.write_text(api_before.replace(f'api.add_router("/{module}/{feature}", "{module_path(module, feature)}")\n', ""))
    assert api.read_text() != api_before
    load_tool("tools/scaffold/new_feature.py").create(repo, module, feature)
    assert snapshot(repo, folder) == original
    assert api.read_text() == api_before


def module_path(module: str, feature: str) -> str:
    return f"modules.{module}.{feature}.endpoint.router"


@pytest.mark.parametrize("name", PROFILES)
def test_a_re_render_keeps_what_the_scaffolds_added(name, copy):
    """layers.toml, INSTALLED_APPS and the API's routers are seeded (the team's after init), so a
    later render never reverts a module or feature made with the scaffolds, and new-module needs
    no edit to .rekha/profile.json."""
    from rekha.render import render

    repo = copy(name)
    assert scaffold(repo, "new_module.py", "billing").returncode == 0
    assert scaffold(repo, "new_feature.py", "billing", "charge_card").returncode == 0
    watched = ["architecture/layers.toml", "backend/config/settings/base.py", "backend/config/api.py"]
    before = {rel: (repo / rel).read_bytes() for rel in watched}
    profile = (repo / ".rekha/profile.json").read_bytes()
    result = render(repo / ".rekha/profile.json", repo)
    assert {rel: (repo / rel).read_bytes() for rel in watched} == before
    assert (repo / ".rekha/profile.json").read_bytes() == profile
    assert not set(result.written) & set(watched)
    assert (repo / "backend/modules/billing/charge_card/logic.py").is_file()


def test_module_agents_md_carries_its_own_context_line(rendered):
    """Plan 08 T6: the reminder is the module AGENTS.md line, read at the module's first touch. The second try
    showed no agent ran `make context`: nothing pointed to it."""
    repo = rendered("full-high")
    for m in product_modules("full-high"):
        agents = (repo / f"backend/modules/{m}/AGENTS.md").read_text()
        assert f"Before changing `{m}`: `make context MODULE={m}`" in agents, m


def test_new_module_scaffold_writes_the_context_line(copy):
    repo = copy("min-low")
    assert scaffold(repo, "new_module.py", "billing").returncode == 0
    agents = (repo / "backend/modules/billing/AGENTS.md").read_text()
    assert "Before changing `billing`: `make context MODULE=billing`" in agents
