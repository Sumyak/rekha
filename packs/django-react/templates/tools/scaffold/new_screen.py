#!/usr/bin/env python3
"""make new-screen NAME=orders ROLES=owner,staff [ENTITY=order] [AT=/orders]: a screen in the menu of some roles.
make new-screen NAME=order UNDER=orders ROLES=owner,staff [ENTITY=order] [AT=/orders/:orderId]: the page of one
thing, which no menu shows, opened from the screen `orders`. AT=/orders/new with UNDER=orders: a page at an
ordinary address that no menu shows either.

Writes the screen's route (frontend/src/app/routes/) and its feature folder
(frontend/src/features/<name>/: View, use<Name>, logic, tests, with a stub for each of loading,
empty and error), adds the screen to frontend/src/app/nav.ts, and, when the screen is the one page
for an entity, the entity and its link helper to frontend/src/shared/links.ts. A page under another
always gets a helper: without a link nobody can reach it. It is the one page for what it is named after
when its address ends in which one (`/orders/:orderId`) and no page of one thing is above it; for
another (`edit_order`), ENTITY= says so. AT= is the address, when it isn't
/<name> or <the parent's address>/:<name>Id; a part with `:` takes any value (`:` and not the
router's `$`, which make would read as its own). Then it writes
backend/modules/accounts/role_screens.json from the map, and (when the frontend is installed) lets
the router rewrite its route tree.

A route file is named for its address: `orders.index.tsx`, `orders.$orderId.tsx`. The router treats a
plain `orders.tsx` as the frame around every `orders.*.tsx`, so one that is there already is renamed
to `orders.index.tsx` when the first page under it is made, unless it is their frame (`<Outlet />`).

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from glob import escape as glob_escape
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import ROOT, ScaffoldError, check_free, check_name, fail, fill, shape_text, title, write_new  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[1] / "checks"))
import screens  # noqa: E402

uilib = importlib.import_module("uilib")  # tools/checks/: how the checks read the routes

ROUTES = Path("frontend/src/app/routes")
FEATURES = Path("frontend/src/features")
LINKS = Path("frontend/src/shared/links.ts")
# "/" and "/sign-in" are the frontend's own routes; the router reads the words in a file name its own way
WORDS = {"index", "route", "lazy", "loader", "component"}
# The server's own addresses: the browser never shows a page there
SERVER = {"api"}
# A `:` part becomes the name of an argument in links.ts and of a variable in the route file
NOT_A_NAME = set(
    "arguments await break case catch class const continue debugger default delete do else enum eval export extends "
    "false finally for function if implements import in instanceof interface let new null package private protected "
    "public return static super switch this throw true try typeof undefined var void while with yield".split()
)
RESERVED_SCREENS = {"sign_in", *WORDS}
CREATED = re.compile(r"(\bcreate(?:Lazy)?FileRoute\(\s*[\"'])([^\"']*)([\"'])")
WIDTH = 100  # .prettierrc's printWidth: lines are laid out the way Prettier will leave them

PART_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|\$[a-z][A-Za-z0-9]*")  # one part of an address, `:` read as `$`


@dataclass
class Plan:
    kebab: str
    to: str  # the address: `/orders`, `/orders/$orderId`
    route: Path
    renames: list[tuple[Path, Path]]  # the plain route files above it, which must not become its frame
    entity: str | None
    entities: list[str]
    helper: str | None  # its function in links.ts
    parent: screens.Screen | None


def feature_files(name: str) -> dict[str, Path]:
    """shape -> file, for the feature folder."""
    folder = FEATURES / name
    names = {n: n for n in ("View.tsx", "View.test.tsx", "logic.ts", "logic.test.ts")}
    return {shape: folder / n for shape, n in (names | {"use.ts": f"use{pascal(name)}.ts"}).items()}


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def helper(entity: str) -> str:
    return screens.helper_name(entity)


def ts_list(items: list[str]) -> str:
    return "[" + ", ".join(json.dumps(i) for i in items) + "]"


def nav_entry(
    screen_id: str, label: str, to: str, roles: list[str], entity: str | None, under: str | None = None
) -> str:
    """The `nav.ts` object for the screen, laid out as Prettier leaves it."""
    roles_line = f"    roles: {ts_list(roles)},"
    if len(roles_line) > WIDTH:
        inner = "".join(f"      {json.dumps(r)},\n" for r in roles)
        roles_line = f"    roles: [\n{inner}    ],"
    lines = [
        "  {",
        f"    id: {json.dumps(screen_id)},",
        f"    label: {json.dumps(label)},",
        f"    to: {json.dumps(to)},",
    ]
    if under:
        lines.append(f"    under: {json.dumps(under)},")
    lines.append(roles_line)
    if entity:
        lines.append(f"    canonicalFor: {json.dumps(entity)},")
    lines += ['    states: ["loading", "empty", "error"],', "  },"]
    return "\n".join(lines)


def entities_declaration(entities: list[str]) -> str:
    one = f"export const entities = {ts_list(entities)} as const;"
    if len(one) <= WIDTH:
        return one
    inner = "".join(f"  {json.dumps(e)},\n" for e in entities)
    return f"export const entities = [\n{inner}] as const;"


def link_function(name: str, to: str) -> str:
    """The `links.ts` helper for an address, laid out as Prettier leaves it. Each `$` part is an argument."""
    params = screens.params(to)
    if not params:
        return f"export function {name}() {{\n  return {{ to: {json.dumps(to)} }} as const;\n}}\n"
    args = [f"{p}: number | string" for p in params]
    head = f"export function {name}({', '.join(args)}) {{"
    if len(head) > WIDTH:
        head = f"export function {name}(\n" + "".join(f"  {a},\n" for a in args) + ") {"
    values = [f"{p}: String({p})" for p in params]
    body = f"  return {{ to: {json.dumps(to)}, params: {{ {', '.join(values)} }} }} as const;"
    if len(body) > WIDTH:
        inner = f"    params: {{ {', '.join(values)} }},"
        if len(inner) > WIDTH:
            inner = "    params: {\n" + "".join(f"      {v},\n" for v in values) + "    },"
        body = f"  return {{\n    to: {json.dumps(to)},\n{inner}\n  }} as const;"
    return f"{head}\n{body}\n}}\n"


def address(name: str, at: str | None, parent: screens.Screen | None) -> str:
    """The screen's address in the router's words (`$orderId`), from AT= or its name."""
    if at is None:
        if parent is None:
            return "/" + name.replace("_", "-")
        if screens.params(parent["to"]):
            raise ScaffoldError(
                f"`{parent['id']}` is the page of one thing itself ({parent['to']}), so say the whole address. "
                f"Fix: add AT={parent['to'].replace('$', ':')}/<word>/:{camel_word(name)}Id."
            )
        return f"{parent['to']}/${camel_word(name)}Id"
    to = at.replace(":", "$")
    parts = to.split("/")[1:]
    wrong = not to.startswith("/") or any(not PART_RE.fullmatch(p) or p.replace("-", "_") in WORDS for p in parts)
    names = screens.params(to)
    reserved = [n for n in names if n in NOT_A_NAME]
    if reserved:
        raise ScaffoldError(
            f"AT={at}: `{reserved[0]}` is a word of TypeScript, so the page's code can't call the part that. "
            f"Fix: name what it holds, like :{reserved[0]}Id."
        )
    if wrong or parts[0] == "sign-in" or len(set(names)) != len(names):
        raise ScaffoldError(
            f"AT={at} isn't an address a screen can have: parts of small letters and digits with one - between words, "
            "and `:orderId` for a part that takes any value, each once. Fix: write it like /orders/new, or "
            "/orders/:orderId with UNDER=orders."
        )
    if parent is None and names:
        raise ScaffoldError(
            f"AT={at} has a part that takes any value, so it is the page of one thing. "
            "Fix: say which screen it is reached from: UNDER=<its id in nav.ts>."
        )
    missing = [p for p in screens.params(parent["to"]) if p not in names] if parent else []
    if parent and missing:
        raise ScaffoldError(
            f"AT={at} doesn't say which `{parent['id']}` it is under. Fix: put {', '.join(':' + p for p in missing)} "
            f"in it: AT={parent['to'].replace('$', ':')}/<word>/..."
        )
    return to


def camel_word(name: str) -> str:
    """order_item -> orderItem"""
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


def route_files(root: Path, to: str) -> tuple[Path, list[tuple[Path, Path]]]:
    """The route file for an address, and the plain files above it to rename (see the top of this file)."""
    parts = to.strip("/").split("/")
    stem = ".".join(parts)
    source = {p.relative_to(root).as_posix() for p in (root / "frontend/src").rglob("*.ts*")}
    children = any((root / ROUTES).glob(f"{glob_escape(stem)}.*.tsx"))
    plain = "$" in parts[-1] and not children
    renames = []
    for n in range(1, len(parts)):
        above = ".".join(parts[:n])
        halves = [half for half in ("", ".lazy") if (root / ROUTES / f"{above}{half}.tsx").is_file()]
        files = [(ROUTES / f"{above}{half}.tsx").as_posix() for half in halves]
        if files and not uilib.shows_pages_under(root, files, source):
            renames += [(ROUTES / f"{above}{half}.tsx", ROUTES / f"{above}.index{half}.tsx") for half in halves]
    return ROUTES / (f"{stem}.tsx" if plain else f"{stem}.index.tsx"), renames


def same_place(a: str, b: str) -> bool:
    """`/orders/$id` and `/orders/$orderId` are one address."""
    return re.sub(r"\$\w+", "$", a) == re.sub(r"\$\w+", "$", b)


def plan(
    root: Path, name: str, role_list: list[str], entity: str | None, under: str | None = None, at: str | None = None
) -> Plan:
    """Check every input and say what will be written, before anything is."""
    name, entity = name.replace("-", "_"), entity.replace("-", "_") if entity else None
    check_name(name, "screen", reserved=RESERVED_SCREENS)
    kebab = name.replace("_", "-")
    known_roles, known_screens = screens.read_map(root)
    unknown = [r for r in role_list if r not in known_roles]
    if not role_list or unknown:
        raise ScaffoldError(
            f"ROLES must name roles of this product ({', '.join(known_roles)}); "
            f"{'none given' if not role_list else 'unknown: ' + ', '.join(unknown)}. "
            f"Fix: `make new-screen NAME={name} ROLES={known_roles[0]}`."
        )
    if len(set(role_list)) != len(role_list):
        raise ScaffoldError("ROLES names a role twice. Fix: list each role once.")
    if name in known_roles:
        raise ScaffoldError(
            f"`{name}` is also the name of a role, and `/{name}/home` is that role's home page. "
            "Fix: choose another name."
        )
    parent = next((s for s in known_screens if s["id"] == (under or "").replace("_", "-")), None)
    if under and parent is None:
        raise ScaffoldError(
            f"UNDER={under} isn't a screen in nav.ts ({', '.join(s['id'] for s in known_screens)}). "
            "Fix: name the screen the page is opened from, or make that one first."
        )
    to = address(name, at, parent)
    first = to.split("/")[1]
    if first in SERVER:
        raise ScaffoldError(
            f"`{to}` starts with /{first}, which is the server's own, so a browser never gets the page there. "
            "Fix: give it another address: AT=/<word>."
        )
    taken = next(
        (s for s in known_screens if s["id"] == kebab or any(same_place(p["to"], to) for p in (s, *s["tabs"]))), None
    )
    if taken:
        raise ScaffoldError(
            f"There is already a screen called `{kebab}` or at `{to}` in nav.ts: `{taken['id']}` at {taken['to']}. "
            "Fix: choose another name or address."
        )
    own_page = parent and "$" in to.split("/")[-1] and not screens.params(parent["to"])
    entity = entity or (name if own_page else None)  # `/orders/$orderId` is the page for an order; its edit page isn't
    link = helper(entity or name) if entity or parent else None  # a page under another always has a helper
    links = (root / LINKS).read_text(encoding="utf-8")
    entities = re.findall(r'"([^"]+)"', _block(links, "// entities:begin", "// entities:end"))
    if entity:
        check_name(entity, "entity", reserved=set())
        if entity in entities:
            canonical = next((s["id"] for s in known_screens if s["canonicalFor"] == entity), "?")
            raise ScaffoldError(
                f"`{entity}` already has its one page, the screen `{canonical}`. "
                f"Fix: link to that one with {helper(entity)} in shared/links.ts instead of making a second. If this "
                f"page takes over from it, first take canonicalFor out of `{canonical}` in nav.ts, and `{entity}` and "
                f"{helper(entity)} out of links.ts."
            )
    if f"  {screens.SCREENS_END}" not in (root / screens.NAV).read_text(encoding="utf-8"):
        raise ScaffoldError(f"{screens.NAV} has no `{screens.SCREENS_END}` marker. Fix: put it back.")
    if link and re.search(rf"^export (?:function|const) {link}\b", links, re.M):
        raise ScaffoldError(
            f"`{link}` already exists in shared/links.ts. Fix: choose another {'entity ' if entity else ''}name."
        )
    route, renames = route_files(root, to)
    check_free(root, [route, *feature_files(name).values(), *(new for _, new in renames)])
    return Plan(kebab, to, route, renames, entity, entities, link, parent)


def _block(text: str, begin: str, end: str) -> str:
    a, b = text.find(begin), text.find(end)
    if a < 0 or b < a:
        raise ScaffoldError(f"{LINKS.as_posix()} has no `{begin}` and `{end}` markers. Fix: put them back.")
    return text[text.index("\n", a) + 1 : b]


def route_argument(path: str) -> str:
    """What stands in `createFileRoute(...)`, laid out as Prettier leaves it."""
    one = json.dumps(path)
    return one if len(f"export const Route = createFileRoute({one})({{") <= WIDTH else f"\n  {one},\n"


def create(
    root: Path,
    name: str,
    role_list: list[str],
    entity: str | None = None,
    under: str | None = None,
    at: str | None = None,
) -> list[Path]:
    """Write the screen; returns the files written. Nothing is written if any input is refused."""
    info = plan(root, name, role_list, entity, under, at)
    name = name.replace("-", "_")
    params = screens.params(info.to)
    indexed = info.route.name.endswith(".index.tsx")
    tokens = {
        "NAME": name,
        "PASCAL": pascal(name),
        "KEBAB": info.kebab,
        "ROUTE": route_argument(info.to + ("/" if indexed else "")),
        "PARAM": params[-1] if params else "",
    }
    shape = "detail" if params else "screen"
    files = {"route.tsx": info.route, **feature_files(name)}
    written = [write_new(root, dest, fill(shape_text(shape, src), tokens)) for src, dest in files.items()]
    for old, new in info.renames:
        text = (root / old).read_text(encoding="utf-8")
        (root / new).write_text(CREATED.sub(lambda m: f"{m[1]}{m[2]}/{m[3]}", text, count=1), encoding="utf-8")
        (root / old).unlink()
        print(f"renamed {old.as_posix()} to {new.name}: it is a page beside the new one, not the frame around it")
        for rel in name_the_index(root, uilib.stem(old.as_posix())):
            print(f"changed {rel}: that page's name in the router ends with a / now")

    nav = root / screens.NAV
    text = nav.read_text(encoding="utf-8")
    marker = f"  {screens.SCREENS_END}"
    parent = under.replace("_", "-") if under else None
    entry = nav_entry(info.kebab, title(name), info.to, role_list, info.entity, parent)
    nav.write_text(text.replace(marker, entry + "\n" + marker, 1), encoding="utf-8")

    if info.helper:
        links_path = root / LINKS
        links = links_path.read_text(encoding="utf-8")
        if info.entity:
            block = f"{_block(links, '// entities:begin', '// entities:end')}"
            links = links.replace(block, entities_declaration([*info.entities, info.entity]) + "\n", 1)
        function = link_function(info.helper, info.to)
        links = links.replace("// links:end", f"\n{function}// links:end", 1)
        links_path.write_text(links, encoding="utf-8")

    screens.write_role_screens(root)
    return written


def still_to_link(info: Plan, role_list: list[str]) -> list[str]:
    """What is left to do for a page no menu shows."""
    if not info.helper or not info.parent:
        return []
    out = [
        f"No menu shows it, so link to it from `{info.parent['id']}`: "
        f"<Link {{...{info.helper}({', '.join(screens.params(info.to))})}}> (src/shared/links.ts). `make verify` says "
        "nobody can reach it until a page that people get to does."
    ]
    without = [r for r in info.parent["roles"] if r not in role_list]
    if without:
        out.append(
            f"{', '.join(without)} can open `{info.parent['id']}` and not this page, so show them no link to it "
            "(or add them to its roles in nav.ts, then run `make api`)."
        )
    return out


def name_the_index(root: Path, stem: str) -> list[str]:
    """A page's name in the router is its route file's path: `orders.tsx` is `/orders`, and `orders.index.tsx` is
    `/orders/`. After the rename, the code that asks for its search or numbers by that name says the new one."""
    path = re.escape("/" + stem.replace(".", "/"))
    by_name = re.compile(rf"(\bfrom\s*:\s*|\bgetRouteApi\(\s*)([\"']){path}\2")
    changed = []
    for file in sorted((root / "frontend/src").rglob("*.ts*")):
        if file.name == "routeTree.gen.ts":
            continue
        text = file.read_text(encoding="utf-8")
        new = by_name.sub(lambda m: f"{m[0][:-1]}/{m[2]}", text)
        if new != text:
            file.write_text(new, encoding="utf-8")
            changed.append(file.relative_to(root).as_posix())
    return changed


def regenerate_route_tree(root: Path) -> str | None:
    """Let the router's plugin rewrite routeTree.gen.ts (a build does it); a message if it couldn't."""
    if not (root / "frontend" / "node_modules").is_dir():
        return (
            "The frontend isn't installed yet, so the route tree wasn't rewritten. "
            "Fix: run `make setup`, then `pnpm --dir frontend build`."
        )
    done = subprocess.run(
        ["pnpm", "--dir", "frontend", "exec", "vite", "build", "--logLevel", "error"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        return (
            "The route tree wasn't rewritten: `pnpm --dir frontend build` failed:\n"
            + (done.stderr + done.stdout).strip()[:1500]  # what is wrong comes first, then the builder's own trail
        )
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add a screen to the screen map, with its route and state stubs.")
    parser.add_argument("name", help="the screen's name, like orders")
    parser.add_argument("--roles", required=True, help="the roles that have it, comma separated, like owner,staff")
    parser.add_argument("--entity", help="the entity this is the one page for, like order")
    parser.add_argument(
        "--under", help="for the page of one thing: the id of the screen it is opened from, like orders"
    )
    parser.add_argument("--at", help="its address, like /orders/new or /orders/:orderId")
    parser.add_argument("--no-build", action="store_true", help="don't rewrite the route tree (tests)")
    args = parser.parse_args(argv)
    role_list = [r.strip() for r in args.roles.split(",") if r.strip()]
    try:
        info = plan(ROOT, args.name, role_list, args.entity, args.under, args.at)
        written = create(ROOT, args.name, role_list, args.entity, args.under, args.at)
    except (ScaffoldError, screens.ScreenMapError) as e:
        return fail(ScaffoldError(str(e)))
    for path in written:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print(f"Added it to {screens.NAV} and {screens.ROLE_SCREENS}.")
    if not args.no_build:
        problem = regenerate_route_tree(ROOT)
        if problem:
            print(problem, file=sys.stderr)
            return 1
        print("Rewrote frontend/src/app/routeTree.gen.ts.")
    name = args.name.replace("-", "_")
    print(f"Next: replace the placeholder in features/{name}/use{pascal(name)}.ts with the real data.")
    for line in still_to_link(info, role_list):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
