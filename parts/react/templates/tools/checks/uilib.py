"""What the UI checks (nav-map, a11y, design-tokens, ui-states) share: the frontend's facts, the screen map
read as plain data, the routes, and a screen's files.

The screen map is `frontend/src/app/nav.ts`; it is read here as plain data (strings, lists, objects and
`...roles`), never run, so what the check sees is exactly what is written. A map written any other way
(a variable, a function call, a spread of something else) is refused with the fix: it could hide a
screen from every check. Written by Rekha; standard library only, plus Node for the facts.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import checklib

NAV = "frontend/src/app/nav.ts"
ROLES = "frontend/src/shared/roles.ts"
LINKS = "frontend/src/shared/links.ts"
ROUTES = "frontend/src/app/routes"
ROLE_SCREENS = f"{checklib.stack.MODULES}/accounts/role_screens.json"
FRONTEND_CODE = "frontend/src/**/*.{ts,tsx}"
CODE_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
CHUNK = 300  # files per Node run

# Not part of the product's pages: tests, their fakes and the generated client and route tree.
NOT_UI = (
    "frontend/src/**/*.test.ts",
    "frontend/src/**/*.test.tsx",
    "frontend/src/test/**",
    "frontend/src/shared/api/**",
    "frontend/src/app/routeTree.gen.ts",
    "frontend/src/**/*.d.ts",
)
# The routes that are not pages of the map: the start, the sign-in page and the root layout.
ROUTE_FILES_EXEMPT = ("__root", "index", "sign-in")


def is_code(path: str) -> bool:
    return path.endswith(CODE_EXTENSIONS)


def ui_files(universe: list[str]) -> list[str]:
    """The product's own frontend source: under src/, without tests and generated code."""
    return [f for f in universe if f.startswith("frontend/src/") and is_code(f) and not checklib.matches(f, NOT_UI)]


# --- plain data in TypeScript --------------------------------------------------------------------------


class Reader:
    """A small reader for the TypeScript that is plain data: objects, lists, strings, numbers, true,
    false, null, comments, a trailing `as const`, and `...roles` (every role) inside a list."""

    SPREAD = "..."

    def __init__(self, text: str, where: str, roles: list[str] | None = None):
        self.text, self.i, self.where, self.roles = text, 0, where, roles

    def fail(self, why: str) -> checklib.DataError:
        line = self.text.count("\n", 0, self.i) + 1
        return checklib.DataError(
            f"{self.where}:{line}: {why}. Fix: write the screen map as plain data (strings, lists and objects, "
            "and `...roles` for every role), so every check can read it."
        )

    def space(self) -> None:
        while self.i < len(self.text):
            if self.text[self.i].isspace():
                self.i += 1
            elif self.text.startswith("//", self.i):
                end = self.text.find("\n", self.i)
                self.i = len(self.text) if end < 0 else end
            elif self.text.startswith("/*", self.i):
                end = self.text.find("*/", self.i)
                self.i = len(self.text) if end < 0 else end + 2
            else:
                break

    def peek(self) -> str:
        self.space()
        return self.text[self.i : self.i + 1]

    def take(self, char: str) -> None:
        if self.peek() != char:
            raise self.fail(f"expected `{char}`")
        self.i += 1

    def value(self) -> Any:
        c = self.peek()
        if c == "{":
            return self.obj()
        if c == "[":
            return self.array()
        if c in "\"'`":
            return self.string()
        m = re.compile(r"-?\d+(?:\.\d+)?").match(self.text, self.i)
        if m:
            self.i = m.end()
            return float(m.group()) if "." in m.group() else int(m.group())
        for word, val in (("true", True), ("false", False), ("null", None)):
            if re.compile(rf"{word}\b").match(self.text, self.i):
                self.i += len(word)
                return val
        raise self.fail(
            f"can't read `{self.text[self.i : self.i + 24].splitlines()[0] if self.text[self.i :] else ''}`"
        )

    def string(self) -> str:
        quote = self.text[self.i]
        self.i += 1
        out = []
        while self.i < len(self.text) and self.text[self.i] != quote:
            if self.text[self.i] == "\\":
                self.i += 1
                escapes = {"n": "\n", "t": "\t", "r": "\r"}
                out.append(escapes.get(self.text[self.i], self.text[self.i]))
            elif quote == "`" and self.text.startswith("${", self.i):
                raise self.fail("a template with `${...}` isn't plain data")
            else:
                out.append(self.text[self.i])
            self.i += 1
        if self.i >= len(self.text):
            raise self.fail("a string is never closed")
        self.i += 1
        return "".join(out)

    def array(self) -> list[Any]:
        self.take("[")
        items: list[Any] = []
        while self.peek() != "]":
            if self.text.startswith("...", self.i):
                self.i += 3
                name = re.compile(r"\w+").match(self.text, self.i)
                if not name or name.group() != "roles" or self.roles is None:
                    raise self.fail("only `...roles` may be spread")
                self.i = name.end()
                items.extend(self.roles)
            else:
                items.append(self.value())
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "]":
                raise self.fail("expected `,` or `]`")
        self.i += 1
        return items

    def obj(self) -> dict[str, Any]:
        self.take("{")
        out: dict[str, Any] = {}
        while self.peek() != "}":
            self.space()
            if self.text[self.i] in "\"'":
                key = self.string()
            else:
                m = re.compile(r"[A-Za-z_$][\w$]*").match(self.text, self.i)
                if not m:
                    raise self.fail("expected a field name")
                key, self.i = m.group(), m.end()
            self.take(":")
            out[key] = self.value()
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "}":
                raise self.fail("expected `,` or `}`")
        self.i += 1
        return out


