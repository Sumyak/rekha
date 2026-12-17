"""R-DONE (section 05, moment 3): the agent never finishes with failing checks. When the agent stops,
run the stack's fast check (tools/guard/stack.toml `[stop] command`, `make verify-fast`) on the repo
the session works in, and keep it working while it fails.

- Blocks at most `max_blocks` (3) times in a turn, counted in .rekha/logs/stop-<session>.json; then
  it lets the agent stop and tells the owner the failure must be reported. Claude Code's own cap of 8
  resets whenever Claude calls a tool, so it can't end a fix-and-retry loop (claude-code-facts F25).
- A new turn (`stop_hook_active` false) starts counting again.
- Runs within `cap_s` (60 s). On a timeout it continues the turn once with a note to run the check by
  hand (F24), then lets the agent stop: a Stop hook can't allow and talk to Claude at once (F20).
- Runs nothing when nothing changed: a clean tree with no commits ahead of origin/main, or the same
  tree it last passed. Outside a git repo, or when the command can't start, it allows with a note.
Its own failure never blocks (onFailure has no effect on Stop, F7): pre-push and CI are the backstop."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from guard import log, paths
from guard.config import Config
from guard.message import broken
from guard.model import ALLOW, Decision

RULE = "R-DONE"
TAIL_LINES = 40
TAIL_CHARS = 4000
STATE_EXCLUDE = ":(exclude).rekha/logs"  # the guard's own logs are not the agent's changes

Runner = Callable[..., subprocess.CompletedProcess[str]]


def _state_path(root: Path, session: str) -> Path:
    return Path(root) / log.LOG_DIR / f"stop-{session}.json"


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(path: Path, state: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, sort_keys=True) + "\n")
    except OSError:
        pass  # a counter that can't be written must not change the answer


def _signature(top: Path, cfg: Config) -> tuple[str, bool] | None:
    """A fingerprint of the work in `top` (HEAD, the changed and new files, and their sizes and times),
    and whether there is any work at all (changed files, or commits ahead of origin/main). None when
    git can't say."""
    try:
        status = paths.run_git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", ".", STATE_EXCLUDE)
        head = paths.run_git(top, "rev-parse", "-q", "--verify", "HEAD")
    except paths.GitUnavailable:
        return None
    if status.returncode != 0:
        return None
    digest = hashlib.sha256(head.stdout.encode())
    entries = [e for e in status.stdout.split("\0") if e]
    for entry in entries:
        digest.update(entry.encode())
        try:
            st = os.lstat(top / entry[3:])
            digest.update(f"{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            digest.update(b"gone")
    work = bool(entries)
    if not work and head.returncode == 0:
        try:
            ref = paths.main_ref(top, cfg.protected_branches)
            if ref is not None:
                ahead = paths.run_git(top, "rev-list", "--count", f"{ref}..HEAD")
                work = ahead.returncode != 0 or ahead.stdout.strip() not in ("", "0")
        except paths.GitUnavailable:
            return None
    return digest.hexdigest(), work


def _tail(text: str) -> str:
    lines = text.rstrip().splitlines()[-TAIL_LINES:]
    return "\n".join(lines)[-TAIL_CHARS:]


def run(
    payload: dict[str, Any],
    cfg: Config,
    root: Path,
    *,
    runner: Runner = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> Decision:
    started = clock()
    if not cfg.stop.enabled:
        return ALLOW
    session = log.safe_name(payload.get("session_id"))
    state_path = _state_path(root, session)
    state = _load(state_path)
    if payload.get("stop_hook_active") is not True:  # a new turn
        state.update(blocks=0, timed_out=False)
    command = list(cfg.stop.command)
    shown = " ".join(command) or "the fast check"
    blocks = int(state.get("blocks", 0) or 0)
    if blocks >= cfg.stop.max_blocks:
        return Decision(
            "allow",
            RULE,
            f"R-DONE: {shown} still failed after {cfg.stop.max_blocks} tries; the agent must report the "
            "failure to the owner instead of saying it is done.",
        )
    cwd = payload.get("cwd")
    top = paths.repo_top(Path(cwd) if isinstance(cwd, str) and cwd else Path(root))
    if top is None:
        return Decision("allow", RULE, "R-DONE: the session is not in a git repo, so the Stop hook checked nothing.")
    signature = _signature(top, cfg)
    if signature is None:
        return Decision("allow", RULE, "R-DONE: git couldn't list the changes, so the Stop hook checked nothing.")
    fingerprint, work = signature
    if not work or state.get("passed") == fingerprint:
        return ALLOW
    if not command:
        return Decision("allow", RULE, "R-DONE: tools/guard/stack.toml sets no Stop command, so nothing was checked.")

    remaining = cfg.stop.cap_s - (clock() - started)
    try:
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, cfg.stop.cap_s)
        result = runner(
            command,
            cwd=top,
            capture_output=True,
            text=True,
            timeout=remaining,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        if state.get("timed_out"):
            return Decision(
                "allow", RULE, f"R-DONE: {shown} ran past {cfg.stop.cap_s} s again; the agent was asked to run it."
            )
        state["timed_out"] = True
        _save(state_path, state)
        note = (
            f"R-DONE: {shown} took longer than {cfg.stop.cap_s} s, so the Stop hook couldn't finish it. Run "
            f"{shown} yourself, fix what it reports, and only then say you're done."
        )
        return Decision("allow", RULE, "", context=note)
    except OSError as e:
        return Decision(
            "allow",
            RULE,
            f"R-DONE: couldn't run {shown} ({type(e).__name__}: {e.strerror or e}), so nothing was checked. "
            "Tell the owner and paste them this message.",
        )

    if result.returncode == 0:
        _save(state_path, {"blocks": 0, "timed_out": False, "passed": fingerprint})
        return ALLOW

    blocks += 1
    state.update(blocks=blocks, passed=None)
    _save(state_path, state)
    what = f"{shown} fails (try {blocks} of {cfg.stop.max_blocks})"
    fix = "fix what it reports, then finish"
    if blocks >= cfg.stop.max_blocks:
        fix += "; this was the last try: if it still fails, stop and report the failure to the owner"
    first, rest = broken(RULE, str(top), None, what, fix).split("\n", 1)
    output = _tail(f"{result.stdout or ''}\n{result.stderr or ''}")
    return Decision("block", RULE, f"{first}\nIts output ends with:\n{output}\n{rest}")
