"""What the dependency checks share (R-COOLDOWN, R-LOCK, R-CVE): reading uv's and pnpm's settings
and lockfiles, durations, and whether git would commit a file.

pnpm-workspace.yaml is read with a small reader for the YAML pnpm's settings use: `key: value`,
flow lists and maps (`[a, b]`, `{a: true}`), block lists (`- a`) and block maps (`name: true`),
quoted text and comments. Anything else (anchors, aliases, tags, multi-line text, several
documents, backslash escapes in quoted text) stops the check with a message, so a setting it can't read is
never taken as absent. pnpm reads `yes`, `on`, `"true"` and the like as true (and `no`, `off`,
`"false"` as false), so a switch is judged with `switch()`, never by comparing with True or False.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import checklib


class YamlError(ValueError):
    """The file uses YAML this reader doesn't read. `line` is 1-based."""

    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line = line


# --- durations --------------------------------------------------------------------------------------

_UNITS = {"minute": 1 / 1440, "min": 1 / 1440, "hour": 1 / 24, "h": 1 / 24, "day": 1, "d": 1, "week": 7, "w": 7}


def days_of(text: str) -> float | None:
    """A relative duration as days: `7 days`, `1 week`, `P7D`, `PT168H`, `168 hours`. None for
    anything else (an absolute date is no cooldown: it never moves)."""
    text = text.strip()
    iso = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", text, re.I)
    if iso and text.upper() not in ("P", "PT"):
        weeks, days, hours, minutes = (int(g) if g else 0 for g in iso.groups())
        return weeks * 7 + days + hours / 24 + minutes / 1440
    friendly = re.fullmatch(r"(\d+)\s*([a-z]+?)s?", text, re.I)
    if friendly and friendly.group(2).lower() in _UNITS:
        return int(friendly.group(1)) * _UNITS[friendly.group(2).lower()]
    return None


def days_text(days: int) -> str:
    return f"{days} day" + ("s" if days != 1 else "")


# --- git ----------------------------------------------------------------------------------------------------


def in_git(root: Path) -> bool:
    done = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=root, text=True, capture_output=True, check=False
    )
    return done.returncode == 0 and done.stdout.strip() == "true"


def ignored(paths: list[str], root: Path) -> set[str]:
    """The paths git ignores (so would never commit); none outside a git repo."""
    if not paths or not in_git(root):
        return set()
    done = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],
        cwd=root,
        input="\n".join(paths) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    return {line.strip() for line in done.stdout.splitlines() if line.strip()}


def committable(root: Path) -> list[str] | None:
    """Every file git would commit (tracked, or new and not ignored), or None outside a git repo."""
    if not in_git(root):
        return None
    done = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        return None
    names = [n for n in done.stdout.decode("utf-8", "replace").split("\0") if n]
    return sorted({n for n in names if (root / n).is_file() and not (root / n).is_symlink()})


# --- files by name ----------------------------------------------------------------------------------------------


def named(name: str, files: list[str]) -> list[str]:
    """The files called `name`, in any folder."""
    return [f for f in files if f.rsplit("/", 1)[-1] == name]


