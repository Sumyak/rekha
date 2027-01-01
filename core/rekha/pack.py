"""Stack packs: `packs/<name>/pack.toml` says what a stack provides (sections 06 and 13). A part
(`parts/<name>/part.toml`) is a piece several packs share, such as the React front end: a pack that lists it in
`parts` gets its files, capabilities, commands and pins, and wins where both say something."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rekha import CORE
from rekha.layout import LayoutError, read_layout

PACK_FLAGS = ("has_ui", "has_db", "has_api_contract")
PACK_KEYS = {
    "schema_version",
    "name",
    "detect",
    "requires",
    "flags",
    "commands",
    "capabilities",
    "versions",
    "images",
    "install",
    "reserved_modules",
    "reserved_features",
    "reserved_roles",
    "readiness",
    "parts",
    "layout",
}
PART_KEYS = {"schema_version", "name", "needs", "commands", "capabilities", "versions", "layout"}
# A capability's file is the pack's own; `core:` in front names one of Rekha's core, which any pack may use, and
# `<part>:` one of a part of the pack.
SOURCE = re.compile(r"(?:([a-z][a-z0-9-]*):)?(.+)")
CAPABILITY_KEYS = {"template", "planted", "dest", "planted_dest", "check", "prove"}


class PackError(Exception):
    pass


@dataclass(frozen=True)
class ReadinessCheck:
    """One check the pack adds to the readiness score of a repo Rekha didn't set up (R100): passed when any of
    `any_of`'s files is in the repo (and, where given, holds the text `contains`). Data only: no code runs."""

    id: str
    level: int
    what: str  # what is missing, said when no file matches
    where: str  # where the fix goes
    fix: str
    any_of: tuple[tuple[str, str | None], ...]  # (a file's path pattern, a text it must hold or None)


@dataclass(frozen=True)
class PackCapability:
    """How a pack checks one capability. An empty table means the check needs no per-capability
    file (for example, the core's guard covers it)."""

    id: str
    template: str | None = None
    planted: str | None = None
    dest: str | None = None
    planted_dest: str | None = None
    check: str | None = None
    prove: str | None = None  # the check's own file, which the interview asks whether it can keep a never (R080)


@dataclass(frozen=True)
class Pack:
    name: str
    root: Path
    detect: list[str]
    requires: list[str]
    flags: dict[str, bool]
    commands: dict[str, str]
    capabilities: dict[str, PackCapability]
    versions: dict[str, str]
    install: dict[str, str] = field(default_factory=dict)
    # Container images by reference, `name:tag@sha256:<digest>` (plan 08 T0, T11); apart from the exact
    # numeric pins in `versions`.
    images: dict[str, str] = field(default_factory=dict)
    # Names the stack itself uses, so a product's module or first feature can't take them
    # (for Django: the labels of the apps the pack installs, and a module's own files).
    reserved_modules: list[str] = field(default_factory=list)
    reserved_features: list[str] = field(default_factory=list)
    reserved_roles: list[str] = field(default_factory=list)  # a role's home is an address of its own
    # R100: the stacks the pack's readiness checks cover, and the checks.
    readiness_stacks: list[str] = field(default_factory=list)
    readiness: list[ReadinessCheck] = field(default_factory=list)
    parts: dict[str, Path] = field(default_factory=dict)  # each part's name and folder, in the order they are laid
    layout: dict[str, Any] = field(default_factory=dict)  # rekha.layout: written to the repo as tools/stack.toml

    def source(self, text: str) -> tuple[str, Path, str]:
        """A capability's file as (layer, that layer's folder, the path in it)."""
        return find_source(text, self.root, self.parts)


def find_source(text: str, own: Path, parts: dict[str, Path]) -> tuple[str, Path, str]:
    found = SOURCE.fullmatch(text)
    layer, rel = (found[1] or "pack", found[2]) if found else ("pack", text)
    folders = {"pack": own, "core": CORE, **parts}
    if layer not in folders:
        raise PackError(f"`{text}` names no layer. Fix: start it with core: or one of the pack's parts, or nothing.")
    return layer, folders[layer], rel


def read_toml(path: Path, what: str) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise PackError(f"{path} isn't valid TOML ({e}). Fix: correct the {what} file.") from None


def _str_list(data: dict[str, Any], key: str, where: Path) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise PackError(f'{where}: `{key}` must be a list of text. Fix: write it like {key} = ["a", "b"].')
    return list(value)


def _str_table(data: dict[str, Any], key: str, where: Path) -> dict[str, str]:
    value = data.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise PackError(f'{where}: [{key}] must map names to text. Fix: write each line as name = "value".')
    return dict(value)