def read_const(text: str, name: str, where: str, roles: list[str] | None = None) -> Any:
    """The plain value of `export const NAME ... = <value>;`, or DataError when it isn't plain data
    (or isn't there)."""
    m = re.search(rf"\bexport\s+const\s+{re.escape(name)}\b[^=;]*=\s*", text)
    if not m:
        raise checklib.DataError(f"{where}: there is no `export const {name} = ...`. Fix: put it back.")
    reader = Reader(text, where, roles)
    reader.i = m.end()
    value = reader.value()
    rest = text[reader.i :].lstrip()
    if not re.match(r"(as\s+const\s*)?(satisfies\s+[\w\[\]<>, ]+\s*)?;", rest):
        reader.i = len(text) - len(rest)
        raise reader.fail(f"`{name}` is followed by more than plain data")
    return value


# --- the screen map -------------------------------------------------------------------------------------------


@dataclass
class Screen:
    id: str
    label: str
    to: str
    roles: list[str]
    tabs: list[dict[str, str]] = field(default_factory=list)
    canonical_for: str | None = None
    home_for: list[str] = field(default_factory=list)
    states: list[str] | None = None
    under: str | None = None  # for a page no menu shows: the id of the screen it is reached from
    opened_from: str | None = None  # where it opens from when no page links to it: "the order email"
    moved_from: list[str] = field(default_factory=list)  # old addresses that lead here
    line: int = 1

    @property
    def detail(self) -> bool:
        """The page of one thing: its address has a `$` part (`/orders/$orderId`), so no menu can link to it."""
        return bool(params(self.to))

    @property
    def in_menu(self) -> bool:
        """Whether its roles find it in their menu. A page of one thing, or one `under` another screen, isn't there."""
        return self.under is None and not self.detail


@dataclass
class ScreenMap:
    roles: list[str]
    screens: list[Screen]
    entities: list[str]


