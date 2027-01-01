"""How the banned-api check reads the pattern of an owner's "never use X outside Y", and where it looks (R080).

The pattern is an owner's, or an agent's for them: a package, a function, an SDK's class, a web address, an
environment variable or some words. `read()` says what it can be; when it can be two things (`graph.example.com`
is a web address, and a Python name too) both are looked for.

    an address   graph.example.com, https://api.example.com/v1, *.example.com, 10.0.0.5: in every string the
                 code could build a call from (plain, f-string, joined with + or join, kept in a name in the same
                 file), settings included; docstrings and comments aside. Its subdomains count, letter case
                 doesn't, and in a path /v1 stands for every version of it, and a blank the way a service's docs
                 write one ({id}, :id, PHONE_ID, *) for whatever fills it. Outside the allowed places, also where
                 the address is taken from a constant (or an HTTP client) of a file in them
    a name       paysdk, requests.post, send_receipt, PayClient, objects.raw: imported, called, or used on
                 what was imported, whatever it is called there; a method on an object made in the same file too
    a setting    PAY_API_KEY: as a name, or as a whole string. a side's own settings files are left alone: it is where a
                 variable becomes a setting (R-ENV)
    words        guaranteed results: in the file's strings, letter case and line breaks ignored
    text         anything else (`objects.raw(`): exactly as written

The planted examples are never made from this reading: tools/checks/never_examples.py writes them from what the
pattern means, so a pattern misread here isn't misread the same way there. tools/checks/eslint_banned.mjs looks
for the same in TypeScript, with the regular expressions made here. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import checklib
import stack

UNKNOWN = "\x00"  # stands for a part of a string that is known only at run time
QUOTES = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’"}

# --- what the pattern can be ------------------------------------------------------------------------------------

# Endings that make `a.b` a web address for certain. One that is missing still counts, after `//` or as the whole
# string. tools/rules.py has the same list (a Rekha test keeps them equal).
_ENDINGS_TEXT = (
    "com org net edu gov mil int io co ai app dev cloud info biz me tv in uk us eu de fr au ca jp cn br sg ae za nz "
    "nl es it ch se no pl ie xyz tech online site store shop icu gg sh ly cc so la ph vn th kr tw hk pk lk bd np ng "
    "ke gh example invalid localhost internal lan"
)
ENDINGS = frozenset(_ENDINGS_TEXT.split())
CODE_ROOTS = {"modules", "django", "self", "settings", "os"}  # `modules.ai` is a module, not an address
LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
ADDRESS = re.compile(
    rf"(?P<slashes>(?:[a-z][a-z0-9+.-]*:)?//(?:[^/@\s]*@)?)?(?P<wild>(?:\*\.|\.)?)"
    rf"(?P<host>{LABEL}(?:\.{LABEL})*)\.?(?P<port>:(?:\d+|\*))?(?P<path>[/?#]\S*)?",
    re.IGNORECASE,
)
NAME = re.compile(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*", re.ASCII)
SETTING = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[A-Z]{3,}")
READS_SETTING = re.compile(r"""(?:os\.)?(?:environ(?:\.get)?|getenv|env)\s*[\[(]\s*["']([A-Z][A-Z0-9_]+)["']\s*[\])]""")
IMPORT = re.compile(r"from\s+([\w.]+)\s+import\s+(\w+)|import\s+([\w.]+)", re.ASCII)
WORDS = re.compile(r"[^\W\d_][\w'’-]*(?:\s+[\w'’-]+)+[.!?]?")
PACKAGE = re.compile(r"@[\w.-]+/[\w./-]+|[a-z0-9]+(?:[.-][a-z0-9]+)*-[a-z0-9]+(?:[.-][a-z0-9]+)*", re.ASCII)
# A part of a path that the service's docs leave for the caller to fill in, or an example of it.
BLANK = re.compile(r".*[{}\[\]<>$*].*|:\w+|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|ID|\d+")
SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu"}  # `co.uk`: not a site of its own


@dataclass(frozen=True)
class Reading:
    """What a pattern can be. `address`, `words`: regular expressions Python and JavaScript read the same way."""

    names: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()  # an npm package no Python name can be: `@pay/client`, `pay-client`
    setting: str | None = None
    address: str | None = None
    words: str | None = None
    text: str | None = None
    shown: str = ""  # the pattern as read, for a person
    sure: bool = False  # an address for certain, not only a name that could be one


def clean(pattern: str) -> str:
    """The pattern without what people write round it: quotes, `()` after a function, `.*` after a package."""
    text = " ".join(pattern.split())
    while len(text) > 1 and QUOTES.get(text[0]) == text[-1]:
        text = text[1:-1].strip()
    plain = text.replace("\\.", ".")
    if plain != text and (NAME.fullmatch(plain) or ADDRESS.fullmatch(plain)):
        text = plain
    text = re.sub(r"//(?:\{[^{}\s]*\}|<[^<>\s]*>|\[[^\[\]\s:]*\])\.", "//*.", text)  # https://{region}.example.com
    if (url := re.search(r"https?://[^\s'\"`<>]+", text, re.IGNORECASE)) is not None:
        return url.group(0)
    if line := IMPORT.fullmatch(text):
        return f"{line.group(1)}.{line.group(2)}" if line.group(1) else line.group(3)
    if reads := READS_SETTING.fullmatch(text):
        return reads.group(1)
    short = re.sub(r"(?:\(\s*\)|\.\*+)$", "", text)
    return short if NAME.fullmatch(short) else text


def _address(text: str) -> tuple[str, str, bool] | None:
    """(host, path, whether for certain) of a pattern that is, or could be, a web address."""
    m = ADDRESS.fullmatch(text)
    if m is None:
        return None
    host = m["host"].lower()
    path = re.sub(r"(?:/\**)+$", "", re.split(r"[?#]", m["path"] or "")[0])
    if m["slashes"] or m["port"] or re.fullmatch(r"\d+(?:\.\d+){3}", host):
        return host, path, True
    first, _, ending = host.partition(".")[0], "", host.rsplit(".", 1)[-1]
    if "." not in host or first in CODE_ROOTS:
        return None
    if ending in ENDINGS or m["wild"]:
        return host, path, True
    if m["path"] or not ending.isalpha() or len(ending) < 2 or re.search(r"[A-Z]", text):
        return None  # `chart.js/auto`, `1.5`, `paysdk.Charge.create`
    return host, path, False


def _host(host: str) -> str:
    """The host, or the end of it after a part known only at run time (f"https://{name}.example.com")."""
    labels = host.split(".")
    ways = [re.escape(host)]
    if not host.replace(".", "").isdigit():
        for at in range(1, len(labels) - 1):
            rest = labels[at:]
            if not (len(rest) == 2 and rest[0] in SECOND_LEVEL):
                ways.append(r"\x00" + re.escape("." + ".".join(rest)))
    return "(?:" + "|".join(ways) + ")"


def _path(segments: list[str]) -> str:
    """The rest of the address: this path, or as much of it as the string tells before it ends or goes on with
    something known only at run time."""
    if not segments:
        return r"(?![\w-])"
    first, *rest = segments
    part = "[^/]*" if BLANK.fullmatch(first) else re.escape(first)
    if re.fullmatch(r"v\d+(?:\.\d+)*", first, re.IGNORECASE):
        part = r"v\d+(?:\.\d+)*"
    return rf"(?:/{part}{_path(rest)}|/?(?:$|[\s\x00?#])|/[^/\s]*\x00)"


def address_regex(host: str, path: str, sure: bool) -> str:
    """Where a string holds the address: after `//` (with a user or a subdomain before it), or on its own. An
    email address at that host isn't a call to it, and `graph.example.com.other.test` is another host. A name that
    only could be an address counts after `//` or as the whole string, not inside a sentence."""
    found = _host(host)
    tail = r"(?![\w-])(?!\.[\w-])" + (r"(?::[\d\x00]+)?" + _path(path.strip("/").split("/")) if path else "")
    after = rf"//(?:[^\s/?#]*[@.])?{found}{tail}"
    if sure:
        return rf"(?:{after}|(?<![\w@.\x00-])(?:[\w\x00-]+\.)*{found}{tail})"
    return rf"(?:{after}|^(?:[\w-]+\.)*{found}{tail}(?::[\d\x00]+)?(?:[/?#]|$))"


def read(pattern: str) -> Reading:
    text = clean(pattern)
    if SETTING.fullmatch(text):
        return Reading(setting=text, shown=text)
    names = (text,) if NAME.fullmatch(text) else ()
    if (found := _address(text)) is not None:
        host, path, sure = found
        return Reading(names=names, address=address_regex(host, path, sure), shown=text, sure=sure)
    if names:
        return Reading(names=names, shown=text)
    if PACKAGE.fullmatch(text):
        importable = () if text.startswith("@") else (text.replace("-", "_"),)
        return Reading(names=importable, modules=(text,), shown=text)
    if WORDS.fullmatch(text):
        return Reading(words=r"\s+".join(re.escape(w) for w in text.split()), shown=text)
    called = text[:-1].rstrip() if text.endswith("(") else ""
    return Reading(names=(called,) if NAME.fullmatch(called) else (), text=pattern, shown=text)


# --- Python: the strings a file builds ------------------------------------------------------------------------------


class _Strings:
    """Every string a Python file writes, joined as far as the file tells: (line, text), with UNKNOWN for what is
    known only at run time. A docstring can't build a call, so it is left out."""

    def __init__(self, tree: ast.Module):
        self.kept: dict[str, str | None] = {}  # a name set once in the file, to its text
        for _ in range(3):  # a name made from another name
            self.kept = self._assigned(tree)
        self.found: list[tuple[int, str]] = []
        self._visit(tree)

    def _assigned(self, tree: ast.Module) -> dict[str, str | None]:
        kept: dict[str, str | None] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                pairs = [(node.target, node.value)]
            else:
                continue
            for target, value in pairs:
                name = target.id if isinstance(target, ast.Name) else _own_attr(target)
                if name is not None:
                    kept[name] = None if name in kept else self.text(value)
        return kept

    def text(self, node: ast.AST) -> str | None:
        """What the expression spells, or None for one that isn't a string as far as the file tells."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bytes):
                return node.value.decode("latin-1")
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            return self.kept.get(node.id)
        if isinstance(node, ast.Attribute):
            return self.kept.get(_own_attr(node) or "")
        if isinstance(node, ast.FormattedValue):
            return self.text(node.value)
        if isinstance(node, ast.JoinedStr):
            return "".join(self._or_unknown(v) for v in node.values)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            if self.text(node.left) is None and self.text(node.right) is None:
                return None
            return self._or_unknown(node.left) + self._or_unknown(node.right)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            left = self.text(node.left)
            if left is None:
                return None
            given = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            return self._filled(r"%(?:\(\w+\))?[sdr]", left, given)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            base = self.text(node.func.value)
            if base is not None and node.func.attr == "format":
                return self._filled(r"\{[^{}]*\}", base, node.args if not node.keywords else [])
            pieces = node.args[0] if node.func.attr == "join" and len(node.args) == 1 else None
            if base is not None and isinstance(pieces, ast.List | ast.Tuple):
                return base.join(self._or_unknown(e) for e in pieces.elts)
        return None

    def _filled(self, hole: str, template: str, given: list[ast.expr]) -> str:
        """The template with what is put in it, in order, where the file tells and every hole has its piece."""
        holes = re.findall(hole, template)
        plain = len(holes) == len(given) and all(re.fullmatch(r"%[sdr]|\{\}", h) for h in holes)
        pieces = iter([self._or_unknown(g) for g in given] if plain else [])
        return re.sub(hole, lambda _: next(pieces, UNKNOWN), template)

    def _or_unknown(self, node: ast.AST) -> str:
        text = self.text(node)
        return UNKNOWN if text is None else text

    def _visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            return
        if isinstance(node, ast.Call) and _last(node.func) in ("patch", "setattr", "delattr"):
            for child in [*node.args[1:], *(k.value for k in node.keywords)]:
                self._visit(child)  # a test's patch("requests.post") names it and calls nothing
            return
        text = None if isinstance(node, ast.Name | ast.Attribute) else self.text(node)
        if isinstance(node, ast.expr) and text is not None:
            self.found.append((node.lineno, text))
            self._pieces(node)
            return
        for child in ast.iter_child_nodes(node):
            self._visit(child)

    def _pieces(self, node: ast.AST) -> None:
        """What is inside a string already read whole: only what isn't a piece of it is read on its own (what
        `%` or `format` puts in, the arguments of a call in an f-string)."""
        joins = isinstance(node, ast.JoinedStr | ast.FormattedValue) or (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
        )
        template = node.left if isinstance(node, ast.BinOp) else node.func if isinstance(node, ast.Call) else None
        for child in ast.iter_child_nodes(node):
            if self.text(child) is not None and (joins or child is template):
                self._pieces(child)
            elif child is not template or joins:
                self._visit(child)


def _own_attr(node: ast.AST) -> str | None:
    """`self.BASE` or `cls.BASE`, as the name a class keeps a value under."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
        return node.attr
    return None


def _last(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


# --- Python: an address another file holds --------------------------------------------------------------------------

HTTP_LIBRARIES = ("httpx", "requests", "aiohttp", "urllib3", "http")
# Calls that give back the text they are given, or a default: env.str("X", "https://…"), URL("https://…").
GIVES_BACK = {"get", "getenv", "str", "env", "url", "URL", "strip", "rstrip", "removesuffix", "urljoin", "cast"}
SETTINGS = "django.conf.settings."
# The folder Python code imports from, where a side is written in it.
PYTHON = next((f"{s['folder']}/" for s in stack.SIDES.values() if s["language"] == "python"), "")
FOLDERS = " or ".join(f"{s['folder']}/" for s in stack.SIDES.values())


def _imports(tree: ast.Module, path: str) -> list[tuple[int, str, str]]:
    """(line, the name in this file, the whole dotted name) of each import, relative ones worked out from `path`."""
    here = path.removeprefix(PYTHON).removesuffix(".py").split("/")
    found: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                found.append(
                    (node.lineno, a.asname or a.name.split(".")[0], a.name if a.asname else a.name.split(".")[0])
                )
        elif isinstance(node, ast.ImportFrom):
            source = [*(here[: -node.level] if node.level else []), *(node.module.split(".") if node.module else [])]
            found += [(a.lineno, a.asname or a.name, ".".join([*source, a.name])) for a in node.names]
    return found


class Elsewhere:
    """The text other files keep under the names a file imports, when the file that holds it is one where the never is
    allowed: borrowing the address from there is using it here. (Anywhere else, that file breaks the rule itself.)"""

    def __init__(self, root: Path, allowed: list[str]):
        self.root, self.allowed = root, allowed
        self.files: dict[str, tuple[dict[str, list[str]], list[tuple[int, str, str]]] | None] = {}

    def lines(self, tree: ast.Module, path: str, looked: list[re.Pattern[str]]) -> set[int]:
        def holds(dotted: str) -> bool:
            return any(r.search(text) for text in self.texts(dotted) for r in looked)

        imports = _imports(tree, path)
        local = {name: dotted for _, name, dotted in imports if name != "*"}
        found = {line for line, name, dotted in imports if name != "*" and holds(dotted)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and (whole := _plain_chain(node)) is not None:
                first, _, rest = whole.partition(".")
                if first in local and holds(f"{local[first]}.{rest}"):
                    found.add(node.lineno)
        return found

    def texts(self, dotted: str, depth: int = 0) -> list[str]:
        """What `modules.messaging.api.BASE_URL` holds, followed through the files that hand it on."""
        if depth > 5:
            return []
        if dotted.startswith(SETTINGS):  # any of the settings files can set it
            name, folder = dotted.removeprefix(SETTINGS), self.root / PYTHON / "config/settings"
            files = [p.relative_to(self.root).as_posix() for p in sorted(folder.glob("*.py"))]
            return [t for rel in files for t in self._held(rel, name, depth)]
        parts = dotted.split(".")
        for at in range(len(parts) - 1, 0, -1):
            stem = PYTHON + "/".join(parts[:at])
            for rel in (f"{stem}.py", f"{stem}/__init__.py"):
                if (self.root / rel).is_file():
                    return self._held(rel, ".".join(parts[at:]), depth)
        return []

    def _held(self, rel: str, name: str, depth: int) -> list[str]:
        if (read := self._read(rel)) is None:
            return []
        kept, imports = read
        if name in kept:
            return kept[name] if checklib.matches(rel, self.allowed) else []
        first, _, rest = name.partition(".")
        out: list[str] = []
        for _, local, dotted in imports:
            if local == first:
                out += self.texts(f"{dotted}.{rest}" if rest else dotted, depth + 1)
            elif local == "*":
                out += self.texts(f"{dotted.removesuffix('*')}{name}", depth + 1)
        return out

    def _read(self, rel: str) -> tuple[dict[str, list[str]], list[tuple[int, str, str]]] | None:
        if rel not in self.files:
            self.files[rel] = None  # a file that can't be read, or one that is asked for while it is read
            tree = checklib.parse((self.root / rel).read_text(encoding="utf-8", errors="replace"))
            if tree is not None:
                self.files[rel] = ({}, _imports(tree, rel))
                self.files[rel] = (self._constants(tree, rel), _imports(tree, rel))
        return self.files[rel]

    def _constants(self, tree: ast.Module, rel: str) -> dict[str, list[str]]:
        """Each name the file (or a class in it) sets outside functions, to every text it can be."""
        strings, names = _Strings(tree), _Names(tree)
        local = {name: dotted for _, name, dotted in _imports(tree, rel)}
        kept: dict[str, list[str]] = {}

        def can_be(node: ast.AST | None) -> list[str]:
            if node is None:
                return []
            if (text := strings.text(node)) is not None:
                return [text]
            if isinstance(node, ast.IfExp):
                return can_be(node.body) + can_be(node.orelse)
            if isinstance(node, ast.BoolOp | ast.List | ast.Tuple | ast.Set | ast.Dict):
                return [t for value in (node.elts if hasattr(node, "elts") else node.values) for t in can_be(value)]  # pyright: ignore[reportAttributeAccessIssue]
            if isinstance(node, ast.Name | ast.Attribute):
                whole = _plain_chain(node) or ""
                first, _, rest = whole.partition(".")
                borrowed = self.texts(f"{local[first]}.{rest}".rstrip(".")) if first in local else []
                return kept.get(whole, []) + borrowed
            if isinstance(node, ast.Call):
                client = (names.chain(node.func) or "").split(".")[0] in HTTP_LIBRARIES
                if client or _last(node.func) in GIVES_BACK:
                    return [t for value in [*node.args, *(k.value for k in node.keywords)] for t in can_be(value)]
            return []

        def walk(body: list[ast.stmt], inside: str) -> None:
            for node in body:
                if isinstance(node, ast.ClassDef):
                    walk(node.body, f"{inside}{node.name}.")
                elif isinstance(node, ast.Assign | ast.AnnAssign):
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        if isinstance(target, ast.Name):
                            kept.setdefault(inside + target.id, []).extend(can_be(node.value))
                elif isinstance(node, ast.If | ast.Try):
                    walk([*node.body, *node.orelse, *getattr(node, "finalbody", [])], inside)
                    walk([s for h in getattr(node, "handlers", []) for s in h.body], inside)

        walk(tree.body, "")
        return kept


def _plain_chain(node: ast.AST) -> str | None:
    """`api.GRAPH_URL` as written, or None when it doesn't start at a plain name."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (start := _plain_chain(node.value)) is not None:
        return f"{start}.{node.attr}"
    return None


# --- Python: the names a file uses ----------------------------------------------------------------------------------


def _is_class(name: str) -> bool:
    return name.rsplit(".", 1)[-1].lstrip("_")[:1].isupper()


class _Names:
    """Each name a Python file imports or uses, spelled out in full: after `from paysdk import Client as C` and
    `c = C()`, `c.charges.create` reads `paysdk.Client.charges.create`. A relative import starts with a dot."""

    def __init__(self, tree: ast.Module):
        self.modules: list[tuple[int, str]] = []  # (line, a module imported, or imported from)
        self.things: list[tuple[int, str]] = []  # (line, something imported from a module)
        self.alias: dict[str, str] = {}
        self.made: dict[str, str] = {}  # a name an object is kept under, to its class
        nodes = list(ast.walk(tree))
        for node in nodes:
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.modules.append((node.lineno, a.name))
                    first = a.name.split(".")[0]
                    self.alias[a.asname or first] = a.name if a.asname else first
            elif isinstance(node, ast.ImportFrom):
                source = "." * bool(node.level) + (node.module or "")
                self.modules.append((node.lineno, source))
                for a in node.names:
                    if a.name != "*":
                        whole = f"{source}.{a.name}" if node.module else f".{a.name}"
                        self.things.append((a.lineno, whole))
                        self.alias[a.asname or a.name] = whole
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    self._keep(target, node.value)
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                self._keep(node.target, node.value)
            elif isinstance(node, ast.With | ast.AsyncWith):
                for item in node.items:
                    if item.optional_vars is not None:
                        self._keep(item.optional_vars, item.context_expr)
            elif isinstance(node, ast.arg) and node.annotation is not None:
                of = self.chain(node.annotation)
                if of and _is_class(of):
                    self.made[node.arg] = of
        self.called = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
        self.uses = [n for n in nodes if isinstance(n, ast.Name | ast.Attribute)]

    def _keep(self, target: ast.expr, value: ast.expr) -> None:
        of = self.chain(value) if isinstance(value, ast.Call) else None
        if of is None:
            return
        if isinstance(target, ast.Name):
            self.made[target.id] = of
        elif (attr := _own_attr(target)) is not None:
            self.made[f"self.{attr}"] = of

    def chain(self, node: ast.expr) -> str | None:
        """The whole dotted name an expression reads, or None when the file doesn't tell what it is read from."""
        if isinstance(node, ast.Name):
            return self.made.get(node.id) or self.alias.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            if (attr := _own_attr(node)) is not None and f"self.{attr}" in self.made:
                return self.made[f"self.{attr}"]
            return f"{self.chain(node.value) or ''}.{node.attr}"
        if isinstance(node, ast.Call):  # `Client().charges`: an object of that class
            made = self.chain(node.func)
            return made if made and _is_class(made) else None
        return None

    def imported(self, node: ast.expr) -> bool:
        """Whether an attribute is read from something the file imported."""
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in self.alias

    def lines(self, name: str) -> set[int]:
        """The lines that import or use `name`."""
        wanted = name.casefold()
        found = {line for line, source in self.modules if checklib.is_or_under(source.casefold(), wanted)}
        if "." in name:
            inside = re.compile(rf"(?:^|\.){re.escape(wanted)}(?:\.|$)")
            found |= {line for line, whole in self.modules + self.things if inside.search(whole.casefold())}
            for node in self.uses:
                if f".{self.chain(node)}".casefold().endswith("." + wanted):
                    found.add(node.lineno)
            return found
        found |= {line for line, whole in self.things if whole.rsplit(".", 1)[-1] == name}
        for node in self.uses:
            if _last(node) != name or not isinstance(node.ctx, ast.Load):
                continue
            from_import = isinstance(node, ast.Attribute) and self.imported(node)
            if _is_class(name) or id(node) in self.called or from_import:
                found.add(node.lineno)
        return found


def _setting_lines(tree: ast.Module, setting: str) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if (node.value if isinstance(node, ast.Constant) else _last(node)) == setting:
            found.add(getattr(node, "lineno", 0))
        elif isinstance(node, ast.Import | ast.ImportFrom):
            module = getattr(node, "module", None) or ""
            if any(setting in a.name.split(".") for a in node.names) or module.split(".")[0] == setting:
                found.add(node.lineno)
    return found


# A variable becomes a setting here, and only here (R-ENV): the rule is about the code that uses it.
SETTING_HOMES = tuple(home for side in stack.SIDES.values() for home in side["settings"])


def python_lines(reading: Reading, text: str, path: str = "", elsewhere: Elsewhere | None = None) -> list[int]:
    """The lines of a Python file that use what the pattern means (its exact `text` aside, which the check looks
    for as it looks for any text). `elsewhere`: the repo's other files, for an address borrowed from one."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    found: set[int] = set()
    looked = [re.compile(r, re.IGNORECASE) for r in (reading.address, reading.words) if r]
    if looked:
        found.update(line for line, built in _Strings(tree).found if any(r.search(built) for r in looked))
    if reading.address and elsewhere is not None:
        found |= elsewhere.lines(tree, path, looked)
    if reading.names:
        names = _Names(tree)
        late = checklib.named_calls(tree, checklib.IMPORTERS)  # import_module("paysdk")
        for name in reading.names:
            found |= names.lines(name)
            for line, _, args in late:
                inside = "." not in name and args[0].rsplit(".", 1)[-1] == name
                if inside or checklib.is_or_under(args[0].casefold(), name.casefold()):
                    found.add(line)
    if reading.setting and not checklib.matches(path, SETTING_HOMES):
        found |= _setting_lines(tree, reading.setting)
    return sorted(found)


# --- what the check can't do with a pattern -------------------------------------------------------------------------

MANY = re.compile(r"[\w@./-]+(?:\s*[|,;]\s*[\w@./-]+)+")
WILD = re.compile(r"[\w.]\*|\*[\w.]|\\[wdsbWDSB.]|\(\?|\[\^|^\^|\$$")
_FOLDERS = "|".join(re.escape(s["folder"]) for s in stack.SIDES.values())
FILE = re.compile(rf"(?:\./|/)?(?:{_FOLDERS}|modules|src)/\S+|\S+/\S+\.(?:py|tsx?|jsx|mjs)|[\w-]+\.py", re.I)
USES = re.compile(
    r"\b(?:call|import|use|send|message|query|connect|contact|talk|reach|request|charge|pay|go)(?:s|ing)?\b", re.I
)
# Names that so much code has that banning one would refuse ordinary code everywhere.
_COMMON_TEXT = (
    "send post get put patch delete call request client message messages create save update run "
    "execute submit open close read write connect publish notify handle process api service gateway provider sdk url "
    "http fetch query charge pay filter all add remove set find load start stop"
)
COMMON = frozenset(_COMMON_TEXT.split())
WORDING = re.compile(r"\b(?:phrase|words?|wording|say|says|write|show|shows|display|promise|claim)\b", re.I)


def problem(pattern: str, languages: list[str], rule: str) -> tuple[str, str] | None:
    """(what, fix) for a pattern no check can be made from, judged from how it is written. `rule`: the never's
    own sentence."""
    text, reading = clean(pattern), read(pattern)
    give = "give the web address, the package as code imports it, or the function"
    if not text:
        return "it is empty", give
    if reading.sure:
        return None
    odd = next((c for c in text if unicodedata.category(c) in ("Cc", "Cf", "Co", "Cn")), "")
    if not odd and re.search(r"\S[.。．｡]\S", text) and " " not in text:
        odd = next((c for c in text if not c.isascii()), "")
    if odd:
        return f"it holds a character that code doesn't (U+{ord(odd):04X})", "type it again in plain letters"
    if text.casefold() in COMMON and re.fullmatch(r"[a-z]+", text):
        return (
            f"`{text}` is a name that code everywhere uses, so ordinary code would be refused",
            f"write what it belongs to, like `modules.messaging.api.{text}`, or give the web address",
        )
    if not reading.names and not WORDING.search(rule):
        if len(re.findall(r"\w", text.partition("//")[2] if "//" in text else text)) < 2:
            return "it names nothing that could be looked for", give
        held = [w for w in (word.strip("()[]{}<>\"'`,;:") for word in text.split()) if (a := _address(w)) and a[2]]
        if held:
            return (
                "it holds more than the web address, and code holds only that",
                f"write only the address, `{held[0]}`, and save one more never for anything else it names",
            )
    if FILE.fullmatch(text):
        dotted = re.sub(rf"^(?:\./|/)?(?:{re.escape(PYTHON)})?|\.py$", "", text).strip("/").replace("/", ".")
        name = f"give the name code imports, like `{dotted}`" if text.endswith(".py") else "give what code imports"
        return "it is a file's path, and the code that uses it doesn't write one", name
    if MANY.fullmatch(text):
        return "it names several things, and a rule looks for one", "save one never for each, in the same words"
    if not reading.names and WILD.search(text):
        return "it is looked for as it is written, and a `*` or a regular expression is never there", "write it plainly"
    if reading.modules and languages == ["python"]:
        return (
            "a package is installed under that name, and Python code imports it under another",
            "give the name after `import`; for an npm package, name an allowed place in "
            + " or ".join(f"{s['folder']}/" for s in stack.SIDES.values() if s["language"] == "typescript"),
        )
    if reading.words and USES.search(rule) and not WORDING.search(rule):
        return "those are words for people, and the code that uses it doesn't hold them", give
    bare = "." not in text and "_" not in text and re.search(r"[A-Z]", text)
    if (reading.names or reading.setting) and bare and re.search(rf"\b{re.escape(text)}\b", rule, re.IGNORECASE):
        return (
            "it is what people call it, and code reaches it by an address or a package",
            f"{give}; for a class, write its package too, like `sdk.{text}`",
        )
    return None


def cant_see(pattern: str, same: list[str], lent: bool) -> str:
    """What the check misses, in plain words, so the owner doesn't take the rule for more than it is. `same`: the
    patterns of the nevers with the same sentence, this one's too; `lent`: whether a place is allowed."""
    reading, others = read(pattern), [read(p) for p in same]
    if reading.words:
        return "the same thing said in other words"
    if reading.setting:
        return "the same value under another name"
    missed: list[str] = []
    if reading.sure:
        missed.append("an address that isn't in the code (it comes from an environment variable or the database)")
        if not any(o.names and not o.sure or o.modules for o in others):
            missed.append("a call through the service's own package (that needs one more never, for the package)")
    elif not any(o.sure for o in others):
        missed.append("a call to the service's web address (that needs one more never, for the address)")
    if lent:
        missed.append("a ready-made connection that the allowed place hands to other code")
    missed.append(f"scripts outside {FOLDERS.replace(' or ', ' and ')}")
    return "; ".join(missed)


def looks_for(pattern: str) -> str:
    """What the check looks for, in plain words, for the interview's playback."""
    reading = read(pattern)
    shown = f"`{reading.shown}`"
    if reading.setting:
        return f"the setting or environment variable {shown}"
    if reading.address:
        return f"the web address {shown}" if reading.sure else f"the code name or web address {shown}"
    if reading.modules:
        return f"the package {shown}"
    if reading.words:
        return f"the words {shown}"
    if reading.text is not None:
        return f"the exact text {shown}"
    return f"the code name {shown}, imported or called"
