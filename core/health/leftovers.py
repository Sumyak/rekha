"""What is left over in this repo and around it, for `make cleanup` (tools/health/cleanup.py).

Each `Left` is of one of three kinds: an agent can take it out (`out`), somebody looks first (`look`), or it is
only the owner's to decide or remove (`owner`). Nothing here removes anything.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import shlex
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from health import gitread, reach
from health.checks import copies, info
from health.model import Finding
from health.repo import Repo
from health.rulelist import CHECKLIB

Kind = Literal["out", "look", "owner"]
OWN_MODULES = ("accounts", "core", "ai")  # Rekha's: what they offer is there to be used later
APP = "frontend/src/"
CLIENT = f"{APP}shared/api/"
MANIFESTS = ("pyproject.toml", "uv.lock", "frontend/package.json", "pnpm-lock.yaml", "frontend/pnpm-lock.yaml")
TEXT = re.compile(r"\.(?:py|tsx?|js|mjs|cjs|css|html|json|toml|ya?ml|cfg|ini|txt|sh|j2|md)$|(?:^|/)(?:\w*file|\.\w+)$")
TODO = re.compile(r"\b(?:TODO|FIXME|XXX)\((\d{4}-\d{2}-\d{2})\):?[ \t]*([^\n]*)")
CODE = re.compile(r"\.(?:py|[cm]?[jt]sx?|html)$")
PAGE = re.compile(r"\.(?:md|txt)$")
# The start or the end of a name that is put together: f"on_{x}", f"{x}_done", "do_%s" % x, "on_" + x, `on${X}`.
STARTS = re.compile(r"(?<!\w)(\w*_)(?=\{|%s|%\(|[\"']\s*[+,)%])|(?<!\w)(\w+)(?=\$\{)")
ENDS = re.compile(r"(?:\}|%s|\)s|[+(,]\s*[\"'])(_\w+)|(?<=\})([A-Z]\w*)(?=\w*[`\"'])")
ABOVE = re.compile(r"\s*(?://|/?\*|#|@)")  # a comment or a decorator, written above what it is about
PY_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+[\w.]+[ \t]+import[ \t]*(?:\([^)]*\)|[^(\n]*)|import[ \t][^\n]*)", re.M)
LOCKS = ("uv.lock", "pnpm-lock.yaml")
BIGGEST = 1_000_000  # characters of a file that is read for names
LISTED = 6  # names written out of what goes with a leftover


@dataclass(frozen=True)
class Left:
    kind: Kind
    what: str
    where: str
    todo: str


def everything(repo: Repo) -> list[Left]:
    parts: tuple[Callable[[Repo], list[Left]], ...] = (code, packages, routes, helpers, todos, outside, branches)
    found = []
    for part in (*parts, databases):
        try:
            found += part(repo)
        except Exception as exc:  # one odd file must not hide the rest
            what = f"the {part.__name__} couldn't be looked at ({type(exc).__name__}: {str(exc)[:120]})"
            found.append(Left("look", what, "`make cleanup`", "tell Rekha's maintainers, with the file it is about"))
    return found


def _files(repo: Repo) -> list[str]:
    return repo.once("leftovers.files", lambda: list(repo.tool(CHECKLIB).all_files(repo.root)))


def _read(repo: Repo, rel: str) -> str:
    try:
        return (repo.root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _untouched(repo: Repo, rel: str) -> bool:
    """A file as Rekha wrote it: a start to build on, not a leftover."""
    entry = repo.manifest.get("files", {}).get(rel)
    try:
        return bool(entry) and entry["sha256"] == hashlib.sha256((repo.root / rel).read_bytes()).hexdigest()
    except (OSError, KeyError, TypeError):
        return False


# --- code -------------------------------------------------------------------------------------------------------------


def _starts(rel: str) -> Literal["whole", "loaded", ""]:
    """How the app gets at this file by itself: all of it, or only what it does when it is loaded."""
    if rel.startswith("frontend/"):
        inside = rel.removeprefix(APP)
        own = not rel.startswith(APP) or inside.startswith("app/routes/") or inside.endswith((".d.ts", ".gen.ts"))
        return "whole" if own or inside in ("main.tsx", "app/nav.ts") else ""
    parts = rel.split("/")
    if parts[1] != "modules" or len(parts) < 4 or parts[2] in OWN_MODULES:
        return "whole"
    inner = "/".join(parts[3:])
    return "whole" if reach.WHOLE.fullmatch(inner) else "loaded" if reach.LOADED.fullmatch(inner) else ""


def code(repo: Repo) -> list[Left]:
    """Functions, classes, components, types and whole files that nothing in the app reaches."""
    files = [
        f
        for f in _files(repo)
        if (f.startswith("backend/") and f.endswith(".py"))
        or (f.startswith("frontend/") and f.endswith((".ts", ".tsx")))
    ]
    made = reach.Code((f, _read(repo, f)) for f in files)
    tests = [f for f in files if reach.is_test(f)]
    how = {f: _starts(f) for f in files if not reach.is_test(f)}
    whole, loaded = ([f for f, h in how.items() if h == wanted] for wanted in ("whole", "loaded"))
    used_files, used = made.reached(whole, loaded)
    tested_files, tested = made.reached([*whole, *tests], loaded)

    out: list[Left] = []
    dead: dict[tuple[str, str], reach.Unit] = {}
    lost: dict[str, reach.Source] = {}  # whole files
    for rel, start in how.items():
        source = made.sources.get(rel)
        if source is None or start == "whole" or rel.startswith(CLIENT) or _untouched(repo, rel):
            continue
        if rel not in used_files:
            lost[rel] = source
            continue
        dead |= {(rel, name): unit for name, unit in source.units.items() if (rel, name) not in used}

    signs = Signs(repo, made, dead, lost)
    file_signs = {rel: signs.of_file(rel, source) for rel, source in lost.items()}
    unit_signs = {one: signs.of(*one) for one in dead}
    # What may be in use needs what it uses: that is then no leftover to offer either.
    maybe = [rel for rel, sign in file_signs.items() if sign], [one for one, sign in unit_signs.items() if sign]
    near_files, near = made.reached([*whole, *maybe[0]], loaded, maybe[1])
    needed = "something else in this list needs it, and may be in use"
    for rel in lost:
        sign = file_signs[rel] or (needed if rel in near_files else None)
        out.append(_left("nothing in the app uses this file", rel, sign, rel in tested_files))

    pulls = {one: reach.pulled(made, set(dead), one) for one in dead}
    users: dict[tuple[str, str], set[tuple[str, str]]] = {one: set() for one in dead}
    for one, used_by_it in pulls.items():
        for other in used_by_it:
            users[other].add(one)
    done: set[tuple[str, str]] = set()
    for one in sorted(dead, key=lambda one: (-len(pulls[one]), one)):
        if one in done:
            continue
        with_it = sorted(two for two in pulls[one] - done if users[two] <= pulls[one] | {one})
        done |= {one, *with_it}
        names = [f"`{name}`" for _, name in with_it]
        more = f" and {len(names) - LISTED} more" if len(names) > LISTED else ""
        goes = f"; only it uses {', '.join(names[:LISTED])}{more}" if names else ""
        others = sorted(f"`{name}`" for _, name in users[one] - set(with_it))
        but = f" but {', '.join(others[:LISTED])}, listed here too: take that out first" if others else ""
        unit = dead[one]
        what = f"nothing in the app uses the {unit.kind} `{unit.name}`{but}{goes}"
        sign = next((s for two in (one, *with_it) if (s := unit_signs[two])), None)
        sign = sign or (needed if one in near else None)
        out.append(_left(what, f"{unit.file}:{unit.line}", sign, one in tested))
    return sorted(out, key=lambda left: left.where)


def _left(what: str, where: str, sign: str | None, tested: bool) -> Left:
    """Only what no other text names is offered to an agent: the code has more ways to use a name than this knows."""
    if sign:
        return Left("look", f"{what}, but {sign}", where, "see there whether that uses it; take it out if not")
    if tested:
        todo = "take it out with those tests, unless it is there to help them test something else"
        return Left("look", f"{what} but its tests", where, todo)
    return Left("out", what, where, "take it out")


class Signs:
    """Where else the name of a leftover stands, read as plain words in every text file of the repo.

    Its own lines, other leftovers, tests and an import that is only handed on say nothing, nor does another thing of
    the same name."""

    def __init__(
        self, repo: Repo, made: reach.Code, dead: dict[tuple[str, str], reach.Unit], lost: dict[str, reach.Source]
    ):
        self.made = made
        self.words: dict[str, list[str]] = {}  # a word -> the files it stands in
        self.starts: dict[str, str] = {}
        self.ends: dict[str, str] = {}
        self.texts: dict[str, str] = {}
        gone: dict[str, list[reach.Unit]] = {}
        for unit in dead.values():
            gone.setdefault(unit.file, []).append(unit)
        for rel in _files(repo):
            if rel in lost or reach.is_test(rel) or _says_nothing(rel):
                continue
            text = _read(repo, rel)
            if len(text) > BIGGEST or "\0" in text:
                continue
            if units := gone.get(rel):
                lines = text.split("\n")
                for unit in units:
                    first = unit.line - 1
                    while first and ABOVE.match(lines[first - 1]):
                        first -= 1
                    lines[first : unit.end] = [""] * (unit.end - first)
                text = "\n".join(lines)
            if rel.endswith(".py") and rel in made.sources:  # handing a name on isn't using it
                text = PY_IMPORT.sub("", text)
                text = re.sub(r"^__all__\b[^=\n]*=\s*[\[(][^\])]*[\])]", "", text, flags=re.M)
            self.texts[rel] = text
            said = _named_in(text) if PAGE.search(rel) else set(re.findall(r"[^\W\d]\w*", text))
            for word in said:
                self.words.setdefault(word, []).append(rel)
            if CODE.search(rel):
                self.starts |= {a or b: rel for a, b in STARTS.findall(text) if len((a or b).strip("_")) > 1}
                self.ends |= {a or b: rel for a, b in ENDS.findall(text) if len((a or b).strip("_")) > 1}

    def of(self, file: str, name: str) -> str | None:
        for rel in self.words.get(name, ()):
            if rel == file or not self._another(rel, file, name):
                return f"{rel} names it"
        # `.charge()` on something that isn't known here
        for made, fits in ((self.starts, name.startswith), (self.ends, name.endswith)):
            for part, rel in made.items():
                if part != name and fits(part):
                    return f"{rel} puts names together with `{part}`"
        return None

    def of_file(self, file: str, source: reach.Source) -> str | None:
        """A file may be named by its path, or by something in it."""
        path = Path(file)
        stem = path.parent.name if path.stem in ("index", "__init__") else path.stem
        if self.made.does_something(file):
            return "it does something when it is loaded, and it may be loaded without its name"
        by_path = re.compile(rf"{re.escape(path.parent.name)}[./]{re.escape(path.stem)}(?!\w)")
        beside = re.compile(rf"[\"'`]\./{re.escape(path.stem)}(?!\w)")
        by_name = re.compile(rf"[\"'`](?:[^\"'`\n]*\.)?{re.escape(stem)}[\"'`]")
        for rel, text in self.texts.items():
            if stem not in text:
                continue
            same = Path(rel).parent == path.parent and beside.search(text)
            if same or by_path.search(text) or by_name.search(text):
                return f"{rel} names it"
        if "_" in stem and (rels := self.words.get(stem)):
            return f"{rels[0]} names it"
        return next((sign for name in source.units if (sign := self.of(file, name))), None)

    def _another(self, rel: str, file: str, name: str) -> bool:
        """Whether the word in `rel` is another thing of that name: made there, or brought from elsewhere."""
        source = self.made.sources.get(rel)
        if source is None or re.search(rf"[\"'`]{re.escape(name)}[\"'`]", self.texts[rel]):
            return False
        brought = source.brings.get(name, set())
        if not brought:
            return name in source.units and not re.search(rf"\.{re.escape(name)}\b", self.texts[rel])
        homes = [b.partition("#")[0] if "#" in b else self.made.where(b) for b in brought]
        return all(home != file and home is not None for home in homes)


def _says_nothing(rel: str) -> bool:
    """Files that name things without using them."""
    return rel.endswith(LOCKS) or rel.startswith((CLIENT, "tools/", ".rekha/", ".claude/guard/", "docs/plans/done/"))


def _named_in(page: str) -> set[str]:
    """The names a page of words gives: what it writes as code, what can't be a plain word, and what is kept."""
    code = re.findall(r"^```.*?^```|`[^`\n]+`", page, re.M | re.S)
    kept = re.search(r"^## Kept on purpose$(.*?)(?=^## |\Z)", page, re.M | re.S)
    code += re.findall(r"^\s*[-*|].*", kept.group(1), re.M) if kept else []
    plain = re.findall(r"\b(?:\w*[a-z0-9]_\w+|[a-zA-Z]+[a-z][A-Z]\w*)", page)
    return {*re.findall(r"[^\W\d]\w*", " ".join(code)), *plain}


