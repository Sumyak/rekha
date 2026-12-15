"""What CI reads from GitHub's API about a pull request: its commits (R060) and its comments (R059).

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

Api = Callable[[str], list[Any] | None]
TIMEOUT = 60
# What gh needs from the environment, and nothing else of the job's.
ENV_KEYS = ("PATH", "HOME", "GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_CONFIG_DIR", "XDG_CONFIG_HOME", "LANG")


def gh_api(environ: Mapping[str, str]) -> Api:
    """An `Api` that runs `gh api` with the token in `environ`."""
    env = {k: v for k, v in environ.items() if k in ENV_KEYS}
    env["GH_PROMPT_DISABLED"] = "1"
    env["NO_COLOR"] = "1"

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