READINESS_KEYS = {"id", "level", "what", "where", "fix", "any_of"}


def parse_readiness(data: dict[str, Any], where: Path) -> tuple[list[str], list[ReadinessCheck]]:
    """`[readiness]`: `stacks` (names, as the score names them) and `[[readiness.check]]` entries."""
    table = data.get("readiness", {})
    fix = (
        'Fix: write [readiness] stacks = ["Python"], then [[readiness.check]] with id, level (1-3), what, where, '
        'fix and any_of = [{ file = "pattern", contains = "text" }].'
    )
    if not isinstance(table, dict) or set(table) - {"stacks", "check"}:
        raise PackError(f"{where}: [readiness] holds only stacks and check. {fix}")
    stacks = _str_list(table, "stacks", where)
    entries = table.get("check", [])
    if not isinstance(entries, list):
        raise PackError(f"{where}: [[readiness.check]] must be a list of tables. {fix}")
    checks: list[ReadinessCheck] = []
    for entry in entries:
        ok = (
            isinstance(entry, dict)
            and set(entry) == READINESS_KEYS
            and all(isinstance(entry[k], str) and entry[k].strip() for k in ("id", "what", "where", "fix"))
            and isinstance(entry["level"], int)
            and not isinstance(entry["level"], bool)
            and entry["level"] in (1, 2, 3)
            and isinstance(entry["any_of"], list)
            and entry["any_of"]
            and all(
                isinstance(f, dict)
                and set(f) <= {"file", "contains"}
                and isinstance(f.get("file"), str)
                and f["file"]
                and isinstance(f.get("contains", ""), str)
                for f in entry["any_of"]
            )
        )
        if not ok:
            raise PackError(f"{where}: a [[readiness.check]] entry is wrong ({entry!r}). {fix}")
        any_of = tuple((f["file"], f.get("contains")) for f in entry["any_of"])
        checks.append(ReadinessCheck(entry["id"], entry["level"], entry["what"], entry["where"], entry["fix"], any_of))
    if len({c.id for c in checks}) != len(checks):
        raise PackError(f"{where}: two [[readiness.check]] entries share an id. {fix}")
    return stacks, checks


def _load_part(name: str, folder: Path) -> dict[str, Any]:
    path = folder / "part.toml"
    if not path.is_file():
        raise PackError(f"There's no part `{name}` in {folder.parent}. Fix: use a part that exists there.")
    data = read_toml(path, "part")
    extra = sorted(set(data) - PART_KEYS)
    if data.get("schema_version") != 1 or data.get("name") != name or extra:
        raise PackError(
            f"{path}: needs schema_version = 1, name = {name!r}, and only {', '.join(sorted(PART_KEYS))}. "
            "Fix: correct it."
        )
    return data


def _lacks(needs: dict[str, list[str]], layout: dict[str, Any], root: Path) -> list[str]:
    """What a part asks of its pack (`needs` in part.toml: keys of [layout], of [layout.run], and files) and the pack
    doesn't have."""
    given = root / "files.toml"
    written = {f.get("dest") for f in read_toml(given, "files").get("file", [])} if given.is_file() else set()
    return [
        *(f"`{key}` in [layout]" for key in needs.get("layout", []) if not layout.get(key)),
        *(f"`{key}` in [layout.run]" for key in needs.get("run", []) if not layout["run"].get(key)),
        *(f"a file `{name}`" for name in needs.get("files", []) if name not in written),
    ]


def _capabilities(
    data: dict[str, Any], path: Path, own: Path, parts: dict[str, Path], prefix: str = ""
) -> dict[str, PackCapability]:
    """The [capabilities.*] tables of a pack.toml or part.toml. `prefix` goes in front of a part's own files."""
    from rekha.rules import load_capabilities  # rules imports this module

    known = load_capabilities()
    raw_caps = data.get("capabilities", {})
    if not isinstance(raw_caps, dict):
        raise PackError(f"{path}: [capabilities] must be tables. Fix: write [capabilities.<id>].")
    capabilities: dict[str, PackCapability] = {}
    for cap_id, table in raw_caps.items():
        if cap_id not in known:
            raise PackError(
                f"{path}: capability `{cap_id}` isn't one of the core's ({len(known)} in core/capabilities.toml). "
                "Fix: use a core capability id."
            )
        if not isinstance(table, dict):
            raise PackError(f"{path}: [capabilities.{cap_id}] must be a table. Fix: write it as a table.")
        extra = sorted(set(table) - CAPABILITY_KEYS)
        if extra:
            raise PackError(
                f"{path}: [capabilities.{cap_id}] has unknown key {', '.join(extra)}. "
                f"Fix: use only {', '.join(sorted(CAPABILITY_KEYS))}."
            )
        if not all(isinstance(v, str) for v in table.values()):
            raise PackError(f"{path}: [capabilities.{cap_id}] values must be text. Fix: quote them.")
        for key in ("template", "planted", "prove"):
            src = table.get(key)
            if src is None:
                continue
            layer, folder, rel = find_source(src, own, parts)
            if not (folder / rel).is_file():
                raise PackError(
                    f"{path}: [capabilities.{cap_id}] {key} {src} doesn't exist in the pack. Fix: add the file."
                )
            if layer == "pack":
                table = table | {key: prefix + src}
        capabilities[cap_id] = PackCapability(id=cap_id, **table)
    return capabilities


