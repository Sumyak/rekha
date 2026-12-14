import json
import tomllib

import pytest

from tests.helpers import load
from tests.pack.conftest import load_tool

PACK_OWN = {"min-low": [["accounts"], ["core"]], "full-high": [["accounts"], ["ai"], ["core"]]}


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_layers_toml_matches_profile_and_section_13(rendered, name):
    profile = load(f"{name}.json")
    data = tomllib.loads((rendered(name) / "architecture/layers.toml").read_text())
    assert set(data) == {"schema_version", "layers", "critical", "public_api"}
    assert data["schema_version"] == 1 and data["public_api"] == "api.py"
    assert data["layers"] == profile["modules"]["layers"] + PACK_OWN[name]  # the pack's own go at the bottom
    assert data["critical"] == profile["answers"]["H1"]


def test_ai_sits_directly_above_core_and_only_with_b4(rendered):
    low = tomllib.loads((rendered("min-low") / "architecture/layers.toml").read_text())["layers"]
    high = tomllib.loads((rendered("full-high") / "architecture/layers.toml").read_text())["layers"]
    assert ["ai"] not in low and high[-2:] == [["ai"], ["core"]]


def test_the_scaffolds_write_layers_toml_the_way_the_render_does(repo):
    common = load_tool("tools/scaffold/scaffold_common.py")
    layers = common.read_layers(repo)
    text = (repo / "architecture/layers.toml").read_text()
    assert common.layers_line(layers) in text.splitlines()
    assert json.dumps(layers, ensure_ascii=False) in text


def test_every_layer_module_has_a_folder_a_spec_and_an_installed_app_line(repo):
    layers = tomllib.loads((repo / "architecture/layers.toml").read_text())["layers"]
    settings = (repo / "backend/config/settings/base.py").read_text()
    for name in (m for layer in layers for m in layer):
        assert (repo / f"backend/modules/{name}/api.py").is_file(), name
        assert f'"modules.{name}",' in settings, name
    product = [m for layer in layers for m in layer if m not in ("accounts", "ai", "core")]
    for name in product:
        assert (repo / f"docs/spec/{name}.md").is_file(), name
    # INSTALLED_APPS lists the modules in the layer map's order, top to bottom
    block = settings.split("# modules:begin")[1].split("# modules:end")[0]
    listed = [
        line.strip().strip(",").strip('"').removeprefix("modules.") for line in block.splitlines()[1:] if line.strip()
    ]
    assert listed == [m for layer in layers for m in layer]
