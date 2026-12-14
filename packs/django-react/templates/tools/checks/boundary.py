"""The boundary check: modules import only lower modules, through their api.py; the frontend keeps
shared -> features -> app; only the AI module imports an AI provider; and the owner's "never import
across a line" rules (section 05: R-LAYERS, R-AI, nevers).

Each [[instance]] in tools/checks/boundary.toml has a `kind`:
    layers      a module imports only modules in lower layers of architecture/layers.toml (siblings
                in one layer are independent), and every module folder is in the layer map
    public-api  another module is imported only through its api.py (config may also name a
                feature's endpoint; migrations are left alone)
    frontend    the frontend's import rules in frontend/eslint.config.js (eslint-plugin-boundaries):
                every file in src is in shared, lib, styles, a feature or app, and no import alias
                hides an import from them
    barrel      no barrel files (index.ts) in frontend/src; the generated API client is exempt
    providers   no module but `ai` (and not config) imports a package in `packages`
    never       the module `from` never imports the module `to`, api.py included
and its `message` and `fix`.

The backend contracts are built at each run from architecture/layers.toml (never from the
profile, which goes stale once `make new-module` runs) and checked by import-linter; the frontend
rules by the repo's own ESLint config, through tools/checks/eslint_boundaries.mjs.

import-linter follows `import` statements in packages. So this file also reads what it can't:
- a module named as text (`importlib.import_module("modules.orders.models")`, `__import__`,
  Django's `import_string`) and another module's model fetched by name (`apps.get_model`), judged
  by the same rules as an import;
- a folder of Python files with no `__init__.py`, whose imports import-linter never sees, which is
  itself reported;
- a package beside `modules` and `config` in backend/, which is held to the same rules as config;
- a provider's package inside a shared namespace (`google.genai`), which import-linter can't name.
Written by Rekha; standard library only, plus the tools it runs.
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
FRONTEND_CODE = tuple(f"frontend/src/**/*.{ext}" for ext in ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"))
# Where an import alias is set up, and what setting one up looks like there. An aliased import
# (`@/features/orders/logic`) isn't a path the import rules can place, so it would pass unchecked.
ALIASES = (
    ("frontend/tsconfig*.json", re.compile(r'"(?:paths|baseUrl)"\s*:')),
    ("frontend/package.json", re.compile(r'"imports"\s*:')),
    ("frontend/vite.config.*", re.compile(r"\balias\s*:")),
    ("frontend/vitest.config.*", re.compile(r"\balias\s*:")),
)
# What the frontend's two "nothing outside the zones" rules found, said plainly.
UNKNOWN = {
    "boundaries/no-unknown-files": (
        "a file outside src/shared, src/lib, src/styles, src/features/<feature> and src/app, so no import rule "
        "covers it",
        "move it into one of those folders (code two features share goes in src/shared)",
    ),
    "boundaries/no-unknown-dependencies": (
        "an import of a file outside src/shared, src/lib, src/styles, src/features/<feature> and src/app",
        "move that file into one of those folders, and import it with a relative path",
    ),
}
# Backend folders the import rules leave alone: the cross-module tests, and nothing else.
NOT_A_PACKAGE = ("tests",)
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


def other_packages(root: Path) -> list[str]:
    """Packages in backend/ beside `modules` and `config` (and the tests). The layer map has no place
    for them, so they get config's rules: a module's api.py and nothing else of it."""
    folder = root / "backend"
    skip = {"modules", "config", *NOT_A_PACKAGE}
    return sorted(
        p.name for p in folder.iterdir() if p.is_dir() and p.name not in skip and (p / "__init__.py").is_file()
    )


def unseen_folders(universe: list[str]) -> list[str]:
    """The first Python file of each backend folder that has Python files and no `__init__.py`.
    import-linter reads packages only, so every import in such a folder would go unchecked."""
    folders: dict[str, list[str]] = {}
    for f in universe:
        parts = f.split("/")
        if parts[0] == "backend" and len(parts) > 2 and parts[1] not in NOT_A_PACKAGE and f.endswith(".py"):
            folders.setdefault("/".join(parts[:-1]), []).append(f)
    return [sorted(files)[0] for folder, files in sorted(folders.items()) if f"{folder}/__init__.py" not in files]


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
    others = other_packages(root)
    out = [
        "[importlinter]",
        "root_packages =\n" + "\n".join(f"    {name}" for name in ["modules", "config", *others]),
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
                *(f"    {name}.** -> modules.*.api" for name in others),
                migrations,
            ]
            out.append("ignore_imports =\n" + "\n".join(ignores) + "\nunmatched_ignore_imports_alerting = none")
        elif kind == "providers":
            sources = [f"modules.{m}" for m in folders if m != "ai"] + ["config", *others]
            # import-linter names a whole outside package only; `google.genai` is read by `written` below.
            packages = [p for p in checklib.strings(instance["packages"], "packages") if "." not in p]
            if not packages:
                out[-1] = ""
                continue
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
    found += _unseen(instances, root)
    found += written(instances, files, root)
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


def _unseen(instances: list[dict[str, Any]], root: Path) -> list[Violation]:
    """A folder import-linter can't read breaks every backend rule here, so each rule reports it once."""
    files = unseen_folders(checklib.checked(checklib.all_files(root)))
    return [
        Violation(
            rule,
            path,
            None,
            f"the folder {path.rsplit('/', 1)[0]} has no __init__.py, so the import rules can't see its files",
            "add an empty __init__.py to it (`make new-module` and `make new-feature` make folders with one)",
        )
        for rule in sorted({i["rule"] for i in instances})
        for path in files
    ]


