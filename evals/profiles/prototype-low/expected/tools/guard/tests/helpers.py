"""Shared helpers for the guard tests: a repo with a guard config, tool-call payloads, the hook log.
Standard library only (these tests also run inside every rendered repo)."""

from __future__ import annotations

import atexit
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

HIGH_RULES = [
    "R-SECRETS",
    "R-GIT",
    "R-MERGE",
    "R-TESTS",
    "R-GEN",
    "R-MIGR",
    "R-DONE",
    "R-ASK",
    "R-DEPS",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "level": "high",
    "rules": HIGH_RULES,
    "protected_branches": ["main"],
    "deny_read": {
        "globs": [
            ".env*",
            "~/.ssh/**",
            "~/.aws/**",
            "~/.config/**",
            "~/.claude/.credentials.json",
            "~/.git-credentials",
            "~/.netrc",
        ]
    },
    "generated": {"never": []},
    "immutable": {"never": []},
    "ask": {"new_migrations": True, "production_settings": True, "commands": [], "never": []},
    "dep": {
        "gate": "ask",
        "min_age_days": 90,
        "min_downloads": 1000,
        "hosts": ["pypi.org", "pypistats.org", "registry.npmjs.org", "api.npmjs.org", "api.osv.dev"],
    },
    "stop": {"cap_s": 60, "max_blocks": 3},
    "merge": {"required_check": "verify"},
}

DEFAULT_STACK: dict[str, Any] = {
    "schema_version": 1,
    "generated": {"globs": ["frontend/src/shared/api/**"], "fix": "change the backend schema and run make api"},
    "migrations": {
        "globs": ["backend/modules/*/migrations/[0-9]*.py"],
        "fix": "add a new migration with make new-migration MODULE=<module>",
    },
    "tests": {
        "globs": [
            "backend/**/tests/**/*.py",
            "backend/**/test_*.py",
            "frontend/src/**/*.test.ts",
            "frontend/src/**/*.test.tsx",
        ]
    },
    "production": {"paths": ["backend/config/settings/production.py"]},
    "dep": {
        "files": [
            "pyproject.toml",
            "backend/pyproject.toml",
            "uv.lock",
            "backend/uv.lock",
            "package.json",
            "frontend/package.json",
            "pnpm-lock.yaml",
            "frontend/pnpm-lock.yaml",
        ],
        "add": {
            "pypi": ["uv", "add", "--directory", "backend", "{name}=={version}"],
            "npm": ["pnpm", "--dir", "frontend", "add", "--save-exact", "{name}@{version}"],
        },
    },
    "stop": {"command": ["make", "verify-fast"]},
    "format": {"py": ["ruff", "format", "{path}"]},
}


# R071.2: the stack's kind of add-only migrations, as the pack writes it, and one such migration.
ADD_ONLY_MIGRATIONS: dict[str, Any] = {
    **DEFAULT_STACK["migrations"],
    "globs": [
        "backend/modules/*/migrations/[0-9]*.py",
        "backend/**/migrations/**/*.py",
        "backend/**/migrations/**/*.pyc",
        "backend/**/migrations/**/*.so",
    ],
    "add_only": "django",
    "new_table_defaults": ["modules.core.clock.now"],
}
ADD_ONLY = """from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]

    operations = [
        migrations.AddField(model_name="order", name="note", field=models.TextField(null=True)),
    ]
"""
DATA_MIGRATION = ADD_ONLY.replace(
    'migrations.AddField(model_name="order", name="note", field=models.TextField(null=True))',
    "migrations.RunPython(migrations.RunPython.noop)",
)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"can't write {value!r} as TOML")


def _key(key: str) -> str:
    return key if key and all(c.isalnum() or c in "_-" for c in key) else json.dumps(key)


def to_toml(data: dict[str, Any], prefix: str = "") -> str:
    """A small TOML writer for test data: values, tables and arrays of tables."""
    lines: list[str] = []
    tables: list[tuple[str, dict[str, Any]]] = []
    arrays: list[tuple[str, list[dict[str, Any]]]] = []
    for key, value in data.items():
        if isinstance(value, dict):
            tables.append((key, value))
        elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            arrays.append((key, value))
        else:
            lines.append(f"{_key(key)} = {_toml_value(value)}")
    out = "\n".join(lines) + ("\n" if lines else "")
    for key, table in tables:
        name = f"{prefix}{_key(key)}"
        out += f"\n[{name}]\n" + to_toml(table, prefix=f"{name}.")
    for key, items in arrays:
        name = f"{prefix}{_key(key)}"
        for item in items:
            out += f"\n[[{name}]]\n" + to_toml(item, prefix=f"{name}.")
    return out


