import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import rekha
from tests.helpers import load
from tests.pack.conftest import TEMPLATES, compose_down, load_tool, make_setup, run, sample_folder_name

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
            rendered(name),
            dest,
            symlinks=True,
            ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist"),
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

    return tomllib.loads((repo / "architecture/layers.toml").read_text())["layers"]


def test_a_second_module_above_the_same_one_says_how_to_put_them_side_by_side(copy):
    repo = copy("full-high")
    assert scaffold(repo, "new_module.py", "returns", "--above", "accounts").returncode == 0
    done = scaffold(repo, "new_module.py", "loans", "--above", "accounts")
    assert done.returncode == 0 and "It sits below `returns`, which may call it" in done.stdout, done.stdout
    assert '["returns", "loans"] (and take the row ["loans"] out)' in done.stdout
    top = scaffold(repo, "new_module.py", "board", "--above", tomllib_layers(repo)[0][0])
    assert top.returncode == 0 and "It sits below" not in top.stdout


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
    assert "ENDPOINT=no" in skill_text("add-module", variants["full-high"])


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


def test_a_job_at_set_times(copy):
    repo = copy("full-high")
    assert scaffold(repo, "new_job.py", "orders", "count_stock", "--cron", "0 6 * * *").returncode == 0
    source = (repo / "backend/modules/orders/tasks.py").read_text()
    assert '@job(cron="0 6 * * *", tries=3)\ndef count_stock(timestamp: int) -> None:' in source
    assert '"0 6 * * *"' in (repo / "backend/modules/orders/tests/test_job_count_stock.py").read_text()
    before = tree(repo)
    for wrong in ("at six", "0 6 * *", '0 6 * * *") #'):
        done = scaffold(repo, "new_job.py", "orders", "other", "--cron", wrong)
        assert done.returncode == 2 and "isn't a cron line. Fix:" in done.stderr
    assert tree(repo) == before


def test_a_new_way_in_says_which_rules_wait_for_it(copy):
    """`make verify` stops on a pending rule that a new route or job wasn't checked against: say so at once."""
    repo = copy("full-high")
    rules = json.loads((repo / "tools/checks/rules.json").read_text())
    text = (repo / "docs/rules.md").read_text()
    waiting = [r["id"] for r in rules if r["state"] == "pending" and r["id"].startswith("R-NEVER")]
    waiting = [i for i in waiting if "module `orders`" in text.split(f"### {i}:")[1].split("### ")[0]]
    assert waiting
    for argv in (("new_feature.py", "orders", "list_orders"), ("new_job.py", "orders", "tidy_up")):
        done = scaffold(repo, *argv)
        assert done.returncode == 0, done.stderr
        for rule in waiting:
            assert f"{rule} (docs/rules.md) isn't switched on yet" in done.stdout
            assert ("job `orders.tidy_up`" if argv[0] == "new_job.py" else "like endpoint `GET ") in done.stdout
            assert f"make rule-activate RULE={rule} TARGET=orders" in done.stdout
    quiet = scaffold(repo, "new_feature.py", "orders", "add_up", "--no-endpoint")  # no route, so no new way in
    assert quiet.returncode == 0 and "switched on" not in quiet.stdout


