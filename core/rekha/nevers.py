"""Whether a never's check can keep it, asked before the never is saved (section 03, R080).

A never is played back to the owner as checked, so it may be saved with a kind of check only when that check has
been shown to catch an example of what the owner means. For the kinds a pack's own check keeps (a banned API,
personal data) the pack's check is run on its own planted examples (`prove` in pack.toml: a file with
`never_problem(never, entries)` and, when it can say more than the kind, `looks_for(never, entries)` and
`cant_see(never, same)`). For the
kinds the guard keeps (files, commands) the guard's own matcher is tried on a file or a command that breaks the
rule. The rest wait for code or name modules, which the profile checks already.

Only the interview asks this (`answer`, `never`, `confirm`): a profile already in a repo stays valid."""

from __future__ import annotations

import functools
import importlib.util
import re
import shlex
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from guard.paths import matching_rel
from guard.rules.ask_gate import _runs
from guard.shell import Unparseable, split_commands
from rekha.pack import Pack
from rekha.profile import Problem
from rekha.shared import rules_tool

# Words no command holds: the never describes what happens rather than what is typed.
SPOKEN = {"to", "the", "a", "an", "any", "my", "our", "without", "when", "into"}


@functools.cache
def _load(path: Path) -> ModuleType:
    """The pack's check, loaded from its file with the files beside it. What it imports there is taken out of
    `sys.modules` again, so no name of the pack's shadows another module's."""
    folder, before = str(path.parent), set(sys.modules)
    spec = importlib.util.spec_from_file_location(f"rekha_pack_{path.stem}", path)
    if spec is None or spec.loader is None:  # pragma: no cover - load_pack checked the file is there
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    sys.path.insert(0, folder)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(folder)
        for name in set(sys.modules) - before - {spec.name}:
            if str(getattr(sys.modules[name], "__file__", None) or "").startswith(folder):
                del sys.modules[name]
    return module


def pack_check(pack: Pack, capability: str) -> ModuleType | None:
    """The pack's own check of a capability, when it can say whether it keeps a never."""
    how = pack.capabilities.get(capability)
    return _load(pack.root / how.prove) if how is not None and how.prove else None


def looks_for(never: dict[str, Any], pack: Pack) -> str | None:
    """What the never's check looks for, in plain words, when the pack's check says it (the playback shows it)."""
    check = pack_check(pack, str(never.get("capability")))
    if check is None or not hasattr(check, "looks_for") or not isinstance(never.get("params"), dict):
        return None
    return check.looks_for(never, rules_tool().derived_instances(never))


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
    return check.never_problem(never, rules_tool().derived_instances(never)) if check is not None else None


def _glob_problem(glob: str) -> tuple[str, str] | None:
    """The guard reads a glob like .gitignore does, from the repo's top folder."""
    plain = glob.strip().strip("\"'`").replace("\\", "/")
    plain = re.sub(r"^(?:\./)+", "", plain)
    if not plain:
        return "a path is empty", "give the folder as `<folder>/**`, or the file"
    if plain != glob:
        return f"the guard would never match `{glob}`", f"write `{plain}`"
    if glob.startswith(("/", "~")):
        return f"`{glob}` isn't in the repo", f"write it from the repo's top folder, like `{glob.lstrip('/~')}`"
    if " " in glob and "/" not in glob and "." not in glob:
        return f"`{glob}` is words, not a file or folder", "give the folder as `<folder>/**`, or the file"
    if re.search(r"\{[^}]*\}", glob):
        return f"the guard doesn't read braces (`{glob}`)", "save one never for each"
    folder = glob.rstrip("/")
    last = folder.rsplit("/", 1)[-1]
    if not re.search(r"[*?\[.]", last) and matching_rel(f"{folder}/planted.txt", [glob], ignore_case=True) is None:
        return f"`{glob}` names the folder itself, not what is in it", f"write `{folder}/**`, which covers both"
    return None


def _command_problem(command: str) -> tuple[str, str] | None:
    """The guard reads the commands an agent runs, and matches the program and its words in order."""
    give = "give the command as it is typed, like `make deploy`"
    words = command.split()
    spoken = not words or words[0][:1].isupper() or words[0].endswith("ing") or SPOKEN & set(words)
    if spoken:
        return f"`{command}` describes something, and the guard reads the commands that are run", give
    try:
        wanted = shlex.split(command)
        ran = split_commands(f"{command} planted")
    except (ValueError, Unparseable):
        return f"the guard can't read `{command}`", give
    if not any(_runs(cmd, wanted) for cmd in ran):
        name = wanted[0].rsplit("/", 1)[-1].lower() if wanted else ""
        return f"the guard would never match `{command}`", f"write it as `{' '.join([name, *wanted[1:]])}`"
    return None
