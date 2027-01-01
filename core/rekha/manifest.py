"""`.rekha/manifest.json`: every file Rekha wrote, and whose it is now (sections 02 and 13).

- owned: Rekha regenerates it; a team edit is kept only with `rekha render --keep-edits`, which marks it `edited`.
- seeded: written once, then the team's.
- vendored: an outside skill at a pinned commit, with its source and license.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from rekha.fsutil import atomic_write_text

KINDS = ("owned", "seeded", "vendored")
LINK = "link"  # a symbolic link; the file's content is where it points
MODES = ("644", "755", LINK)
META = ("source", "commit", "license", "edited")
PATH = Path(".rekha/manifest.json")
AS_WRITTEN = ".rekha/as-written.zip"  # rekha/written.py
SCHEMA_VERSION = 1
# Rekha's own input and bookkeeping. The render never writes or removes these, and neither does
# anything a manifest lists; nor anything in a `.git` folder.
OWN_FILES = (
    ".rekha/profile.json",
    ".rekha/profile.draft.json",
    ".rekha/profile.draft.backup.json",
    PATH.as_posix(),
    AS_WRITTEN,
)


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
    edited: str | None = None  # "yes": the team's own version, kept by every render

    def to_dict(self) -> dict[str, str]:
        return {k: v for k, v in dataclasses.asdict(self).items() if v is not None}


@dataclass(frozen=True)
class Drift:
    path: str
    kind: str
    state: str  # changed | missing


def version_number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def never_written(rel: str) -> bool:
    """Rekha's own files or git's folder, compared the way a disk that ignores case (macOS,
    Windows) or trailing dots and spaces (Windows) would: `.GIT/hooks/x` is `.git/hooks/x` there."""
    parts = [part.casefold().rstrip(". ") for part in rel.split("/")]
    return ".git" in parts or "/".join(parts) in OWN_FILES


def check_rel_path(rel: str) -> str:
    """A path inside the repo that Rekha may write: relative, POSIX, already normal, with no
    control or invisible characters, and not one of Rekha's own files or git's. Raises ValueError."""
    if not isinstance(rel, str) or not rel or "\\" in rel or rel.endswith("/"):
        raise ValueError(f"{rel!r} isn't a relative POSIX path")
    pure = PurePosixPath(rel)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in rel.split("/")):
        raise ValueError(f"{rel!r} must stay inside the repo, written without . or ..")
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in rel):
        raise ValueError(f"{rel!r} holds a control or invisible character")
    if never_written(rel):
        raise ValueError(
            f"{rel!r} is one Rekha never writes (its profile, draft, manifest and as-written.zip, and git's folder)"
        )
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
    if meta.get("edited") is not None and kind != "owned":
        raise ValueError(f"{rel}: only an owned file is marked edited")


def _executable(mode: int) -> bool:
    return bool(mode & stat.S_IXUSR)


TOP_KEYS = ("schema_version", "rekha_version", "files", "profile_sha256")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


class Manifest:
    def __init__(
        self,
        files: dict[str, Entry] | None = None,
        profile_sha256: str | None = None,
        rekha_version: str | None = None,
    ):
        self.files: dict[str, Entry] = dict(files or {})
        # The profile the files were rendered from (plan 08 T0; T3 says what it covers and checks it).
        self.profile_sha256 = profile_sha256
        self.rekha_version = rekha_version  # the Rekha that wrote the files; none before 0.2.0

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Manifest) and vars(self) == vars(other)

    def __repr__(self) -> str:
        return f"Manifest({len(self.files)} files)"

    @classmethod
    def load(cls, root: Path) -> Manifest:
        path = Path(root) / PATH
        if not path.exists():
            return cls()
        fix = (
            "Fix: restore it from git, or delete it and re-render with --overwrite-owned "
            "(seeded files are kept as they are)."
        )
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
        unknown = sorted(set(data) - set(TOP_KEYS))
        if unknown:
            raise ManifestError(
                f"{path} has unknown key {', '.join(unknown)}. Fix: update the Rekha plugin, if a newer one wrote "
                f"this file. Otherwise: {fix.removeprefix('Fix: ')}"
            )
        profile_hash = data.get("profile_sha256")
        if "profile_sha256" in data and not (
            isinstance(profile_hash, str) and re.fullmatch(r"[0-9a-f]{64}", profile_hash)
        ):
            raise ManifestError(f"{path}: profile_sha256 must be 64 hex characters. {fix}")
        version = data.get("rekha_version")
        if "rekha_version" in data and not (isinstance(version, str) and VERSION.fullmatch(version)):
            raise ManifestError(f"{path}: rekha_version must be a version like 0.2.0. {fix}")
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
        return cls(files, profile_hash, version)

    def dumps(self) -> str:
        data: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "files": {rel: self.files[rel].to_dict() for rel in sorted(self.files)},
        }
        if self.profile_sha256 is not None:
            data["profile_sha256"] = self.profile_sha256
        if self.rekha_version is not None:
            data["rekha_version"] = self.rekha_version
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

    def written_by(self, asked_by: str) -> tuple[int, ...] | None:
        """The version of Rekha that wrote the files; `asked_by`, the one that asked the questions, where the files
        are from before the manifest said so. None where nothing was written yet."""
        return version_number(self.rekha_version or asked_by) if self.files else None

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


def content(path: Path, mode: str) -> bytes | None:
    """What is at the path, as Rekha would have written it: a file's bytes, or where a link points. None where that
    isn't there. A computer that can't make links holds git's stand-in, a file with the link's target in it."""
    if mode == LINK and path.is_symlink():
        return os.readlink(path).encode("utf-8")
    return path.read_bytes() if path.is_file() and not path.is_symlink() else None


def file_drift(path: Path, entry: Entry) -> str | None:
    """`missing`, `changed` or None for one file against its entry."""
    there = content(path, entry.mode)
    if there is None:
        return "missing"
    if sha256_bytes(there) != entry.sha256:
        return "changed"
    if entry.mode == LINK:
        return None
    if _executable(path.stat().st_mode) != _executable(int(entry.mode, 8)):
        return "changed"
    return None