def test_ai_module_only_with_b4(rendered, copy):
    low, high = rendered("min-low"), rendered("full-high")
    assert not (low / "backend/modules/ai").exists() and not (low / "tools/scaffold/new_ai_job.py").exists()
    ai = high / "backend/modules/ai"
    for rel in (
        "api.py",
        "adapters.py",
        "live.toml",
        "AGENTS.md",
        "CLAUDE.md",
        "prompts",
        "eval_cases",
        "evals",
        "answers",
    ):
        assert (ai / rel).exists(), rel
    assert "modules.ai" in (high / "backend/config/settings/base.py").read_text()
    assert "modules.ai" not in (low / "backend/config/settings/base.py").read_text()
    repo = copy("full-high")
    assert scaffold(repo, "new_ai_job.py", "summarise_order").returncode == 0
    assert (repo / "backend/modules/ai/prompts/summarise_order/v1.md").is_file()
    cases = json.loads((repo / "backend/modules/ai/eval_cases/summarise_order.json").read_text())
    assert cases["job"] == "summarise_order" and cases["cases"] == []
    assert scaffold(repo, "new_ai_job.py", "summarise_order").returncode == 2
    live = tomllib.loads((repo / "backend/modules/ai/live.toml").read_text())
    assert live["jobs"] == {} and live["limits"]["usd_per_day"] > 0  # not live until evaluated
    # The next version is a copy beside the last one: an evaluated version is never edited.
    (repo / "backend/modules/ai/prompts/summarise_order/v1.md").write_text("Sum it up.\n")
    assert scaffold(repo, "new_ai_job.py", "summarise_order", "--next").returncode == 0
    assert (repo / "backend/modules/ai/prompts/summarise_order/v2.md").read_text() == "Sum it up.\n"
    assert "`summarise_order` v2 answers" in (repo / "backend/modules/ai/answers/summarise_order_v2.py").read_text()
    done = scaffold(repo, "new_ai_job.py", "count_boxes", "--next")
    assert done.returncode == 2 and "no AI job `count_boxes`" in done.stderr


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
        own = {
            "scaffold_common",
            "worktree_env",
            "routes",
            "screens",
            "new_feature",
            "scaffold_base",
            "flow_rules",
            "stack",
        }  # the scaffolds' own files
        assert mods <= set(sys.stdlib_module_names) | own, (path, mods)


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
        # R071.2: a real new table, as this Django writes it, only adds
        [previewed] = re.findall(r"^would write (\S+): needs no yes$", done.stdout, re.M)
        assert not list((repo / "backend/modules/billing/migrations").glob("0001_*.py"))
        done = run(repo, "make", "new-migration", "MODULE=billing")
        assert done.returncode == 0, done.stdout + done.stderr
        assert [
            p.relative_to(repo).as_posix() for p in (repo / "backend/modules/billing/migrations").glob("0001_*.py")
        ] == [previewed]
        assert f"wrote {previewed}: needs no yes\n" in done.stdout, done.stdout
        # a new column leaves what is stored alone; one that turns into another kind may not
        for column, verdict in (
            ("cents = models.IntegerField()\n    note = models.SlugField(null=True)", r"needs no yes$"),
            ("cents = models.TextField()", r"needs a yes \(.+\)$"),
        ):
            before = models.read_text()
            models.write_text(before.replace("cents = models.IntegerField()", column))
            done = run(repo, "make", "new-migration", "MODULE=billing", "DRY=1")
            models.write_text(before)
            assert re.search(r"^would write \S+/0002_\w+\.py: " + verdict, done.stdout, re.M), done.stdout
        done = run(repo, "make", "verify", timeout=1800)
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
        (  # a new feature for the flow, and the API's routers list is gone: not even the feature is made
            "full-high",
            ["new_workflow.py", "orders", "recount", "--kind", "transaction", "--steps", "accounts.create_user"],
            lambda r: unmark(r, "backend/config/api.py", "# routers:end"),
        ),
        (  # an existing feature, and its tests already hold the file the flow's tests would be
            "full-high",
            ["new_workflow.py", "orders", "place_order", "--kind", "later", "--steps", "accounts.create_user"],
            lambda r: (r / "backend/modules/orders/place_order/tests/test_workflow.py").write_text("# mine\n"),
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


ORDINARY_COMMANDS = [
    ("new_module.py", "billing"),
    ("new_feature.py", "billing", "charge_card"),
    ("new_screen.py", "invoices", "--roles", "owner"),
    ("new_adapter.py", "billing", "label_printer"),
    ("new_job.py", "billing", "send_reminders"),
    ("new_ai_job.py", "summarise_order"),
    ("new_workflow.py", "billing", "close_month", "--kind", "transaction", "--steps", "accounts.create_user"),
]


def test_the_scaffolds_change_nothing_of_rekhas_own(copy):
    """No ordinary command changes a check, its data or a tool's settings: those are Rekha's own (owned) files."""
    repo = copy("full-high")
    files = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    before = tree(repo)
    for argv in ORDINARY_COMMANDS:
        done = scaffold(repo, *argv)
        built = done.returncode == 0 or "the route tree wasn't rewritten" in done.stderr  # no frontend installed here
        assert built, (argv, done.stdout + done.stderr)
    after = tree(repo)
    touched = {rel for rel in after if before.get(rel) != after[rel]}
    assert len(touched) > 25
    assert [rel for rel in sorted(touched) if files.get(rel, {}).get("kind") == "owned"] == []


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


# --- plan 08 T8: make new-workflow, three kinds, generated tests (R043, R044) ---------------------------------------

STOCK_API = '''"""The stock module's public functions: the only file other modules import from `stock`."""

from modules.stock.counting import count_left

__all__ = ["count_left", "put_back"]


def put_back(order_id: int) -> None:
    """Put an order's items back on the shelf."""
'''
STOCK_COUNTING = '''"""Counting what is left."""


def count_left(item_id: int) -> int:
    return 0
'''
BILLING_API = '''"""The billing module's public functions: the only file other modules import from `billing`."""

__all__ = ["charge", "refund"]


def charge(order_id: int, note: str = "") -> None:
    """A local write."""


def refund(order_id: int, *, idempotency_key: str) -> None:
    """Calls the payment provider, with the key as its idempotency key."""


def _secret(order_id: int) -> None:
    """Not public."""
'''
FLOW_FILES = ("workflow.py", "tests/test_workflow.py")


def flow_repo(copy, profile: str = "full-high") -> Path:
    """A copy of a rendered repo with two modules below `orders`: `stock` (a re-exported public function) and
    `billing` (a local write and an outside call that takes an idempotency key)."""
    repo = copy(profile)
    new_module = load_tool("tools/scaffold/new_module.py")
    for name, api in (("stock", STOCK_API), ("billing", BILLING_API)):
        new_module.create(
            repo, name, new_module.layer_index_above(repo, None), today=load(f"{profile}.json")["created"]
        )
        (repo / f"backend/modules/{name}/api.py").write_text(api)
    (repo / "backend/modules/stock/counting.py").write_text(STOCK_COUNTING)
    return repo


def new_workflow(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return scaffold(repo, "new_workflow.py", *args)


def flow(repo: Path, module: str = "orders", feature: str = "cancel_order") -> tuple[str, str]:
    folder = repo / "backend/modules" / module / feature
    return (folder / "workflow.py").read_text(), (folder / "tests/test_workflow.py").read_text()


def calls_in_order(tree: ast.AST) -> list[str]:
    """`stock.put_back` for each call of an attribute of a name, in the order they are written."""
    found = [
        (n.lineno, f"{n.func.value.id}.{n.func.attr}")
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
    ]
    return [name for _, name in sorted(found) if not name.startswith("transaction.")]


def test_transaction_kind_writes_one_atomic_function_calling_each_api_in_order(copy):
    repo = flow_repo(copy)
    done = new_workflow(
        repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "stock.put_back,billing.charge"
    )
    assert done.returncode == 0, done.stderr
    source, _ = flow(repo)
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert [f.name for f in functions] == ["cancel_order"]
    [atomic] = [n for n in ast.walk(functions[0]) if isinstance(n, ast.With)]
    assert ast.unparse(atomic.items[0].context_expr) == "transaction.atomic()"
    assert calls_in_order(atomic) == ["stock.put_back", "billing.charge"]
    assert "def cancel_order(*, order_id: int) -> None:" in source  # a step's argument with a default is left out
    assert "stock.put_back(order_id=order_id)" in source and "billing.charge(order_id=order_id)" in source
    imports = {ast.unparse(n) for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)}
    assert imports == {
        "from django.db import transaction",
        "from modules.billing import api as billing",
        "from modules.stock import api as stock",
    }
    assert "@later" not in source


def test_the_service_calls_the_workflow_and_the_workflow_calls_the_apis(copy):
    """One answer for where each thing lives: the service is the entry point and calls workflow.py, which calls
    each lower module through its api.py only."""
    repo = flow_repo(copy)
    service = TEMPLATES_SCAFFOLD / "shapes/feature/service.py.tmpl"
    assert "workflow.py" in service.read_text()
    assert new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", "stock.put_back").returncode == 0
    folder = repo / "backend/modules/orders/cancel_order"
    assert "workflow.py" in (folder / "service.py").read_text()
    source, tests = flow(repo)
    modules = {n.module for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom) and n.module}
    assert modules == {"modules.core.api", "modules.stock"}  # `from modules.stock import api as stock`
    assert "from modules.orders.cancel_order import workflow" in tests
    assert "workflow.cancel_order(" in tests


def test_generated_transaction_tests_fail_each_step_and_expect_nothing_saved(copy):
    repo = flow_repo(copy)
    done = new_workflow(
        repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "stock.put_back,billing.charge"
    )
    assert done.returncode == 0, done.stderr
    _, tests = flow(repo)
    tree = ast.parse(tests)
    assert 'STEPS = [(stock, "put_back"), (billing, "charge")]' in tests  # in the flow's order
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == ["test_the_whole_flow_through_its_endpoint", "test_a_step_that_fails_leaves_nothing_saved"]
    assert "client_as" in tests and "monkeypatch.setattr(api, function, fail)" in tests
    assert "assert saved() == before" in tests and "pytest.raises(StepFailed)" in tests


