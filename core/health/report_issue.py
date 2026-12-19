"""One GitHub issue for each thing the nightly run looks at, so a failure is told once and not every night anew.

    file(key, title, body)     the open issue for `key`: a dated comment when there is one, a new issue when not
    resolve(key, said)         says it is fixed and closes it, when there is one
    redact(text)               what may not stand in an issue, taken out

An issue is this one's when it carries the label and `<!-- rekha:<key> -->` in its body. GitHub is asked through
`gh`, always for the repo named, never for the one `gh` would pick in a fork. Texts go in through standard input.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import functools
import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from typing import Any

LABEL = "rekha-nightly"
LABEL_SAYS = "What the nightly run found. Rekha opens these and closes them when the same check passes again"
MAX_BODY = 60_000  # GitHub takes 65,536 characters
GH_S = 60

Gh = Callable[[list[str], str], "subprocess.CompletedProcess[str]"]


class FilingError(Exception):
    """GitHub didn't take it. The message says why."""


def run_gh(args: list[str], text: str = "", *, repo: str) -> subprocess.CompletedProcess[str]:
    argv = ["gh", *args, "--repo", repo]
    env = {k: v for k, v in os.environ.items() if k not in ("GH_REPO", "GH_HOST")} | {"GH_PROMPT_DISABLED": "1"}
    try:
        return subprocess.run(argv, input=text, text=True, capture_output=True, timeout=GH_S, env=env, check=False)
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, "", "GitHub's command `gh` isn't installed here")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(argv, 1, "", f"`gh` gave no answer ({type(exc).__name__})")


def gh_for(repo: str) -> Gh:
    return functools.partial(run_gh, repo=repo)


def _ask(gh: Gh, args: list[str], text: str = "") -> str:
    done = gh(args, text)
    if done.returncode != 0:
        why = next((s.strip() for s in (done.stderr or "").splitlines() if s.strip()), f"exit code {done.returncode}")
        raise FilingError(f"`gh {' '.join(args[:2])}` failed: {redact(why)[:300]}")
    return done.stdout


def marker(key: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9-]*", key):
        raise ValueError(f"not an issue key: {key!r}")
    return f"<!-- rekha:{key} -->"


def _open(mark: str, gh: Gh) -> list[dict[str, Any]]:
    """The open issues that carry this marker, the oldest first."""
    asked = ["issue", "list", "--state", "open", "--label", LABEL, "--limit", "200", "--json", "number,body,url"]
    said = _ask(gh, asked)
    try:
        issues = [i for i in json.loads(said) if mark in (i["body"] or "")]
        return sorted(issues, key=lambda i: int(i["number"]))
    except (ValueError, KeyError, TypeError):
        raise FilingError("`gh issue list` gave an answer that can't be read") from None


def file(key: str, title: str, body: str, *, gh: Gh, day: datetime.date | None = None) -> str:
    """Tell it on the open issue for `key`, or open one. Returns the issue's address."""
    mark = marker(key)
    there = _open(mark, gh)
    if there:
        number, url = str(there[0]["number"]), str(there[0].get("url") or "")
        _ask(gh, ["issue", "comment", number, "--body-file", "-"], _body(f"**Still so on {_day(day)}.** {body}"))
        return url or f"issue {number}"
    _ask(gh, ["label", "create", LABEL, "--description", LABEL_SAYS[:100], "--color", "B60205", "--force"])
    made = _ask(
        gh,
        ["issue", "create", "--title", redact(title)[:200], "--label", LABEL, "--body-file", "-"],
        _body(f"{mark}\n{body}"),
    )
    return made.strip().splitlines()[-1] if made.strip() else "a new issue"


def resolve(key: str, said: str = "", *, gh: Gh, day: datetime.date | None = None) -> list[str]:
    """Say "fixed" on the open issue for `key` and close it. Returns the addresses of what it closed."""
    closed = []
    for issue in _open(marker(key), gh):
        number = str(issue["number"])
        _ask(gh, ["issue", "comment", number, "--body-file", "-"], _body(f"**Fixed on {_day(day)}.** {said}".strip()))
        _ask(gh, ["issue", "close", number])
        closed.append(str(issue.get("url") or f"issue {number}"))
    return closed


def _day(day: datetime.date | None) -> str:
    return (day or datetime.datetime.now(datetime.UTC).date()).isoformat()


def _body(text: str) -> str:
    text = redact(text)
    return text if len(text) <= MAX_BODY else text[:MAX_BODY].rstrip() + "\n\n(cut here: too long for an issue)"


# --- what may not stand in an issue ----------------------------------------------------------------------------------

GONE = "[removed]"
_NAME = (  # a file's name (`test_token.py:12`) isn't one
    r"(?!\S*\.(?:py|tsx?|jsx?|toml|json|ya?ml|md|lock)\b)[\w.-]*(?:token|secret|passw(?:or)?d|passphrase|credential|api[_-]?key|private[_-]?key|access[_-]?key|"
    r"signing[_-]?key|encryption[_-]?key|database_url|db_url|dsn|session_?id|cookie|authorization)[\w.-]*"
)
_SECRET_NAME = re.compile(_NAME, re.IGNORECASE)
_PATTERNS = (
    # a key file, whole or cut off
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.DOTALL),
        GONE,
    ),
    # https://name:password@host
    (re.compile(r"(?<=://)[^\s/@:]*:[^\s/@]+(?=@)"), GONE),
    # Authorization: Bearer ...
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {GONE}"),
    # NAME=value, NAME: value, "name": "value", --name value
    (
        re.compile(
            rf"(?i)(?P<head>(?<![\w.-])(?:--)?{_NAME}[\"']?\s*(?:=(?!=)|:(?!:))\s*)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,;)}}\]]+)"
        ),
        rf"\g<head>{GONE}",
    ),
    (re.compile(rf"(?i)(?P<head>(?<![\w.-])--{_NAME}\s+)[^\s-]\S*"), rf"\g<head>{GONE}"),
    # keys with a known start, and signed web tokens
    (
        re.compile(
            r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|sk_live_|sk_test_|rk_live_|pk_live_|whsec_|xox[abposr]-|AKIA|ASIA|"
            r"AIza|ya29\.|npm_|pypi-|hf_|SG\.)[A-Za-z0-9_.-]{8,}"
        ),
        GONE,
    ),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)?"), GONE),
)
# A long run that looks drawn at random: one case and digits in hex, or both cases and digits
_RUN = re.compile(r"(?<![A-Za-z0-9_+=-])[A-Za-z0-9_+=-]{32,}(?![A-Za-z0-9_+=-])")
_HEX = re.compile(r"[0-9a-f]{32,}|[0-9A-F]{32,}")


def redact(text: str, env: Mapping[str, str] | None = None) -> str:
    """`text` without what looks like a secret: the values of this run's own secret variables wherever they stand,
    the patterns above, and long runs that look drawn at random. It takes out too much rather than too little."""
    values = {
        v for k, v in (os.environ if env is None else env).items() if _SECRET_NAME.search(k) and len(v.strip()) >= 6
    }
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, GONE)
    for pattern, put in _PATTERNS:
        text = pattern.sub(put, text)
    return _RUN.sub(_random, text)


def _random(m: re.Match[str]) -> str:
    run = m.group()
    kinds = (re.search(p, run) for p in ("[a-z]", "[A-Z]", "[0-9]"))
    return GONE if _HEX.fullmatch(run) or all(kinds) else run
