"""What an app that already exists says about itself: the first step of `/rekha:adopt` (section 02).

    look(root) -> Found    its name, main branch, commands, migrations, hooks, agent pages and what stands in the way

Facts are found here and only decisions are asked. It reads the files git holds, as the readiness score does, and
writes and runs nothing. A command is where the repo says it is (a script, a target, a tool's settings): whether it
works, the one who sets the repo up tries before it is written down.
"""

from __future__ import annotations

import dataclasses
import json
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from rekha.readiness.checks import NOT_A_PROJECT, environment_file, json_of, manifests
from rekha.readiness.files import Folder

# Folders whose files are made, installed, or only play a part in tests: nothing of the app's own is looked for there.
ASIDE = NOT_A_PROJECT | {"test", "tests", "__tests__", "mocks", "__mocks__", "docs", "doc", "dist", "build", "e2e"}
MIGRATION_FOLDERS = {"migrations", "migration", "migrate", "drizzle", "versions"}
MIGRATION_FILES = (
    ".sql",
    ".py",
    ".js",
    ".ts",
    ".mjs",
    ".cjs",
    ".rb",
    ".go",
    ".php",
    ".cs",
    ".java",
    ".kt",
    ".ex",
    ".exs",
)
# A migration's file name carries its place in the order, in front or (Alembic) anywhere.
ORDERED = re.compile(r"^(?:V?\d{3,}|V\d[\d._]*__|[0-9a-f]{12}_|Migration\d{6,})", re.I)
# The scripts of a package.json that check something, by the group each belongs to; the first name found counts.
SCRIPTS = {
    "format": ("format:check", "check:format", "fmt:check", "prettier:check", "check-format"),
    "lint": ("lint", "check:lint", "lint:check", "eslint"),
    "types": ("typecheck", "type-check", "check:types", "check-types", "types:check", "tsc", "types"),
    "unit": ("test", "test:unit", "unit", "test:ci"),
    "e2e": ("test:e2e", "e2e", "playwright", "cypress"),
}
WHOLE = ("check", "verify", "validate", "ci")  # one script for several of them: used where a group has none
TARGETS = {
    "format": ("format-check", "check-format", "fmt-check"),
    "lint": ("lint",),
    "types": ("typecheck", "types", "mypy", "pyright"),
    "unit": ("test", "tests", "unit"),
    "e2e": ("e2e", "test-e2e"),
}
WRITES = re.compile(r"--fix\b|--write\b|(?<!\S)-w\b")  # it changes files, so it is no check
TESTS = {
    "**/*.test.*": r"\.test\.[cm]?[jt]sx?$",
    "**/*.spec.*": r"\.spec\.[cm]?[jt]sx?$",
    "**/__tests__/**": r"(?:^|/)__tests__/.*\.[cm]?[jt]sx?$",
    "**/test_*.py": r"(?:^|/)test_[^/]*\.py$",
    "**/*_test.py": r"_test\.py$",
    "**/tests.py": r"(?:^|/)tests\.py$",
    "**/*_test.go": r"_test\.go$",
    "**/*_spec.rb": r"_spec\.rb$",
    "**/*_test.rb": r"_test\.rb$",
    "**/src/test/**": r"(?:^|/)src/test/.*\.(?:java|kt|groovy|scala)$",
    "**/*Test.php": r"Test\.php$",
    "**/*Test.cs": r"Test\.cs$",
    "**/*Tests.cs": r"Tests\.cs$",
    "**/*Tests.swift": r"Tests\.swift$",
    "**/tests/**/*.rs": r"(?:^|/)tests/.*\.rs$",
    "**/*_test.exs": r"_test\.exs$",
    "**/*_test.dart": r"_test\.dart$",
}
PLACEHOLDER = "no test specified"
GROUPS = ("format", "lint", "types", "unit", "e2e")


@dataclass(frozen=True)
class Command:
    """One check the app already has: `run` in the folder `cwd`, said by `where`."""

    group: str
    run: list[str]
    cwd: str
    where: str


