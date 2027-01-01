"""What the app's code reaches, and what nothing in it does: for `make cleanup` (checks/leftovers.py).

It starts where the app does (its settings, routes, jobs, commands, screens, and whatever a framework finds by itself)
and follows each name from there: an import, a use, a dotted path in text (`"modules.orders.tasks.send"`), or a name
put together while the app runs (`f"handle_{kind}"`, for every name that starts so). What is left over is code that
nothing in the app uses. In doubt it counts as used: a function that is wrongly called a leftover costs more trust
than one that isn't found.

It follows the ways this app's stack calls code, and can't know every way there is: so leftovers.py also looks for
the name as a plain word, and calls nothing a leftover whose name stands anywhere else. It does not see methods, a
table (that is stored data), or a name that comes from outside the code.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import itertools
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TypeGuard

PLAIN_DECORATORS = {"dataclass", "cache", "lru_cache", "cached_property", "contextmanager", "atomic", "wraps"}
PLAIN_DECORATORS |= {"total_ordering", "final", "override", "deprecated"}
PLAIN_BASES = {"object", "ABC", "Protocol", "Generic", "NamedTuple", "TypedDict", "Exception", "ValueError", "Schema"}
PLAIN_BASES |= {"Enum", "StrEnum", "IntEnum", "TextChoices", "IntegerChoices", "BaseModel", "RuntimeError"}
DOTTED = re.compile(r"[A-Za-z_]\w*(?:[.:][A-Za-z_]\w*)+")
PART = re.compile(r"[A-Za-z_][\w.]*[_.]")

FOUND_BY_NAME = {"urlpatterns", "app_name", "handler400", "handler403", "handler404", "handler500"}

TS_START = re.compile(r"^[A-Za-z@/\[(_$;!+]", re.M)
TS_DEF = re.compile(
    r"(?:export )?(default )?(?:declare )?(?:abstract )?(?:async )?"
    r"(function\*?|const enum|const|let|class|type|interface|enum) (\w+)"
)
TS_FROM = re.compile(
    r"""^(import|export)\s+(?:type\s+)?"""
    r"""((?:[\w$]+\s*,?\s*)?(?:\{[^{}]*\}|\*(?:\s+as\s+[\w$]+)?)?)\s*from\s*["']([^"']+)["']""",
    re.M,
)
TS_BARE = re.compile(r"""(?:^import\s*|\bimport\(\s*)["']([^"']+)["']""", re.M)
TS_PATH = re.compile(r"""(["'`])((?:\.{1,2}|/src|@)/[^"'`\n]+)\1""")  # also a glob, or one with `${...}` in it
# A text comes first: `"image/*"` opens no comment.
TS_COMMENT = re.compile(
    r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|/\*(?:.*?\*/|.*)|(?<![:\w])//[^\n]*""", re.S
)
TS_MADE = re.compile(r"^[^=]*=(?!=|>)\s*+(?!async\b|function\b|\(|<|[\w$]+\s*=>)[^;]*?[\w$>]\(", re.S)


@dataclass
class Unit:
    """One function, class, constant, component or type at the top of a file."""

    file: str
    name: str
    kind: str
    line: int
    uses: set[tuple[str, str]] = field(default_factory=set)  # (how, what): see Code._follow
    kept: bool = False  # a framework finds it: a route, a job, a table
    end: int = 0  # its last line
    finds: bool = False  # a class that finds its subclasses by itself


@dataclass
class Source:
    path: str
    units: dict[str, Unit] = field(default_factory=dict)
    loose: set[tuple[str, str]] = field(default_factory=set)  # what the file uses by being loaded
    brings: dict[str, set[str]] = field(default_factory=dict)  # a name the file imports -> what it may stand for
    loads: list[str] = field(default_factory=list)  # `import a.b.c` loads the file, and brings only `a`
    stars: list[str] = field(default_factory=list)  # `export * from`, `from x import *`
    test: bool = False
    command: bool = False  # `if __name__ == "__main__"`
    acts: bool = False  # it does something by being loaded: a call at its top, as `register(...)`


class Code:
    """`folders`: the sides of the app (`backend`, `frontend`), each the top of its own imports."""

    def __init__(self, files: Iterable[tuple[str, str]], folders: Iterable[str]):
        self.folders = tuple(folders)
        self.sources: dict[str, Source] = {}
        given = list(files)
        self.paths = {path for path, _ in given}
        for path, text in given:
            made = self._python(path, text) if path.endswith(".py") else self._typescript(path, text)
            if made is not None:
                made.test = is_test(path)
                self.sources[path] = made
        self.by_name: dict[str, list[Unit]] = {}
        for source in self.sources.values():
            for unit in source.units.values() if not source.test else ():
                self.by_name.setdefault(unit.name, []).append(unit)
        self.asked = {  # `Exporter.__subclasses__()`
            what.split(".")[-2]
            for source in self.sources.values()
            for uses in (source.loose, *(unit.uses for unit in source.units.values()))
            for how, what in uses
            if how == "member" and what.endswith(".__subclasses__")
        }

    # --- reading ------------------------------------------------------------------------------------------------

    def _python(self, path: str, text: str) -> Source | None:
        try:
            tree = ast.parse(text.removeprefix("\ufeff"))
            return self._python_tree(path, tree)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None  # the checks say so

    def _python_tree(self, path: str, tree: ast.Module) -> Source:
        source = Source(path)
        package = path.removeprefix(f"{self._side(path)}/").split("/")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    top = a.name.split(".")[0]
                    source.brings.setdefault(a.asname or top, set()).add(a.name if a.asname else top)
                    source.loads.append(a.name)
            elif isinstance(node, ast.ImportFrom):
                up = package[: len(package) - node.level + 1] if node.level else []
                base = ".".join([*up, *([node.module] if node.module else [])])
                for a in node.names:
                    if a.name == "*":
                        source.stars.append(base)
                    else:
                        source.brings.setdefault(a.asname or a.name, set()).add(f"{base}.{a.name}")
        for node in tree.body:
            names = _named(node)
            if not names:
                source.loose |= _uses(node)
                does = isinstance(node, ast.Expr | ast.Assign | ast.AnnAssign | ast.For | ast.With)
                source.acts |= does and any(isinstance(n, ast.Call) for n in ast.walk(node))
            for name in names:
                if name == "__all__":  # offering a name isn't using it
                    continue
                itself = set() if name in source.brings else {("name", name), ("value", name)}
                unit = Unit(
                    path,
                    name,
                    _kind(node),
                    node.lineno,
                    _uses(node) - itself,
                    _framework(node),
                )
                unit.end = node.end_lineno or node.lineno
                unit.kept |= name in FOUND_BY_NAME or (name.startswith("__") and name.endswith("__"))
                if isinstance(node, ast.ClassDef):
                    unit.finds = _finds_subclasses(node)
                    unit.uses |= {("base", b) for b in map(_last, node.bases) if b}
                if name in source.units:  # written twice, under an `if`: both count
                    unit.uses |= source.units[name].uses
                    unit.kept |= source.units[name].kept
                source.units[name] = unit
        last = tree.body[-1] if tree.body else None
        if isinstance(last, ast.If) and "__main__" in ast.dump(last.test):  # run as a command, from anywhere
            source.command = True
        if any(isinstance(n, ast.Name) and n.id in ("globals", "vars", "locals") for n in ast.walk(tree)):
            for unit in source.units.values():  # its names may be asked for by what comes in
                unit.kept = True
        return source

    def _typescript(self, path: str, text: str) -> Source:
        source = Source(path)
        code = TS_COMMENT.sub(lambda m: m.group() if m.group(1) else re.sub(r"[^\n]", " ", m.group()), text)
        for m in TS_FROM.finditer(code):
            what, where = m.group(2), self._ts_file(path, m.group(3))
            if where is None:
                continue
            names = re.search(r"\{(.*)\}", what, re.S)
            for part in names.group(1).split(",") if names else []:
                if words := re.findall(r"[\w$]+", re.sub(r"^\s*type\s+(?=[\w$])", "", part)):
                    source.brings.setdefault(words[-1], set()).add(f"{where}#{words[0]}")
            outside = re.sub(r"\{.*\}", "", what, flags=re.S)
            if star := re.search(r"\*\s+as\s+(\w+)", outside):
                source.brings.setdefault(star.group(1), set()).add(f"{where}#*")
            elif "*" in outside:
                source.stars.append(where)
            elif m.group(1) == "import" and (word := re.search(r"\w+", outside)):
                source.brings.setdefault(word.group(), set()).add(f"{where}#default")
            source.loose.add(("file", where))
        for m in TS_BARE.finditer(code):
            if where := self._ts_file(path, m.group(1)):
                source.loose.add(("all", where))
        imported = {(m.start(3), m.end(3)) for m in TS_FROM.finditer(code)}
        for m in TS_PATH.finditer(code):  # a worker, a glob, a page loaded by its path
            if m.span(2) not in imported:
                source.loose |= {("all", file) for file in self._ts_files(path, m.group(2))}
        code = TS_FROM.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), code)
        starts = [m.start() for m in TS_START.finditer(code)]
        for begin, end in itertools.pairwise([*starts, len(code)]):
            part, found = code[begin:end], TS_DEF.match(code, begin)
            words = {("name", w) for w in re.findall(r"[A-Za-z_$][\w$]*", part)}
            words |= {("member", w) for w in re.findall(r"\b\w+\.\w+", part)}
            if found is None:
                source.loose |= words
                source.acts |= bool(re.match(r"(?:await )?[\w$.]+(?:<[^>\n]*>)?\(|[\w$.]+\s*=[^=]", part))
                continue
            name = found.group(3)
            unit = Unit(path, name, _ts_kind(found.group(2), name, path, part), code.count("\n", 0, begin) + 1)
            unit.end = code.count("\n", 0, begin + len(part.rstrip())) + 1
            unit.uses = words - {("name", name)}
            if found.group(2) in ("const", "let") and TS_MADE.match(part):  # making it may do something
                unit.kept = True
            if name in source.units:  # a value and its type, or a function's other shapes
                unit.uses |= source.units[name].uses
                unit.kept |= source.units[name].kept
                unit.line = source.units[name].line
            source.units[name] = unit
            if found.group(1):
                source.brings["default"] = {f"{path}#{name}"}
        if last := re.search(r"^export default (\w+);", code, re.M):
            source.brings["default"] = {f"{path}#{last.group(1)}"}
        return source

    def _side(self, path: str) -> str:
        return next((f for f in self.folders if path.startswith(f"{f}/")), self.folders[0])

    def _ts_files(self, here: str, said: str) -> list[str]:
        """The files a path in a text may mean: `./widgets/*.tsx`, or `./lang/${name}.ts`."""
        if "*" not in said and "${" not in said:
            one = self._ts_file(here, said)
            return [one] if one else []
        base = said.replace("@/", "/src/", 1) if said.startswith("@/") else said
        folder = self._side(here) if base.startswith("/") else posixpath.dirname(here)
        whole = posixpath.normpath(posixpath.join(folder, base.lstrip("/")))
        pieces = re.split(r"\*\*/|\*+|\$\{[^}]*\}", whole)
        shape = re.compile(".*".join(map(re.escape, pieces)) + r"(?:\.tsx?|/index\.tsx?)?")
        return [p for p in self.paths if shape.fullmatch(p)]

    def _ts_file(self, here: str, said: str) -> str | None:
        """The file an import names, or None for a package."""
        if said.startswith("@/"):
            base = f"{self._side(here)}/src/{said[2:]}"
        elif said.startswith("/src/"):
            base = self._side(here) + said
        elif said.startswith("."):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(here), said))
        else:
            return None
        base = re.sub(r"\?.*$|\.js$", "", base)
        return next(
            (p for p in (base, *(base + e for e in (".ts", ".tsx", "/index.ts", "/index.tsx"))) if p in self.paths),
            None,
        )

    # --- following ----------------------------------------------------------------------------------------------

    def reached(
        self, whole: Iterable[str], loaded: Iterable[str] = (), units: Iterable[tuple[str, str]] = ()
    ) -> tuple[set[str], set[tuple[str, str]]]:
        """The files, and the (file, name)s, that something reaches: from everything in the files in `whole`, from
        the files in `loaded` being loaded, and from `units`."""
        self._files: set[str] = set()
        self._wholes: set[str] = set()
        self._units: set[tuple[str, str]] = set()
        self._todo: list[tuple[Source, set[tuple[str, str]]]] = []
        for path in whole:
            self._whole(path)
        for path in loaded:
            self._file(path)
        for path, source in self.sources.items():
            if source.command:
                self._whole(path)
        for one in units:
            self._unit(*one)
        self._go_on()
        return self._files, self._units

    def _go_on(self) -> None:
        while self._todo:
            source, uses = self._todo.pop()
            for how, what in uses:
                self._follow(source, how, what)

    def reached_from(self, one: tuple[str, str]) -> set[tuple[str, str]]:
        self._files, self._wholes, self._units, self._todo = set(), set(), set(), []
        path, name = one
        self._files.add(path)  # the one thing, and not what its file does by being loaded
        self._unit(path, name)
        self._go_on()
        return self._units

    def _whole(self, path: str) -> None:
        if path in self._wholes:
            return
        self._wholes.add(path)
        self._file(path)
        source = self.sources.get(path)
        for name in source.units if source else ():
            self._unit(path, name)
        if source and path.endswith(".py"):  # what it imports may be there for a framework: `... as handler404`
            self._todo.append((source, {("value", name) for name in source.brings}))

    def _file(self, path: str) -> None:
        source = self.sources.get(path)
        if source is None or path in self._files:
            return
        self._files.add(path)
        self._todo.append((source, source.loose))
        for unit in source.units.values():
            if unit.kept or self._framework_base(source, unit, 0):
                self._unit(path, unit.name)
        if path.endswith(".py"):
            brought = {("module", b) for b in (*itertools.chain(*source.brings.values()), *source.loads)}
            stars = {("all", f) for star in source.stars if (f := self._python_file(star.split(".")))}
            self._todo.append((source, brought | stars))

    def _unit(self, path: str, name: str) -> None:
        source = self.sources.get(path)
        if source is None or (path, name) in self._units or name not in source.units:
            return
        self._file(path)
        self._units.add((path, name))
        self._todo.append((source, source.units[name].uses))

    def _follow(self, source: Source, how: str, what: str) -> None:
        if how == "file":
            self._file(what)
        elif how == "all":
            self._whole(what)
        elif how == "module":
            self._module(what)
        elif how in ("name", "base", "value"):
            if what in source.units:
                self._unit(source.path, what)
            for brought in source.brings.get(what, ()):
                self._brought(brought, set(), whole=how == "value")
        elif how == "member":  # `logic.total`, where `logic` is a module
            first, _, rest = what.partition(".")
            for brought in source.brings.get(first, ()):
                self._brought(brought[:-1] + rest if brought.endswith("#*") else f"{brought}.{rest}", set())
        elif how == "path":
            self._brought(what, set(), whole=True)
        elif how == "text":
            for unit in self.by_name.get(what, ()):
                self._unit(unit.file, unit.name)
        elif how == "part" and not source.test:  # the first part of a name or a path that is put together later
            path = f"{self._side(source.path)}/" + what.replace(".", "/")
            deep = what.count(".") > 1  # inside a module's folder: `modules.` alone says nothing
            for file in self.sources:
                if deep and file.startswith(path):
                    self._whole(file)
            for name, units in self.by_name.items():
                if "." not in what and name.startswith(what):
                    for unit in units:
                        self._unit(unit.file, name)

    def _brought(self, what: str, seen: set[str], *, whole: bool = False) -> None:
        """What an import stands for: a name in a file, or a file, through the files that only hand it on. `whole`:
        the file itself is used as a value (`getmembers(rules)`), so anything in it may be."""
        if what in seen:
            return
        seen.add(what)
        if "#" in what:
            path, _, name = what.partition("#")
            name = name.split(".")[0]
        else:
            parts = what.split(".")
            path = name = ""
            for cut in range(len(parts), 0, -1):
                if found := self._python_file(parts[:cut]):
                    path, name = found, parts[cut] if cut < len(parts) else ""
                    break
            if not path:
                return
        source = self.sources.get(path)
        if source is None:
            return
        self._file(path)
        if name == "*" or (whole and not name):
            self._whole(path)
        elif name in source.units:
            self._unit(path, name)
        elif name in source.brings:
            for brought in source.brings[name]:
                self._brought(brought, seen, whole=whole)
        else:
            for star in source.stars if name else ():
                self._brought(f"{star}#{name}" if "/" in star else f"{star}.{name}", seen, whole=whole)

    def _module(self, dotted: str) -> None:
        """An imported file is loaded, whether its names are used or not."""
        parts = dotted.split(".")
        for cut in (len(parts), len(parts) - 1):
            if file := self._python_file(parts[:cut]):
                self._file(file)
                return

    def _python_file(self, parts: list[str]) -> str | None:
        bases = [f"{folder}/{'/'.join(parts)}" for folder in self.folders] if parts else []
        return next((p for base in bases for p in (f"{base}.py", f"{base}/__init__.py") if p in self.paths), None)

    def _at(self, one: tuple[str, str]) -> Unit:
        return self.sources[one[0]].units[one[1]]

    def _home(self, brought: str, depth: int) -> tuple[str, str] | None:
        """Where the thing an import names is written, through the files that hand it on."""
        *folder, name = brought.split(".")
        source = self.sources.get(self._python_file(folder) or "")
        if source is None or depth > 8:
            return None
        if name in source.units:
            return source.path, name
        return next((at for b in source.brings.get(name, ()) if (at := self._home(b, depth + 1))), None)

    def does_something(self, path: str) -> bool:
        """Whether loading the file has an effect of its own, so that whoever loads it may never name it."""
        source = self.sources[path]
        return source.acts or any(u.kept or self._framework_base(source, u, 0) for u in source.units.values())

    def where(self, brought: str) -> str | None:
        """The file an import's name is written in, or None when that can't be told."""
        at = self._home(brought, 0)
        return at[0] if at else None

    def _framework_base(self, source: Source, unit: Unit, depth: int) -> bool:
        """Whether the class is built on one of a framework's (a table, a form): then it may be found without a name."""
        for base in [what for how, what in unit.uses if how == "base"]:
            brought = source.brings.get(base, set())
            ours = [b for b in brought if b.startswith("modules.") or self._python_file(b.split(".")[:1])]
            if base in source.units:
                at: tuple[str, str] | None = (source.path, base)
            elif ours:
                at = self._home(ours[0], 0)
            elif base in PLAIN_BASES:  # from a package, and one that nothing looks for
                continue
            else:
                return True
            if at is None or depth > 8 or self._at(at).finds or at[1] in self.asked:
                return True
            if self._framework_base(self.sources[at[0]], self._at(at), depth + 1):
                return True
        return False


