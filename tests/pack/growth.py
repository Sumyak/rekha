"""Helpers for plan 08 T16's tests (a critical module added later; the init sequence): an environment with and
without `rekha` on PATH, a decision as `make decision` writes it, the critical scaffold, and a tree snapshot."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROFILE = ".rekha/profile.json"


def without_rekha() -> dict[str, str]:
    """This environment with no `rekha` on PATH (the plugin isn't loaded)."""
    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not shutil.which("rekha", path=d)]
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    return {**env, "PATH": os.pathsep.join(keep)}


def with_rekha(folder: Path) -> dict[str, str]:
    """An environment with `rekha` on PATH, as Claude Code puts the plugin's bin folder there."""
    folder.mkdir(parents=True, exist_ok=True)
    shim = folder / "rekha"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m rekha "$@"\n')
    shim.chmod(0o755)
    env = without_rekha()
    return {**env, "PATH": f"{folder}{os.pathsep}{env['PATH']}"}


def decide(repo: Path, number: str, changed: str, *, words: str = '"yes, make it critical"') -> str:
    """A decision file as `make decision` writes it and the agent fills it in."""
    (repo / "docs/decisions" / f"{number}-critical-module.md").write_text(
        f"# {number} · A critical module\n- Date: 2026-12-18\n- Modules: repo\n- The owner's words: {words}\n"
        f"- What changed: {changed}\n",
        encoding="utf-8",
    )
    return number


def new_module(repo: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/scaffold/new_module.py", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=600,
        env=env,
    )


def tree(repo: Path) -> dict[str, bytes]:
    """Every file of the repo but its logs and caches, to see that a refusal wrote nothing."""
    return {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and ".git" not in p.parts
        and not p.relative_to(repo).as_posix().startswith(".rekha/logs/")
    }


def decided(repo: Path, rel: str, text: str, *, decision: str = "0009") -> None:
    """`rel`, an owned file, now holding `text` as an edit the team recorded with a decision (what
    tools/guard/wrappers/accept_edit.py writes in the manifest): a render keeps such a file as it is."""
    (repo / rel).write_text(text, encoding="utf-8")
    path = repo / ".rekha/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["files"][rel] |= {"sha256": hashlib.sha256(text.encode()).hexdigest(), "decision": decision}
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def pure_only_in(repo: Path) -> list[list[str]]:
    """`only_in` of every instance of the pure-logic rule in the banned-api check's data."""
    import tomllib

    data = tomllib.loads((repo / "tools/checks/banned_api.toml").read_text(encoding="utf-8"))
    return [i["only_in"] for i in data.get("instance", []) if i["rule"] == "R-PURE"]