@dataclass
class Found:
    name: str
    about: str | None  # its own words, from a manifest or the README
    main: str
    stacks: dict[str, list[str]]
    install: list[Command]
    commands: list[Command]
    migrations: list[str]  # globs
    tests: list[str]  # globs, each naming some file
    unread_migrations: list[str]  # those whose language no reader knows: still never edited once on main
    pages: dict[str, int]  # agent instructions -> lines
    agent_settings: bool
    agents: list[str]  # the programs besides Claude Code that have files here
    hooks: str | None  # husky, pre-commit, lefthook, simple-git-hooks or .githooks
    makefile: str | None
    targets: list[str]
    workflows: bool
    decisions: str | None
    env_files: list[str]
    in_the_way: list[str] = field(default_factory=list)

    def as_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), indent=2, ensure_ascii=False)


def _toml(folder: Folder, rel: str) -> dict[str, Any]:
    try:
        return tomllib.loads(folder.text(rel) or "")
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}


def _ours(rel: str) -> bool:
    return not ASIDE & set(rel.split("/")[:-1])


# --- the main branch --------------------------------------------------------------------------------------------------


def main_branch(root: Path) -> str:
    """GitHub's default branch as the clone recorded it, else `main` or `master`, else the one checked out."""
    git = root / ".git"
    if git.is_file():  # a worktree: its main folder has the remote's branches
        m = re.match(r"gitdir: (.+?)/worktrees/", git.read_text(encoding="utf-8", errors="replace"))
        git = Path(m.group(1)) if m else git
    if m := re.match(r"ref: refs/remotes/origin/(\S+)", _read(git / "refs/remotes/origin/HEAD")):
        return m.group(1)
    packed = _read(git / "packed-refs")
    for name in ("main", "master"):
        for ref in (f"refs/heads/{name}", f"refs/remotes/origin/{name}"):
            if (git / ref).is_file() or re.search(rf"(?m) {ref}$", packed):
                return name
    m = re.match(r"ref: refs/heads/(\S+)", _read(git / "HEAD"))
    return m.group(1) if m else "main"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# --- its commands -----------------------------------------------------------------------------------------------------


def _node_runner(folder: Folder) -> tuple[list[str], list[str]]:
    """(how a script is run, how packages are installed) by the lockfile, or what package.json asks for."""
    package = json_of(folder, "package.json")
    asked = str(package.get("packageManager", "")) if isinstance(package, dict) else ""
    if folder.has("pnpm-lock.yaml") or asked.startswith("pnpm"):
        return ["pnpm", "run"], ["pnpm", "install", "--frozen-lockfile"]
    if folder.has("yarn.lock") or asked.startswith("yarn"):
        berry = folder.has(".yarnrc.yml") or re.match(r"yarn@[2-9]", asked)
        return ["yarn", "run"], ["yarn", "install", "--immutable" if berry else "--frozen-lockfile"]
    if folder.has("bun.lock") or folder.has("bun.lockb") or asked.startswith("bun"):
        return ["bun", "run"], ["bun", "install", "--frozen-lockfile"]
    return ["npm", "run"], ["npm", "ci" if folder.has("package-lock.json") else "install"]


def _scripts(folder: Folder, rel: str) -> dict[str, str]:
    package = json_of(folder, rel)
    scripts = package.get("scripts") if isinstance(package, dict) else None
    return {k: v for k, v in scripts.items() if isinstance(v, str)} if isinstance(scripts, dict) else {}


def _from_package(folder: Folder, rel: str, runner: list[str]) -> list[Command]:
    scripts, cwd, out = _scripts(folder, rel), _cwd(rel), []
    for group, names in SCRIPTS.items():
        for name in names:
            said = scripts.get(name, "")
            if said.strip() and PLACEHOLDER not in said and not (group in ("format", "lint") and WRITES.search(said)):
                out.append(Command(group, [*runner, name], cwd, f"{rel} › scripts.{name}"))
                break
    if not any(c.group in ("lint", "types") for c in out):
        for name in WHOLE:
            if scripts.get(name, "").strip():
                out.append(Command("lint", [*runner, name], cwd, f"{rel} › scripts.{name}"))
                break
    return out


