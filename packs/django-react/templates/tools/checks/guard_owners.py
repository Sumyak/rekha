"""The guard-owners check (section 05, R-GUARDS, Medium and up): CODEOWNERS makes the owner, and only
the owner, the code owner of every guard file, so GitHub asks the owner to approve any change to them
(with branch protection's code-owner review). The other half of R-GUARDS, an owned file changed without
a decision, is tools/guard/ci.py's, which the pull request workflow runs.

Each [[instance]] in tools/checks/guard_owners.toml has:
    codeowners   the CODEOWNERS file Rekha writes (.github/CODEOWNERS)
    guarded      the guard paths, written as CODEOWNERS patterns (`/.claude/`, `/Makefile`, ...)
    owner        the owner's GitHub login (identities.owner_github_login in .rekha/profile.json), or ""
                 until init step 10 records it
    placeholder  the owner CODEOWNERS names until then (`@REKHA_OWNER_TODO`, never a GitHub login)
    message      what was found; fix: what to do instead

Every CODEOWNERS GitHub might read (in .github/, the root or docs/) is judged as GitHub reads it: the
last line whose pattern matches a path wins, and its owners are the path's. So for each guard path, and
for paths inside each guarded folder (its files, a file of each common kind, and whatever path another
line names inside it), the winning line must name the owner alone. A line with no owner leaves its
paths with none. While the owner is still the placeholder, the file passes in a repo with no GitHub
remote, and fails once the repo has one (the workflow's checkout does).

The file is split as GitHub splits it, not as Python would: a line ends at a newline only, and its words
are parted by spaces and tabs only. So a no-break space or a Unicode line separator, which a reviewer
can't see, never makes this check read an owner where GitHub reads none. GitHub reads the name
CODEOWNERS in capitals only, and no file over 3 MB; either way the guard files would have no owner.

    matches(pattern, path) -> bool        a CODEOWNERS pattern, as GitHub matches it
    owners_of(line) -> (pattern, owners) | None

Written by Rekha; standard library only.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "guard-owners"
# Where GitHub looks for CODEOWNERS; it uses the first it finds, so each may be the one in force.
LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
# A file of each common kind inside a guarded folder, so a `*.py` line further down is seen too.
KINDS = ("x", "x.py", "x.ts", "x.tsx", "x.js", "x.mjs", "x.json", "x.toml", "x.md", "x.yml", "x.yaml", "x.sh", "x.txt")
MAX_BYTES = 3 * 1024 * 1024  # GitHub doesn't load a larger CODEOWNERS at all
BLANK = " \t"  # what parts the words of a line on GitHub; a no-break space doesn't


def validate(instance: dict[str, Any]) -> None:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    for key in ("codeowners", "placeholder"):
        if not isinstance(instance.get(key), str) or not instance[key]:
            raise checklib.DataError(f"{where}: no `{key}`. Fix: restore it from git, or render the repo again.")
    if not isinstance(instance.get("owner"), str) or not re.fullmatch(
        r"|[A-Za-z0-9][A-Za-z0-9-]{0,38}", instance["owner"]
    ):
        raise checklib.DataError(
            f'{where}: `owner` isn\'t a GitHub login. Fix: owner = "<login>", or "" until init step 10.'
        )
    if not checklib.strings(instance.get("guarded"), f"{where}: guarded"):
        raise checklib.DataError(f'{where}: no `guarded` paths. Fix: guarded = ["/.claude/", "/tools/guard/", ...].')


# --- CODEOWNERS, as GitHub reads it -------------------------------------------------------------------------


def rule_lines(text: str) -> list[str]:
    """The file's lines as GitHub counts them: ended by a newline (a Windows line end too), nothing else."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def owners_of(line: str) -> tuple[str, list[str]] | None:
    """A rule line's pattern and owners; None for a blank line or a comment. `#` starts a comment.
    Words are parted by spaces and tabs only, as on GitHub."""
    words = [w for w in re.split(f"[{BLANK}]+", line.strip(BLANK)) if w]
    if not words or words[0].startswith("#"):
        return None
    owners: list[str] = []
    for word in words[1:]:
        if word.startswith("#"):
            break
        owners.append(word)
    return words[0], owners