def routes(repo: Repo) -> list[Left]:
    """Addresses of the API that no screen asks."""
    client = _read(repo, f"{CLIENT}sdk.gen.ts")
    asked = "\n".join(
        _read(repo, f)
        for f in _files(repo)
        if f.startswith(APP) and not f.startswith(CLIENT) and not reach.is_test(f) and f.endswith((".ts", ".tsx"))
    )
    words = set(re.findall(r"\w+", asked))
    out = []
    for m in re.finditer(
        r"^export const (\w+) = .*?\.(get|post|put|patch|delete)<.*?\burl: '([^']+)'", client, re.S | re.M
    ):
        name, verb, url = m.groups()
        made = (name, *(f"{name}{end}" for end in ("Options", "Mutation", "QueryKey", "InfiniteOptions")))
        if words.isdisjoint((*made, f"{name}InfiniteQueryKey")) and not url.startswith("/api/health"):
            what = f"no screen asks {verb.upper()} {url}"
            out.append(Left("look", what, f"`{name}`", "take it out, unless something outside the app calls it"))
    return out


def helpers(repo: Repo) -> list[Left]:
    return [_from(f, "look") for f in copies.copied(repo)]


def _from(f: Finding, kind: Kind) -> Left:
    return Left(kind, f.what, f.where, f.fix)