def _everywhere(folder: Folder, run: list[str], found: list[Command], workspace: bool) -> list[Command]:
    """One command that runs a script in every package of a workspace that has it, else each package's own."""
    names = {c.run[-1] for c in found}
    if len(found) < 2 or len(names) > 1 or not workspace:
        return found
    name = names.pop()
    every = {
        "pnpm": ["pnpm", "-r", "run", name],
        "yarn": ["yarn", "workspaces", "foreach", "-A", "run", name] if folder.has(".yarnrc.yml") else None,
        "npm": ["npm", "run", name, "--workspaces", "--if-present"],
        "bun": ["bun", "run", "--filter", "*", name],
    }[run[0]]
    where = f"{found[0].where} and {len(found) - 1} more"
    return [Command(found[0].group, every, ".", where)] if every else found


def _cwd(rel: str) -> str:
    parent = str(PurePosixPath(rel).parent)
    return "." if parent == "." else parent


def _python_runner(folder: Folder, cwd: str) -> tuple[list[str], list[str] | None]:
    def beside(name: str) -> bool:
        return folder.has(name if cwd == "." else f"{cwd}/{name}")

    if beside("uv.lock"):
        return ["uv", "run"], ["uv", "sync", "--locked"]
    if beside("poetry.lock"):
        return ["poetry", "run"], ["poetry", "install"]
    if beside("Pipfile.lock"):
        return ["pipenv", "run"], ["pipenv", "sync", "--dev"]
    if beside("pdm.lock"):
        return ["pdm", "run"], ["pdm", "sync"]
    for name in ("requirements-dev.txt", "requirements.txt"):
        if beside(name):
            return ["python3", "-m"], ["python3", "-m", "pip", "install", "-r", name]
    return ["python3", "-m"], None


def _from_python(folder: Folder, cwd: str) -> tuple[list[Command], list[Command]]:
    def at(name: str) -> str:
        return name if cwd == "." else f"{cwd}/{name}"

    runner, install = _python_runner(folder, cwd)
    project = _toml(folder, at("pyproject.toml")) if folder.has(at("pyproject.toml")) else {}
    tool = project.get("tool", {}) if isinstance(project.get("tool"), dict) else {}
    setup = folder.text(at("setup.cfg")) or "" if folder.has(at("setup.cfg")) else ""
    out = []

    def add(group: str, run: list[str], *signs: tuple[bool, str]) -> None:
        for there, where in signs:
            if there:
                out.append(Command(group, [*runner, *run], cwd, where))
                return

    def file(name: str) -> tuple[bool, str]:
        return folder.has(at(name)), at(name)

    def table(name: str) -> tuple[bool, str]:
        return name in tool, f"{at('pyproject.toml')} › tool.{name}"

    add("lint", ["ruff", "check", "."], file("ruff.toml"), file(".ruff.toml"), table("ruff"))
    add("lint", ["flake8"], file(".flake8"), ("[flake8]" in setup, at("setup.cfg")))
    add(
        "types", ["mypy", "."], file("mypy.ini"), file(".mypy.ini"), table("mypy"), ("[mypy]" in setup, at("setup.cfg"))
    )
    add("types", ["pyright"], file("pyrightconfig.json"), table("pyright"))
    tests = next((p for p in folder.starting("" if cwd == "." else f"{cwd}/") if _py_test(p)), None)
    add(
        "unit",
        ["pytest"],
        file("pytest.ini"),
        table("pytest"),
        ("[tool:pytest]" in setup, at("setup.cfg")),
        (bool(tests) and not folder.has(at("manage.py")), str(tests)),
    )
    if folder.has(at("manage.py")) and not any(c.group == "unit" for c in out) and tests:
        python = ["python", "manage.py", "test"] if runner[-1] == "run" else ["python3", "manage.py", "test"]
        run = [*runner, *python] if runner[-1] == "run" else python
        out.append(Command("unit", run, cwd, at("manage.py")))
    return out, [Command("install", install, cwd, at("pyproject.toml"))] if install else []