def test_later_kind_writes_the_record_calls_and_four_tests(copy):
    repo = flow_repo(copy)
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", "stock.put_back,billing.charge")
    assert done.returncode == 0, done.stderr
    source, tests = flow(repo)
    assert '@later("orders.cancel_order.put_back")\ndef put_back(*, key: str, order_id: int) -> None:' in source
    assert '@later("orders.cancel_order.charge")\ndef charge(*, key: str, order_id: int) -> None:' in source
    assert "def cancel_order(*, key: str, order_id: int) -> None:" in source
    assert "put_back.record(key=key, order_id=order_id)" in source
    assert "charge.record(key=key, order_id=order_id)" in source
    assert "outside=True" not in source and "with transaction.atomic()" not in source
    names = [n.name for n in ast.parse(tests).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == [
        "test_a_rollback_leaves_no_action",
        "test_the_same_key_twice_is_one_action",
        "test_the_job_run_twice_does_the_work_once",
        "test_an_interrupted_handler_run_again_ends_done_with_its_effect_once",
    ]
    assert 'ACTIONS = [(workflow.put_back, stock, "put_back"), (workflow.charge, billing, "charge")]' in tests


def test_an_ai_step_is_sent_to_the_skill_that_shows_it(copy):
    repo = flow_repo(copy)
    for kind in ("later", "external"):
        done = new_workflow(repo, "orders", "sort_message", "--kind", kind, "--steps", "ai.run")
        assert done.returncode == 2 and "as the add-ai-job skill shows" in done.stderr, done.stderr


def test_external_kind_passes_the_key_and_adds_the_recovery_tests(copy):
    repo = flow_repo(copy)
    done = new_workflow(
        repo, "orders", "cancel_order", "--kind", "external", "--steps", "billing.refund,stock.put_back"
    )
    assert done.returncode == 0, done.stderr
    source, tests = flow(repo)
    assert '@later("orders.cancel_order.refund", outside=True)\ndef refund(*, key: str, order_id: int)' in source
    assert "billing.refund(order_id=order_id, idempotency_key=key)" in source
    # a step that takes no idempotency key is local: its own later action, without outside=True
    assert '@later("orders.cancel_order.put_back")\ndef put_back(' in source
    names = [n.name for n in ast.parse(tests).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == [
        "test_a_rollback_leaves_no_action",
        "test_the_same_key_twice_is_one_action",
        "test_the_job_run_twice_does_the_work_once",
        "test_an_interrupted_handler_run_again_ends_done_with_its_effect_once",
        "test_an_outside_call_made_again_after_a_crash_passes_the_same_key_and_acts_once",
        "test_permanent_ends_failed_and_is_never_tried_again",
        "test_the_last_try_ends_waiting_for_a_person",
    ]
    assert "calls_by_key" in tests and 'Permanent("declined")' in tests and '"needs_person"' in tests
    assert 'OUTSIDE = [(workflow.refund, billing, "refund")]' in tests
    assert 'LOCAL = [(workflow.put_back, stock, "put_back")]' in tests


def test_the_external_test_expects_the_whole_key_the_provider_is_given(copy):
    """The key an outside step passes on is the action's whole address, `<name>:<key>`, with the organisation in
    front where organisations share the app: the generated test expects exactly that, not only its end."""
    repo = flow_repo(copy)
    assert (
        new_workflow(repo, "orders", "cancel_order", "--kind", "external", "--steps", "billing.refund").returncode == 0
    )
    _, tests = flow(repo)
    assert 'assert sent == f"org{organisation.pk}:{handler.name}:{KEY}"' in tests
    assert "endswith" not in tests
    (repo / "backend/modules/core/scoping.py").unlink()  # as in a repo without organisations
    assert (
        new_workflow(repo, "orders", "refund_late", "--kind", "external", "--steps", "billing.refund").returncode == 0
    )
    _, tests = flow(repo, feature="refund_late")
    assert 'assert sent == f"{handler.name}:{KEY}"' in tests and "organisation" not in tests


def test_an_external_flow_with_only_outside_steps_has_no_local_interruption_test(copy):
    """An empty parameter list would be a skipped test, and a skip is refused: the test isn't written."""
    repo = flow_repo(copy)
    assert (
        new_workflow(repo, "orders", "cancel_order", "--kind", "external", "--steps", "billing.refund").returncode == 0
    )
    _, tests = flow(repo)
    assert "test_an_interrupted_handler" not in tests and "LOCAL" not in tests
    assert "skip" not in tests


def test_new_workflow_makes_the_feature_when_it_does_not_exist(copy, rendered, tmp_path):
    repo = flow_repo(copy)
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "stock.put_back")
    assert done.returncode == 0, done.stderr
    folder = "backend/modules/orders/cancel_order"
    for rel in (*FEATURE_FILES, *FLOW_FILES):
        assert (repo / folder / rel).is_file(), rel
    assert (
        'api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")'
        in (repo / "backend/config/api.py").read_text()
    )
    # the feature itself is exactly what `make new-feature` makes
    fresh = tmp_path / "fresh"
    shutil.copytree(rendered("full-high"), fresh, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules"))
    load_tool("tools/scaffold/new_feature.py").create(fresh, "orders", "cancel_order")
    made = {k: v for k, v in snapshot(repo, folder).items() if not k.endswith(FLOW_FILES)}
    assert made == snapshot(fresh, folder)


def test_new_workflow_on_an_existing_feature_touches_nothing_else(copy):
    repo = flow_repo(copy)
    feature = load("full-high.json")["modules"]["first_feature"]
    folder = f"backend/modules/orders/{feature}"
    (repo / folder / "tests/test_mine.py").write_text("def test_mine():\n    assert True\n")
    before = tree(repo)
    done = new_workflow(repo, "orders", feature, "--kind", "transaction", "--steps", "stock.put_back")
    assert done.returncode == 0, done.stderr
    after = tree(repo)
    added = {f"{folder}/{rel}" for rel in FLOW_FILES}
    assert set(after) - set(before) == added
    changed = {rel for rel in before if before[rel] != after.get(rel)}
    assert changed == {"docs/spec/orders.md"}  # only the spec page's stub line
    spec = after["docs/spec/orders.md"].decode()
    assert f"`{feature}`" in spec.split("## Rules", 1)[0] and "stock.put_back" in spec


def test_new_workflow_refuses_when_workflow_py_exists(copy):
    repo = flow_repo(copy)
    args = ("orders", "cancel_order", "--kind", "transaction", "--steps", "stock.put_back")
    assert new_workflow(repo, *args).returncode == 0
    before = tree(repo)
    again = new_workflow(repo, *args)
    assert again.returncode == 2 and "workflow.py already exists" in again.stderr and "Fix:" in again.stderr
    assert tree(repo) == before


def test_refuses_a_step_in_a_peer_or_higher_module_with_both_fixes(copy):
    repo = flow_repo(copy)
    layers = tomllib_layers(repo)
    set_layers(
        repo, [[*layer, "stock"] if "orders" in layer else [m for m in layer if m != "stock"] for layer in layers]
    )
    set_layers(repo, [layer for layer in tomllib_layers(repo) if layer])
    before = tree(repo)
    for steps, named, above in (
        ("payments.anything,stock.put_back", ("`payments` (beside", "`stock` (beside"), "orders"),  # two peers
        ("reports.anything", ("`reports` (above",), "reports"),  # above
    ):
        done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", steps)
        assert done.returncode == 2, done.stdout
        for name in named:
            assert name in done.stderr
        assert f"make new-module NAME=order_flows ABOVE={above}" in done.stderr
        assert "architecture/layers.toml" in done.stderr and "decision" in done.stderr
        assert "Traceback" not in done.stderr
    assert tree(repo) == before


def test_refuses_later_and_external_when_jobs_are_off(copy):
    repo = copy("min-low")
    load_tool("tools/scaffold/new_module.py").create(repo, "billing", 1, today=load("min-low.json")["created"])
    (repo / "backend/modules/billing/api.py").write_text(BILLING_API)
    before = tree(repo)
    for kind in ("later", "external"):
        done = new_workflow(repo, "stock", "recount", "--kind", kind, "--steps", "billing.charge")
        assert done.returncode == 2, done.stdout
        assert "This flow needs background jobs. Ask the owner." in done.stderr and "Fix:" in done.stderr
    assert tree(repo) == before
    done = new_workflow(repo, "stock", "recount", "--kind", "transaction", "--steps", "billing.charge")
    assert done.returncode == 0, done.stderr


def test_a_re_exported_public_function_is_a_valid_step(copy):
    repo = flow_repo(copy)
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "stock.count_left")
    assert done.returncode == 0, done.stderr
    source, _ = flow(repo)
    assert "def cancel_order(*, item_id: int) -> None:" in source and "stock.count_left(item_id=item_id)" in source


def test_refuses_a_step_that_is_not_a_public_name(copy):
    repo = flow_repo(copy)
    before = tree(repo)
    for step, says in (
        ("billing._secret", "isn't a public name of `billing`"),
        ("billing.nope", "isn't a public name of `billing`"),
        ("nowhere.thing", "no module `nowhere`"),
        ("billing", "<module>.<function>"),
        ("orders.anything", "the flow's own module"),
    ):
        done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", step)
        assert done.returncode == 2 and says in done.stderr and "Fix:" in done.stderr, (step, done.stderr)
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "billing.nope")
    assert "charge, refund" in done.stderr  # the names it could have meant
    assert tree(repo) == before


