"""The boundary check: modules import only lower modules, through their api.py; the frontend keeps
shared -> features -> app; only the AI module imports an AI provider; and the owner's "never import
across a line" rules (section 05: R-LAYERS, R-AI, nevers).

Each [[instance]] in tools/checks/boundary.toml has a `kind`:
    layers      a module imports only modules in lower layers of architecture/layers.toml (siblings
                in one layer are independent), and every module folder is in the layer map
    public-api  another module is imported only through its api.py (config may also name a
                feature's endpoint; migrations are left alone)
    frontend    the frontend's import rules in frontend/eslint.config.js (eslint-plugin-boundaries)
    barrel      no barrel files (index.ts) in frontend/src; the generated API client is exempt
    providers   no module but `ai` (and not config) imports a package in `packages`
    never       the module `from` never imports the module `to`, api.py included
and its `message` and `fix`.

The backend contracts are built at each run from architecture/layers.toml (never from the
profile, which goes stale once `make new-module` runs) and checked by import-linter; the frontend
rules by the repo's own ESLint config, through tools/checks/eslint_boundaries.mjs. Written by Rekha;
standard library only, plus the tools it runs.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "boundary"
LAYERS = "architecture/layers.toml"
MODULES = "backend/modules"
KINDS = ("layers", "public-api", "frontend", "barrel", "providers", "never")
BACKEND_KINDS = ("layers", "public-api", "providers", "never")
FRONTEND_CODE = ("frontend/src/**/*.ts", "frontend/src/**/*.tsx")
BARRELS = tuple(f"frontend/src/**/index.{ext}" for ext in ("ts", "js", "mts", "mjs", "cts", "cjs"))
CHAIN = re.compile(r"^-\s+(\S+) -> (\S+) \(l\.([^)]*)\)")
LINK = re.compile(r"^\s+(\S+) -> (\S+) \(l\.([^)]*)\)")


def where(instance: dict[str, Any]) -> str:
    return f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"


def validate(instance: dict[str, Any]) -> None:
    kind = instance.get("kind")
    if kind not in KINDS:
        raise checklib.DataError(f"{where(instance)}: kind must be one of {', '.join(KINDS)}, not {kind!r}.")
    if kind == "providers" and not checklib.strings(instance.get("packages"), f"{where(instance)}: packages"):
        raise checklib.DataError(f"{where(instance)}: a providers instance lists its `packages`. Fix: add them.")
    if kind == "never":
        for key in ("from", "to"):
            if not isinstance(instance.get(key), str) or not re.fullmatch(r"[a-z][a-z0-9_]*", instance[key]):
                raise checklib.DataError(
                    f'{where(instance)}: a never instance names `{key}`, a module. Fix: {key} = "…".'
                )


# --- the layer map -------------------------------------------------------------------------------------------


def layer_map(root: Path) -> list[list[str]]:
    path = root / LAYERS
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise checklib.DataError(f"{LAYERS} is missing. Fix: restore it from git.") from None
    except tomllib.TOMLDecodeError as e:
        raise checklib.DataError(f"{LAYERS} isn't valid TOML ({e}). Fix: correct it.") from None
    layers = data.get("layers")
    ok = isinstance(layers, list) and all(
        isinstance(layer, list) and layer and all(isinstance(m, str) and m for m in layer) for layer in layers
    )
    if not ok or not layers:
        raise checklib.DataError(f"{LAYERS}: `layers` must be a list of lists of module names. Fix: correct it.")
    return layers


def module_folders(root: Path) -> list[str]:
    """The backend's modules: each package folder in backend/modules."""
    folder = root / MODULES
    return sorted(p.name for p in folder.iterdir() if p.is_dir() and (p / "__init__.py").is_file())


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    kind = instance["kind"]
    if kind in ("layers", "public-api"):
        return [LAYERS, f"{MODULES}/**"]
    if kind in ("frontend", "barrel"):
        return ["frontend/eslint.config.js", "frontend/src/**"] if kind == "frontend" else ["frontend/src/**"]
    if kind == "providers":
        return [f"{MODULES}/ai/**"]
    return [f"{MODULES}/{instance['from']}/**", f"{MODULES}/{instance['to']}/**"]


# --- the contracts -----------------------------------------------------------------------------------------------