# --- packages ---------------------------------------------------------------------------------------------------------


def packages(repo: Repo) -> list[Left]:
    """Packages that no file names: not in an import, a setting, a command, a script or a page of the docs. Looked
    at first, always: a driver or a plugin works by being installed, and no check may notice that it is gone."""
    said = "\n".join(
        _read(repo, f)
        for f in [*_files(repo), *_tools(repo)]
        if TEXT.search(f) and f not in MANIFESTS and ".rekha/" not in f
    )
    out = []
    rekhas = set(repo.profile.get("versions", {}))  # the stack itself: the host runs some of it (gunicorn)
    # Only an installed package says that django-ninja is imported as `ninja`.
    installed = _installed(repo)
    for name, group in _python(repo):
        if (modules := installed.get(_plain(name))) is None:
            continue
        names = {name, name.replace("-", "_"), *modules}
        if name in rekhas or name.startswith(("pytest-", "types-")) or name.endswith("-stubs"):
            continue  # found by being installed
        if not any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", said, re.I) for n in names):
            what = f"nothing names the Python package {name}"
            out.append(Left("look", what, "pyproject.toml", _if_unused(f"uv remove {group}{name}")))
    try:
        listed = json.loads(_read(repo, "frontend/package.json") or "{}")
    except ValueError:
        return out
    if not isinstance(listed, dict):
        return out
    lists = ("dependencies", "devDependencies")
    said += json.dumps({k: v for k, v in listed.items() if k not in lists})
    for name in [n for part in lists for n in listed.get(part) or {}]:
        if name in rekhas or name.startswith("@types/") or re.search(rf"(?<![\w@/-]){re.escape(name)}(?![\w-])", said):
            continue
        what = f"nothing names the frontend's package {name}"
        out.append(Left("look", what, "frontend/package.json", _if_unused(f"pnpm --dir frontend remove {name}")))
    return out


