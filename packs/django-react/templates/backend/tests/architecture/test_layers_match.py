"""architecture/layers.toml is the one layer map (section 13). The module folders, INSTALLED_APPS and
the import contracts tools/checks/boundary.py builds all follow it, its `critical` list is the
profile's H1 answer and the modules whose logic.py R-PURE keeps pure, and the frontend keeps its own
order: shared -> features -> app."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings

ROOT = Path(__file__).resolve().parents[3]
LAYERS = ROOT / "architecture" / "layers.toml"
# The frontend's import zones (frontend/eslint.config.js): who each may import, besides itself.
FRONTEND_POLICIES = {
    "shared": ["shared", "lib"],
    "lib": ["lib"],
    "feature": ["shared", "lib"],
    "app": ["app", "feature", "shared", "lib", "styles"],
}


def layer_map() -> dict[str, Any]:
    return tomllib.loads(LAYERS.read_text(encoding="utf-8"))


def modules_top_to_bottom() -> list[str]:
    return [m for layer in layer_map()["layers"] for m in layer]


def boundary() -> Any:
    folder = str(ROOT / "tools" / "checks")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return importlib.import_module("boundary")


def test_every_module_folder_is_in_the_layer_map_and_the_reverse():
    folders = sorted(p.name for p in (ROOT / "backend" / "modules").iterdir() if (p / "__init__.py").is_file())
    named = modules_top_to_bottom()
    assert len(named) == len(set(named)), f"a module is in two layers: {named}"
    assert sorted(named) == folders, "Fix: make modules with `make new-module`, which keeps both in step"


def test_installed_apps_list_the_modules_in_the_layer_maps_order():
    installed = [app for app in settings.INSTALLED_APPS if app.startswith("modules.")]
    assert installed == [f"modules.{m}" for m in modules_top_to_bottom()]


def test_migrations_are_where_the_guard_looks_for_them():
    """The guard reads what is in each module's `migrations/` folder (tools/guard/stack.toml [migrations]), so no
    settings file moves them, production's included (the tests run on other settings)."""
    files = sorted((ROOT / "backend" / "config" / "settings").glob("*.py"))
    moved = [f.name for f in files if "MIGRATION_MODULES" in f.read_text(encoding="utf-8")]
    assert files and not moved and not settings.MIGRATION_MODULES, (
        f"MIGRATION_MODULES is set ({moved}). Fix: keep every module's migrations in its own migrations/ folder"
    )


def test_critical_modules_are_the_profiles_h1_answer():
    profile = json.loads((ROOT / ".rekha" / "profile.json").read_text(encoding="utf-8"))
    critical = layer_map()["critical"]
    assert critical == profile["answers"].get("H1", []), (
        "Fix: a module becomes critical with the owner's decision through `make new-module NAME=<module> CRITICAL=1 "
        "DECISION=<id>`, which changes both lists together; put back the one edited by hand"
    )
    assert set(critical) <= set(modules_top_to_bottom())


def test_the_pure_logic_rule_covers_exactly_the_critical_modules():
    """R-PURE names its modules in tools/checks/banned_api.toml (rendered from the profile's H1), so a module made
    critical later must be there too, or its logic.py would go unchecked."""
    data = ROOT / "tools" / "checks" / "banned_api.toml"
    instances = tomllib.loads(data.read_text(encoding="utf-8")).get("instance", []) if data.is_file() else []
    pure = [i for i in instances if i["rule"] == "R-PURE"]
    expected = [f"backend/modules/{m}/**/logic.py" for m in layer_map()["critical"]]
    for instance in pure:
        assert instance.get("only_in") == expected, (
            f"R-PURE's `{instance['pattern']}` covers {instance.get('only_in')}, and the critical modules are "
            f"{layer_map()['critical']}. Fix: make the profile's H1 the critical list (`make new-module NAME=<module> "
            "CRITICAL=1 DECISION=<id>` does it), then `rekha render --profile .rekha/profile.json`, which writes "
            "tools/checks/banned_api.toml from it."
        )
    assert pure or not expected, (
        f"{layer_map()['critical']} are critical, and tools/checks/banned_api.toml has no R-PURE rule for their "
        "logic.py. Fix: run `rekha render --profile .rekha/profile.json`, which writes them from the profile's H1."
    )


def test_the_import_contracts_follow_the_layer_map():
    instances = [{"rule": "R-LAYERS", "kind": "layers"}, {"rule": "R-LAYERS", "kind": "public-api"}]
    config = boundary().contracts(instances, ROOT)
    block = re.search(r"^layers =\n((?:    .+\n)+)", config, re.M)
    assert block, config
    lines = [line.strip() for line in block.group(1).splitlines()]
    assert lines == [" | ".join(layer) for layer in layer_map()["layers"]]
    assert "protected_modules = modules.*" in config


def test_ai_providers_are_forbidden_to_every_module_but_ai():
    instance = {"rule": "R-AI", "kind": "providers", "packages": ["anthropic"]}
    config = boundary().contracts([instance], ROOT)
    sources = re.search(r"^source_modules =\n((?:    .+\n)+)", config, re.M)
    assert sources, config
    expected = [f"modules.{m}" for m in sorted(modules_top_to_bottom()) if m != "ai"] + ["config"]
    assert [line.strip() for line in sources.group(1).splitlines()] == expected


def test_the_frontend_zones_are_shared_features_app():
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node isn't installed, so the frontend's import zones can't be read. Fix: run `make setup`.")
    script = (
        "const config = (await import(process.argv[1])).default;"
        "const zone = config.find((c) => c.settings?.['boundaries/elements']);"
        "console.log(JSON.stringify({elements: zone.settings['boundaries/elements'],"
        " rule: zone.rules['boundaries/dependencies'], files: zone.files,"
        " unknown: [zone.rules['boundaries/no-unknown-files'], zone.rules['boundaries/no-unknown-dependencies']]}));"
    )
    url = (ROOT / "frontend" / "eslint.config.js").as_uri()
    done = subprocess.run(
        [node, "--input-type=module", "-e", script, url],
        cwd=ROOT / "frontend",
        text=True,
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    zones = json.loads(done.stdout)
    types = [e["type"] for e in zones["elements"]]
    assert types == ["shared", "lib", "styles", "feature", "app"]
    level, options = zones["rule"]
    assert level == "error" and options["default"] == "disallow"
    policies = {}
    for policy in options["policies"]:
        allowed = policy["allow"]["to"]["element"]
        policies[policy["from"]["element"]["type"]] = allowed.get("types", [allowed.get("type")])
    assert policies == FRONTEND_POLICIES
    # Nothing in src sits outside the zones, whatever kind of source file it is.
    assert zones["unknown"] == ["error", "error"], "Fix: keep both boundaries/no-unknown rules on"
    assert zones["files"] == ["src/**/*.{ts,tsx,mts,cts,js,jsx,mjs,cjs}"]
