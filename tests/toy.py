"""The toy stack (tests/fixtures/stacks/packs/toy-cli): a command-line tool in plain JavaScript, with no screens, no
database and no API. Nobody is offered it. It is rendered with the real core and the real adapter, so what core still
knew of one stack would show here."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

from rekha.render import render

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "tests/fixtures/stacks/packs/toy-cli"


def toy_profile(**more: Any) -> dict[str, Any]:
    profile = json.loads((ROOT / "evals/profiles/prototype-low/profile.json").read_text(encoding="utf-8"))
    answers = {
        "A0": "Greeter",
        "A1": "A command that greets people by name.",
        "A3": "You run it → it greets you",
        "F1": "Plain text in a terminal",
    }
    never = {"id": "R-NEVER-1", "text": "Never call the network", "capability": "banned-api"}
    versions = tomllib.loads((PACK / "pack.toml").read_text(encoding="utf-8"))["versions"]
    return profile | {
        "pack": "toy-cli",
        "answers": profile["answers"] | answers | more,
        "nevers": [never | {"params": {"pattern": "fetch", "allowed": []}}],
        "modules": {"layers": [["greetings"]], "first": "greetings", "first_feature": "greet"},
        "versions": versions | {"uv": profile["versions"]["uv"]},
    }


def toy_root(at: Path) -> Path:
    """A Rekha whose only pack is the toy; the adapters are the real ones, and core always is."""
    (at / "packs").mkdir(parents=True)
    (at / "packs" / "toy-cli").symlink_to(PACK, target_is_directory=True)
    (at / "adapters").symlink_to(ROOT / "adapters", target_is_directory=True)
    return at


def render_toy(tmp: Path, **answers: Any) -> Path:
    repo = tmp / "greeter"
    (repo / ".rekha").mkdir(parents=True)
    path = repo / ".rekha" / "profile.json"
    path.write_text(json.dumps(toy_profile(**answers)), encoding="utf-8")
    render(path, repo, rekha_root=toy_root(tmp / "rekha"))
    return repo
