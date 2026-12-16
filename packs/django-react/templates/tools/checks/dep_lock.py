"""The dep-lock check (section 05, R-LOCK): installs are locked, and package build code runs only when
allowed.

Each [[instance]] in tools/checks/dep_lock.toml has:
    source_builds  whether uv may build a Python package from source (false at High: `no-build`)
    manifests      the projects' files, each of which must exist (pyproject.toml, pnpm-workspace.yaml)
    message        what was found; fix: what to do instead

Wherever they are in the repo:
- Each Python project (a pyproject.toml with [project]) has its uv.lock beside it, which git doesn't
  ignore, which is in step with it (`uv lock --check --offline`), and which gives a hash for every
  file it installs from a package index; with source_builds false, its uv settings say no-build.
- Each pnpm workspace (pnpm-workspace.yaml) has its pnpm-lock.yaml beside it, which git doesn't
  ignore, which is in step with its package.json files (`pnpm install --frozen-lockfile
  --lockfile-only --offline`), and which gives an integrity hash for every tarball. Install scripts
  run only for the packages its `allowBuilds` map names: no `dangerouslyAllowAllBuilds`, no
  `strictDepBuilds: false` (however the value is spelled: pnpm reads `on` and `"true"` as true), and
  none of the settings pnpm 12 no longer reads (`onlyBuiltDependencies` and the like), which would
  look like an allow list and not be one. Its settings are all in that file: no `include`, config
  packages or pnpmfile (.pnpmfile.cjs, whose hooks can set anything and choose what is installed).
- Every package.json belongs to a pnpm workspace, so nothing installs outside a lockfile.
- Every image a Compose file runs is pinned by its digest, `image: <name>:<tag>@sha256:<64 hex>` (R048),
  so a tag can't bring a different build. A Compose file is any file Renovate's docker-compose manager
  reads: `compose*.yml`, `docker-compose*.yaml` and the like, in any folder. A service that also has
  `build:` builds its image here, and its `image:` only names the result: it has no digest to pin.
Written by Rekha; standard library only, plus uv and pnpm.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import checklib
import deplib
from report import Violation

CAPABILITY = "dep-lock"
DEPENDENCY_FILES = (
    "pyproject.toml",
    "uv.toml",
    "uv.lock",
    "pnpm-workspace.yaml",
    "pnpm-lock.yaml",
    "package.json",
    *deplib.PNPMFILES,
    ".gitignore",  # it may start ignoring a lockfile
)
IGNORED_BY_PNPM_12 = ("onlyBuiltDependencies", "onlyBuiltDependenciesFile", "neverBuiltDependencies")
# The files Renovate's docker-compose manager reads, by name (its default managerFilePatterns).
COMPOSE_FILE = re.compile(r"(?:docker-)?compose[^/]*\.ya?ml")
# An `image:` key and its value, quoted or not, and a value pinned by digest.
IMAGE_LINE = re.compile(r"^[ \t]*(?:-[ \t]+)?image:[ \t]*(?P<value>[^#\r\n]*?)[ \t]*(?:#.*)?$", re.M)
PINNED = re.compile(r"[^\s@'\"]+@sha256:[0-9a-f]{64}")
TIMEOUT_S = 300


def validate(instance: dict[str, Any]) -> None:
    if not isinstance(instance.get("source_builds"), bool):
        raise checklib.DataError(
            f"{instance['rule']}: `source_builds` in {checklib.data_path(CAPABILITY)} must be true or false. "
            "Fix: set it to the level's value (false at High)."
        )
    if not checklib.strings(instance.get("manifests"), "manifests"):
        raise checklib.DataError(
            f"{instance['rule']}: no `manifests` in {checklib.data_path(CAPABILITY)}. "
            'Fix: add manifests = ["pyproject.toml", "pnpm-workspace.yaml"].'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return checklib.strings(instance["manifests"], "manifests")


def _tool(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise checklib.DataError(
            f"`{name}` isn't installed, so the lockfiles can't be compared with their projects. Fix: run `make setup` "
            f"({'https://docs.astral.sh/uv/' if name == 'uv' else 'https://pnpm.io/installation'})."
        )
    return found


def _first_error(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    lines = [line for line in lines if "native-tls" not in line and not line.startswith(("Using ", "Resolved "))]
    useful = [line for line in lines if re.search(r"error|cause|differ|changed|added|removed|ERR_", line, re.I)]
    return " ".join((useful or lines or ["no output"])[:3])[:400]


class _Found:
    def __init__(self, instance: dict[str, Any], root: Path, every: list[str]):
        self.instance = instance
        self.root = root
        self.rule = instance["rule"]
        self.every = every
        self.out: list[Violation] = []

    def add(self, path: str, line: int | None, what: str, fix: str) -> None:
        self.out.append(Violation(self.rule, path, line, f"{self.instance['message']}: {what}", fix))

    def lock_exists(self, manifest: str, lock: str, make: str) -> bool:
        if lock not in self.every:
            self.add(manifest, None, f"there is no {lock} beside it", f"run `{make}` and commit {lock}")
            return False
        if lock in deplib.ignored([lock], self.root):
            self.add(lock, None, "git ignores it, so it is never committed", f"stop ignoring {lock} in .gitignore")
        return True

    # --- uv ---------------------------------------------------------------------------------------------------

    def uv_project(self, rel: str) -> None:
        if not deplib.is_uv_project(rel, self.root):
            return
        text = (self.root / rel).read_text(encoding="utf-8")
        settings = deplib.uv_settings(rel, self.root) or {}
        uv_toml = deplib.sibling(rel, "uv.toml")
        if uv_toml in self.every:
            settings = deplib.uv_settings(uv_toml, self.root) or {}  # uv reads uv.toml instead of [tool.uv]
        if not self.instance["source_builds"] and settings.get("no-build") is not True:
            where = uv_toml if uv_toml in self.every else rel
            self.add(
                where,
                deplib.line_of(text, r"^\s*no-build\s*=") if where == rel else None,
                "uv may build packages from source (no-build isn't true)",
                "set no-build = true in [tool.uv]; a package with no wheel is an ask-first item",
            )
        lock = deplib.sibling(rel, "uv.lock")
        if not self.lock_exists(rel, lock, "uv lock"):
            return
        folder = self.root / deplib.folder(rel) if deplib.folder(rel) else self.root
        done = subprocess.run(
            [_tool("uv"), "lock", "--check", "--offline", "--project", str(folder)],
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
            timeout=TIMEOUT_S,
        )
        if done.returncode != 0:
            self.add(
                rel,
                deplib.line_of(text, r"^dependencies\s*="),
                f"{lock} isn't in step with it ({_first_error(done.stderr + done.stdout)})",
                "add packages with `make add-dep`, which locks them; to re-lock as it is, run `uv lock`",
            )
        self.uv_hashes(lock)

    def uv_hashes(self, lock: str) -> None:
        text = (self.root / lock).read_text(encoding="utf-8")
        data = deplib.read_toml(self.root / lock, lock)
        for package in data.get("package", []):
            if not isinstance(package, dict) or not isinstance(package.get("source"), dict):
                continue
            if not ({"registry", "url"} & set(package["source"])):
                continue  # the project itself, a folder or a git commit
            files = ([package["sdist"]] if isinstance(package.get("sdist"), dict) else []) + [
                w for w in package.get("wheels", []) if isinstance(w, dict)
            ]
            if "url" in package["source"] and not files:
                files = [package["source"]]
            for item in files:
                if not str(item.get("hash", "")).startswith("sha256:"):
                    where = str(item.get("url") or package.get("name"))
                    self.add(
                        lock,
                        deplib.line_of(text, re.escape(where)),
                        f"{package.get('name')} {package.get('version')} has a file with no hash",
                        "lock it again with `uv lock`, so every file is checked when it is installed",
                    )

    # --- pnpm -------------------------------------------------------------------------------------------------

    def pnpm_workspace(self, rel: str) -> None:
        settings, lines = deplib.pnpm_workspace(rel, self.root)
        allow = settings.get("allowBuilds")
        if not isinstance(allow, dict) or not all(isinstance(v, bool) for v in allow.values()):
            self.add(
                rel,
                lines.get("allowBuilds"),
                "pnpm has no allow list of packages whose install scripts may run (allowBuilds)",
                "set `allowBuilds: {}` (or `name: true` for each package an owner approved)",
            )
        if (
            "dangerouslyAllowAllBuilds" in settings
            and deplib.switch(settings["dangerouslyAllowAllBuilds"]) is not False
        ):
            self.add(
                rel,
                lines["dangerouslyAllowAllBuilds"],
                "dangerouslyAllowAllBuilds runs every package's install scripts",
                "remove it; name each package that needs its scripts in allowBuilds (an ask-first item)",
            )
        if "strictDepBuilds" in settings and deplib.switch(settings["strictDepBuilds"]) is not True:
            self.add(
                rel,
                lines["strictDepBuilds"],
                "strictDepBuilds: false installs packages whose scripts were refused",
                "remove `strictDepBuilds`",
            )
        for path, line, what, fix in deplib.pnpm_settings_elsewhere(rel, settings, lines, self.every, "the allow list"):
            self.add(path, line, what, fix)
        for key in IGNORED_BY_PNPM_12:
            if key in settings:
                self.add(
                    rel,
                    lines[key],
                    f"{key} looks like a build allow list, but pnpm 12 doesn't read it",
                    f"move its names to allowBuilds and remove {key}",
                )
        lock = deplib.sibling(rel, "pnpm-lock.yaml")
        if not self.lock_exists(rel, lock, "pnpm install --lockfile-only"):
            return
        if deplib.sibling(rel, "package.json") in self.every:
            folder = self.root / deplib.folder(rel) if deplib.folder(rel) else self.root
            argv = [_tool("pnpm"), "install", "--frozen-lockfile", "--lockfile-only", "--offline", "--ignore-scripts"]
            argv += ["--trust-lockfile", "--reporter", "silent"]  # in step only: pnpm's age check needs the network
            done = subprocess.run(argv, cwd=folder, text=True, capture_output=True, check=False, timeout=TIMEOUT_S)
            if done.returncode != 0:
                self.add(
                    lock,
                    None,
                    f"it isn't in step with the package.json files ({_first_error(done.stderr + done.stdout)})",
                    "add packages with `make add-dep`, which locks them; to re-lock as it is, run "
                    "`pnpm install --lockfile-only`",
                )
        self.pnpm_hashes(lock)

    def pnpm_hashes(self, lock: str) -> None:
        text = (self.root / lock).read_text(encoding="utf-8")
        for m in re.finditer(r"^\s+resolution: \{(.*)\}\s*$", text, re.M):
            fields = m.group(1)
            if "tarball:" in fields and "integrity:" not in fields:
                self.add(
                    lock,
                    text.count("\n", 0, m.start()) + 1,
                    "a package downloaded as a tarball has no integrity hash",
                    "depend on a registry release instead, or lock it again so pnpm records its integrity",
                )

    # --- Compose images (R048) --------------------------------------------------------------------------------

    def compose(self, rel: str) -> None:
        text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        for m in IMAGE_LINE.finditer(text):
            value = m["value"].strip().strip("'\"")
            if PINNED.fullmatch(value) or _built_here(lines, text.count("\n", 0, m.start())):
                continue
            self.add(
                rel,
                text.count("\n", 0, m.start()) + 1,
                f"the image has no digest (`{value or 'empty'}`), so the same tag can bring a different build",
                "pin it as `<name>:<tag>@sha256:<digest>` with the tag's multi-platform digest "
                "(`docker buildx imagetools inspect <name>:<tag>` prints it); Renovate keeps the digest current",
            )

    def package_json(self, rel: str, workspaces: dict[str, list[str]]) -> None:
        here = deplib.folder(rel)
        for top, members in workspaces.items():
            if here == top:
                return
            if top and not here.startswith(top + "/"):
                continue
            if checklib.matches(here[len(top) + 1 :] if top else here, members):
                return
        self.add(
            rel,
            None,
            "this package.json is in no pnpm workspace, so nothing locks its packages",
            "add its folder to `packages` in pnpm-workspace.yaml, or move its packages to frontend/package.json",
        )


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" -\t"))


def _built_here(lines: list[str], index: int) -> bool:
    """The `image:` on line `index` sits beside a `build:` key of the same service (the same indentation, with
    nothing less indented between them)."""
    depth = _indent(lines[index])
    for step in (-1, 1):
        i = index + step
        while 0 <= i < len(lines):
            line = lines[i]
            if line.strip() and not line.lstrip().startswith("#"):
                if _indent(line) < depth:
                    break
                if _indent(line) == depth and re.match(r"build[ \t]*:", line.lstrip(" -\t")):
                    return True
            i += step
    return False


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    every = checklib.all_files(root)
    # A changed dependency file is checked with every project: there are few, and a lockfile is
    # judged against the files beside it.
    if files is not None and not any(
        f.rsplit("/", 1)[-1] in DEPENDENCY_FILES or COMPOSE_FILE.fullmatch(f.rsplit("/", 1)[-1]) for f in files
    ):
        return []
    workspaces: dict[str, list[str]] = {}
    for rel in deplib.named("pnpm-workspace.yaml", every):
        settings, _ = deplib.pnpm_workspace(rel, root)
        members = settings.get("packages") or []
        workspaces[deplib.folder(rel)] = [str(m).rstrip("/") for m in members if isinstance(m, str)]
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        f = _Found(instance, root, every)
        for rel in every:
            name = rel.rsplit("/", 1)[-1]
            if name == "pyproject.toml":
                f.uv_project(rel)
            elif name == "pnpm-workspace.yaml":
                f.pnpm_workspace(rel)
            elif name == "package.json":
                f.package_json(rel, workspaces)
            elif COMPOSE_FILE.fullmatch(name):
                f.compose(rel)
        found += f.out
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """The repo's Python project with a locked package added to its dependencies but not locked
    again, its uv.lock with one hash taken out, a pnpm workspace that runs every install script, and a
    Compose file whose image has a tag and no digest."""
    validate(instance)
    base = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    project, lock = root / "pyproject.toml", root / "uv.lock"
    if not lock.is_file():
        raise checklib.DataError(
            "R-LOCK's planted example copies uv.lock, which isn't there yet. Fix: run `make setup` (it locks once)."
        )
    text, locked = project.read_text(encoding="utf-8"), lock.read_text(encoding="utf-8")
    data = deplib.read_toml(lock, "uv.lock")
    direct = {
        re.split(r"[\[=<>!~ ;]", d, maxsplit=1)[0].lower()
        for d in deplib.read_toml(project, "pyproject.toml").get("project", {}).get("dependencies", [])
    }
    extra = next(
        (p for p in data.get("package", []) if "registry" in p.get("source", {}) and p["name"] not in direct), None
    )
    if extra is None or "dependencies = [\n" not in text:
        raise checklib.DataError("R-LOCK's planted example needs a locked package to add. Fix: run `make setup`.")
    text = text.replace("dependencies = [\n", f'dependencies = [\n    "{extra["name"]}=={extra["version"]}",\n', 1)
    locked = re.sub(r', hash = "sha256:[0-9a-f]+"', "", locked, count=1)
    return {
        f"{base}/pyproject.toml": text,
        f"{base}/uv.lock": locked,
        f"{base}/pnpm-workspace.yaml": "packages: []\nallowBuilds: {}\ndangerouslyAllowAllBuilds: true\n",
        f"{base}/docker-compose.yml": "services:\n  db:\n    image: postgres:17\n",
    }
