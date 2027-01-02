"""What the stack knows about a module, read from the code. Written by Rekha; standard library only, and it writes
nothing: the same input gives the same output, in a fixed order. tools/context.py says what it asks of this file.

`ways_in(root, module)` is the one resolver for a module's entry points, by name:
- `endpoint:<METHOD> <path>`: a route of the module's, from the `app.register(<routes>, { prefix: "..." })` lines of
  backend/config/app.ts, and from any that a feature's routes register in turn;
- `job:<name>`: a `job("<name>", ...)` or `scheduled("<name>", ...)`, the name the worker runs it under;
- `later:<name>`: a `later("<name>", ...)`;
- `event:<event>`: a `subscribe("<event>", ...)`: another module's `notify` runs it.
Core's helpers are found under any name they are imported as. Not read: a name or a path built at run time. The tests
compare the routes here with what the app really serves (backend/tests/access.test.ts)."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent / "checks"))
import tsfacts  # noqa: E402

BACKEND, MODULES = tsfacts.BACKEND, tsfacts.MODULES
APP = f"{BACKEND}/config/app.ts"
PUBLIC, SCHEMAS, WORKFLOW = "api.ts", "schemas.ts", "workflow.ts"  # a module's and a feature's own files
METHODS = ("get", "post", "put", "patch", "delete")
NOT_FEATURES = {"tests"}


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str  # the whole path: /api/orders/cancel_order/:id
    file: str
    line: int

    @property
    def name(self) -> str:
        return f"endpoint:{self.method} {self.path}"


@dataclass(frozen=True)
class Way:
    """A way in that isn't an endpoint: `kind` is job, later or event."""

    kind: str
    name: str
    file: str
    line: int
    function: str  # the constant it is kept in, or ""

    @property
    def full(self) -> str:
        return f"{self.kind}:{self.name}"


@dataclass(frozen=True)
class Link:
    """A use of a public name (or a file) of one module from another file, read from an import."""

    name: str
    path: str
    line: int
    sure: bool = True


def _files(root: Path, module: str) -> dict[str, tsfacts.Facts]:
    return tsfacts.read(root, tsfacts.code(root, f"{MODULES}/{module}"))


# --- ways in ----------------------------------------------------------------------------------------------------------


def _join(prefix: str, path: str) -> str:
    return re.sub(r"/{2,}", "/", f"{prefix}/{path}").rstrip("/") or "/"


def _routes(root: Path, rel: str, name: str, prefix: str, seen: frozenset[str] = frozenset()) -> Iterator[Endpoint]:
    """Each route of the routes `name` in `rel`, under `prefix`, and of any they register in turn."""
    facts = tsfacts.read(root, [rel]).get(rel)
    made = facts["defines"].get(name) if facts else None
    if facts is None or made is None or f"{rel}:{name}" in seen:
        return
    first, last = made["line"], made["line"] + made["text"].count("\n")
    for call in facts["calls"]:
        if not first <= call["line"] <= last:
            continue
        args = call["args"]
        if (
            call["method"] in METHODS
            and args
            and (path := tsfacts.text_of(args[0], facts)) is not None
            and len(args) > 1
        ):
            yield Endpoint(call["method"].upper(), _join(prefix, path), rel, call["line"])
        elif call["method"] == "route" and args and "object" in args[0]:
            path = tsfacts.text_of(args[0]["object"].get("url"), facts)
            method = args[0]["object"].get("method", {})
            for each in method.get("list", [method]):
                if path is not None and "text" in each:
                    yield Endpoint(each["text"].upper(), _join(prefix, path), rel, call["line"])
        elif call["method"] == "register":
            yield from _registered(root, rel, facts, call, prefix, seen | {f"{rel}:{name}"})


def _registered(
    root: Path, rel: str, facts: tsfacts.Facts, call: dict[str, Any], prefix: str, seen: frozenset[str]
) -> Iterator[Endpoint]:
    args = call["args"]
    if not args or "name" not in args[0]:
        return
    home, real = tsfacts.origin(rel, facts, args[0]["name"])
    given = args[1].get("object", {}) if len(args) > 1 else {}
    under = tsfacts.text_of(given.get("prefix"), facts) or ""
    yield from _routes(root, home, real, _join(prefix, under), seen)