def _if_unused(command: str) -> str:
    return f"see whether something needs it only to be installed (a driver, a plugin); if not, `{command}`"


def _tools(repo: Repo) -> list[str]:
    """Rekha's tools are out of git, and run some of the packages."""
    return [p.relative_to(repo.root).as_posix() for p in (repo.root / "tools").rglob("*") if p.is_file()]


def _python(repo: Repo) -> list[tuple[str, str]]:
    """Each package the project asks for, with what `uv remove` needs to find it."""
    try:
        data = tomllib.loads(_read(repo, "pyproject.toml"))
    except tomllib.TOMLDecodeError:
        return []
    groups = data.get("dependency-groups")
    asked = [("", data.get("project", {}).get("dependencies"))]
    asked += [(f"--group {name} ", group) for name, group in (groups if isinstance(groups, dict) else {}).items()]
    return [
        (m.group().lower(), group)
        for group, listed in asked
        for one in (listed if isinstance(listed, list) else [])
        if isinstance(one, str) and (m := re.match(r"[\w.-]+", one))
    ]


def _plain(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def _installed(repo: Repo) -> dict[str, set[str]]:
    """Each installed Python package, and what it is imported as."""
    found = {}
    for folder in (repo.root / ".venv").glob("lib/python*/site-packages/*.dist-info"):
        try:
            record = (folder / "RECORD").read_text(encoding="utf-8")
        except OSError:
            continue
        tops = {line.split(",")[0].split("/")[0] for line in record.splitlines()}
        names = {t.removesuffix(".py") for t in tops if re.fullmatch(r"[A-Za-z_]\w*(?:\.py)?", t)}
        found[_plain(folder.name.removesuffix(".dist-info").rsplit("-", 1)[0])] = names - {"__pycache__"}
    return found


# --- words, and what is outside the code ------------------------------------------------------------------------------


def todos(repo: Repo) -> list[Left]:
    out = []
    for rel in _files(repo):
        if rel.startswith("tools/") or not rel.endswith((".py", ".ts", ".tsx", ".css")):
            continue
        text = _read(repo, rel)
        for m in TODO.finditer(text):
            if m.group(1) < repo.today.isoformat() and not _in_a_string(rel, text, text.count("\n", 0, m.start()) + 1):
                what = f"a note to do “{m.group(2).strip(' .')[:120]}” was for {m.group(1)}"
                line = text.count("\n", 0, m.start()) + 1
                out.append(Left("look", what, f"{rel}:{line}", "do it, or take the note out"))
    return out


def _in_a_string(rel: str, text: str, line: int) -> bool:
    """Whether a Python note is only text in a string (a test's sample)."""
    if not rel.endswith(".py"):
        return False
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) and n.lineno <= line <= (n.end_lineno or n.lineno)
        for n in ast.walk(tree)
    )


