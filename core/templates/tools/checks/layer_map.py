"""architecture/layers.toml, the map of the modules: who may import whom (section 05: R-LAYERS). A pack's boundary check
reads it at each run. Written by Rekha; standard library only."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import checklib
import stack
from report import Violation

LAYERS = "architecture/layers.toml"
MODULES = stack.MODULES


def layer_map(root: Path) -> list[list[str]]:
    path = root / LAYERS
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise checklib.DataError(f"{LAYERS} is missing. Fix: restore it from git.") from None
    except tomllib.TOMLDecodeError as e:
        raise checklib.DataError(f"{LAYERS} isn't valid TOML ({e}). Fix: correct it.") from None
    layers = data.get("layers")
    ok = isinstance(layers, list) and all(
        isinstance(layer, list) and layer and all(isinstance(m, str) and m for m in layer) for layer in layers
    )
    if not ok or not layers:
        raise checklib.DataError(f"{LAYERS}: `layers` must be a list of lists of module names. Fix: correct it.")
    return layers


def problems(instance: dict[str, Any], root: Path, folders: list[str]) -> list[Violation]:
    """Every module folder is in the layer map, and every module there has a folder."""
    named = [m for layer in layer_map(root) for m in layer]
    out = []
    for name in folders:
        if name not in named:
            out.append(
                Violation(
                    instance["rule"],
                    LAYERS,
                    None,
                    f"the module `{name}` ({MODULES}/{name}) isn't in the layer map",
                    "make modules with `make new-module`, which adds them here; or add it to the layer it belongs in",
                )
            )
    for name in named:
        if name not in folders:
            out.append(
                Violation(
                    instance["rule"],
                    LAYERS,
                    None,
                    f"the layer map names `{name}`, but {MODULES}/{name} isn't a module folder",
                    "take it out of the layer map, or put the module's folder back",
                )
            )
    return out