def test_refuses_a_step_whose_function_it_cannot_read(copy):
    """The scaffold reads a step's arguments, and whether it takes `idempotency_key`, from its definition. A public
    name it can't follow to a plain function (a class, a value, an async function, a re-export of a re-export)
    would be written as a call with no arguments and taken for a local step: refused instead, with the fix."""
    repo = flow_repo(copy)
    (repo / "backend/modules/billing/deeper.py").write_text(
        '"""Re-exports the gateway call."""\n\nfrom modules.billing.gateway import pay\n\n__all__ = ["pay"]\n'
    )
    (repo / "backend/modules/billing/gateway.py").write_text(
        '"""The gateway call."""\n\n\ndef pay(order_id: int, *, idempotency_key: str) -> None:\n    """Outside."""\n'
    )
    (repo / "backend/modules/billing/api.py").write_text(
        BILLING_API.replace(
            '__all__ = ["charge", "refund"]', '__all__ = ["Invoice", "RATE", "charge", "pay", "refund", "settle"]'
        ).replace(
            '"""The billing module\'s public functions: the only file other modules import from `billing`."""\n',
            '"""The billing module\'s public functions."""\n\nfrom modules.billing.deeper import pay\n',
        )
        + '\n\nclass Invoice:\n    """A class."""\n\n\nRATE = 3\n'
        + '\n\nasync def settle(order_id: int) -> None:\n    """Async."""\n'
    )
    before = tree(repo)
    for step in ("billing.Invoice", "billing.RATE", "billing.settle", "billing.pay"):
        done = new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", step)
        assert done.returncode == 2 and "Fix:" in done.stderr, (step, done.stdout, done.stderr)
        assert step.split(".")[1] in done.stderr, (step, done.stderr)
    assert tree(repo) == before


def test_the_kind_must_fit_what_each_step_takes(copy):
    """A step that takes an idempotency key calls an outside service: kind 3. One that doesn't is local."""
    repo = flow_repo(copy)
    before = tree(repo)
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "transaction", "--steps", "billing.refund")
    assert done.returncode == 2 and "KIND=external" in done.stderr, done.stderr
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", "billing.refund")
    assert done.returncode == 2 and "KIND=external" in done.stderr, done.stderr
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "external", "--steps", "stock.put_back")
    assert done.returncode == 2 and "idempotency_key" in done.stderr and "KIND=later" in done.stderr, done.stderr
    for args in (["--kind", "saga", "--steps", "stock.put_back"], ["--kind", "transaction"]):
        done = new_workflow(repo, "orders", "cancel_order", *args)
        assert done.returncode == 2 and "Fix:" in done.stderr, done.stderr
    assert tree(repo) == before


def test_adapter_write_methods_take_a_key_and_the_fake_counts_by_key(copy):
    repo = copy("min-low")
    assert scaffold(repo, "new_adapter.py", "stock", "label_printer").returncode == 0
    source = (repo / "backend/modules/stock/adapters.py").read_text()
    tree_ = ast.parse(source)
    classes = {n.name: n for n in tree_.body if isinstance(n, ast.ClassDef)}
    for cls in ("LabelPrinterAdapter", "FakeLabelPrinterAdapter"):
        [send] = [n for n in classes[cls].body if isinstance(n, ast.FunctionDef) and n.name == "send"]
        assert [a.arg for a in send.args.kwonlyargs] == ["idempotency_key"], cls
        annotation = send.args.kwonlyargs[0].annotation
        assert annotation is not None and ast.unparse(annotation) == "str"
    assert "calls_by_key" in ast.unparse(classes["FakeLabelPrinterAdapter"])
    test = (repo / "backend/modules/stock/tests/test_adapter_label_printer.py").read_text()
    assert "calls_by_key" in test and "def test_the_fake_acts_once_per_key" in test


def test_generated_tests_start_red_and_name_what_to_fill_in(copy):
    repo = flow_repo(copy)
    for kind, steps in (("transaction", "stock.put_back"), ("later", "stock.put_back"), ("external", "billing.refund")):
        feature = f"flow_{kind}"
        assert new_workflow(repo, "orders", feature, "--kind", kind, "--steps", steps).returncode == 0
        _, tests = flow(repo, feature=feature)
        assert "skip" not in tests and "xfail" not in tests
        tree_ = ast.parse(tests)
        helpers = {n.name: n for n in tree_.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("test_")}
        fills = [n for n in ast.walk(tree_) if isinstance(n, ast.Call) and ast.unparse(n.func) == "pytest.fail"]
        assert fills and all(ast.unparse(f.args[0]).strip("'\"").startswith("Fill in: ") for f in fills), kind
        # every test reaches a "Fill in" before it can pass: it calls a helper that fails, or fails itself
        failing = {name for name, node in helpers.items() if any(f in list(ast.walk(node)) for f in fills)}
        for node in tree_.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                called = {ast.unparse(c.func) for c in ast.walk(node) if isinstance(c, ast.Call)}
                assert called & (failing | {"pytest.fail"}), (kind, node.name)