def load_pack(rekha_root: Path, name: str) -> Pack:
    """Read and check `<rekha_root>/packs/<name>/pack.toml`, with the parts it lists."""
    root = Path(rekha_root) / "packs" / name
    path = root / "pack.toml"
    if not path.is_file():
        raise PackError(f"There's no pack `{name}` in {root.parent}. Fix: use a pack that exists there.")
    data = read_toml(path, "pack")
    version = data.get("schema_version")
    if version != 1:
        raise PackError(
            f"{path}: schema_version {version!r} isn't one this Rekha reads (1); it may need a newer Rekha. "
            "Fix: update the Rekha plugin."
        )
    if data.get("name") != name:
        raise PackError(f"{path}: name is {data.get('name')!r} but the folder is `{name}`. Fix: make them match.")
    unknown = sorted(set(data) - PACK_KEYS)
    if unknown:
        raise PackError(f"{path}: unknown key {', '.join(unknown)}. Fix: remove it, or add it to the core first.")

    flags = data.get("flags", {})
    if not isinstance(flags, dict):
        raise PackError(f"{path}: flags must be a table. Fix: write flags = {{ has_ui = true, ... }}.")
    bad_flags = sorted(k for k in flags if k not in PACK_FLAGS)
    if bad_flags:
        raise PackError(
            f"{path}: unknown flag {', '.join(bad_flags)} (has_jobs, has_ai and has_sensitive_data come from "
            "the answers E4, B4 and B2). "
            f"Fix: use only {', '.join(PACK_FLAGS)}."
        )
    if not all(isinstance(v, bool) for v in flags.values()):
        raise PackError(f"{path}: every flag must be true or false. Fix: write has_ui = true.")

    parts = {name: Path(rekha_root) / "parts" / name for name in _str_list(data, "parts", path)}
    shared = [_load_part(name, folder) for name, folder in parts.items()]
    capabilities: dict[str, PackCapability] = {}
    for part, folder in zip(shared, parts.values(), strict=True):
        capabilities |= _capabilities(part, folder / "part.toml", folder, parts, prefix=f"{part['name']}:")
    capabilities |= _capabilities(data, path, root, parts)
    try:
        layout = read_layout(data.get("layout", {}), *(part.get("layout", {}) for part in shared))
    except LayoutError as e:
        raise PackError(f"{path}: [layout] {e}") from None

    for part in shared:
        if lacks := _lacks(part.get("needs", {}), layout, root):
            raise PackError(f"{path}: the part `{part['name']}` needs {', '.join(lacks)} from the pack. Fix: add it.")

    readiness_stacks, readiness = parse_readiness(data, path)
    return Pack(
        name=name,
        root=root,
        detect=_str_list(data, "detect", path),
        requires=_str_list(data, "requires", path),
        flags={k: bool(flags.get(k, False)) for k in PACK_FLAGS},
        commands=_merged("commands", shared, data, path),
        capabilities=capabilities,
        versions=_merged("versions", shared, data, path),
        install=_str_table(data, "install", path),
        images=_str_table(data, "images", path),
        reserved_modules=_str_list(data, "reserved_modules", path),
        reserved_features=_str_list(data, "reserved_features", path),
        reserved_roles=_str_list(data, "reserved_roles", path),
        readiness_stacks=readiness_stacks,
        readiness=readiness,
        parts=parts,
        layout=layout,
    )


def _merged(key: str, shared: list[dict[str, Any]], data: dict[str, Any], path: Path) -> dict[str, str]:
    """A table of the pack, then what the same table of its parts adds to it, in that order."""
    out = _str_table(data, key, path)
    for table in shared:
        out |= {name: text for name, text in _str_table(table, key, path).items() if name not in out}
    return out