def outside(repo: Repo) -> list[Left]:
    return [_from(f, "owner") for f in info.cleanup(repo)]


def branches(repo: Repo) -> list[Left]:
    """Branches on this computer whose work is on main, or whose branch on GitHub is gone."""
    main = next((m for m in ("origin/main", "main") if gitread.git(repo, "rev-parse", "-q", "--verify", m)), None)
    if main is None:
        return []
    shape = "%(refname:lstrip=2)%09%(worktreepath)%09%(upstream:track)%09%(upstream:remotename)"
    out = []
    for line in (gitread.git(repo, "for-each-ref", "refs/heads", f"--format={shape}") or "").splitlines():
        name, folder, track, remote = (line.split("\t") + [""] * 3)[:4]
        if folder or name in ("main", "master"):
            continue
        ahead = (gitread.git(repo, "rev-list", "--count", f"refs/heads/{name}", f"^{main}", "--") or "").strip()
        command = f"git branch -D {shlex.quote(name)}"
        if ahead == "0":
            what = f"the branch `{name}` is still on this computer, and its work is on main"
            out.append(Left("owner", what, "git", f"`{command}`"))
        elif "gone" in track and remote not in ("", "."):
            what = f"the branch `{name}` is still on this computer, and the one it was pushed to is gone"
            sure = f"{ahead or 'some'} of its commits are not on main as they are; once you know none is missed, "
            out.append(Left("owner", what, "git", f"{sure}`{command}`"))
    return out


def databases(repo: Repo) -> list[Left]:
    """Databases of working copies that are gone from this computer."""
    shape = '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.working_dir"}}'
    done = repo.run(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project", "--format", shape], 20)
    out = []
    for line in sorted(set(done.stdout.splitlines())) if done.returncode == 0 else ():
        project, _, folder = line.partition("\t")
        if re.fullmatch(r"app-[\w-]+-[0-9a-f]{6}", project) and folder and not Path(folder).exists():
            what = f"the local database `{project}` is still on this computer, and its folder {folder} is gone"
            out.append(Left("owner", what, "Docker", f"`docker compose -p {project} down --volumes`"))
    return out