def _list_of_text(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise checklib.DataError(f'{where} must be a list of text. Fix: write it as ["a", "b"].')
    return value


def read_map(root: Path) -> ScreenMap:
    """roles.ts, nav.ts and links.ts, read as plain data."""
    for rel in (ROLES, NAV):
        if not (root / rel).is_file():
            raise checklib.DataError(f"{rel} is missing. Fix: restore it from git; the screen map is built from it.")
    roles = _list_of_text(read_const((root / ROLES).read_text(encoding="utf-8"), "roles", ROLES), f"{ROLES}: roles")
    nav_text = (root / NAV).read_text(encoding="utf-8")
    raw = read_const(nav_text, "screens", NAV, roles)
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        raise checklib.DataError(f"{NAV}: `screens` must be a list of objects. Fix: write one object per screen.")
    screens: list[Screen] = []
    for n, entry in enumerate(raw, 1):
        where = f"{NAV}: screen {n}"
        for key in ("id", "label", "to"):
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise checklib.DataError(f'{where} has no `{key}` as text. Fix: add {key}: "…" to it.')
        if not isinstance(entry.get("under", ""), str):
            raise checklib.DataError(f'{where}: `under` is the id of one screen. Fix: write it as under: "orders".')
        if not isinstance(entry.get("openedFrom", ""), str):
            raise checklib.DataError(
                f'{where}: `openedFrom` says in words where the page opens from. Fix: openedFrom: "the order email".'
            )
        line = nav_text.count("\n", 0, nav_text.find(json.dumps(entry["id"]))) + 1
        screens.append(
            Screen(
                id=entry["id"],
                label=entry["label"],
                to=entry["to"],
                roles=_list_of_text(entry.get("roles", []), f"{where} `roles`"),
                tabs=[t for t in entry.get("tabs", []) if isinstance(t, dict)],
                canonical_for=entry.get("canonicalFor"),
                home_for=_list_of_text(entry.get("homeFor", []), f"{where} `homeFor`"),
                states=_list_of_text(entry["states"], f"{where} `states`") if "states" in entry else None,
                under=entry.get("under"),
                opened_from=entry.get("openedFrom"),
                moved_from=_list_of_text(entry.get("movedFrom", []), f"{where} `movedFrom`"),
                line=line,
            )
        )
    entities: list[str] = []
    if (root / LINKS).is_file():
        entities = _list_of_text(read_const((root / LINKS).read_text(encoding="utf-8"), "entities", LINKS), "entities")
    return ScreenMap(roles, screens, entities)


# --- routes ---------------------------------------------------------------------------------------------------

# `createLazyFileRoute` too: a `x.lazy.tsx` with no `x.tsx` beside it still makes a route (the router adds the rest).
CREATE_ROUTE = re.compile(r"\bcreate(Lazy)?FileRoute\(\s*([\"'`])([^\"'`]*)\2\s*\)")
REQUIRE_SCREEN = re.compile(r"\brequireScreen\(\s*[\w.]+\s*,\s*([A-Za-z_$][\w$]*|\"[^\"]*\"|'[^']*')\s*(?:,[^()]*)?\)")
CONSTANT = r"\b(?:const|let|var)\s+{name}\s*(?::[^=]+)?=\s*([\"'])([^\"']*)\1"


@dataclass
class Route:
    file: str
    path: str | None  # what createFileRoute names; None when the file doesn't make a route
    guards: list[str]  # the screen ids requireScreen is called with ("?" when it can't be told)
    line: int
    lazy: bool = False  # made with createLazyFileRoute: only the component half of a route
    parts: list[str] = field(default_factory=list)  # this file and the lazy half the router joins to it


def route_files(universe: list[str]) -> list[str]:
    """The files in the routes folder that make routes: not tests, and not the router's own `-` files."""
    out = []
    for f in universe:
        rel = f.removeprefix(ROUTES + "/")
        ignored = any(part.startswith("-") for part in rel.split("/"))
        if f.startswith(ROUTES + "/") and is_code(f) and not checklib.matches(f, NOT_UI) and not ignored:
            out.append(f)
    return out


def read_route(root: Path, rel: str) -> Route:
    text = (root / rel).read_text(encoding="utf-8", errors="replace")
    made = CREATE_ROUTE.search(text)
    guards = []
    for m in REQUIRE_SCREEN.finditer(text):
        arg = m.group(1)
        if arg[0] in "\"'":
            guards.append(arg[1:-1])
        else:
            const = re.search(CONSTANT.format(name=re.escape(arg)), text)
            guards.append(const.group(2) if const else "?")
    line = text.count("\n", 0, made.start()) + 1 if made else 1
    return Route(rel, made.group(3) if made else None, guards, line, lazy=bool(made and made.group(1)))


def routes(root: Path, universe: list[str]) -> list[Route]:
    """Every route, one per path: the route file, or the lazy half when there is no route file for its path
    (the router then makes the route from the lazy half alone). Each carries `parts`: its file and the lazy
    half beside it, which the router joins to it. A file that makes no route is kept, with path None, so the
    checks can say so."""
    read = [read_route(root, f) for f in route_files(universe) if (root / f).is_file()]
    lazy_halves: dict[str, list[str]] = {}
    for r in read:
        if r.lazy and r.path is not None:
            lazy_halves.setdefault(normal(r.path), []).append(r.file)
    whole = {normal(r.path) for r in read if r.path and not r.lazy}
    out = []
    for r in read:
        if r.lazy and (r.path is None or normal(r.path) in whole):
            continue
        r.parts = [r.file] + [f for f in lazy_halves.get(normal(r.path), []) if f != r.file] if r.path else [r.file]
        out.append(r)
    return out


def stem(rel: str) -> str:
    """A route file's name as the router reads it: `orders/$orderId.lazy.tsx` -> `orders.$orderId`."""
    name = rel.removeprefix(ROUTES + "/").rsplit(".", 1)[0].replace("/", ".")
    return name.removesuffix(".lazy").removesuffix(".route")


IMPORTED_BESIDE = re.compile(r"(?:\bfrom|\bimport\s*\()\s*[\"'](\.[^\"']+)[\"']")


def shows_pages_under(root: Path, parts: list[str], universe: set[str]) -> bool:
    """Whether a route file with others under it (`orders.tsx` beside `orders.$orderId.tsx`) is their frame: it has
    no component of its own, so the router shows what is under it, or it says where that goes (`<Outlet />`), in
    itself, in its lazy half or in what either imports. Otherwise its page stands at their addresses too.
    `parts`: the route file and its lazy half. `make new-screen` asks the same before it renames one."""
    texts = [code_of(root, f) for f in parts]
    if not re.search(r"\bcomponent\b\s*[:,}]", " ".join(texts)):
        return True
    for part, text in zip(parts, list(texts), strict=True):
        for source in IMPORTED_BESIDE.findall(text):
            file = resolve(part, source, universe)
            if file and (root / file).is_file():
                texts.append(code_of(root, file))
    return bool(re.search(r"<Outlet\b|\buseOutlet\b", " ".join(texts)))


def normal(path: str) -> str:
    return path if len(path) <= 1 else path.rstrip("/")


def params(path: str) -> list[str]:
    """The `$` parts of an address: `/orders/$orderId` -> ["orderId"]."""
    return re.findall(r"\$(\w*)", path)


def layout_only(path: str) -> bool:
    """A layout with no address of its own (`/_signed-in`, `/(shop)`). The routes under it are pages like any
    other; `/_signed-in/` is the page at the top of it."""
    return path.rsplit("/", 1)[-1].startswith(("_", "("))


def address(path: str) -> str:
    """What the browser shows for the path a route file names. The router leaves out a part that starts with `_`
    or is in brackets, and the `_` at the end of one: `/_signed-in/orders_/$orderId` opens at `/orders/$orderId`."""
    parts = [p for p in path.split("/") if p and not p.startswith(("_", "("))]
    return "/" + "/".join(p.rstrip("_") for p in parts)


# --- facts from the code ---------------------------------------------------------------------------------------


_READ: dict[tuple[str, int, int], dict[str, Any]] = {}  # each file is read once in a run, however many rules ask


def facts(root: Path, files: list[str]) -> dict[str, dict[str, Any]]:
    """file -> its facts (ui_facts.mjs). A file that can't be parsed is an error with the file named."""
    stamps = {f: (str(root / f), (st := (root / f).stat()).st_mtime_ns, st.st_size) for f in files}
    for f, found in _read(root, [f for f in files if stamps[f] not in _READ]).items():
        _READ[stamps[f]] = found
    return {f: _READ[stamps[f]] for f in files}


def _read(root: Path, files: list[str]) -> dict[str, dict[str, Any]]:
    if not files:
        return {}
    node = shutil.which("node")
    if node is None:
        raise checklib.DataError("Node isn't installed, so the frontend rules can't be checked. Fix: run `make setup`.")
    frontend = root / "frontend"
    helper = Path(__file__).resolve().parent / "ui_facts.mjs"
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(files), CHUNK):
        part = files[i : i + CHUNK]
        request = {"frontend": str(frontend), "files": [f.removeprefix("frontend/") for f in part]}
        done = subprocess.run(
            [node, str(helper)], input=json.dumps(request), cwd=frontend, text=True, capture_output=True, check=False
        )
        if done.returncode != 0:
            missing = re.search(r"Cannot find (?:module|package) '([^']+)'", done.stderr)
            if missing:
                raise checklib.DataError(
                    f"The frontend's packages aren't installed ({missing.group(1)} is missing), so its rules can't be "
                    "checked. Fix: run `make setup`."
                )
            raise checklib.DataError(
                f"The frontend couldn't be read: {done.stderr.strip()[-800:]}. Fix: run `make setup`, then correct "
                "what the message names (`make lint` shows where)."
            )
        for rel, found in json.loads(done.stdout).items():
            if "error" in found:
                raise checklib.DataError(
                    f"frontend/{rel} can't be parsed ({found['error']}). Fix: correct it; `make lint` shows where."
                )
            out["frontend/" + rel] = found
    return out