def pulled(code: Code, dead: set[tuple[str, str]], one: tuple[str, str]) -> set[tuple[str, str]]:
    """The other leftovers that only hang on this one: what it uses, and what that uses."""
    return (code.reached_from(one) & dead) - {one}


def is_test(path: str) -> bool:
    return bool(
        re.search(
            r"(?:^|/)(?:tests|e2e)/|(?:^|/)(?:test_\w+|conftest|testing|factories|fakes)\.py$|\.(?:test|spec)\.(?:tsx?|m?js)$"
            r"|(?:^|/)src/test/",
            path,
        )
    )


def _named(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.TypeAlias):
        return [node.name.id]
    value = node.value if isinstance(node, ast.Assign | ast.AnnAssign) else None
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
    if all(isinstance(t, ast.Name) for t in targets):
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        # A call may do something by being made (`router = Router()`, `register(...)`).
        if names == ["__all__"] or not (value is None or any(isinstance(n, ast.Call) for n in ast.walk(value))):
            return names
    return []


def _finds_subclasses(node: ast.ClassDef) -> bool:
    return any(k.arg == "metaclass" for k in node.keywords) or any(
        isinstance(n, ast.FunctionDef)
        and n.name == "__init_subclass__"
        or isinstance(n, ast.Attribute)
        and n.attr == "__subclasses__"
        for n in ast.walk(node)
    )


