"""Shared helpers for the guard tests: a repo with a guard config, tool-call payloads, the hook log.
Standard library only (these tests also run inside every rendered repo)."""

from __future__ import annotations

import copy
import json
import subprocess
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
    "ask": {"new_migrations": True, "production_settings": True, "commands": ["make add-dep"], "never": []},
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


def init_repo(root: Path, branch: str = "main", commit: bool = True) -> Path:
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


def payload(tool: str = "Bash", *, cwd: Path | str | None = None, session: str = "s1", **tool_input: Any) -> str:
    data: dict[str, Any] = {
        "session_id": session,
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input,
    }
    if cwd is not None:
        data["cwd"] = str(cwd)
    return json.dumps(data)


def log_lines(root: Path, name: str = "hooks.jsonl") -> list[dict[str, Any]]:
    path = root / ".rekha" / "logs" / name
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def last_log(root: Path, name: str = "hooks.jsonl") -> dict[str, Any]:
    lines = log_lines(root, name)
    assert lines, f"nothing logged in {name}"
    return lines[-1]