ANY_IMPORT = re.compile(
    r"\b(?:import|export)\b[^;\"'`()]*?\bfrom\s*([\"'])(?P<a>[^\"']+)\1|\bimport\s*([\"'])(?P<b>[^\"']+)\3"
    r"|\bimport\s*\(\s*([\"'])(?P<c>[^\"']+)\5"
)


def link_facts(root: Path, files: list[str]) -> dict[str, dict[str, Any]]:
    """file -> what it imports and which names it uses. Before the frontend's packages are there (`make setup`), a
    rougher reading without Node: every word outside comments and imports counts as a name in use, so it can miss a
    leftover and never invents one. R-A11Y needs the packages, so the whole run says so."""
    if (root / "frontend" / "node_modules").is_dir():
        return facts(root, files)
    out: dict[str, dict[str, Any]] = {}
    for f in files:
        code = code_of(root, f)
        found = list(ANY_IMPORT.finditer(code))
        sources = [m["a"] or m["b"] or m["c"] for m in found]
        renamed = {name for m in found for name in re.findall(r"(\w+)\s+as\s", m[0])}
        out[f] = {
            "imports": [{"source": s, "names": [], "line": 1} for s in sources],
            "words": renamed | set(re.findall(r"[A-Za-z_$][\w$]*", ANY_IMPORT.sub(" ", code))),
        }
    return out


