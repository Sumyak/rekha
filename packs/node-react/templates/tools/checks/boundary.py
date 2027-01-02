"""The boundary check: modules import only lower modules, through their api.ts; the frontend keeps shared -> features ->
app; and the owner's "never import across a line" rules (section 05: R-LAYERS, nevers).

Each [[instance]] in tools/checks/boundary.toml has a `kind`:
    layers      a module imports only modules in lower layers of architecture/layers.toml (siblings in one layer are
                independent), and every module folder is in the layer map
    public-api  another module is imported only through its api.ts; config may also name a feature's endpoint, and it
    and
                seed.ts may reach into `core`, which they start and stop
    providers   an AI provider's package (`packages`) is imported only in the `ai` module
    frontend, barrel    the front end's: front_borders.py, which comes with it
    never       the module `from` never imports the module `to`, api.ts included
and its `message` and `fix`.

TypeScript itself reads the imports (tsfacts.py): `import`, `export ... from`, `import("...")` and `require("...")`, by
`#modules/...` or by a relative path, types too. A file no rule reads (a .js or .mts file among the modules) is
reported. backend/tests/ may import anything. Written by Rekha; standard library only, plus the repo's own
TypeScript."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import checklib
import front_borders
import tsfacts
from layer_map import LAYERS, layer_map
from layer_map import problems as layer_map_problems
from report import Violation

CAPABILITY = "boundary"
BACKEND, MODULES = tsfacts.BACKEND, tsfacts.MODULES
BACKEND_KINDS = ("layers", "public-api", "never", "providers")
KINDS = (*BACKEND_KINDS, *front_borders.KINDS)
FREE = f"{BACKEND}/tests/"
UNREAD = re.compile(rf"{MODULES}/.*\.(?:m?js|cjs|jsx|tsx|mts|cts)")


def where(instance: dict[str, Any]) -> str:
    return f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"


def validate(instance: dict[str, Any]) -> None:
    kind = instance.get("kind")
    if kind not in KINDS:
        raise checklib.DataError(f"{where(instance)}: kind must be one of {', '.join(KINDS)}, not {kind!r}.")
    if kind == "providers" and not checklib.strings(instance.get("packages"), "packages"):
        raise checklib.DataError(
            f"{where(instance)}: a providers instance lists its `packages`. Fix: restore them from git."
        )
    for key in ("from", "to") if kind == "never" else ():
        if not isinstance(instance.get(key), str) or not re.fullmatch(r"[a-z][a-z0-9_]*", instance[key]):
            raise checklib.DataError(f'{where(instance)}: a never instance names `{key}`, a module. Fix: {key} = "…".')


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    if instance["kind"] in front_borders.KINDS:
        return front_borders.targets(instance)
    if instance["kind"] == "never":
        return [f"{MODULES}/{instance['from']}/**", f"{MODULES}/{instance['to']}/**"]
    return [LAYERS, f"{MODULES}/**"]


def module_folders(root: Path) -> list[str]:
    folder = root / MODULES
    return sorted(p.name for p in (folder.iterdir() if folder.is_dir() else ()) if p.is_dir() and any(p.rglob("*.ts")))


def imports(rel: str, facts: tsfacts.Facts) -> Iterator[tuple[int, str]]:
    """(line, the module's file it names) for each import in `rel` of a file under backend/modules."""
    given = [(each["line"], each["from"]) for each in facts["imports"]]
    given += [
        (c["line"], c["args"][0].get("text", "")) for c in facts["calls"] if c["callee"] == "require" and c["args"]
    ]
    for line, source in given:
        target = tsfacts.target(rel, source)
        if target is not None and tsfacts.module_of(target + "/") is not None:
            yield line, target


def breaks(instance: dict[str, Any], rel: str, target: str, level: dict[str, int]) -> bool:
    """Whether the code in `rel` may not import the file `target`, by this instance's rule."""
    own, other = tsfacts.module_of(rel), tsfacts.module_of(target + "/")
    if other == own or other is None:
        return False
    if instance["kind"] == "layers":  # a lower number is a higher layer
        return own in level and other in level and level[other] <= level[own]
    if instance["kind"] == "never":
        return own == instance["from"] and other == instance["to"]
    starts = own is None and (rel.startswith(f"{BACKEND}/config/") or rel == f"{BACKEND}/seed.ts")
    if starts and (other == "core" or target.endswith("/endpoint.ts")):
        return False
    return target != f"{MODULES}/{other}/api.ts"


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    found: list[Violation] = []
    backend = [i for i in instances if i["kind"] in BACKEND_KINDS]
    changed = None if files is None else set(files)
    if backend and (changed is None or LAYERS in changed or any(f.startswith(f"{BACKEND}/") for f in changed)):
        level = {module: n for n, layer in enumerate(layer_map(root)) for module in layer}
        for instance in [i for i in backend if i["kind"] == "layers"]:
            found += layer_map_problems(instance, root, module_folders(root))
            for rel in checklib.checked(checklib.all_files(root)):
                if UNREAD.fullmatch(rel):
                    what = f"{instance['message']}: no rule reads this file, as it isn't a .ts one"
                    found.append(Violation(instance["rule"], rel, None, what, "write it as a .ts file"))
        for rel, facts in tsfacts.read(root, tsfacts.code(root, tests=True)).items():
            if rel.startswith(FREE) or (changed is not None and LAYERS not in changed and rel not in changed):
                continue
            for instance in [i for i in backend if i["kind"] == "providers" and not rel.startswith(f"{MODULES}/ai/")]:
                for each in facts["imports"]:
                    if any(each["from"] == p or each["from"].startswith(f"{p}/") for p in instance["packages"]):
                        what = f"{instance['message']} (`{each['from']}`)"
                        found.append(Violation(instance["rule"], rel, each["line"], what, instance["fix"]))
            for line, target in imports(rel, facts):
                for instance in [i for i in backend if i["kind"] != "providers"]:
                    if breaks(instance, rel, target, level):
                        what = f"{instance['message']} (`{target.removeprefix(MODULES + '/')}`)"
                        found.append(Violation(instance["rule"], rel, line, what, instance["fix"]))
    return found + front_borders.check(instances, files, root)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """Files that break the instance, in each way an import is written."""
    validate(instance)
    kind, tag = instance["kind"], f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    if kind in front_borders.KINDS:
        return front_borders.planted(instance, tag, root)
    layers = layer_map(root)
    if kind == "providers":
        text = f'import * as planted from "{instance["packages"][0]}";\n\nexport {{ planted }};\n'
        return {f"{MODULES}/{layers[0][0]}/{tag}.ts": text}
    source, other, file = {
        "layers": (layers[-1][0], layers[0][0], "api.ts"),  # the lowest module imports the highest one
        "public-api": (layers[0][0], layers[-1][0], "tables.ts"),  # a higher module reaches into a lower one
        "never": (instance.get("from"), instance.get("to"), "api.ts"),
    }[kind]
    at = f"{MODULES}/{source}/{tag}"
    return {
        f"{at}.ts": f'import * as planted from "#modules/{other}/{file}";\n\nexport {{ planted }};\n',
        f"{at}_path.ts": f'export * from "../{other}/{file}";\n',
        f"{at}_type.ts": f'import type * as Planted from "#modules/{other}/{file}";\n\nexport type {{ Planted }};\n',
        f"{at}_late.ts": f'export const planted = () => import("#modules/{other}/{file}");\n',
    } | ({f"{at}_unread.js": "export const planted = 1;\n"} if kind == "layers" else {})