def endpoints(root: Path) -> list[Endpoint]:
    """Every route a module serves, sorted by path and method."""
    facts = tsfacts.read(root, [APP]).get(APP, tsfacts.NOTHING)
    found = {
        e
        for c in facts["calls"]
        if c["method"] == "register"
        for e in _registered(root, APP, facts, c, "", frozenset())
    }
    return sorted(found, key=lambda e: (e.path, e.method, e.file, e.line))


def other_ways(root: Path, module: str) -> list[Way]:
    """The module's jobs, later actions and event handlers, sorted by kind and name."""
    kinds = {"job": "job", "scheduled": "job", "later": "later", "subscribe": "event"}
    found: set[Way] = set()
    for rel, facts in _files(root, module).items():
        for call in facts["calls"]:
            if (helper := tsfacts.from_core(rel, facts, call, *kinds)) and call["args"]:
                name = tsfacts.text_of(call["args"][0], facts) or f"?{module}.{call['bound'] or call['line']}"
                found.add(Way(kinds[helper], name, rel, call["line"], call["bound"]))
    return sorted(found, key=lambda w: (w.kind, w.name, w.file, w.line))


def ways_in(root: Path, module: str) -> list[str]:
    """Every entry point of `module`, by name, sorted."""
    names = {e.name for e in endpoints(root) if e.file.startswith(f"{MODULES}/{module}/")}
    return sorted(names | {w.full for w in other_ways(root, module)})


# --- the module map, the public API and its callers -------------------------------------------------------------------


def features(root: Path, module: str) -> list[str]:
    """The module's feature folders."""
    folder = Path(root) / MODULES / module
    return sorted(
        p.name
        for p in (folder.iterdir() if folder.is_dir() else ())
        if p.is_dir() and p.name not in NOT_FEATURES and not p.name.startswith((".", "_")) and any(p.glob("*.ts"))
    )


def _public(rel: str, facts: tsfacts.Facts, name: str) -> tuple[str, str]:
    """(the file that defines an exported name, its name there)."""
    given = facts["exports"][name]
    if source := given.get("from"):
        return tsfacts.target(rel, source) or source, given["real"]
    return tsfacts.origin(rel, facts, given["real"])


def public_api(root: Path, module: str) -> list[dict[str, object]]:
    """What the module's `api.ts` exports; a name handed on from another file is followed one step. Each: {name,
    signature, source, line, sure, home (the file it is from, "" for api.ts itself), real (its name there)}."""
    rel = f"{MODULES}/{module}/{PUBLIC}"
    facts = tsfacts.read(root, [rel]).get(rel)
    out: list[dict[str, object]] = []
    for name in sorted(facts["exports"]) if facts else ():
        home, real = _public(rel, facts, name)
        made = tsfacts.read(root, [home]).get(home, tsfacts.NOTHING)["defines"].get(real)
        signature = (
            f"{name} (?)" if made is None else made["signature"] if real == name else f"{name} = {made['signature']}"
        )
        out.append({
            "name": name, "signature": signature, "source": home, "line": made["line"] if made else 0,
            "sure": made is not None, "home": "" if home == rel else home, "real": real,
        })  # fmt: skip
    return out


def code_files(root: Path) -> list[Path]:
    """Every TypeScript file under backend/."""
    return [Path(root) / rel for rel in tsfacts.code(root, tests=True)]


def _rels(root: Path, files: list[Path] | None) -> list[str]:
    top = Path(root).resolve()
    return [p.resolve().relative_to(top).as_posix() for p in (files if files is not None else code_files(root))]


def importers_of(root: Path, dotted: str, files: list[Path] | None = None) -> list[Link]:
    """Files that import the file `dotted`."""
    found = {
        Link("", rel, each["line"])
        for rel, facts in tsfacts.read(root, _rels(root, files)).items()
        for each in facts["imports"]
        if tsfacts.target(rel, each["from"]) == dotted
    }
    return sorted(found, key=lambda link: (link.path, link.line))


def links_to(root: Path, module: str, files: list[Path] | None = None) -> list[Link]:
    """Every use of `module`'s public API from outside the module: the import, and each call of an imported name."""
    api, own = f"{MODULES}/{module}/{PUBLIC}", f"{MODULES}/{module}/"
    found: set[Link] = set()
    for rel, facts in tsfacts.read(root, _rels(root, files)).items():
        if rel.startswith(own):
            continue
        imported = [e for e in facts["imports"] if tsfacts.target(rel, e["from"]) == api]
        found |= {Link("" if real == "*" else real, rel, e["line"]) for e in imported for real, _ in e["names"]}
        for call in facts["calls"] if imported else ():
            home, real = tsfacts.origin(rel, facts, call["callee"])
            if home == api:
                found.add(Link(real.split(".")[0], rel, call["line"]))
    return sorted(found, key=lambda link: (link.name, link.path, link.line))