# --- imports, followed ------------------------------------------------------------------------------------------


def resolve(importer: str, source: str, universe: set[str]) -> str | None:
    """The repo file a relative import names, or None (a package, or something that isn't there)."""
    if not source.startswith("."):
        return None
    base = target_path(importer, source.split("?")[0]) or ""
    stem = re.sub(r"\.(?:js|jsx|mjs|cjs)$", "", base)
    for candidate in (
        base,
        *(f"{stem}{ext}" for ext in CODE_EXTENSIONS),
        *(f"{base}/index{ext}" for ext in CODE_EXTENSIONS),
    ):
        if candidate in universe:
            return candidate
    return None


def closure(start: str, universe: set[str], by_file: dict[str, dict[str, Any]], stop: tuple[str, ...]) -> list[str]:
    """`start` and every frontend file it imports, followed through relative imports, never going into
    the files in `stop` (globs)."""
    seen = {start: None}
    follow([start], seen, universe, by_file, stop)
    return list(seen)


def follow(
    starts: Iterable[str],
    seen: dict[str, None],
    universe: set[str],
    by_file: dict[str, dict[str, Any]],
    stop: tuple[str, ...] = (),
    *,
    types: bool = True,
) -> None:
    """Add to `seen` every file the `starts` import, and those import, that isn't there yet (a file already in it is
    never read again). `types=False` leaves out an import that takes only types: nothing of that file is shown."""
    todo = list(starts)
    while todo:
        current = todo.pop()
        for imp in by_file.get(current, {}).get("imports", []):
            if imp.get("type") and not types:
                continue
            for target in targets_of(current, imp["source"], universe):
                if target not in seen and not checklib.matches(target, stop):
                    seen[target] = None
                    todo.append(target)


