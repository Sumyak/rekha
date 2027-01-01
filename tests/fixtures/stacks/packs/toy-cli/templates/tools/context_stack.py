"""What the toy stack knows about a module, read from the code. tools/context.py says what it asks of this file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PUBLIC, SCHEMAS, WORKFLOW = "index.js", "schemas.js", "workflow.js"
IMPORT = re.compile(r"""^(?:import|export)\b[^"']*?(?:\{([^}]*)\}\s*from\s*)?["'](\.[^"']+)["']""", re.M)
MADE = re.compile(r"^export (?:async )?(?:function|const|class) (\w+)([^\n]*)", re.M)


@dataclass(frozen=True)
class Link:
    name: str
    path: str
    line: int
    sure: bool


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def code_files(root: Path) -> list[Path]:
    return sorted((Path(root) / "src").rglob("*.js"))


def is_code(path: str) -> bool:
    return path.startswith("src/") and path.endswith(".js")


def is_test(path: str) -> bool:
    return path.endswith(".test.js")


def is_public(path: str) -> bool:
    return re.fullmatch(r"src/[^/]+/index\.js", path) is not None


def is_migration(path: str) -> bool:
    return False


def shapes_api(path: str) -> bool:
    return False


def dotted(path: str) -> str:
    return path


def files_of(name: str) -> tuple[str, ...]:
    return (name,)


def features(root: Path, module: str) -> list[str]:
    return []


def endpoints(root: Path) -> list[Any]:
    return []


def other_ways(root: Path, module: str) -> list[Any]:
    return []


def ways_in(root: Path, module: str) -> list[str]:
    return []


def events_sent(root: Path, module: str) -> list[tuple[str, str, int]]:
    return []


def public_names(text: str | None) -> dict[str, str]:
    """{name: signature}, the signature empty for a name handed on from another file."""
    found = {m[1]: f"{m[1]}{m[2]}".rstrip(" {;") for m in MADE.finditer(text or "")}
    handed = [n.split(" as ")[-1].strip() for m in IMPORT.finditer(text or "") for n in (m[1] or "").split(",")]
    return found | {n: "" for n in handed if n and n not in found}


def public_api(root: Path, module: str) -> list[dict[str, Any]]:
    path = Path(root) / "src" / module / PUBLIC
    text, out = _read(path), []
    for name, said in public_names(text).items():
        home = next((m[2] for m in IMPORT.finditer(text) if name in (m[1] or "")), None)
        file = (path.parent / home).resolve().relative_to(Path(root).resolve()) if home else Path("src") / module / PUBLIC
        made = {m[1]: m for m in MADE.finditer(_read(Path(root) / file))}
        line = _read(Path(root) / file).count("\n", 0, made[name].start()) + 1 if name in made else 1
        whole = said or public_names(_read(Path(root) / file)).get(name, name)
        out.append({"name": name, "signature": whole, "source": file.as_posix(), "line": line, "sure": name in made, "home": home and file.as_posix() or "", "real": name})
    return out


def source_of(text: str | None, name: str) -> str | None:
    m = next((m for m in MADE.finditer(text or "") if m[1] == name), None)
    return None if m is None or text is None else re.split(r"\n(?=\S)(?!\})", text[m.start() :], maxsplit=1)[0]


def importers_of(root: Path, dotted: str, files: list[Path] | None = None) -> list[Link]:
    root, out = Path(root).resolve(), []
    for path in files or code_files(root):
        text = _read(path)
        for m in IMPORT.finditer(text):
            if (path.resolve().parent / m[2]).resolve() == root / dotted:
                rel = path.resolve().relative_to(root).as_posix()
                out += [Link(n.strip(), rel, text.count("\n", 0, m.start()) + 1, True) for n in (m[1] or "").split(",")]
    return out


def links_to(root: Path, module: str, files: list[Path] | None = None) -> list[Link]:
    return [u for u in importers_of(root, f"src/{module}/{PUBLIC}", files) if not u.path.startswith(f"src/{module}/")]


def tests_of(root: Path, module: str) -> list[tuple[str, int]]:
    count = len([p for p in (Path(root) / "src" / module).rglob("*.test.js")])
    return [(f"src/{module}/", count)] if count else []