def folder(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def sibling(path: str, name: str) -> str:
    return f"{folder(path)}/{name}" if folder(path) else name


def line_of(text: str, pattern: str) -> int | None:
    m = re.search(pattern, text, re.M)
    return text.count("\n", 0, m.start()) + 1 if m else None


# --- uv ---------------------------------------------------------------------------------------------------------


def read_toml(path: Path, rel: str) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise checklib.DataError(f"{rel} isn't valid TOML ({e}). Fix: correct it.") from None


def uv_settings(rel: str, root: Path) -> dict[str, Any] | None:
    """The uv settings a pyproject.toml or uv.toml holds: [tool.uv] of the one, the whole of the other."""
    data = read_toml(root / rel, rel)
    if rel.rsplit("/", 1)[-1] == "uv.toml":
        return data
    tool = data.get("tool", {})
    uv = tool.get("uv") if isinstance(tool, dict) else None
    return uv if isinstance(uv, dict) else None


def is_uv_project(rel: str, root: Path) -> bool:
    data = read_toml(root / rel, rel)
    return isinstance(data.get("project"), dict)


# --- pnpm-workspace.yaml -----------------------------------------------------------------------------------------


def _scalar(text: str, line: int) -> Any:
    text = text.strip()
    if text.startswith(("&", "*", "!", "|", ">")):
        raise YamlError(line, "anchors, aliases, tags and multi-line text aren't read here")
    if text[:1] in "\"'":
        quote = text[0]
        end = text.find(quote, 1)
        if end == -1 or text[end + 1 :].strip():
            raise YamlError(line, "a quoted value isn't closed")
        return _plain(text[1:end], line)
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~", ""):
        return None
    if re.fullmatch(r"[-+]?\d+", text):
        return int(text)
    if re.fullmatch(r"[-+]?\d+\.\d*", text):
        return float(text)
    return text


def _plain(quoted: str, line: int) -> str:
    """The text inside quotes, which must be what it looks like: YAML reads `\\u0065` as `e`, so an
    escape could spell a setting's name in a way this reader wouldn't know."""
    if "\\" in quoted:
        raise YamlError(line, "an escape (`\\`) in quoted text isn't read here")
    return quoted


def _split_flow(text: str, line: int) -> list[str]:
    parts, depth, quote, start = [], 0, "", 0
    for i, c in enumerate(text):
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    if quote or depth:
        raise YamlError(line, "a list or map isn't closed on its line")
    parts.append(text[start:])
    return [p for p in (p.strip() for p in parts) if p]


def _key(text: str, line: int) -> tuple[str, str]:
    """`key: value` -> (key, value text); the key may be quoted."""
    if text[:1] in "\"'":
        end = text.find(text[0], 1)
        if end == -1 or not text[end + 1 :].lstrip().startswith(":"):
            raise YamlError(line, "a quoted key isn't followed by `:`")
        return _plain(text[1:end], line), text[end + 1 :].lstrip()[1:]
    if text[:1] in "&*!?|>%@`{[":
        # YAML reads `&a name:` and `!!str name:` as the key `name`; a whole file may be one `{...}` map.
        raise YamlError(line, "a key that starts with a YAML mark (an anchor, alias, tag or flow map) isn't read here")
    m = re.match(r"([^:#]+?):(?:\s|$)(.*)", text)
    if m is None:
        raise YamlError(line, "a line here isn't `key: value`")
    return m.group(1).strip(), m.group(2)


def _value(text: str, line: int) -> Any:
    text = text.strip()
    if text.startswith("["):
        if not text.endswith("]"):
            raise YamlError(line, "a list must close on its own line")
        return [_value(p, line) for p in _split_flow(text[1:-1], line)]
    if text.startswith("{"):
        if not text.endswith("}"):
            raise YamlError(line, "a map must close on its own line")
        out = {}
        for part in _split_flow(text[1:-1], line):
            key, rest = _key(part, line)
            out[key] = _value(rest, line)
        return out
    return _scalar(text, line)


def _strip_comment(raw: str) -> str:
    quote = ""
    for i, c in enumerate(raw):
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c == "#" and (i == 0 or raw[i - 1] in " \t"):
            return raw[:i].rstrip()
    return raw.rstrip()


def read_pnpm_workspace(text: str) -> tuple[dict[str, Any], dict[str, int]]:
    """(the top-level settings, the line of each) of a pnpm-workspace.yaml. Raises YamlError."""
    settings: dict[str, Any] = {}
    lines: dict[str, int] = {}
    current: str | None = None
    text = text.removeprefix("\ufeff")  # a byte-order mark: YAML skips it, so the first key is read as it is
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.strip() in ("---", "...") and n == 1:
            continue
        if raw.strip() in ("---", "..."):
            raise YamlError(n, "a second document isn't read here")
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(n, "indentation with tabs isn't YAML")
        body = _strip_comment(raw)
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip())
        if indent == 0:
            key, rest = _key(body, n)
            if key in settings:
                raise YamlError(n, f"`{key}` is set twice")
            lines[key] = n
            if rest.strip():
                settings[key] = _value(rest, n)
                current = None
            else:
                settings[key] = None
                current = key
            continue
        if current is None:
            raise YamlError(n, "an indented line here belongs to no setting")
        item = body.strip()
        holder = settings[current]
        if item.startswith("- ") or item == "-":
            if holder is None:
                holder = settings[current] = []
            if not isinstance(holder, list):
                raise YamlError(n, f"`{current}` mixes a list and a map")
            holder.append(_value(item[1:], n))
        else:
            if holder is None:
                holder = settings[current] = {}
            if not isinstance(holder, dict):
                raise YamlError(n, f"`{current}` mixes a list and a map")
            key, rest = _key(item, n)
            if not rest.strip():
                raise YamlError(n, "a map nested more than one level isn't read here")
            holder[key] = _value(rest, n)
    return settings, lines


