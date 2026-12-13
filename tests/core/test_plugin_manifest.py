import json
from pathlib import Path

import rekha

ROOT = Path(__file__).resolve().parents[2]


def test_plugin_manifest():
    m = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
    assert (m["name"], m["license"], m["version"]) == ("rekha", "MIT", rekha.__version__)
    assert not (ROOT / "agents").exists()  # adapters/, never agents/ (section 02)


def test_marketplace_lists_the_plugin():
    m = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    [p] = m["plugins"]
    assert (p["name"], p["version"]) == ("rekha", rekha.__version__)


def test_package_root_is_the_plugin_root():
    assert rekha.ROOT == ROOT
