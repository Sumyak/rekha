"""The one file a repo keeps Rekha's own tools in, `.rekha/tools.pyz` (section 02). `rekha/unpack.py` is its
`__main__.py`: it unpacks them where the repo's commands run them from."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from rekha import unpack

# What stays a file of its own in git: the settings a person or a command changes, and that a review should see.
SETTINGS = (".toml", ".yml", ".json")
FIXED_DATE = (1980, 1, 1, 0, 0, 0)


def packed(dest: str, kind: str) -> bool:
    """Whether a planned file goes in the archive: the code of Rekha's tools."""
    return kind == "owned" and dest.startswith("tools/") and PurePosixPath(dest).suffix not in SETTINGS


def build(files: dict[str, tuple[bytes, str]]) -> bytes:
    """The archive of `{path: (bytes, mode)}`."""
    main = Path(unpack.__file__).read_bytes()
    return archive([("__main__.py", main, "644"), *((name, *file) for name, file in sorted(files.items()))])


def archive(files: Iterable[tuple[str, bytes, str]]) -> bytes:
    """One zip of (path, bytes, mode): the same bytes on every computer (nothing compressed, no real dates)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name, data, mode in files:
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.create_system = 3  # as written on Unix, so the mode below counts
            info.external_attr = (0o100000 | int(mode, 8)) << 16
            z.writestr(info, data)
    return out.getvalue()