def pnpm_workspace(rel: str, root: Path) -> tuple[dict[str, Any], dict[str, int]]:
    try:
        text = (root / rel).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise checklib.DataError(
            f"{rel} isn't UTF-8 text, so its install settings can't be checked. Fix: save it as UTF-8."
        ) from None
    try:
        return read_pnpm_workspace(text)
    except YamlError as e:
        raise checklib.DataError(
            f"{rel}:{e.line} can't be read by Rekha's checks ({e}), so its install settings can't be checked. "
            "Fix: write pnpm's settings as plain `key: value` lines, lists and maps."
        ) from None


_TRUE, _FALSE = ("true", "yes", "on", "y"), ("false", "no", "off", "n")


def switch(value: Any) -> bool | None:
    """An on/off setting as pnpm reads it: true, false, or None for a value that is neither. pnpm
    takes `yes`, `on` and `"true"` for true and `no`, `off` and `"false"` for false, whatever the case."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in _TRUE + _FALSE:
        return value.strip().lower() in _TRUE
    return None


# Where pnpm's settings can come from other than pnpm-workspace.yaml itself: nothing checks them there.
# `{}` is what the rule relies on (the cooldown, the allow list).
PNPM_ELSEWHERE = {
    "include": "`include` hands pnpm's settings to another file or package, where {} isn't checked",
    "configDependencies": (
        "`configDependencies` installs packages whose hooks can change pnpm's settings, so {} isn't checked"
    ),
    "pnpmfile": (
        "`pnpmfile` names a script whose hooks can change pnpm's settings and what it installs, so {} isn't checked"
    ),
    "globalPnpmfile": (
        "`globalPnpmfile` names a script whose hooks can change pnpm's settings and what it installs, "
        "so {} isn't checked"
    ),
}
PNPMFILES = (".pnpmfile.cjs", ".pnpmfile.mjs")  # pnpm runs one beside pnpm-workspace.yaml without being told


def pnpm_settings_elsewhere(
    rel: str, settings: dict[str, Any], lines: dict[str, int], every: list[str], thing: str
) -> list[tuple[str, int | None, str, str]]:
    """(path, line, what, fix) for each way this workspace's settings can be set or changed outside
    its pnpm-workspace.yaml: an `include`, config packages, or a pnpmfile (its `updateConfig` hook
    may set any setting, and its other hooks choose what is installed). `thing` is what the rule
    relies on those settings for."""
    found: list[tuple[str, int | None, str, str]] = []
    for key, what in PNPM_ELSEWHERE.items():
        if key in settings:
            fix = f"remove `{key}` and write pnpm's settings in {rel} itself"
            found.append((rel, lines.get(key), what.format(thing), fix))
    for name in PNPMFILES:
        path = sibling(rel, name)
        if path in every:
            what = f"{name} is a script pnpm runs: its hooks can change pnpm's settings and what it installs"
            found.append(
                (path, None, f"{what}, so {thing} isn't checked", f"remove {path}; pnpm's settings go in {rel}")
            )
    return found


_REMOTE = re.compile(r"(?:https?|git(?:\+[a-z]+)?|ssh|github|gitlab|bitbucket):", re.I)


def pnpm_locked_elsewhere(text: str) -> list[tuple[int, str]]:
    """(line, package name) for each package a pnpm-lock.yaml takes from a git repository or a URL
    instead of the registry: its key is `name@<a URL>`, or its resolution says git."""
    found = []
    section, key_line, name, spec = "", 0, "", ""
    for n, raw in enumerate(text.splitlines(), 1):
        if raw and not raw[0].isspace():
            section = raw.split(":", 1)[0].strip()
            continue
        if section != "packages":
            continue
        entry = re.match(r"  (['\"]?)((?:@[^@/\s]+/)?[^@\s'\"]+)@(.+?)\1:\s*$", raw)
        if entry:
            key_line, name, spec = n, entry.group(2), entry.group(3)
            if _REMOTE.match(spec):
                found.append((key_line, name))
            continue
        git = re.match(r"\s+resolution: \{.*\b(?:gitHosted: true|type: git)\b", raw)
        if git and name and (key_line, name) not in found:
            found.append((key_line, name))
    return found


def package_name(entry: str) -> str:
    """`@scope/name@1.2.3` -> `@scope/name`; `name@^2` -> `name`; a pattern stays as written."""
    at = entry.rfind("@")
    return entry[:at] if at > 0 else entry