def test_later_and_external_names_follow_module_feature_handler(copy):
    repo = flow_repo(copy)
    done = new_workflow(
        repo, "orders", "cancel_order", "--kind", "external", "--steps", "billing.refund,stock.put_back"
    )
    assert done.returncode == 0, done.stderr
    source, _ = flow(repo)
    found = re.findall(r'^@later\("([^"]+)"', source, re.M)
    assert found == ["orders.cancel_order.refund", "orders.cancel_order.put_back"]
    for name in found:
        handler = name.rsplit(".", 1)[1]
        assert f"\ndef {handler}(*, key: str" in source
    # the entry points the rule checks and `run_job` read see the new flow
    context_stack = load_tool("tools/context_stack.py")
    ways = context_stack.ways_in(repo, "orders")
    assert {f"later:{name}" for name in found} <= set(ways)


def test_two_steps_with_one_function_name_get_handlers_named_by_module(copy):
    repo = flow_repo(copy)
    (repo / "backend/modules/stock/api.py").write_text(
        STOCK_API.replace('"put_back"]', '"put_back", "charge"]')
        + ('\n\ndef charge(order_id: int) -> None:\n    """A local write."""\n')
    )
    done = new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", "billing.charge,stock.charge")
    assert done.returncode == 0, done.stderr
    source, _ = flow(repo)
    assert re.findall(r'^@later\("([^"]+)"', source, re.M) == [
        "orders.cancel_order.billing_charge",
        "orders.cancel_order.stock_charge",
    ]


