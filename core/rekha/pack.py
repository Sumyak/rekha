"""Stack packs: `packs/<name>/pack.toml` says what a stack provides (sections 06 and 13)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
    "standing",
    "readiness",
}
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
    # R058, R063: the standing go-aheads the pack seeds (docs/decisions), as the playback says them:
    # {"says": text, "decisions": ["0002", ...], "unattended": [the ones that merge with nobody there]}.
    standing: dict[str, Any] = field(default_factory=dict)
    # R100: the stacks the pack's readiness checks cover, and the checks.
    readiness_stacks: list[str] = field(default_factory=list)
    readiness: list[ReadinessCheck] = field(default_factory=list)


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


def load_pack(rekha_root: Path, name: str) -> Pack:
    """Read and check `<rekha_root>/packs/<name>/pack.toml`."""
    from rekha.rules import load_capabilities  # rules imports this module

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
            if src is not None and not (root / src).is_file():
                raise PackError(
                    f"{path}: [capabilities.{cap_id}] {key} {src} doesn't exist in the pack. Fix: add the file."
                )
        capabilities[cap_id] = PackCapability(id=cap_id, **table)

    standing = data.get("standing", {})
    ok = (
        isinstance(standing, dict)
        and set(standing) <= {"says", "decisions", "unattended"}
        and isinstance(standing.get("says", ""), str)
        and all(isinstance(standing.get(k, []), list) for k in ("decisions", "unattended"))
        and all(isinstance(n, str) and n.isdigit() for k in ("decisions", "unattended") for n in standing.get(k, []))
        and set(standing.get("unattended", [])) <= set(standing.get("decisions", []))
    )
    if not ok or (standing and not (standing.get("says") and standing.get("decisions"))):
        raise PackError(
            f"{path}: [standing] needs says (text) and decisions (ids), and unattended only among them. "
            'Fix: write says = "…", decisions = ["0002"], unattended = [].'
        )

    readiness_stacks, readiness = parse_readiness(data, path)
    return Pack(
        name=name,
        root=root,
        detect=_str_list(data, "detect", path),
        requires=_str_list(data, "requires", path),
        flags={k: bool(flags.get(k, False)) for k in PACK_FLAGS},
        commands=_str_table(data, "commands", path),
        capabilities=capabilities,
        versions=_str_table(data, "versions", path),
        install=_str_table(data, "install", path),
        images=_str_table(data, "images", path),
        reserved_modules=_str_list(data, "reserved_modules", path),
        reserved_features=_str_list(data, "reserved_features", path),
        standing=dict(standing),
        readiness_stacks=readiness_stacks,
        readiness=readiness,
    )