def contracts(instances: list[dict[str, Any]], root: Path) -> str:
    """import-linter's configuration for the backend instances: one contract each, named c<n>."""
    layers = layer_map(root)
    folders = module_folders(root)
    out = [
        "[importlinter]",
        "root_packages =\n    modules\n    config",
        "include_external_packages = True",
    ]
    migrations = "    modules.*.migrations.** -> modules.**"
    for n, instance in enumerate(instances):
        kind = instance["kind"]
        out.append(f"\n[importlinter:contract:c{n}]\nname = c{n}")
        if kind == "layers":
            lines = [" | ".join(m for m in layer if m in folders) for layer in layers]
            out.append("type = layers\ncontainers = modules")
            out.append("layers =\n" + "\n".join(f"    {line}" for line in lines if line))
            out.append(f"ignore_imports =\n{migrations}\nunmatched_ignore_imports_alerting = none")
        elif kind == "public-api":
            out.append("type = protected\nprotected_modules = modules.*\nallowed_importers =")
            ignores = [
                "    modules.** -> modules.*.api",
                "    config.** -> modules.*.api",
                "    config.** -> modules.**.endpoint",
                migrations,
            ]
            out.append("ignore_imports =\n" + "\n".join(ignores) + "\nunmatched_ignore_imports_alerting = none")
        elif kind == "providers":
            sources = [f"modules.{m}" for m in folders if m != "ai"] + ["config"]
            packages = checklib.strings(instance["packages"], "packages")
            out.append("type = forbidden")
            out.append("source_modules =\n" + "\n".join(f"    {s}" for s in sources))
            out.append("forbidden_modules =\n" + "\n".join(f"    {p}" for p in packages))
            out.append("allow_indirect_imports = True")
        else:  # never
            out.append(f"type = forbidden\nsource_modules =\n    modules.{instance['from']}")
            out.append(f"forbidden_modules =\n    modules.{instance['to']}\nallow_indirect_imports = True")
    return "\n".join(out) + "\n"


