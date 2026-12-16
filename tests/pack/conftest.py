"""Fixtures for the django-react pack's tests: render a fixture profile once per session, and
helpers for running commands inside a rendered repo (the `sample` tests, which need Docker)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

import rekha
from rekha.pack import load_pack
from rekha.render import render
from tests.helpers import fixture

PACK_NAME = "django-react"
PROFILES = ("min-low", "full-high")
# This test run's own token. A rendered repo takes its database name, ports and Compose project
# from its folder's name, so every sample folder carries the token: the sample tests of two
# worktrees can then run at the same time without sharing a container (or removing the other's).
SESSION = uuid.uuid4().hex[:6]


def sample_folder_name(name: str) -> str:
    return f"{name}-{SESSION}"


def pack_versions() -> dict[str, str]:
    return dict(load_pack(rekha.ROOT, PACK_NAME).versions)


def write_profile(path: Path, name: str) -> Path:
    """The fixture profile as `interview confirm` would write it: the pack's exact pins copied in (SQ2)."""
    data = json.loads(fixture(f"{name}.json").read_text())
    data["versions"] = pack_versions()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path


def built_later() -> set[str]:
    """Every destination a `files.toml` entry registers for a later task to write (`built_by`, plan 08 T0).
    The render skips each until its source is there; plan 07's `stubs` step proves none is left in v0."""
    import tomllib

    found: set[str] = set()
    for layer in ("core", f"packs/{PACK_NAME}", "adapters/claude"):
        data = tomllib.loads((rekha.ROOT / layer / "files.toml").read_text(encoding="utf-8"))
        for entry in [*data.get("file", []), *data.get("tree", [])]:
            if entry.get("built_by"):
                found.add(entry["dest"])
    return found


def still_to_build() -> dict[str, str]:
    """destination -> task, for every `built_by` entry whose source isn't written yet: what a render skips today."""
    import tomllib

    found: dict[str, str] = {}
    for layer in ("core", f"packs/{PACK_NAME}", "adapters/claude"):
        data = tomllib.loads((rekha.ROOT / layer / "files.toml").read_text(encoding="utf-8"))
        for entry in [*data.get("file", []), *data.get("tree", [])]:
            if entry.get("built_by") and not (rekha.ROOT / layer / entry["src"]).exists():
                found[entry["dest"]] = entry["built_by"]
    return found


def rendered_or_built_later(repo: Path, path: str) -> bool:
    """A verify step's `needs` path is there, or a later task registered in plan 08 T0 writes it."""
    later = built_later()
    return (repo / path).exists() or path in later or any(path.startswith(f"{d}/") for d in later)


@pytest.fixture(scope="session")
def pack():
    return load_pack(rekha.ROOT, PACK_NAME)


@pytest.fixture(scope="session")
def rendered(tmp_path_factory) -> Callable[[str], Path]:
    """`rendered("min-low")` -> the folder the fixture profile renders to (rendered once per session)."""
    cache: dict[str, Path] = {}

    def get(profile_name: str) -> Path:
        if profile_name not in cache:
            out = tmp_path_factory.mktemp("samples") / sample_folder_name(f"sample-{profile_name}")
            render(write_profile(out / ".rekha" / "profile.json", profile_name), out)
            cache[profile_name] = out
        return cache[profile_name]

    return get


SIX_ROLES = ["shop_owner", "staff", "customer", "driver2", "area_manager", "auditor"]


@pytest.fixture(scope="session")
def odd(tmp_path_factory) -> Path:
    """Six roles and multi-word module and feature names, in a folder with spaces and brackets in its name."""
    from tests.helpers import load

    data = load("full-high.json")
    data["answers"]["A2"] = SIX_ROLES
    data["modules"] = {  # the fixture's nevers name orders and payments, so they stay
        "layers": [["reports"], ["orders", "payments"], ["order_items", "stock_levels"]],
        "first": "order_items",
        "first_feature": "place_order",
    }
    data["versions"] = pack_versions()
    out = tmp_path_factory.mktemp("odd") / sample_folder_name("shop (odd) 2")
    (out / ".rekha").mkdir(parents=True)
    (out / ".rekha/profile.json").write_text(json.dumps(data))
    render(out / ".rekha/profile.json", out)
    return out


def render_variant(base: Path, name: str, edit, profile: str = "min-low") -> Path:
    """Render a fixture profile changed by `edit(data)` into `base / name`."""
    from tests.helpers import load

    data = load(f"{profile}.json")
    edit(data)
    data["versions"] = pack_versions()
    out = base / name
    (out / ".rekha").mkdir(parents=True)
    (out / ".rekha/profile.json").write_text(json.dumps(data))
    render(out / ".rekha/profile.json", out)
    return out


@pytest.fixture(params=PROFILES)
def repo(request, rendered) -> Path:
    """Each test using this runs once for each fixture profile."""
    return rendered(request.param)


def run(
    cwd: Path, *cmd: str, env: dict[str, str] | None = None, timeout: int = 900
) -> subprocess.CompletedProcess[str]:
    import os

    base = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # Rekha's own environment isn't the sample's
    return subprocess.run(
        cmd, cwd=cwd, env={**base, **(env or {})}, text=True, capture_output=True, timeout=timeout, check=False
    )


def make_targets(repo: Path) -> list[str]:
    """The Makefile's targets, sorted: every `name:` at the start of a line that isn't a variable."""
    text = (repo / "Makefile").read_text()
    names = re.findall(r"^([a-z][a-z0-9-]*):(?!=)", text, re.M)
    return sorted(set(names))


def files_containing(root: Path, needle: str, glob: str = "*.py") -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob(glob) if needle in p.read_text(errors="replace"))


TEMPLATES = Path(rekha.ROOT) / "packs" / PACK_NAME / "templates"


def load_tool(rel: str):
    """Import one of the pack's copied stdlib-only tool scripts straight from the templates folder."""
    import importlib.util
    import sys

    path = TEMPLATES / rel
    name = "pack_tool_" + re.sub(r"\W", "_", rel)
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def make_setup(repo: Path) -> None:
    """`make setup` in a rendered sample (locks and installs both stacks, starts its database, migrates,
    generates the API client): every sample test that runs the repo's own checks starts here."""
    done = run(repo, "make", "setup", timeout=1800)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]


def compose_down(repo: Path) -> None:
    """Stop and remove a rendered sample's database container and volume (its own Compose project)."""
    env = dict(
        line.split("=", 1)
        for line in run(repo, sys.executable, "tools/worktree_env.py").stdout.splitlines()
        if "=" in line
    )
    run(repo, "docker", "compose", "down", "-v", env=env)
