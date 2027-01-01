"""Which folders the owner set up with Rekha on this computer (R100, the third review).

    record(folder)        keep a folder as the owner's Rekha repo
    is_mine(folder) -> bool    whether it is the very folder recorded (its path, and the folder itself)
    refusal() -> str | None    why `rekha health --mine` won't record now (an agent, no terminal), or None

/rekha:health's normal path runs a repo's own code (`tools/health`, `make verify`), and a `.rekha/profile.json`
is easy to copy into any repo. So the path is taken only for a folder recorded here: by `rekha interview answer`
(the owner's own /rekha:init, which refuses once a profile is there, so a repo that arrives with one is never
recorded this way), or by `rekha health --mine <folder>`, which the owner types at their own terminal and which
refuses a coding agent. `rekha render` records nothing: a repo's own tools render previews into folders of their
own, and an agent could run it in any folder.

The record is kept outside every repo, in the user's own home folder as the system knows it (not `$HOME` or
`$XDG_CONFIG_HOME`, which a session's settings can set), and only this module writes it. A rendered repo's settings
deny an agent reading or editing `~/.config/**`; this program reading its own file is not an agent's read.

A folder is known by its real path and by the folder itself (its device and inode numbers), so a moved folder, or
another one put at the same path, is not the one recorded. Not its first commit: reading that would mean running
git in a repo nobody vouched for, or reading git's packed objects, and the folder's own numbers can't be copied.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

RECORD = "owned.json"
MAX_RECORD = 1024 * 1024
# Set by coding agents in the shells they start (as tools/db_reset.py has them).
AGENT_ENV = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "AI_AGENT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CURSOR_AGENT",
    "GROK_SESSION_ID",
    "GEMINI_CLI",
)


def user_home() -> Path:
    """The user's home folder from the system's account list, never from a variable."""
    try:
        import pwd

        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):  # Windows has no pwd; a user the list doesn't name
        return Path.home()


def config_home() -> Path:
    return user_home() / ".config" / "rekha"


_real_config_home = config_home


def _identity(folder: Path) -> dict[str, object]:
    real = os.path.realpath(folder)
    st = os.stat(real)
    return {"path": real, "device": st.st_dev, "inode": st.st_ino}


def _records() -> list[dict[str, object]]:
    path = config_home() / RECORD
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return []
        with open(path, "rb") as fh:
            data = json.loads(fh.read(MAX_RECORD + 1)[:MAX_RECORD])
    except (OSError, ValueError, RecursionError):
        return []  # none yet, or one that can't be read: no folder is recorded
    repos = data.get("repos") if isinstance(data, dict) else None
    return [r for r in repos if isinstance(r, dict)] if isinstance(repos, list) else []


def is_mine(folder: Path) -> bool:
    try:
        me = _identity(folder)
    except OSError:
        return False
    return any(all(r.get(k) == v for k, v in me.items()) for r in _records())


def _in_a_test_run() -> bool:
    """pytest is running this (it sets PYTEST_CURRENT_TEST, which the programs a test starts inherit) and the
    record is still the home folder's: a test's interview isn't the owner's. It can only stop a record being
    made, never make one."""
    return "PYTEST_CURRENT_TEST" in os.environ and config_home is _real_config_home


def record(folder: Path) -> None:
    """Keep the folder as the owner's. A record of the same path for another folder is replaced, and records of
    folders that are gone are dropped."""
    if _in_a_test_run():
        return
    me = _identity(folder)
    kept = [r for r in _records() if r.get("path") != me["path"] and os.path.isdir(str(r.get("path")))] + [me]
    home = config_home()
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = home / f".{RECORD}.{os.getpid()}"
    temporary.write_text(json.dumps({"schema_version": 1, "repos": kept}, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, home / RECORD)


def at_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def refusal() -> str | None:
    """Why the owner's record can't be made now, or None: a coding agent started this, or no person is at a
    terminal (an agent's shell has none)."""
    if any(os.environ.get(name) for name in AGENT_ENV):
        return "a coding agent started this, and only the owner says a repo is theirs"
    if not at_terminal():
        return "it needs a person at a terminal, and this isn't one"
    return None