def module_file(module: str, root: Path) -> str | None:
    """`modules.orders.api` -> backend/modules/orders/api.py (or the package's __init__.py)."""
    base = root / "backend" / Path(*module.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path.relative_to(root).as_posix()
    return None


def _lint_imports(instances: list[dict[str, Any]], root: Path) -> dict[int, list[list[tuple[str, str, int]]]]:
    """Run import-linter; for each broken contract, its illegal import chains as (importer, imported,
    line) links, the first link first."""
    tool = Path(sys.executable).parent / "lint-imports"
    if not tool.is_file():
        found = shutil.which("lint-imports")
        if found is None:
            raise checklib.DataError("import-linter isn't installed here. Fix: run `make setup`.")
        tool = Path(found)
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "importlinter.ini"
        config.write_text(contracts(instances, root), encoding="utf-8")
        done = subprocess.run(
            [str(tool), str(config), "--no-cache"],
            cwd=root / "backend",
            text=True,
            capture_output=True,
            check=False,
        )
    text = done.stdout
    if done.returncode == 0:
        return {}
    if "Broken contracts" not in text:
        detail = (done.stderr.strip() or text.strip())[-800:]
        raise checklib.DataError(f"import-linter couldn't check the backend: {detail}")
    names = {f"c{n}" for n in range(len(instances))}
    broken: dict[int, list[list[tuple[str, str, int]]]] = {}
    current: int | None = None
    lines = text.split("Broken contracts", 1)[1].splitlines()
    for i, line in enumerate(lines):
        if line.strip() in names and i + 1 < len(lines) and set(lines[i + 1].strip()) == {"-"}:
            current = int(line.strip()[1:])
            continue
        if current is None:
            continue
        first, more = CHAIN.match(line), LINK.match(line)
        if first:
            broken.setdefault(current, []).append([_link(first)])
        elif more and broken.get(current):
            broken[current][-1].append(_link(more))
    return broken


def _link(m: re.Match[str]) -> tuple[str, str, int]:
    numbers = re.findall(r"\d+", m.group(3))
    return (m.group(1), m.group(2), int(numbers[0]) if numbers else 0)


def _backend(instances: list[dict[str, Any]], files: list[str] | None, root: Path) -> list[Violation]:
    found: list[Violation] = []
    if any(i["kind"] == "layers" for i in instances):
        found += _layer_map_problems([i for i in instances if i["kind"] == "layers"][0], root)
    for n, chains in sorted(_lint_imports(instances, root).items()):
        instance = instances[n]
        for chain in chains:
            importer, _, line = chain[0]
            path = module_file(importer, root)
            if path is None or (files is not None and path not in files):
                continue
            route = " -> ".join([chain[0][0], *(link[1] for link in chain)])
            found.append(
                Violation(instance["rule"], path, line or None, f"{instance['message']} ({route})", instance["fix"])
            )
    return found


def _layer_map_problems(instance: dict[str, Any], root: Path) -> list[Violation]:
    """Every module folder is in the layer map, and every module there has a folder."""
    named = [m for layer in layer_map(root) for m in layer]
    folders = module_folders(root)
    out = []
    for name in folders:
        if name not in named:
            out.append(
                Violation(
                    instance["rule"],
                    LAYERS,
                    None,
                    f"the module `{name}` ({MODULES}/{name}) isn't in the layer map",
                    "make modules with `make new-module`, which adds them here; or add it to the layer it belongs in",
                )
            )
    for name in named:
        if name not in folders:
            out.append(
                Violation(
                    instance["rule"],
                    LAYERS,
                    None,
                    f"the layer map names `{name}`, but {MODULES}/{name} isn't a module folder",
                    "take it out of the layer map, or put the module's folder back",
                )
            )
    return out


# --- the frontend -------------------------------------------------------------------------------------------------


def _barrels(instance: dict[str, Any], universe: list[str]) -> list[Violation]:
    return [
        Violation(instance["rule"], f, None, instance["message"], instance["fix"])
        for f in universe
        if checklib.matches(f, BARRELS)
    ]


def _eslint(instance: dict[str, Any], files: list[str], root: Path) -> list[Violation]:
    if not files:
        return []
    node = shutil.which("node")
    if node is None:
        raise checklib.DataError("Node isn't installed, so the frontend rules can't be checked. Fix: run `make setup`.")
    frontend = root / "frontend"
    helper = Path(__file__).resolve().parent / "eslint_boundaries.mjs"
    request = {"frontend": str(frontend), "files": [f.removeprefix("frontend/") for f in files]}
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
        raise checklib.DataError(f"ESLint couldn't check the frontend: {done.stderr.strip()[-800:]}")
    found = []
    for item in json.loads(done.stdout):
        if "error" in item:
            raise checklib.DataError(
                f"frontend/{item['file']} can't be read ({item['error']}). Fix: correct it; `make lint` shows where."
            )
        detail = " ".join(item["message"].split())
        found.append(
            Violation(
                instance["rule"],
                f"frontend/{item['file']}",
                item["line"],
                f"{instance['message']} ({detail})",
                instance["fix"],
            )
        )
    return found


# --- checking -----------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    backend = [i for i in instances if i["kind"] in BACKEND_KINDS]
    found: list[Violation] = []
    if backend and (files is None or any(f.startswith("backend/") for f in universe)):
        found += _backend(backend, None if files is None else universe, root)
    if files is not None and "frontend/eslint.config.js" in files:  # the rules changed: every file again
        universe = checklib.checked(checklib.all_files(root))
    code = [f for f in universe if checklib.matches(f, FRONTEND_CODE)]
    for instance in instances:
        if instance["kind"] == "barrel":
            found += _barrels(instance, universe)
        elif instance["kind"] == "frontend":
            found += _eslint(instance, code, root)
    return found


# --- the planted examples -----------------------------------------------------------------------------------------


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A file that breaks the instance, inside the modules or features it names."""
    validate(instance)
    kind = instance["kind"]
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    layers = layer_map(root)
    top, bottom = layers[0][0], layers[-1][0]
    if kind == "layers":  # the lowest module imports the highest one
        return {f"{MODULES}/{bottom}/{tag}.py": f"from modules.{top} import api\n"}
    if kind == "public-api":  # a higher module imports a lower one's internals
        inside = sorted(
            p.stem
            for p in (root / MODULES / bottom).glob("*.py")
            if p.name not in ("__init__.py", "api.py") and not p.name.startswith("_planted")
        )
        if not inside:
            raise checklib.DataError(f"{where(instance)}: {MODULES}/{bottom} has no file but api.py to import.")
        return {f"{MODULES}/{top}/{tag}.py": f"from modules.{bottom} import {inside[0]}\n"}
    if kind == "providers":
        package = checklib.strings(instance["packages"], "packages")[0]
        return {f"{MODULES}/{top}/{tag}.py": f"import {package}\n"}
    if kind == "never":
        return {f"{MODULES}/{instance['from']}/{tag}.py": f"from modules.{instance['to']} import api\n"}
    features = root / "frontend/src/features"
    if kind == "barrel":
        return {f"frontend/src/features/{tag}/index.ts": "export {};\n"}
    others = sorted(
        (p.stem != "logic", p.parent.name, p.stem)  # another feature's logic.ts first
        for p in features.glob("*/*.ts")
        if not p.parent.name.startswith("_planted") and ".test" not in p.name
    )
    target = f"../{others[0][1]}/{others[0][2]}" if others else "../../app/nav"
    return {f"frontend/src/features/{tag}/planted.ts": f'import "{target}";\n'}