def _py_test(rel: str) -> bool:
    return bool(re.search(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$", rel))


def targets_of(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"(?m)^([A-Za-z][\w.-]*)\s*:(?![=:])", text)))


def _commands(folder: Folder, found: list[tuple[str, str]], targets: list[str]) -> tuple[list[Command], list[Command]]:
    install: list[Command] = []
    out: list[Command] = []
    for group, names in TARGETS.items():
        if name := next((n for n in names if n in targets), None):
            out.append(Command(group, ["make", name], ".", f"Makefile › {name}"))
    packages = [rel for stack, rel in found if stack == "JavaScript"]
    if packages:
        run, add = _node_runner(folder)
        first = "package.json" if "package.json" in packages else packages[0]
        install.append(Command("install", add, _cwd(first), first))
        here = _from_package(folder, "package.json", run) if "package.json" in packages else []
        out += [c for c in here if c.group not in {o.group for o in out}]  # a Makefile's target goes first
        # A workspace's own scripts count only for what the root has no script for: the root's run them all.
        apart: dict[str, list[Command]] = {}
        for rel in packages:
            if rel != "package.json":
                for c in _from_package(folder, rel, run):
                    apart.setdefault(c.group, []).append(c)
        for group in [g for g in apart if g not in {c.group for c in here}]:
            out += _everywhere(folder, run, apart[group], "package.json" in packages)
    for cwd in dict.fromkeys(_cwd(rel) for stack, rel in found if stack == "Python"):
        more, also = _from_python(folder, cwd)
        out += more
        install += also
    for stack, rel in found:
        if stack == "Go":
            out += [
                Command("lint", ["go", "vet", "./..."], _cwd(rel), rel),
                Command("unit", ["go", "test", "./..."], _cwd(rel), rel),
            ]
        if stack == "Rust" and (rel == "Cargo.toml" or not folder.has("Cargo.toml")):
            out.append(Command("unit", ["cargo", "test"], _cwd(rel), rel))
    return install, sorted(out, key=lambda c: GROUPS.index(c.group))


# --- its migrations ---------------------------------------------------------------------------------------------------


def _migrations(folder: Folder) -> tuple[list[str], list[str]]:
    """Globs for the migrations of each folder that holds some, and those no reader knows."""
    groups: Counter[tuple[str, str]] = Counter()
    for rel in folder.paths:
        path = PurePosixPath(rel)
        if path.suffix not in MIGRATION_FILES or path.name.endswith(".d.ts") or not _ours(rel):
            continue
        parts = path.parts[:-1]
        home = next((i for i in range(len(parts) - 1, -1, -1) if parts[i].lower() in MIGRATION_FOLDERS), None)
        if home is None or len(parts) - home > 2:
            continue
        # Prisma keeps each migration in a folder of its own: migrations/<when>_<name>/migration.sql
        if len(parts) - home == 2:
            if ORDERED.match(parts[-1]) and path.suffix == ".sql":
                groups["/".join((*parts[: home + 1], "*")), path.suffix] += 1
        elif ORDERED.match(path.name):
            groups["/".join(parts), path.suffix] += 1
    known, unread = [], []
    for (where, suffix), _ in sorted(groups.items()):
        # A Django app's other Python files aren't migrations. An app made later has such a folder of its own.
        django = suffix == ".py" and parts_named(where, "migrations")
        glob = f"**/migrations/[0-9]*{suffix}" if django else f"{where}/*{suffix}"
        (known if _readable(folder, where, suffix) else unread).append(glob)
    known, unread = list(dict.fromkeys(known)), list(dict.fromkeys(unread))
    unread = [glob for glob in unread if glob not in known]
    return known, unread


def parts_named(where: str, name: str) -> bool:
    return where.rsplit("/", 1)[-1] == name


def _readable(folder: Folder, where: str, suffix: str) -> bool:
    if suffix in (".sql", ".js", ".ts", ".mjs", ".cjs"):
        return True
    if suffix != ".py":
        return False
    first = next((p for p in folder.starting(where + "/") if ORDERED.match(p.rsplit("/", 1)[-1])), None)
    return bool(first) and bool(re.search(r"class Migration\(|(?m:^def upgrade\()", folder.text(str(first)) or ""))


