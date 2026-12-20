"""What CI reads from GitHub's API about a pull request: its commits (R060) and its comments (R059); and the
one thing it writes, the approvals workflow's commit status (R059).

One reader, `gh api`, which a GitHub runner has; the workflow gives it the job's own token (GH_TOKEN) with
read rights to pull requests. Every list endpoint is read whole (--paginate) and one item a line (--jq
'.[]'). A call that fails, times out or gives anything but JSON items answers None, and every caller
treats None as "can't tell": the go-ahead or the grant doesn't count (fail closed). Tests pass their own
`Api`. Standard library only.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Mapping
from typing import Any

Api = Callable[[str], list[Any] | None]  # a list endpoint, read whole
Get = Callable[[str], dict[str, Any] | None]  # one object
Post = Callable[[str, dict[str, str]], bool]  # write one object (the approvals workflow's status)
TIMEOUT = 60
# What gh needs from the environment, and nothing else of the job's.
ENV_KEYS = ("PATH", "HOME", "GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_CONFIG_DIR", "XDG_CONFIG_HOME", "LANG")


def gh_api(environ: Mapping[str, str]) -> Api:
    """An `Api` that runs `gh api` with the token in `environ`."""
    env = _env(environ)

    def call(path: str) -> list[Any] | None:
        try:
            done = subprocess.run(
                ["gh", "api", "--paginate", "--jq", ".[]", path],
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        items: list[Any] = []
        for line in done.stdout.splitlines():
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except ValueError:
                return None
        return items

    return call


def _env(environ: Mapping[str, str]) -> dict[str, str]:
    env = {k: v for k, v in environ.items() if k in ENV_KEYS}
    env["GH_PROMPT_DISABLED"] = "1"
    env["NO_COLOR"] = "1"
    return env


def _run(args: list[str], env: dict[str, str], stdin: str | None = None) -> str | None:
    try:
        done = subprocess.run(
            ["gh", "api", *args], capture_output=True, text=True, timeout=TIMEOUT, env=env, check=False, input=stdin
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def gh_get(environ: Mapping[str, str]) -> Get:
    """A `Get` that runs `gh api <path>` for one JSON object."""
    env = _env(environ)

    def call(path: str) -> dict[str, Any] | None:
        out = _run([path], env)
        try:
            data = json.loads(out) if out is not None else None
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    return call


def gh_post(environ: Mapping[str, str]) -> Post:
    """A `Post` that runs `gh api --method POST <path> --input -` with the fields as JSON."""
    env = _env(environ)

    def call(path: str, body: dict[str, str]) -> bool:
        return _run(["--method", "POST", path, "--input", "-"], env, json.dumps(body)) is not None

    return call


def field(item: Any, *keys: str) -> Any:
    """item[k1][k2]…, or None where a level is missing or isn't an object."""
    for key in keys:
        item = item.get(key) if isinstance(item, dict) else None
    return item


def text(item: Any, *keys: str) -> str:
    value = field(item, *keys)
    return value if isinstance(value, str) else ""


def pull_request(pr: Mapping[str, Any]) -> tuple[str, int] | None:
    """(the base repository's `owner/name`, the pull request's number) from the pull_request event."""
    repo, number = text(pr, "base", "repo", "full_name"), pr.get("number")
    if not repo or "/" not in repo or not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return None
    return repo, number
