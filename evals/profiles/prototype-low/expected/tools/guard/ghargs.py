"""gh's own arguments: which command a `gh` call runs, and for `gh api` its method, address and fields.
Words known only at run time ($VAR, $(…)) are never guessed: they come back as None."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from guard.shell import Command, program

# Flags that take a value, as the next word or attached (`-Rx`, `--repo=x`). Only what's needed to
# find the command words and read `gh api`; other flags are taken as having no value.
_VALUE_FLAGS = {
    "-R", "--repo", "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "-q", "--jq",
    "-t", "--template", "--hostname", "-p", "--preview", "--input", "--cache", "-b", "--body", "--body-file",
}  # fmt: skip
_SHORT_VALUE = {f[1] for f in _VALUE_FLAGS if len(f) == 2}


@dataclass(frozen=True)
class Flag:
    name: str  # "-X" or "--method"
    value: str | None  # None: no value, or a value known only at run time
    dynamic: bool = False


@dataclass(frozen=True)
class GhCall:
    """`group` and `action` are the first two command words (`pr`, `merge`); None when a word is known
    only at run time. `flags` and `positionals` are everything after `gh`."""

    group: str | None
    action: str | None
    flags: list[Flag]
    positionals: list[str | None]
    dynamic: bool  # a word known only at run time sits where a flag or a command word goes

    def has(self, *names: str) -> bool:
        return any(f.name in names for f in self.flags)

    def values(self, *names: str) -> list[Flag]:
        return [f for f in self.flags if f.name in names]


def parse_gh(cmd: Command) -> GhCall | None:
    if not cmd.argv or program(cmd.argv[0]) != "gh":
        return None
    args = cmd.argv[1:]
    unknown = {i - 1 for i in cmd.unknown if i >= 1}
    flags: list[Flag] = []
    positionals: list[str | None] = []
    dynamic = False
    i = 0
    while i < len(args):
        arg = args[i]
        if i in unknown:
            dynamic = True
            positionals.append(None)
        elif arg == "--":
            positionals.extend(None if j in unknown else args[j] for j in range(i + 1, len(args)))
            break
        elif arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if eq:
                flags.append(Flag(name, value))
            elif name in _VALUE_FLAGS and i + 1 < len(args):
                late = i + 1 in unknown
                flags.append(Flag(name, None if late else args[i + 1], late))
                i += 1
            else:
                flags.append(Flag(name, None))
        elif arg.startswith("-") and len(arg) > 1:
            for j in range(1, len(arg)):
                ch = arg[j]
                if ch in _SHORT_VALUE:
                    rest = arg[j + 1 :].removeprefix("=")
                    if rest:
                        flags.append(Flag(f"-{ch}", rest))
                    elif i + 1 < len(args):
                        late = i + 1 in unknown
                        flags.append(Flag(f"-{ch}", None if late else args[i + 1], late))
                        i += 1
                    else:
                        flags.append(Flag(f"-{ch}", None))
                    break
                flags.append(Flag(f"-{ch}", None))
        else:
            positionals.append(arg)
        i += 1
    group = positionals[0] if positionals else ""
    action = positionals[1] if len(positionals) > 1 else ""
    return GhCall(group, action, flags, positionals, dynamic)


@dataclass(frozen=True)
class ApiCall:
    """`gh api`: the address (lower case, no host, no query; None when known only at run time), the
    method (upper case; None when known only at run time), and the fields (a value is None when it is
    known only at run time or read from a file)."""

    endpoint: str | None
    method: str | None
    fields: dict[str, str | None] = field(default_factory=dict)
    from_file: bool = False  # --input: the body is a file the guard doesn't read
    dynamic: bool = False  # a field whose name is known only at run time

    @property
    def writes(self) -> bool:
        return self.method != "GET"


def parse_api(gh: GhCall) -> ApiCall:
    endpoint_word = gh.positionals[1] if len(gh.positionals) > 1 else ""
    endpoint = _normal(endpoint_word) if endpoint_word is not None else None
    fields: dict[str, str | None] = {}
    dynamic = False
    for f in gh.values("-f", "--raw-field", "-F", "--field"):
        if f.value is None:
            dynamic = True
            continue
        name, _, value = f.value.partition("=")
        if f.name in ("-F", "--field") and value.startswith("@"):
            fields[name] = None  # read from a file
        else:
            fields[name] = value
    from_file = gh.has("--input")
    method: str | None
    explicit = gh.values("-X", "--method")
    if explicit:
        method = explicit[-1].value.upper() if explicit[-1].value else None
    else:
        method = "POST" if fields or from_file or dynamic else "GET"
    if any(f.dynamic for f in gh.values("-f", "--raw-field", "-F", "--field")):
        dynamic = True
    return ApiCall(endpoint, method, fields, from_file, dynamic)


def _normal(endpoint: str) -> str:
    """The address as GitHub routes it: no host or query, %-escapes decoded, `//` folded, lower case."""
    e = re.sub(r"^https?://[^/]+(?:/api/v3)?", "", endpoint.strip(), flags=re.IGNORECASE)
    e = e.split("?", 1)[0]
    e = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), e)
    return re.sub(r"/{2,}", "/", e).strip("/").lower()