def config_data(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(DEFAULT_CONFIG)
    data.update(copy.deepcopy(changes))
    return data


def stack_data(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(DEFAULT_STACK)
    data.update(copy.deepcopy(changes))
    return data


def write_config(root: Path, config: dict[str, Any] | None = None, stack: dict[str, Any] | None = None) -> Path:
    folder = root / "tools" / "guard"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(to_toml(config if config is not None else config_data()))
    (folder / "stack.toml").write_text(to_toml(stack if stack is not None else stack_data()))
    return root


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


# --- the same repo, made once and copied (speed: git's own start-up was most of these tests' time) ---------------

_MADE: dict[str, tuple[Path, Any]] = {}
# A run that was killed (a timeout, a stopped sample run) never reaches atexit: its folders go a day later.
for _old in Path(tempfile.gettempdir()).glob("guard-tests-made-*"):
    try:
        if time.time() - _old.stat().st_mtime > 86_400:
            shutil.rmtree(_old, ignore_errors=True)
    except OSError:
        pass
# Made at import, before any test points the temporary folder elsewhere (test_owner_merge does), and removed at exit.
_MADE_IN = Path(tempfile.mkdtemp(prefix="guard-tests-made-")).resolve()
atexit.register(shutil.rmtree, _MADE_IN, True)
_GIT_PATH_FILES = {"config", "gitdir", ".git", "commondir"}  # where git writes a folder's path: a remote, a worktree
_A_PATH = re.compile(r"^\s*(?:gitdir:|url\s*=|worktree\s*=|pushurl\s*=)?\s*(/\S+)\s*$", re.M)


def _moved(value: Any, made: Path, folder: Path) -> Any:
    if isinstance(value, Path):
        return folder / value.relative_to(made) if value.is_relative_to(made) else value
    if isinstance(value, tuple):
        return tuple(_moved(v, made, folder) for v in value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    # a list, a dict or an object would be the template's own, shared by every test that gets a copy
    raise TypeError(f"made_once can hand back a Path, a tuple, text or a number, not {type(value).__name__}")


def _kept_inside(made: Path) -> None:
    """Fail when the build left something every copy would share: a link to an absolute path, or a git file that
    names a folder outside the build (a remote or a worktree made elsewhere)."""
    for path in (made, *made.rglob("*")):
        if path.is_symlink() and Path(os.readlink(path)).is_absolute():
            raise AssertionError(f"made_once: {path} links to an absolute path; every copy would share it")
        if path.name in _GIT_PATH_FILES and path.is_file() and not path.is_symlink():
            for named in _A_PATH.findall(path.read_text(errors="replace")):
                if not Path(named).resolve().is_relative_to(made.resolve()):
                    raise AssertionError(
                        f"made_once: {path} names {named}, outside the build; every copy would share it"
                    )


def made_once(folder: Path, key: tuple[Any, ...], build: Callable[[Path], Any], *, beside: bool = False) -> Any:
    """What `build(folder)` makes in `folder` (a test's tmp_path, or a repo's root), built for real the first
    time this test session sees `key` and copied after: the same files, the same commits, the same branches.
    `key` must hold everything `build` reads (its arguments, by value); a key that leaves one out would hand a
    test another test's repo, so a builder's key is its name and all its arguments. Git's own files that name
    the folder (a remote that is a folder, a worktree) are made to name the copy, and so is a path `build`
    returns. The copy goes only into an empty folder, or with `beside` (a build that reads and writes only the
    names it makes) into one that has none of those names; anywhere else it is built there for real."""
    name = repr(key)
    if name not in _MADE:
        made = Path(tempfile.mkdtemp(dir=_MADE_IN)) / folder.name  # a folder of its own: builds nest
        made.mkdir()
        value = build(made)
        _kept_inside(made)
        _moved(value, made, made)  # a value no copy can have of its own fails now, at the first build
        _MADE[name] = (made, value)
    made, value = _MADE[name]
    there = list(folder.iterdir()) if folder.is_dir() else []
    if there and (not beside or any(os.path.lexists(folder / entry.name) for entry in made.iterdir())):
        return build(folder)
    shutil.copytree(made, folder, symlinks=True, dirs_exist_ok=True)
    old, new = str(made).encode(), str(folder).encode()
    copied = [folder / entry.name for entry in made.iterdir()]
    for path in [p for top in copied for p in (top, *(top.rglob("*") if top.is_dir() else ()))]:
        if path.name in _GIT_PATH_FILES and path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if old in data:
                path.write_bytes(data.replace(old, new))
    return _moved(value, made, folder)


def _init_repo(root: Path, branch: str, commit: bool) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", branch)
    git(root, "config", "user.email", "agent@example.org")
    git(root, "config", "user.name", "Agent")
    git(root, "config", "commit.gpgsign", "false")
    if commit:
        (root / "README.md").write_text("readme\n")
        git(root, "add", "README.md")
        git(root, "commit", "-q", "-m", "first")
    return root


def init_repo(root: Path, branch: str = "main", commit: bool = True) -> Path:
    if (root / ".git").exists():  # git init again in a repo: as it always was
        return _init_repo(root, branch, commit)
    return made_once(root, ("init_repo", branch, commit), lambda r: _init_repo(r, branch, commit), beside=True)


def payload(
    tool: str = "Bash",
    *,
    cwd: Path | str | None = None,
    session: str = "s1",
    transcript: Path | str | None = None,
    **tool_input: Any,
) -> str:
    data: dict[str, Any] = {
        "session_id": session,
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input,
    }
    if cwd is not None:
        data["cwd"] = str(cwd)
    if transcript is not None:
        data["transcript_path"] = str(transcript)
    return json.dumps(data)


# --- the session's transcript (R056), in the shape Claude Code 2.1.3xx writes it, with made-up words ---

CLAUDE_CODE = "2.1.329"


def _line(kind: str, session: str, message: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "parentUuid": None,
        "isSidechain": False,
        "type": kind,
        "message": message,
        "uuid": "u-" + hashlib.sha256(json.dumps([kind, message, extra], sort_keys=True).encode()).hexdigest()[:16],
        "timestamp": "2026-12-15T10:00:00.000Z",
        "userType": "external",
        "entrypoint": "cli",
        "cwd": "/work/shop",
        "sessionId": session,
        "version": CLAUDE_CODE,
        "gitBranch": "task-1",
        **extra,
    }


def typed_line(text: str, session: str = "s1") -> dict[str, Any]:
    """A prompt the owner typed (or pasted) in the terminal: no origin, promptSource "typed"."""
    return _line(
        "user",
        session,
        {"role": "user", "content": text},
        promptSource="typed",
        turnOrigin="human",
        permissionMode="default",
    )


def print_mode_line(text: str, session: str = "s1") -> dict[str, Any]:
    """A prompt given to `claude -p` (a script's, nobody typed it): no origin, promptSource "sdk"."""
    message = {"role": "user", "content": text}
    return _line("user", session, message, promptSource="sdk", turnOrigin="sdk", permissionMode="default")


def owner_line(text: str, session: str = "s1", *, blocks: bool = False) -> dict[str, Any]:
    """A prompt the owner typed (or pasted) in an app that drives Claude Code (the editor's panel):
    origin.kind "human", promptSource "sdk"."""
    content: Any = [{"type": "text", "text": text}] if blocks else text
    return _line(
        "user",
        session,
        {"role": "user", "content": content},
        origin={"kind": "human"},
        promptSource="sdk",
        permissionMode="default",
    )


def agent_line(text: str, session: str = "s1") -> dict[str, Any]:
    return _line(
        "assistant",
        session,
        {"id": "msg-1", "type": "message", "role": "assistant", "content": [{"type": "text", "text": text}]},
    )


def tool_result_line(text: str, session: str = "s1") -> dict[str, Any]:
    """A tool's output (a file read, a web page, a command): a user line with a tool_result block."""
    block = {"type": "tool_result", "tool_use_id": "toolu-1", "content": text}
    return _line("user", session, {"role": "user", "content": [block]})


def system_line(text: str, kind: str, session: str = "s1", **extra: Any) -> dict[str, Any]:
    """A prompt Claude Code started on its own: a background task's report ("task-notification"), a
    scheduled task, another session's message ("peer")."""
    return _line(
        "user", session, {"role": "user", "content": text}, origin={"kind": kind}, promptSource="system", **extra
    )


def subagent_line(text: str, session: str = "s1") -> dict[str, Any]:
    return {**owner_line(text, session), "isSidechain": True}


def queued_line(text: str, session: str = "s1", *, kind: str | None = "human", **changes: Any) -> dict[str, Any]:
    """A message sent while the agent was working, as Claude Code 2.1.3xx hands it over before the agent's next
    step: an attachment, not a user line. `kind` "human": the owner typed it in the editor's panel (measured);
    None: no origin, as the terminal's own lines have none. A background task's report has another commandMode."""
    attachment: dict[str, Any] = {
        "type": "queued_command",
        "prompt": [{"type": "text", "text": text}],
        "source_uuid": "q-1",
        "timestamp": "2026-12-15T10:00:00.000Z",
        "commandMode": "prompt",
        **changes,
    }
    if kind is not None:
        attachment["origin"] = {"kind": kind}
    line = _line("attachment", session, {}, attachment=attachment)
    del line["message"]
    return line


def esc_line(session: str = "s1", *, tool: bool = False) -> dict[str, Any]:
    """What Claude Code writes when the owner presses Esc: a user line with no origin and no promptSource."""
    text = f"[Request interrupted by user{' for tool use' if tool else ''}]"
    return _line("user", session, {"role": "user", "content": [{"type": "text", "text": text}]})


def write_transcript(path: Path, *lines: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def log_lines(root: Path, name: str = "hooks.jsonl") -> list[dict[str, Any]]:
    path = root / ".rekha" / "logs" / name
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def last_log(root: Path, name: str = "hooks.jsonl") -> dict[str, Any]:
    lines = log_lines(root, name)
    assert lines, f"nothing logged in {name}"
    return lines[-1]


# --- R060: Renovate's commits, and GitHub's API as CI reads it (guard/github.py) -------------------------------

BOT = "renovate[bot]"
BOT_EMAIL = "29139614+renovate[bot]@users.noreply.github.com"
PR_NUMBER = 7
REPO_NAME = "example/shop"


def bot_commit(root: Path, message: str) -> str:
    """Commit everything as Renovate does through GitHub's API: Renovate the author, GitHub the committer.
    Anyone can write these names; what GitHub's API adds is the signature it verified (`github_api`)."""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": BOT,
        "GIT_AUTHOR_EMAIL": BOT_EMAIL,
        "GIT_COMMITTER_NAME": "GitHub",
        "GIT_COMMITTER_EMAIL": "noreply@github.com",
    }
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-q", "--allow-empty", "-m", message],
        check=True,
        capture_output=True,
        env=env,
    )
    return git(root, "rev-parse", "HEAD")


def github_api(root: Path, base: str = "main", *, unsigned: frozenset[str] = frozenset(), down: bool = False):
    """A fake of GitHub's API for pull request PR_NUMBER of REPO_NAME: its commits are the branch's since
    `base`, with the logins GitHub would give them. A commit is signed as GitHub verifies it when Renovate
    made it through the API (Renovate the author, GitHub the committer) and its sha isn't in `unsigned` (one
    made with borrowed names). `down`: every call fails. Comments come from `.comments` on the function."""

    def api(path: str) -> list | None:
        if down:
            return None
        if path.startswith(f"repos/{REPO_NAME}/issues/{PR_NUMBER}/comments"):
            return list(api.comments)  # type: ignore[attr-defined]
        if not path.startswith(f"repos/{REPO_NAME}/pulls/{PR_NUMBER}/commits"):
            return []
        log = git(root, "log", "--reverse", "--format=%H%x1f%an%x1f%cn", f"{base}..HEAD")
        out = []
        for line in filter(None, log.splitlines()):
            sha, author, committer = line.split("\x1f")
            out.append(
                {
                    "sha": sha,
                    "author": {"login": BOT if author == BOT else author.lower()},
                    "committer": {"login": "web-flow" if committer == "GitHub" else committer.lower()},
                    "commit": {
                        "verification": {"verified": author == BOT and committer == "GitHub" and sha not in unsigned}
                    },
                }
            )
        return out

    api.comments = []  # type: ignore[attr-defined]
    return api