def _kind(node: ast.stmt) -> str:
    if isinstance(node, ast.ClassDef):
        return "class"
    return "function" if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else "constant"


def _ts_kind(word: str, name: str, path: str, text: str) -> str:
    if word in ("type", "interface"):
        return "type"
    if word == "class":
        return "class"
    if path.endswith(".tsx") and name[0].isupper() and not name.isupper():
        return "component"
    return "function" if word.startswith("function") or re.search(r"=>|=\s*(?:async )?function\b", text) else "constant"


def _framework(node: ast.stmt) -> bool:
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return False
    return any(_last(d) not in PLAIN_DECORATORS for d in node.decorator_list)


def _last(node: ast.expr) -> str:
    while isinstance(node, ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _puts_together(n: ast.AST) -> TypeGuard[ast.JoinedStr | ast.BinOp]:
    return isinstance(n, ast.JoinedStr) or (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add))


def _uses(node: ast.stmt) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    said = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    joined = [n.values if isinstance(n, ast.JoinedStr) else [n.left] for n in ast.walk(node) if _puts_together(n)]
    parts = {id(one) for values in joined for one in values}
    inside = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Attribute)}
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            found.add(("name" if id(n) in inside else "value", n.id))
        elif isinstance(n, ast.Attribute):
            chain = [n.attr]
            inner = n.value
            while isinstance(inner, ast.Attribute):
                chain.append(inner.attr)
                inner = inner.value
            if isinstance(inner, ast.Name):
                found.add(("member", ".".join([inner.id, *reversed(chain)])))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in said:
            text = n.value
            if DOTTED.fullmatch(text):
                found.add(("path", text.replace(":", ".")))
            elif id(n) in parts and PART.fullmatch(text) and len(text) > 3:
                found.add(("part", text))
            elif text.isidentifier():
                found |= {("text", text), ("name", text)} if "_" in text else {("name", text)}
    return found