def _own_module(path: str) -> str | None:
    """backend/modules/orders/place_order/service.py -> orders; None outside backend/modules."""
    parts = path.split("/")
    return parts[2] if len(parts) > 3 and parts[:2] == ["backend", "modules"] else None


def _breaks(instance: dict[str, Any], path: str, target: str, level: dict[str, int]) -> bool:
    """Whether the code at `path` may not import `target`, by this instance's rule."""
    own = _own_module(path)  # None: config, or a package beside it
    kind = instance["kind"]
    if kind == "providers":
        packages = checklib.strings(instance["packages"], "packages")
        return own != "ai" and any(checklib.is_or_under(target, p) for p in packages)
    parts = target.split(".")
    other = parts[1] if parts[0] == "modules" and len(parts) > 1 else None
    if other is None or other == own:
        return False
    if kind == "layers":  # a lower index is a higher layer
        return own in level and other in level and level[other] <= level[own]
    if kind == "public-api":
        inside = parts[2:]
        config = path.startswith("backend/config/")  # as in the contract: config may also name an endpoint
        return inside[:1] != ["api"] and not (config and "endpoint" in inside)
    return own == instance["from"] and other == instance["to"]  # never


def written(instances: list[dict[str, Any]], files: list[str] | None, root: Path) -> list[Violation]:
    """What import-linter can't follow, judged by the same rules: a module named as text
    (`import_module`, `__import__`, `import_string`), another module's model fetched by name
    (`apps.get_model`), and a provider's package inside a shared namespace (`google.genai`)."""
    level = {m: n for n, layer in enumerate(layer_map(root)) for m in layer}
    places = tuple(f"backend/{name}/**/*.py" for name in ["modules", "config", *other_packages(root)])
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    providers = [i for i in instances if i["kind"] == "providers"]
    found: list[Violation] = []
    for path in universe:
        if not checklib.matches(path, places) or not (root / path).is_file():
            continue
        tree = checklib.parse((root / path).read_text(encoding="utf-8", errors="replace"))
        if tree is None:
            continue
        own = _own_module(path)
        for line, name, args in checklib.named_calls(tree, (*checklib.IMPORTERS, "get_model")):
            target = args[0]
            if name == "get_model":  # apps.get_model("orders", "Order") or apps.get_model("orders.Order")
                label = target.split(".")[0]
                if label not in level:
                    continue
                target = f"modules.{label}.models"
            for instance in instances:
                if _breaks(instance, path, target, level):
                    said = f'{name}("{args[0]}")'
                    found.append(
                        Violation(
                            instance["rule"], path, line, f"{instance['message']} (through {said})", instance["fix"]
                        )
                    )
        for instance in providers:
            inside = [p for p in checklib.strings(instance["packages"], "packages") if "." in p]
            for line, name in checklib.imported(tree):
                if own != "ai" and any(checklib.is_or_under(name, p) for p in inside):
                    found.append(
                        Violation(instance["rule"], path, line, f"{instance['message']} ({name})", instance["fix"])
                    )
    return found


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
        path = f"frontend/{item['file']}"
        if item.get("rule") in UNKNOWN:
            what, fix = UNKNOWN[item["rule"]]
            found.append(Violation(instance["rule"], path, item["line"], what, fix))
            continue
        detail = " ".join(item["message"].split())
        found.append(
            Violation(instance["rule"], path, item["line"], f"{instance['message']} ({detail})", instance["fix"])
        )
    return found