def _translate(body: str) -> str:
    out, i = "", 0
    while i < len(body):
        if body.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif body.startswith("**", i):
            out, i = out + ".*", i + 2
        elif body[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif body[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(body[i]), i + 1
    return out


_PATTERNS: dict[tuple[str, bool], re.Pattern[str]] = {}


def matches(pattern: str, path: str, wide: bool = False) -> bool:
    """GitHub's CODEOWNERS matching (gitignore's, mostly): a `/` at the start or in the middle ties the
    pattern to the root, otherwise it matches at any depth; a trailing `/` means a folder's contents; a
    pattern whose last part has no wildcard covers what is inside it too (`/apps/github`, `**/logs`),
    while `docs/*` is only the files directly in docs/.

    GitHub's page doesn't say what a last part like `gu*` or `*.py` does when it names a folder. `wide`
    reads it as git does (the folder, so all that is in it); without it, only the name itself matches.
    The check asks both ways, and the owner must win both."""
    if (pattern, wide) not in _PATTERNS:
        folder = pattern.endswith("/")
        body = pattern.strip("/")
        anchored = pattern.startswith("/") or "/" in body
        last = body.rsplit("/", 1)[-1]
        if folder:
            tail = "/.*"
        elif last == "*" or (any(c in last for c in "*?") and not wide):
            tail = ""
        else:
            tail = "(?:/.*)?"
        _PATTERNS[pattern, wide] = re.compile(("" if anchored else "(?:.*/)?") + _translate(body) + tail + r"\Z")
    return bool(_PATTERNS[pattern, wide].match(path))


def _examples(pattern: str) -> list[str]:
    """Paths a pattern matches, made from it: `/.claude/hooks/` -> `.claude/hooks/x`, `*.py` -> `x.py`."""
    body = pattern.strip("/").replace("**/", "").replace("/**", "/x").replace("**", "x")
    body = body.replace("*", "x").replace("?", "x")
    return [p for p in (body, f"{body}/x") if p]


def _paths(guard: str, rules: list[tuple[int, str, list[str]]], files: list[str]) -> list[str]:
    """The paths a guard stands for: the file itself, or for a folder its files, a file of each kind,
    and the paths inside it that any line's pattern names (anchored, or found at the folder's level)."""
    if not guard.endswith("/"):
        return [guard.lstrip("/")]
    folder = guard.strip("/") + "/"
    paths = [folder + k for k in KINDS] + [folder + "a/x.py"]
    paths += [f for f in files if f.startswith(folder)]
    for _, pattern, _ in rules:
        for example in _examples(pattern):
            for path in (example, folder + example):
                if path.startswith(folder) and matches(pattern, path, wide=True):
                    paths.append(path)
    return list(dict.fromkeys(paths))


def _on_github(root: Path) -> bool:
    """Whether the repo has a GitHub remote, as the pull request workflow's checkout does."""
    try:
        done = subprocess.run(
            ["git", "remote", "-v"], cwd=root, text=True, capture_output=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    urls = (
        [line.split()[1] for line in done.stdout.splitlines() if len(line.split()) >= 2] if done.returncode == 0 else []
    )
    return any(re.match(r"(?:[a-z+]+://)?(?:[^@/]+@)?github\.com[:/]", url) for url in urls)


def _check_file(rel: str, text: str, instance: dict[str, Any], files: list[str], on_github: bool) -> list[Violation]:
    rule, fix = instance["rule"], instance["fix"]
    expected = f"@{instance['owner']}" if instance["owner"] else instance["placeholder"]
    rules = [(n, *parsed) for n, line in enumerate(rule_lines(text), 1) if (parsed := owners_of(line))]
    found: dict[tuple[str, int | None], Violation] = {}
    for guard in checklib.strings(instance["guarded"], "guarded"):
        shown = guard.lstrip("/")
        for path in _paths(guard, rules, files):
            for wide in (False, True):  # as GitHub's page reads a wildcard, and as git does
                winner = next((r for r in reversed(rules) if matches(r[1], path, wide)), None)
                if winner is None:
                    what = f"`{shown}` has no code owner: no line covers `{path}`"
                    found.setdefault((guard, None), Violation(rule, rel, None, f"{instance['message']}: {what}", fix))
                    continue
                n, _, owners = winner
                if [o.casefold() for o in owners] != [expected.casefold()]:
                    who = " and ".join(owners) if owners else "nobody"
                    what = f"`{path}` is owned by {who} (line {n}), not by {expected} alone"
                    found.setdefault((guard, n), Violation(rule, rel, n, f"{instance['message']}: {what}", fix))
    out = list(found.values())
    if not instance["owner"] and on_github and instance["placeholder"] in text:
        out.append(
            Violation(
                rule,
                rel,
                None,
                f"{instance['message']}: the code owner is still the placeholder {instance['placeholder']}, "
                "and this repo is on GitHub",
                "record the owner's GitHub login (init step 10 writes identities.owner_github_login into "
                ".rekha/profile.json), then render the repo again: CODEOWNERS and this check follow it",
            )
        )
    return out


def _is_file(root: Path, rel: str) -> bool:
    """Whether the file is there under exactly this name: GitHub doesn't read `.github/codeowners`,
    which a disk that ignores letter case would find."""
    path = root / rel
    try:
        return path.is_file() and path.name in os.listdir(path.parent)
    except OSError:
        return False


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    every = checklib.all_files(root)
    for instance in instances:
        validate(instance)
        if files is None:
            paths = [p for p in LOCATIONS if _is_file(root, p)]
            if instance["codeowners"] not in paths:
                what = f"{instance['codeowners']} isn't there, so no change to a guard file waits for the owner"
                fix = "restore it from git (it is Rekha's file), or render the repo again"
                found.append(
                    Violation(instance["rule"], instance["codeowners"], None, f"{instance['message']}: {what}", fix)
                )
        else:
            paths = [f for f in files if f in LOCATIONS and _is_file(root, f)]
        github = bool(paths) and not instance["owner"] and _on_github(root)
        for rel in paths:
            if (root / rel).stat().st_size > MAX_BYTES:
                what = f"{rel} is over 3 MB, and GitHub reads no CODEOWNERS that large, so nothing has a code owner"
                fix = (
                    "cut it down to the lines that name owners; changing CODEOWNERS needs the owner's recorded decision"
                )
                found.append(Violation(instance["rule"], rel, None, f"{instance['message']}: {what}", fix))
                continue
            text = (root / rel).read_bytes().decode("utf-8", errors="replace")
            found += _check_file(rel, text, instance, every, github)
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [instance["codeowners"]]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A CODEOWNERS at the root (GitHub reads it when .github/ has none) that leaves out tools/guard/
    (or the first guard path)."""
    validate(instance)
    guarded = checklib.strings(instance["guarded"], "guarded")
    dropped = "/tools/guard/" if "/tools/guard/" in guarded else guarded[0]
    owner = f"@{instance['owner']}" if instance["owner"] else instance["placeholder"]
    lines = [f"{g} {owner}" for g in guarded if g != dropped]
    return {"CODEOWNERS": f"# Planted: {dropped} is left out.\n" + "\n".join(lines) + "\n"}
