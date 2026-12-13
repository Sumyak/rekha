"""Rekha: interviews a product owner, then writes an agent-native repo setup."""

from pathlib import Path

__version__ = "0.1.0"

# The plugin root: core/rekha/__init__.py -> core/rekha -> core -> root.
ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core"
