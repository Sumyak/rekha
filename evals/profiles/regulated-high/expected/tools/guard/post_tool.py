"""The format hook (PostToolUse): after the agent writes a file, run the stack's formatter on that one
file (tools/guard/stack.toml `[format]`, by extension: ruff format, prettier). It never blocks: any
failure, a missing formatter, or the 2 s deadline is ignored, and pre-commit formats anyway."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from guard import paths
from guard.config import Config, load_config

TIMEOUT_S = 2
NEVER = (".env*",)  # never opened, even when R-SECRETS isn't in force


def format_file(
    path: Path,
    root: Path,
    *,
    cfg: Config | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    try:
        cfg = cfg or load_config(root)
        path = Path(os.path.normpath(path))
        if not path.is_file() or path.is_symlink():
            return
        if paths.matches(path, (*NEVER, *cfg.deny_read), root, ignore_case=True):
            return
        top = paths.repo_top(path)
        template = cfg.format.get(path.suffix.lstrip("."))
        if top is None or not template:
            return
        cmd = [arg.replace("{path}", str(path)) for arg in template]
        if not any("{path}" in arg for arg in template):
            cmd.append(str(path))
        runner(cmd, cwd=top, capture_output=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL, check=False)
    except Exception:  # noqa: BLE001 - the format hook never blocks and never fails the call
        return