def test_a_handler_is_never_named_like_something_the_file_imports(copy):
    """A step's function called `later`, or like a module the flow calls, would hide that import in workflow.py:
    its handler is named by module and function instead, and the file still passes lint and imports cleanly."""
    repo = flow_repo(copy)
    (repo / "backend/modules/billing/api.py").write_text(
        BILLING_API.replace('__all__ = ["charge", "refund"]', '__all__ = ["charge", "later", "refund", "stock"]')
        + '\n\ndef later(order_id: int) -> None:\n    """Named like the decorator."""\n'
        + '\n\ndef stock(order_id: int) -> None:\n    """Named like a module the flow calls."""\n'
    )
    done = new_workflow(
        repo, "orders", "cancel_order", "--kind", "later", "--steps", "billing.later,billing.stock,stock.put_back"
    )
    assert done.returncode == 0, done.stderr
    source, _ = flow(repo)
    assert re.findall(r'^@later\("([^"]+)"', source, re.M) == [
        "orders.cancel_order.billing_later",
        "orders.cancel_order.billing_stock",
        "orders.cancel_order.put_back",
    ]
    files = [f"backend/modules/orders/cancel_order/{rel}" for rel in FLOW_FILES]
    done = subprocess.run([sys.executable, "-m", "ruff", "check", *files], cwd=repo, text=True, capture_output=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_refuses_a_name_that_would_hide_an_import_of_the_flow(copy):
    """The flow's function named like a module it calls, or a step's argument named like a module, `transaction`
    or a handler, would hide that name where the generated code uses it: refused, with the fix."""
    repo = flow_repo(copy)
    (repo / "backend/modules/stock/api.py").write_text(
        STOCK_API.replace('"put_back"]', '"put_back", "move", "hold"]')
        + '\n\ndef move(transaction: int) -> None:\n    """Its argument is called transaction."""\n'
        + '\n\ndef hold(billing: int) -> None:\n    """Its argument is called like a module."""\n'
    )
    new_module = load_tool("tools/scaffold/new_module.py")
    new_module.create(repo, "start", new_module.layer_index_above(repo, None), today=load("full-high.json")["created"])
    (repo / "backend/modules/start/api.py").write_text(
        '"""Start."""\n\n\ndef go(order_id: int) -> None:\n    """Go."""\n'
    )
    before = tree(repo)
    for name, kind, steps, says in (
        ("billing", "transaction", "billing.charge", "NAME"),
        ("billing", "later", "billing.charge", "NAME"),
        ("cancel_order", "transaction", "stock.move", "`transaction`"),
        ("cancel_order", "later", "stock.hold,billing.charge", "`billing`"),
        ("cancel_order", "later", "start.go", "`start`"),  # the generated tests define start()
    ):
        done = new_workflow(repo, "orders", name, "--kind", kind, "--steps", steps)
        assert done.returncode == 2 and says in done.stderr and "Fix:" in done.stderr, (name, steps, done.stderr)
    assert tree(repo) == before


@pytest.mark.parametrize("kind", ["transaction", "later", "external"])
def test_the_generated_files_pass_the_repos_own_format_and_lint(kind, copy):
    repo = flow_repo(copy)
    steps = {
        "transaction": "stock.put_back,billing.charge",
        "later": "stock.put_back",
        "external": "billing.refund,stock.put_back",
    }
    assert new_workflow(repo, "orders", "cancel_order", "--kind", kind, "--steps", steps[kind]).returncode == 0
    files = [f"backend/modules/orders/cancel_order/{rel}" for rel in FLOW_FILES]
    for command in (["format", "--check", "--diff"], ["check"]):
        done = subprocess.run(
            [sys.executable, "-m", "ruff", *command, *files], cwd=repo, text=True, capture_output=True
        )
        assert done.returncode == 0, (command, done.stdout + done.stderr)


LONG_API = '''"""The billing module's public functions, with long argument lists."""

__all__ = ["charge", "fee", "refund"]


def charge(
    order_id: int, /, amount_in_paise_for_the_whole_order: int, *, note: str | None, very_long_flag_number_one: bool
) -> None:
    """A local write."""


def fee(order_id: int, reason_code: str, very_long_argument_name_number_two: float, items: list[int]) -> None:
    """A local write."""


def refund(order_id: int, *, idempotency_key: str, amount_in_paise_for_the_whole_order: int) -> None:
    """Calls the payment provider."""
'''


@pytest.mark.parametrize(
    ("kind", "steps"),
    [
        ("transaction", "billing.charge,billing.fee"),
        ("later", "billing.charge,billing.fee"),
        ("external", "billing.refund,billing.charge,billing.fee"),
    ],
)
def test_long_step_calls_are_written_as_the_formatter_writes_them(kind, steps, copy):
    """A step with many arguments makes a call longer than a line: the generated files still pass the repo's own
    format check and lint, untouched."""
    repo = flow_repo(copy)
    (repo / "backend/modules/billing/api.py").write_text(LONG_API)
    feature = f"a_rather_long_feature_name_{kind}"
    done = new_workflow(repo, "orders", feature, "--kind", kind, "--steps", steps)
    assert done.returncode == 0, done.stderr
    files = [f"backend/modules/orders/{feature}/{rel}" for rel in FLOW_FILES]
    for command in (["format", "--check", "--diff"], ["check"]):
        done = subprocess.run(
            [sys.executable, "-m", "ruff", *command, *files], cwd=repo, text=True, capture_output=True
        )
        assert done.returncode == 0, (command, done.stdout + done.stderr)


def test_the_new_feature_and_the_spec_line_say_where_each_thing_lives(copy):
    repo = flow_repo(copy)
    assert new_workflow(repo, "orders", "cancel_order", "--kind", "later", "--steps", "stock.put_back").returncode == 0
    spec = (repo / "docs/spec/orders.md").read_text()
    [line] = [x for x in spec.splitlines() if "`cancel_order`" in x]
    assert "after the change commits" in line and "backend/modules/orders/cancel_order/workflow.py" in line
    assert "Fill in" in line


TEMPLATES_SCAFFOLD = TEMPLATES / "tools/scaffold"


FILLED = Path(__file__).parents[1] / "fixtures/flows"
SAMPLE_FLOWS = {
    "transaction": ("close_order", "billing.charge,billing.fee"),
    "later": ("charge_later", "billing.charge,billing.fee"),
    "external": ("refund_order", "billing.refund,billing.fee"),
}


@pytest.fixture(scope="module")
def flow_sample(tmp_path_factory, rendered):
    """One installed `full-high` copy for the three kinds, with the `billing` module the flows call
    (tests/fixtures/flows/README.md)."""
    repo = tmp_path_factory.mktemp("flows") / sample_folder_name("full-high")
    shutil.copytree(rendered("full-high"), repo, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules"))
    try:
        make_setup(repo)
        for step in (
            ["make", "new-module", "NAME=billing"],
            ["make", "new-adapter", "MODULE=billing", "NAME=card_gateway"],
        ):
            done = run(repo, *step)
            assert done.returncode == 0, (step, done.stdout, done.stderr)
        for path in (FILLED / "billing").iterdir():
            shutil.copy(path, repo / "backend/modules/billing" / path.name)
        done = run(repo, "make", "new-migration", "MODULE=billing")
        assert done.returncode == 0, done.stdout + done.stderr
        yield repo
    finally:
        compose_down(repo)


@pytest.mark.sample
@pytest.mark.parametrize("kind", ["transaction", "later", "external"])
def test_generated_flow_fails_then_passes_make_verify_once_filled(kind, flow_sample):
    from tests.checks.helpers import in_repo

    repo = flow_sample
    feature, steps = SAMPLE_FLOWS[kind]
    done = run(repo, "make", "new-workflow", "MODULE=orders", f"NAME={feature}", f"KIND={kind}", f"STEPS={steps}")
    assert done.returncode == 0, done.stdout + done.stderr
    tests = f"backend/modules/orders/{feature}/tests/test_workflow.py"
    red = in_repo(repo, "uv", "run", "pytest", tests, "-q", "-p", "no:cacheprovider", "-rf")
    summary = red.stdout.strip().splitlines()[-1]
    assert red.returncode == 1 and re.fullmatch(r"=* ?\d+ failed in .*", summary), red.stdout[-3000:] + red.stderr
    failures = [line for line in red.stdout.splitlines() if line.startswith("FAILED ")]
    assert failures and red.stdout.count("Failed: Fill in: ") == len(failures), red.stdout[-3000:]
    for path in (FILLED / feature).rglob("*.py"):
        shutil.copy(path, repo / "backend/modules/orders" / feature / path.relative_to(FILLED / feature))
    if kind == "transaction":  # a new route: the generated frontend client follows
        done = run(repo, "make", "api")
        assert done.returncode == 0, done.stdout + done.stderr
    done = in_repo(repo, "uv", "run", "pytest", tests, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    checked_the_pending_rules(repo)
    done = run(repo, "make", "verify", timeout=1800)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]


def checked_the_pending_rules(repo: Path) -> None:
    """A new flow is a new way in (an endpoint, a later action), and a pending rule of its module must be looked at
    again (plan 08 T9). These flows touch no rule, so do what the check's fix says: name the ways in looked at."""
    from tests.checks.helpers import in_repo

    done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "rule-test")
    found = re.findall(
        r"^(R-[A-Z0-9-]+) broken in docs/rules.md:\d+: .*?`(- Entry points: none apply yet [^`]*)`",
        done.stdout,
        re.M | re.S,
    )
    if done.returncode == 0:
        return
    assert found, done.stdout + done.stderr
    rules = repo / "docs/rules.md"
    text = rules.read_text()
    for rule, line in found:
        head, entry = text.split(f"### {rule}:", 1)
        entry, *rest = entry.split("\n### ", 1)
        entry = re.sub(r"^- Entry points: .*$", lambda _, line=line: line, entry, count=1, flags=re.M)
        text = head + f"### {rule}:" + entry + "".join("\n### " + r for r in rest)
    rules.write_text(text)
    again = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "rule-test")
    assert again.returncode == 0, again.stdout + again.stderr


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


# --- plan 08 T16: a critical module is one operation ---------------------------------------------------------------


def test_critical_needs_the_plugin_and_writes_nothing_without_it(copy):
    from tests.pack.growth import new_module, tree, without_rekha

    repo = copy("min-low")
    before = tree(repo)
    done = new_module(repo, "refunds", "--critical", env=without_rekha())
    assert done.returncode == 2, done.stdout + done.stderr
    assert "`rekha` isn't on PATH" in done.stderr and "Fix:" in done.stderr and "Traceback" not in done.stderr
    assert tree(repo) == before


def test_a_plain_new_module_changes_no_profile_hash(copy, tmp_path):
    """Without CRITICAL=1 nothing changes from before: the profile isn't touched, so the hash the render recorded
    still matches and `render-fresh` passes (modules are outside the hash; a plain module isn't in the profile)."""
    from tests.pack.growth import PROFILE, new_module, without_rekha

    repo = copy("min-low")
    profile = (repo / PROFILE).read_bytes()
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    done = new_module(repo, "refunds", env=without_rekha())
    assert done.returncode == 0, done.stderr
    assert (repo / PROFILE).read_bytes() == profile
    assert json.loads((repo / ".rekha/manifest.json").read_text()) == manifest
    fresh = subprocess.run(
        [sys.executable, "tools/checks/run.py", "doc-fresh"], cwd=repo, text=True, capture_output=True
    )
    assert fresh.returncode == 0, fresh.stdout + fresh.stderr
    assert "critical" not in done.stdout.lower()