# --- what is there for agents, and in the way ------------------------------------------------------------------------

PAGES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", ".cursorrules", ".github/copilot-instructions.md", "GEMINI.md")
# What Rekha writes as its own in an app that exists: a file of the app's at one of these stops the setup.
OWN = (
    "docs/facts.md", ".claude/guard", ".github/workflows/rekha.yml", ".rekha",
)  # fmt: skip


PROGRAMS = {
    "codex": (".codex", ".agents"),
    "cursor": (".cursor", ".cursorrules"),
    "gemini": (".gemini", "GEMINI.md"),
}


def _hooks(folder: Folder) -> str | None:
    package = json_of(folder, "package.json")
    keys = package if isinstance(package, dict) else {}
    for name, there in (
        ("husky", folder.has_folder(".husky") or "husky" in keys),
        ("pre-commit", folder.has(".pre-commit-config.yaml") or folder.has(".pre-commit-config.yml")),
        ("lefthook", any(folder.has(n) for n in ("lefthook.yml", "lefthook.yaml", ".lefthook.yml", "lefthook.toml"))),
        ("simple-git-hooks", "simple-git-hooks" in keys),
        (".githooks", folder.has_folder(".githooks")),
    ):
        if there:
            return name
    return None


def _about(folder: Folder) -> tuple[str | None, str | None]:
    """The app's name and its own description, from a manifest at the root, else the README's heading."""
    package = json_of(folder, "package.json")
    project = _toml(folder, "pyproject.toml").get("project", {}) if folder.has("pyproject.toml") else {}
    told = [package if isinstance(package, dict) else {}, project if isinstance(project, dict) else {}]
    name = next((str(t["name"]) for t in told if t.get("name")), None)
    about = next((str(t["description"]) for t in told if t.get("description")), None)
    readme = next((folder.text(n) for n in ("README.md", "readme.md", "Readme.md") if folder.has(n)), None) or ""
    if not name and (heading := re.search(r"(?m)^#\s+(.+?)\s*#*$", readme)):
        plain = re.sub(r"<[^>]+>|!?\[([^\]]*)\]\([^)]*\)", r"\1", heading.group(1)).strip()
        name = plain if plain and len(plain) <= 40 else name
    return name, about


def look(root: Path) -> Found:
    folder = Folder(root)
    found = [(kind.name, rel) for kind, rel in manifests(folder)[0]]
    stacks: dict[str, list[str]] = {}
    for stack, rel in found:
        stacks.setdefault(stack, []).append(rel)
    makefile = next((n for n in ("GNUmakefile", "makefile", "Makefile") if folder.has(n)), None)
    targets = targets_of(folder.text(makefile) or "") if makefile else []
    install, commands = _commands(folder, found, targets)
    known, unread = _migrations(folder)
    name, about = _about(folder)
    decisions = Counter(
        m.group(1)
        for p in folder.paths
        if (m := re.match(r"(.*?(?:decisions|adrs?|decision-records))/[^/]+\.md$", p, re.I))
    )
    return Found(
        name=name or root.resolve().name,
        about=about,
        main=main_branch(root),
        stacks=stacks,
        install=install,
        commands=commands,
        migrations=known,
        tests=[glob for glob, named in TESTS.items() if any(map(re.compile(named).search, folder.paths))],
        unread_migrations=unread,
        pages={p: len((folder.text(p) or "").splitlines()) for p in PAGES if folder.has(p)},
        agent_settings=folder.has(".claude/settings.json"),
        agents=[n for n, at in PROGRAMS.items() if any(folder.has(p) or folder.has_folder(p) for p in at)],
        hooks=_hooks(folder),
        makefile=makefile,
        targets=targets,
        workflows=folder.has_folder(".github/workflows"),
        decisions=decisions.most_common(1)[0][0] if decisions else None,
        env_files=[p for p in folder.paths if environment_file(p)],
        in_the_way=[p for p in OWN if folder.has(p) or folder.has_folder(p)],
    )