# --- events and tests -------------------------------------------------------------------------------------------------


def events_sent(root: Path, module: str) -> list[tuple[str, str, int]]:
    """(event, file, line) for each `notify(db, "<event>", ...)` in the module's files."""
    found = {
        (event, rel, call["line"])
        for rel, facts in _files(root, module).items()
        for call in facts["calls"]
        if tsfacts.from_core(rel, facts, call, "notify") and len(call["args"]) > 1
        if (event := tsfacts.text_of(call["args"][1], facts)) is not None
    }
    return sorted(found)


def tests_of(root: Path, module: str) -> list[tuple[str, int]]:
    """(test folder, how many test files) for the module's own test folders, its own first."""
    folder = Path(root) / MODULES / module
    counts: dict[str, int] = {}
    for path in folder.rglob("*.test.ts") if folder.is_dir() else ():
        at = path.parent.relative_to(Path(root)).as_posix() + "/"
        counts[at] = counts.get(at, 0) + 1
    return sorted(counts.items(), key=lambda t: (t[0].count("/"), t[0]))


# --- a file by its path, and an old version of one (`make context CHANGED=1`) -----------------------------------------


def is_code(path: str) -> bool:
    return path.startswith(f"{BACKEND}/") and path.endswith(".ts")


def is_public(path: str) -> bool:
    return re.fullmatch(rf"{MODULES}/[^/]+/{re.escape(PUBLIC)}", path) is not None


def is_migration(path: str) -> bool:
    return re.fullmatch(rf"{BACKEND}/migrations/[^/]+\.sql", path) is not None


def shapes_api(path: str) -> bool:
    """Whether a change here changes the API's contract, so `make api` has work."""
    return path.endswith((f"/{SCHEMAS}", "/endpoint.ts")) or path == APP


def dotted(path: str) -> str:
    return path


def files_of(name: str) -> tuple[str, ...]:
    return (name,)


def _here() -> Path:
    return Path(__file__).resolve().parents[1]


def public_names(text: str | None) -> dict[str, str]:
    """{name: signature} of an api.ts's public names, read from its text; the signature is empty for a name from
    another file, whose own change is listed."""
    if text is None:
        return {}
    facts = tsfacts.read_text(_here(), text)
    return {
        name: "" if given.get("from") else facts["defines"].get(given["real"], {}).get("signature", "")
        for name, given in facts["exports"].items()
    }


def source_of(text: str | None, name: str) -> str | None:
    return None if text is None else tsfacts.read_text(_here(), text)["defines"].get(name, {}).get("text")


# --- a rule that waits for a table ------------------------------------------------------------------------------------


def _plain(name: str) -> str:
    """`Receipt`, `receipts` and `RECEIPTS` are one name, and so are `StockEntry` and `stock_entries`."""
    low = re.sub(r"[^a-z0-9]", "", name.lower())
    return low[:-3] + "y" if low.endswith("ies") else re.sub(r"(?<=x|h)es$|(?<!s)s$", "", low)


def tables(root: Path, module: str | None = None) -> dict[str, tuple[str, int, dict[str, Any]]]:
    """{`module.Name` as it is written in the code: (file, line, what it says)} for each `pgTable(...)`."""
    found = {}
    for rel, facts in tsfacts.read(root, tsfacts.code(root, f"{MODULES}/{module}" if module else MODULES)).items():
        for name, made in facts["defines"].items():
            if (value := made.get("value", {})).get("call", "").split(".")[-1] in ("pgTable", "table"):
                found[f"{tsfacts.module_of(rel)}.{name}"] = (rel, made["line"], value)
    return found


def model_at(label: str, root: Path) -> tuple[str, int] | None:
    """Where the table of `module.Name` is (`orders.Receipt` is the table `receipts` of orders), or None."""
    module, _, name = label.partition(".")
    for found, (rel, line, _) in tables(root, module).items():
        if _plain(found.partition(".")[2]) == _plain(name):
            return rel, line
    return None