def test_critical_is_all_or_nothing(copy, tmp_path):
    """A render that refuses part-way (an owned file was changed by hand) puts every file back: the module's
    files, the layer map, INSTALLED_APPS and the profile."""
    from tests.pack.growth import new_module, tree, with_rekha

    repo = copy("full-high")
    env = with_rekha(tmp_path / "plugin-bin")
    owned = repo / "tools/checks/banned_api.toml"
    owned.write_text(owned.read_text() + "# changed by hand\n")
    before = tree(repo)
    done = new_module(repo, "refunds", "--above", "payments", "--critical", env=env)
    assert done.returncode == 2, done.stdout + done.stderr
    assert "nothing was changed" in done.stderr and "tools/checks/banned_api.toml" in done.stderr, done.stderr
    assert "Fix:" in done.stderr and "Traceback" not in done.stderr
    assert tree(repo) == before
    assert not (repo / "backend/modules/refunds").exists()


def test_critical_stopped_part_way_puts_every_file_back(copy, tmp_path):
    """The session ends (SIGTERM) while the render runs in the repo, after the module, the layer map and the
    profile are written: every file goes back."""
    from tests.pack.growth import PROFILE, new_module, tree, with_rekha

    repo = copy("min-low")
    env = with_rekha(tmp_path / "plugin-bin")
    shim = tmp_path / "plugin-bin" / "rekha"  # the render in the repo (its profile given by a relative path) stops
    shim.write_text(
        "#!/bin/sh\n"
        f'if [ "$3" = "{PROFILE}" ]; then kill -TERM $PPID; sleep 5; exit 1; fi\n'
        f'exec "{sys.executable}" -m rekha "$@"\n'
    )
    before = tree(repo)
    done = new_module(repo, "refunds", "--critical", env=env)
    assert done.returncode == 128 + 15, done.stdout + done.stderr  # ended by the stop, after putting back
    assert tree(repo) == before
    assert not (repo / "backend/modules/refunds").exists()


def test_critical_stopped_takes_the_render_down_with_it(copy, tmp_path):
    """The plugin's `rekha` is a launcher (`uv run`) whose Python is a child of its own: ending only the launcher
    leaves the render running, and it goes on writing after every file was put back. The stop ends the whole
    group the render runs in, and waits for it."""
    import time

    from tests.pack.growth import PROFILE, new_module, tree, with_rekha

    repo = copy("min-low")
    env = with_rekha(tmp_path / "plugin-bin")
    shim = tmp_path / "plugin-bin" / "rekha"  # the render in the repo: a child that writes late, then the stop
    shim.write_text(
        "#!/bin/sh\n"
        f'if [ "$3" = "{PROFILE}" ]; then (sleep 2; echo late > written-late.txt) & kill -TERM $PPID; wait; fi\n'
        f'exec "{sys.executable}" -m rekha "$@"\n'
    )
    before = tree(repo)
    done = new_module(repo, "refunds", "--critical", env=env)
    assert done.returncode == 128 + 15, done.stdout + done.stderr
    time.sleep(3)  # past the moment the child would have written
    assert not (repo / "written-late.txt").exists(), "the render outlived the stop and wrote after the putting back"
    assert tree(repo) == before


def test_a_stop_while_the_render_is_being_started_ends_it_too(tmp_path):
    """The stop comes after the group is there and before its number is known: it is held until then."""
    script = """
import os, signal, subprocess, sys, time
from pathlib import Path
import rules

start, started = subprocess.Popen.__init__, []

def stopped_meanwhile(self, *args, **kwargs):
    start(self, *args, **kwargs)
    started.append(self.pid)
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(0.05)

subprocess.Popen.__init__ = stopped_meanwhile
try:
    with rules._signals(rules._stop):
        rules._run_group(["sleep", "60"], Path(sys.argv[1]), 60)
except SystemExit as stop:
    print("stopped", stop.code)
try:
    os.killpg(started[0], 0)
    print("left running")
except OSError:
    print("gone")
"""
    env = {**os.environ, "PYTHONPATH": str(rekha.ROOT / "core/templates/tools")}
    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], env=env, text=True, capture_output=True, timeout=60
    )
    assert done.stdout.split("\n")[:2] == ["stopped 143", "gone"], done.stdout + done.stderr