def parts_in_use(
    starts: list[str], universe: set[str], by_file: dict[str, dict[str, Any]], stop: tuple[str, ...] = ()
) -> dict[str, list[dict[str, Any]]]:
    """file -> its statements that the `starts` use, followed name by name: a page that takes `useAddThing` from a
    file doesn't use the `useThings` beside it. A statement that declares nothing runs with its file."""
    used: dict[str, list[dict[str, Any]]] = {}
    todo: list[tuple[str, str]] = [(f, "*") for f in starts]
    asked: set[tuple[str, str]] = set()
    while todo:
        file, name = todo.pop()
        if (file, name) in asked or file not in by_file or checklib.matches(file, stop):
            continue
        asked.add((file, name))
        fact = by_file[file]
        by_local = {n["local"]: (i["source"], n["imported"]) for i in fact["imports"] for n in i["names"]}
        tops = [t for t in fact["tops"] if name == "*" or name in t["names"]]
        elsewhere = name == "*" or not tops
        if file not in used:
            used[file] = []
            tops += [t for t in fact["tops"] if not t["names"] and t not in tops]
            for i in fact["imports"]:  # one with no names: all of it, or it only runs
                todo += [
                    (to, "*") for to in targets_of(file, i["source"], universe) if not i["names"] and not i.get("from")
                ]
        if elsewhere:  # passed on from another file
            for i in fact["imports"]:
                names = [n["imported"] for n in i["names"] if name in ("*", n["local"])] or (
                    [] if i["names"] else [name]
                )
                if i.get("from"):
                    todo += [(to, n) for to in targets_of(file, i["source"], universe) for n in names]
        for top in tops:
            if top in used[file]:
                continue
            used[file].append(top)
            for ref in top["refs"]:
                todo.append((file, ref))
                if ref in by_local:
                    source, imported = by_local[ref]
                    todo += [(to, imported) for to in targets_of(file, source, universe)]
    return used


def targets_of(importer: str, source: str, universe: set[str]) -> list[str]:
    """The files an import names: one, or for `import.meta.glob("./cards/*.tsx")` all that match."""
    if "*" in source:
        pattern = target_path(importer, source)
        return sorted(f for f in universe if pattern and checklib.matches(f, (pattern,)))
    found = resolve(importer, source, universe)
    return [found] if found else []


# --- Tailwind class names -----------------------------------------------------------------------------------------


