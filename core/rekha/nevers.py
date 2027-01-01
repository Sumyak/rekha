"""Whether a never's check can keep it, asked before the never is saved (section 03, R080).

A never is played back to the owner as checked, so it may be saved with a kind of check only when that check has
been shown to catch an example of what the owner means. For the kinds a pack's own check keeps (a banned API,
personal data) the pack's check is run on its own planted examples (`prove` in pack.toml: a file with
`never_problem(never, entries)` and, when it can say more than the kind, `looks_for(never, entries)` and
`cant_see(never, same)`). For a
rule about files the glob is tried on a file that breaks it, and for a command its words are read as the guard
reads them. The rest wait for code or name modules, which the profile checks already.

Only the interview asks this (`answer`, `never`, `confirm`): a profile already in a repo stays valid."""

from __future__ import annotations

import functools
import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from rekha import CORE
from rekha.pack import Pack
from rekha.profile import Problem
from rekha.shared import TOOLS, rules_tool

# Words no command holds: the never describes what happens rather than what is typed.
SPOKEN = {"to", "the", "a", "an", "any", "my", "our", "without", "when", "into"}


def _stack(layout: dict[str, Any]) -> ModuleType:
    """The repo's tools/stack.py with the pack's layout, as it will be once there is a repo."""
    spec = importlib.util.spec_from_file_location("stack", TOOLS / "stack.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    module.__dict__["LAYOUT"] = layout
    spec.loader.exec_module(module)
    return module


@functools.cache
def _load(path: Path, beside: tuple[str, ...] = (), layout: str = "") -> ModuleType:
    """A check, loaded from its file with the files that will be beside it, whatever layer has them (its own folder
    when none is given). What it imports there is taken out of `sys.modules` again, so none of its names shadows
    another module's. There is no repo yet, so a pack's check gets the pack's own layout (JSON, as the cache's key) as
    its `stack` (tools/stack.py)."""
    beside = beside or (str(path.parent),)
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location(f"rekha_pack_{path.stem}", path)
    if spec is None or spec.loader is None:  # pragma: no cover - load_pack checked the file is there
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    if layout:
        sys.modules["stack"] = _stack(json.loads(layout))
    sys.path[:0] = beside
    try:
        spec.loader.exec_module(module)
    finally:
        for folder in beside:
            sys.path.remove(folder)
        sys.modules.pop("stack", None)
        for name in set(sys.modules) - before - {spec.name}:
            if str(getattr(sys.modules[name], "__file__", None) or "").startswith(beside):
                del sys.modules[name]
    return module


def pack_check(pack: Pack, capability: str) -> ModuleType | None:
    """The pack's own check of a capability, when it can say whether it keeps a never."""
    how = pack.capabilities.get(capability)
    if how is None or not how.prove:
        return None
    _, folder, rel = pack.source(how.prove)
    layers = dict.fromkeys((folder, pack.root, *pack.parts.values(), CORE))
    beside = tuple(str((layer / rel).parent) for layer in layers)
    return _load(folder / rel, beside, json.dumps(pack.layout))


def looks_for(never: dict[str, Any], pack: Pack) -> str | None:
    """What the never's check looks for, in plain words, when the pack's check says it (the playback shows it)."""
    check = pack_check(pack, str(never.get("capability")))
    if check is None or not hasattr(check, "looks_for") or not isinstance(never.get("params"), dict):
        return None
    return check.looks_for(never, rules_tool().derived_instances(never, pack.layout["sides"]))


def cant_see(never: dict[str, Any], nevers: list[dict[str, Any]], pack: Pack) -> str | None:
    """What the never's check misses, in plain words, when the pack's check says it. `nevers`: all of them, because
    the one that looks for a service's package covers what the one for its address doesn't."""
    check = pack_check(pack, str(never.get("capability")))
    if check is None or not hasattr(check, "cant_see") or not isinstance(never.get("params"), dict):
        return None

    def sentence(n: dict[str, Any]) -> str:
        return " ".join(str(n.get("text", "")).casefold().split()).rstrip(".")

    return check.cant_see(never, [n for n in nevers if sentence(n) == sentence(never)])


def never_problems(nevers: Any, pack: Pack) -> list[Problem]:
    """A problem for each never whose check wouldn't catch what it names. Call it on nevers `validate_profile`
    passed."""
    out: list[Problem] = []
    for i, never in enumerate(nevers or []):
        if (found := _problem(never, pack)) is None:
            continue
        what, fix = found
        out.append(
            Problem(
                f"nevers[{i}] ({never.get('id')})",
                f"The `{never['capability']}` check can't keep this one yet, so it can't be saved as checked: {what}.",
                f"{fix[:1].upper()}{fix[1:]}; or save it as `prose-only` with the reason, if no check fits.",
            )
        )
    return out


def _problem(never: dict[str, Any], pack: Pack) -> tuple[str, str] | None:
    capability, params = never.get("capability"), never.get("params") or {}
    if capability != "prose-only" and capability not in pack.capabilities:
        return f"the {pack.name} stack has no check of this kind", "choose another kind of check"
    if capability == "boundary" and params.get("from") == params.get("to"):
        return f"`{params.get('from')}` can't be kept from itself", "name two different modules"
    if capability in ("immutable-path", "generated-path"):
        return _glob_problem(str(params.get("glob", "")))
    if capability == "ask-gate":
        for glob in params.get("paths") or []:
            if found := _glob_problem(str(glob)):
                return found
        for command in params.get("commands") or []:
            if found := _command_problem(str(command)):
                return found
        return None
    check = pack_check(pack, str(capability))
    return (
        check.never_problem(never, rules_tool().derived_instances(never, pack.layout["sides"]))
        if check is not None
        else None
    )


def _glob_problem(glob: str) -> tuple[str, str] | None:
    """The checks read a glob from the repo's top folder; a folder's name covers what is in it."""
    plain = glob.strip().strip("\"'`").replace("\\", "/")
    plain = re.sub(r"^(?:\./)+", "", plain)
    if not plain:
        return "a path is empty", "give the folder as `<folder>/**`, or the file"
    if plain != glob:
        return f"the check would never match `{glob}`", f"write `{plain}`"
    if glob.startswith(("/", "~")):
        return f"`{glob}` isn't in the repo", f"write it from the repo's top folder, like `{glob.lstrip('/~')}`"
    if " " in glob and "/" not in glob and "." not in glob:
        return f"`{glob}` is words, not a file or folder", "give the folder as `<folder>/**`, or the file"
    if re.search(r"[{\[]", glob):
        return f"the check doesn't read braces or brackets (`{glob}`)", "save one never for each"
    return None


def _command_problem(command: str) -> tuple[str, str] | None:
    """The guard reads the commands an agent runs, and matches the program and its words in order."""
    give = "give the command as it is typed, like `make deploy`"
    words = command.split()
    spoken = not words or words[0][:1].isupper() or words[0].endswith("ing") or SPOKEN & set(words)
    if spoken:
        return f"`{command}` describes something, and the guard reads the commands that are run", give
    try:
        shlex.split(command)
    except ValueError:
        return f"the guard can't read `{command}`", give
    if re.search(r"[|;&<>$`(){}*]", command):
        return f"`{command}` is more than one plain command", "give one command for each, as it is typed"
    return None
