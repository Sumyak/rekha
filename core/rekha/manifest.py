"""`.rekha/manifest.json`: every file Rekha wrote, and whose it is now (sections 02 and 13).

- owned: Rekha regenerates it; a team edit needs a decision.
- seeded: written once, then the team's.
- vendored: an outside skill at a pinned commit, with its source and license.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from rekha.fsutil import atomic_write_text

KINDS = ("owned", "seeded", "vendored")
MODES = ("644", "755")
META = ("source", "commit", "license", "decision")
PATH = Path(".rekha/manifest.json")
SCHEMA_VERSION = 1


class ManifestError(Exception):
    pass


@dataclass(frozen=True)
class Entry:
    kind: str
    sha256: str
    mode: str
    source: str | None = None
    commit: str | None = None
    license: str | None = None
    decision: str | None = None

    def to_dict(self) -> dict[str, str]:
        return {k: v for k, v in dataclasses.asdict(self).items() if v is not None}


@dataclass(frozen=True)
class Drift:
    path: str
    kind: str
    state: str  # changed | missing


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_rel_path(rel: str) -> str:
    """A path inside the repo, relative, POSIX, already normal. Raises ValueError otherwise."""
    if not isinstance(rel, str) or not rel or "\\" in rel or rel.endswith("/"):
        raise ValueError(f"{rel!r} isn't a relative POSIX path")
    pure = PurePosixPath(rel)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in rel.split("/")):
        raise ValueError(f"{rel!r} must stay inside the repo, written without . or ..")
    if rel == PATH.as_posix():
        raise ValueError(f"{rel!r} is the manifest itself")
    return rel


def _check_entry(rel: str, kind: str, mode: str, meta: dict[str, Any]) -> None:
    if kind not in KINDS:
        raise ValueError(f"{rel}: kind {kind!r} isn't one of {', '.join(KINDS)}")
    if mode not in MODES:
        raise ValueError(f"{rel}: mode {mode!r} isn't one of {', '.join(MODES)}")
    unknown = sorted(set(meta) - set(META))
    if unknown:
        raise ValueError(f"{rel}: unknown detail {', '.join(unknown)}")
    if kind == "vendored":
        for key in ("source", "commit", "license"):
            if not meta.get(key):
                raise ValueError(f"{rel}: a vendored file needs its {key}")
    for key, value in meta.items():
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{rel}: {key} must be text")


def _executable(mode: int) -> bool:
    return bool(mode & stat.S_IXUSR)


class Manifest:
    def __init__(self, files: dict[str, Entry] | None = None):
        self.files: dict[str, Entry] = dict(files or {})

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Manifest) and self.files == other.files

    def __repr__(self) -> str:
        return f"Manifest({len(self.files)} files)"

    @classmethod
    def load(cls, root: Path) -> Manifest:
        path = Path(root) / PATH
        if not path.exists():
            return cls()
        fix = "Fix: restore it from git, or re-render with --overwrite-owned."
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ManifestError(f"{path} isn't valid JSON. {fix}") from None
        if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
            raise ManifestError(f"{path} must be an object with `files`. {fix}")
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ManifestError(
                f"{path} has schema_version {data.get('schema_version')!r}; this Rekha reads "
                f"{SCHEMA_VERSION}. Fix: update the Rekha plugin."
            )
        files: dict[str, Entry] = {}
        for rel, raw in data["files"].items():
            try:
                check_rel_path(rel)
                if not isinstance(raw, dict):
                    raise ValueError(f"{rel}: an entry must be an object")
                meta = {k: v for k, v in raw.items() if k not in ("kind", "sha256", "mode")}
                _check_entry(rel, raw.get("kind", ""), raw.get("mode", ""), meta)
                if not isinstance(raw.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", raw["sha256"]):
                    raise ValueError(f"{rel}: sha256 must be 64 hex characters")
            except ValueError as e:
                raise ManifestError(f"{path}: {e}. {fix}") from None
            files[rel] = Entry(kind=raw["kind"], sha256=raw["sha256"], mode=raw["mode"], **meta)
        return cls(files)

    def dumps(self) -> str:
        data = {
            "schema_version": SCHEMA_VERSION,
            "files": {rel: self.files[rel].to_dict() for rel in sorted(self.files)},
        }
        return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    def save(self, root: Path) -> None:
        atomic_write_text(Path(root) / PATH, self.dumps())

    def record(self, rel_path: str, kind: str, data: bytes, mode: str, **meta: Any) -> Entry:
        check_rel_path(rel_path)
        _check_entry(rel_path, kind, mode, meta)
        entry = Entry(kind=kind, sha256=sha256_bytes(data), mode=mode, **meta)
        self.files[rel_path] = entry
        return entry

    def get(self, rel_path: str) -> Entry | None:
        return self.files.get(rel_path)

    def remove(self, rel_path: str) -> None:
        self.files.pop(rel_path, None)

    def drift(self, root: Path) -> list[Drift]:
        """Owned and vendored files that changed (content or executable bit) or went missing.
        Seeded files are the team's, so editing or deleting them is never drift."""
        out = []
        for rel in sorted(self.files):
            entry = self.files[rel]
            if entry.kind == "seeded":
                continue
            state = file_drift(Path(root) / rel, entry)
            if state:
                out.append(Drift(rel, entry.kind, state))
        return out


def file_drift(path: Path, entry: Entry) -> str | None:
    """`missing`, `changed` or None for one file against its entry."""
    if path.is_symlink() or not path.is_file():
        return "missing"
    if sha256_bytes(path.read_bytes()) != entry.sha256:
        return "changed"
    if _executable(path.stat().st_mode) != _executable(int(entry.mode, 8)):
        return "changed"
    return None