def aliases(instance: dict[str, Any], root: Path) -> list[Violation]:
    """An import alias in the frontend's settings. The import rules place a file by its relative
    path, so `@/features/orders/logic` would cross a line without anyone seeing it."""
    found = []
    for path in checklib.all_files(root):
        for glob, pattern in ALIASES:
            if not checklib.matches(path, (glob,)):
                continue
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            for m in pattern.finditer(text):
                found.append(
                    Violation(
                        instance["rule"],
                        path,
                        text.count("\n", 0, m.start()) + 1,
                        "an import alias is set up here, and the import rules can only follow relative imports",
                        "remove the alias and import with relative paths (../../shared/links), as the rest of src does",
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
            found += aliases(instance, root)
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
    late = 'import importlib\n\nPLANTED = importlib.import_module("{name}")\n'  # a module named as text
    if kind == "layers":  # the lowest module imports the highest one, as a statement and as text
        return {
            f"{MODULES}/{bottom}/{tag}.py": f"from modules.{top} import api\n",
            f"{MODULES}/{bottom}/{tag}_late.py": late.format(name=f"modules.{top}.api"),
        }
    if kind == "public-api":  # a higher module reaches a lower one's internals
        inside = sorted(
            p.stem
            for p in (root / MODULES / bottom).glob("*.py")
            if p.name not in ("__init__.py", "api.py") and not p.name.startswith("_planted")
        )
        if not inside:
            raise checklib.DataError(f"{where(instance)}: {MODULES}/{bottom} has no file but api.py to import.")
        return {
            f"{MODULES}/{top}/{tag}.py": f"from modules.{bottom} import {inside[0]}\n",
            f"{MODULES}/{top}/{tag}_late.py": late.format(name=f"modules.{bottom}.{inside[0]}"),
            f"{MODULES}/{top}/{tag}_model.py": (
                f'from django.apps import apps\n\nPLANTED = apps.get_model("{bottom}", "Planted")\n'
            ),
            # a folder with no __init__.py, where import-linter would never look
            f"{MODULES}/{top}/{tag}_folder/planted.py": f"from modules.{bottom} import {inside[0]}\n",
        }
    if kind == "providers":
        packages = checklib.strings(instance["packages"], "packages")
        whole = [p for p in packages if "." not in p]
        files = {f"{MODULES}/{top}/{tag}_late.py": late.format(name=packages[0])}
        if whole:
            files[f"{MODULES}/{top}/{tag}.py"] = f"import {whole[0]}\n"
        for package in packages:
            if "." in package:  # inside a shared namespace, such as google.genai
                files[f"{MODULES}/{top}/{tag}_inside.py"] = f"import {package}\n"
                break
        return files
    if kind == "never":
        return {
            f"{MODULES}/{instance['from']}/{tag}.py": f"from modules.{instance['to']} import api\n",
            f"{MODULES}/{instance['from']}/{tag}_late.py": late.format(name=f"modules.{instance['to']}.api"),
        }
    features = root / "frontend/src/features"
    if kind == "barrel":
        return {f"frontend/src/features/{tag}/index.ts": "export {};\n"}
    others = sorted(
        (p.stem != "logic", p.parent.name, p.stem)  # another feature's logic.ts first
        for p in features.glob("*/*.ts")
        if not p.parent.name.startswith("_planted") and ".test" not in p.name
    )
    target = f"../{others[0][1]}/{others[0][2]}" if others else "../../app/nav"
    return {
        f"frontend/src/features/{tag}/planted.ts": f'import "{target}";\n',
        f"frontend/src/{tag}/planted.ts": "export {};\n",  # a folder outside shared, lib, features and app
    }