def split_variants(token: str) -> tuple[list[str], str]:
    """`md:aria-[current=page]:bg-accent` -> (["md", "aria-[current=page]"], "bg-accent"): split at the colons
    outside brackets and parentheses."""
    parts: list[str] = []
    depth, start = 0, 0
    for i, ch in enumerate(token):
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        elif ch == ":" and depth == 0:
            parts.append(token[start:i])
            start = i + 1
    return parts, token[start:]


def theme_tokens(text: str) -> dict[str, set[str]]:
    """The names theme.css defines, by group: `color` {"ink", "ink-muted", ...}, `font`, `text`, `radius`, and
    `other` (`--spacing`). The `--color-*: initial` lines that switch the default palette off don't count."""
    names: dict[str, set[str]] = {"color": set(), "font": set(), "text": set(), "radius": set(), "other": set()}
    code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for m in re.finditer(r"(?<![\w-])--([a-z][\w-]*)\s*:", code):
        name = m.group(1)
        group, _, rest = name.partition("-")
        if "--" in name:  # --text-xs--line-height belongs to --text-xs
            continue
        if group in ("color", "font", "text", "radius") and rest:
            names[group].add(rest)
        else:
            names["other"].add(name)
    return names


def target_path(importer: str, source: str) -> str | None:
    """Where a relative import points, as a repo path without checking that anything is there."""
    if not source.startswith("."):
        return None
    parts: list[str] = importer.split("/")[:-1]
    for piece in source.split("/"):
        if piece == "..":
            if parts:
                parts.pop()
        elif piece not in (".", ""):
            parts.append(piece)
    return "/".join(parts)


# --- strings in TypeScript, without Node ---------------------------------------------------------------------


def strip_comments(text: str) -> str:
    """TypeScript or JavaScript without its comments (strings that look like them are left alone)."""
    out, i, quote = [], 0, ""
    while i < len(text):
        two = text[i : i + 2]
        if quote:
            out.append(text[i])
            if text[i] == "\\":
                out.append(text[i + 1 : i + 2])
                i += 1
            elif text[i] == quote:
                quote = ""
        elif text[i] in "\"'`":
            quote = text[i]
            out.append(text[i])
        elif two == "//":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end - 1
        elif two == "/*":
            end = text.find("*/", i + 2)
            blank = text[i : len(text) if end < 0 else end + 2]
            out.append(re.sub(r"[^\n]", " ", blank))
            i = len(text) if end < 0 else end + 1
        else:
            out.append(text[i])
        i += 1
    return "".join(out)


_CODE: dict[tuple[str, int, int], str] = {}


def code_of(root: Path, rel: str) -> str:
    """A file's text without its comments, read once in a run."""
    path = root / rel
    stamp = (str(path), (st := path.stat()).st_mtime_ns, st.st_size)
    if stamp not in _CODE:
        _CODE[stamp] = strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    return _CODE[stamp]


def string_literals(code: str) -> list[tuple[str, int]]:
    """(text, line) for each quoted string in code whose comments are already blanked, and for each text part
    of a template (`/a/${x}/b` gives `/a/` and `/b`). Good enough to find a written path; the Node facts are
    used where more is needed."""
    out: list[tuple[str, int]] = []
    i, n = 0, len(code)
    while i < n:
        quote = code[i]
        if quote not in "\"'`":
            i += 1
            continue
        start_line = code.count("\n", 0, i) + 1
        i += 1
        part: list[str] = []
        while i < n and code[i] != quote:
            if code[i] == "\\":
                part.append(code[i + 1 : i + 2])
                i += 2
                continue
            if quote != "`" and code[i] == "\n":
                break  # not a string after all (a quote in a regex or in JSX text)
            if quote == "`" and code.startswith("${", i):
                out.append(("".join(part), start_line))
                part = []
                depth, i = 1, i + 2
                while i < n and depth:
                    depth += {"{": 1, "}": -1}.get(code[i], 0)
                    i += 1
                continue
            part.append(code[i])
            i += 1
        out.append(("".join(part), start_line))
        i += 1
    return out