@pytest.mark.parametrize(("name", "module"), [("min-low", "refunds"), ("full-high", "reports")])
def test_critical_follows_an_edit_the_team_kept(name, module, copy, tmp_path):
    """A render keeps an owned file the team made its own (the add-check skill's way to add an instance to a check's
    data), so the render alone would leave the pure-logic rule's data saying the old thing. The operation carries
    the same change into such a file and keeps the team's lines."""
    import hashlib

    from tests.pack.growth import PROFILE, kept, new_module, pure_only_in, with_rekha

    repo = copy(name)
    data = "tools/checks/banned_api.toml"
    text = (repo / data).read_text()
    message = re.search(r'^message = "(.*)"$', text, re.M)
    assert message is not None
    ours = text.replace(message.group(0), 'message = "the team\'s own words for it"', 1) + "# the team's own note\n"
    kept(repo, data, ours)
    critical_before = json.loads((repo / PROFILE).read_text())["answers"].get("H1", [])
    done = new_module(repo, module, "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    expected = [f"backend/modules/{m}/**/logic.py" for m in [*critical_before, module]]
    found = pure_only_in(repo)
    assert found and all(only_in == expected for only_in in found), found[:2]
    now = (repo / data).read_text()
    assert 'message = "the team\'s own words for it"' in now and now.endswith("# the team's own note\n")
    entry = json.loads((repo / ".rekha/manifest.json").read_text())["files"][data]
    assert entry["sha256"] == hashlib.sha256((repo / data).read_bytes()).hexdigest() and entry["edited"] == "yes"
    assert f"- {data}" in done.stdout
    for argv in (["tools/checks/run.py", "doc-fresh"], ["tools/rules.py", "check"]):
        ran = subprocess.run([sys.executable, *argv], cwd=repo, text=True, capture_output=True)
        assert ran.returncode == 0, (argv, ran.stdout + ran.stderr)


def test_critical_refuses_a_critical_list_it_cannot_rewrite_or_that_already_disagrees(copy, tmp_path):
    """The layer map's `critical` line is rewritten in place. A list written over several lines would be left
    half-replaced (broken TOML), and a list that already differs from the profile's would be silently overwritten:
    both are refused before anything is written."""
    from tests.pack.growth import new_module, tree, with_rekha

    repo = copy("full-high")
    env = with_rekha(tmp_path / "plugin-bin")
    path = repo / "architecture/layers.toml"
    one_line = 'critical = ["orders", "payments"]'
    text = path.read_text()
    assert one_line in text
    cases = [
        ('critical = [\n  "orders",\n  "payments",\n]', "on one line"),
        ('critical = ["orders"]', "don't match"),
    ]
    for written, said in cases:
        path.write_text(text.replace(one_line, written))
        before = tree(repo)
        done = new_module(repo, "reports", "--critical", env=env)
        assert done.returncode == 2, (written, done.stdout + done.stderr)
        assert "architecture/layers.toml" in done.stderr and said in done.stderr and "Fix:" in done.stderr, done.stderr
        assert "Traceback" not in done.stderr
        assert tree(repo) == before, written


def test_critical_takes_back_a_file_whose_kept_edit_is_the_renders_own(copy, tmp_path):
    """A file marked as the team's own whose bytes are what the render writes (the hand edit was brought into the
    profile since): the render would still keep it for the record's sake. It is the render's file again."""
    from tests.pack.growth import kept, new_module, pure_only_in, with_rekha
    from tests.render.test_growth import fresh_render

    repo = copy("full-high")
    data = "tools/checks/banned_api.toml"
    kept(repo, data, (repo / data).read_text())
    done = new_module(repo, "reports", "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert all(only_in[-1] == "backend/modules/reports/**/logic.py" for only_in in pure_only_in(repo))
    fresh = fresh_render(repo, tmp_path / "fresh")
    assert (repo / data).read_bytes() == (fresh / data).read_bytes()
    entry = json.loads((repo / ".rekha/manifest.json").read_text())["files"][data]
    assert entry == json.loads((fresh / ".rekha/manifest.json").read_text())["files"][data] and "edited" not in entry


def test_critical_refuses_when_a_kept_edit_holds_the_lines_it_changes(copy, tmp_path):
    """The team's kept edit is on the very lines the change rewrites: neither is written over the other, and
    nothing is changed."""
    from tests.pack.growth import kept, new_module, tree, with_rekha

    repo = copy("full-high")
    data = "tools/checks/banned_api.toml"
    both = 'only_in = ["backend/modules/orders/**/logic.py", "backend/modules/payments/**/logic.py"]'
    text = (repo / data).read_text()
    assert both in text
    kept(repo, data, text.replace(both, 'only_in = ["backend/modules/payments/**/logic.py"]', 1))
    before = tree(repo)
    done = new_module(repo, "reports", "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 2, done.stdout + done.stderr
    assert data in done.stderr and "Fix:" in done.stderr, done.stderr
    assert "Traceback" not in done.stderr
    assert tree(repo) == before


PURE_LINE = "- Capability: banned-api (modules `orders`, `payments`)"


def test_critical_keeps_the_teams_words_on_the_rules_page(copy, tmp_path):
    """docs/rules.md is the team's file. On the pure-logic rule's `- Capability:` line only the text the render
    wrote changes (the modules it names); what the team added on that line stays."""
    from tests.pack.growth import new_module, with_rekha

    repo = copy("full-high")
    page = repo / "docs/rules.md"
    assert PURE_LINE + "\n" in page.read_text()
    page.write_text(page.read_text().replace(PURE_LINE, PURE_LINE + ", rule-test (module `orders`)"))
    done = new_module(repo, "reports", "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    line = "- Capability: banned-api (modules `orders`, `payments`, `reports`), rule-test (module `orders`)"
    assert line + "\n" in page.read_text()


def test_critical_refuses_a_rules_page_line_it_cannot_follow(copy, tmp_path):
    """The team rewrote the part of the line the render wrote: the operation doesn't write over it and doesn't
    leave it saying the old modules. It refuses with the text to write, and takes the line once it says it."""
    from tests.pack.growth import new_module, tree, with_rekha

    repo = copy("full-high")
    env = with_rekha(tmp_path / "plugin-bin")
    page = repo / "docs/rules.md"
    theirs = "- Capability: banned-api (modules `payments`, `orders`)"
    page.write_text(page.read_text().replace(PURE_LINE, theirs))
    before = tree(repo)
    done = new_module(repo, "reports", "--critical", env=env)
    assert done.returncode == 2, done.stdout + done.stderr
    wanted = "banned-api (modules `orders`, `payments`, `reports`)"
    assert "docs/rules.md" in done.stderr and "R-PURE" in done.stderr and wanted in done.stderr, done.stderr
    assert "Fix:" in done.stderr and "Traceback" not in done.stderr
    assert tree(repo) == before
    mine = f"- Capability: {wanted}, as the team says it"
    page.write_text(page.read_text().replace(theirs, mine))
    done = new_module(repo, "reports", "--critical", env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert mine + "\n" in page.read_text()


def test_critical_adds_only_its_own_entry_to_the_rules_page(copy, tmp_path):
    """The first critical module brings one new entry (the pure-logic rule). An entry the team took out stays
    out, and the new one goes after the whole of the entry before it, the team's own lines under it included."""
    from tests.pack.growth import new_module, with_rekha

    repo = copy("min-low")
    page = repo / "docs/rules.md"
    text = page.read_text()
    todo = text[text.index('<a name="r-todo"></a>') : text.index('<a name="r-map"></a>')]
    assert "### R-TODO: " in todo
    text = text.replace(todo, "")
    before_it = text[text.index("### R-A11Y: ") : text.index('<a name="r-rules"></a>')]
    note = "The team's own note on the rule above.\n\n"
    page.write_text(text.replace(before_it, before_it + note))
    done = new_module(repo, "refunds", "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    now = page.read_text()
    assert "### R-TODO: " not in now
    assert before_it + note + '<a name="r-pure"></a>\n### R-PURE: ' in now, now[now.index("### R-A11Y: ") :][:900]
    assert "- Capability: banned-api (modules `refunds`)\n" in now
    assert now.index("### R-PURE: ") < now.index("### R-RULES: ")


def test_critical_leaves_a_rule_that_starts_with_the_word_critical(copy, tmp_path):
    """The spec page is the team's. Its `- Critical:` line is under "What it does"; a rule bullet that happens to
    start the same way is a rule, and stays as written."""
    from tests.pack.growth import new_module, with_rekha, without_rekha

    repo = copy("min-low")
    assert new_module(repo, "billing", env=without_rekha()).returncode == 0
    spec = repo / "docs/spec/billing.md"
    rule = "- Critical: a refund above 5,000 needs a second person (5,001 by one person is refused)."
    lead = "One bullet per rule, each with an example (an input and what must happen).\n"
    assert lead in spec.read_text() and "- Critical: " not in spec.read_text()
    spec.write_text(spec.read_text().replace(lead, f"{lead}\n{rule}\n"))
    done = new_module(repo, "billing", "--critical", env=with_rekha(tmp_path / "plugin-bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    now = spec.read_text()
    assert rule + "\n" in now
    does = now[now.index("## What it does") : now.index("## Rules")]
    assert "- Critical: yes." in does
    assert re.search(r"^- Addition \(\d{4}-\d{2}-\d{2}\): ", now, re.M)
