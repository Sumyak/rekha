#!/usr/bin/env python3
"""make new-screen NAME=orders ROLES=owner,staff [ENTITY=order]: a screen for some roles.

Writes the screen's route (frontend/src/app/routes/<name>.tsx) and its feature folder
(frontend/src/features/<name>/: View, use<Name>, logic, tests, with a stub for each of loading,
empty and error), adds the screen to frontend/src/app/nav.ts, and, when the screen is the one page
for an entity, the entity and its link helper to frontend/src/shared/links.ts. Then it writes
backend/modules/accounts/role_screens.json from the map, and (when the frontend is installed) lets
the router rewrite its route tree.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import ROOT, ScaffoldError, check_free, check_name, fail, fill, shape_text, title, write_new  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
import screens  # noqa: E402

ROUTES = Path("frontend/src/app/routes")
FEATURES = Path("frontend/src/features")
LINKS = Path("frontend/src/shared/links.ts")
# "/" and "/sign-in" are the frontend's own routes; the router reads the other four file names its own way
RESERVED_SCREENS = {"index", "sign_in", "route", "lazy", "loader", "component"}
WIDTH = 100  # .prettierrc's printWidth: lines are laid out the way Prettier will leave them

FILES = [
    ("route.tsx", lambda name, kebab: ROUTES / f"{kebab}.tsx"),
    ("View.tsx", lambda name, kebab: FEATURES / name / "View.tsx"),
    ("View.test.tsx", lambda name, kebab: FEATURES / name / "View.test.tsx"),
    ("logic.ts", lambda name, kebab: FEATURES / name / "logic.ts"),
    ("logic.test.ts", lambda name, kebab: FEATURES / name / "logic.test.ts"),
    ("use.ts", lambda name, kebab: FEATURES / name / f"use{pascal(name)}.ts"),
]


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def helper(entity: str) -> str:
    return screens.helper_name(entity)


def ts_list(items: list[str]) -> str:
    return "[" + ", ".join(json.dumps(i) for i in items) + "]"


def nav_entry(screen_id: str, label: str, to: str, roles: list[str], entity: str | None) -> str:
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


def plan(root: Path, name: str, role_list: list[str], entity: str | None) -> dict[str, object]:
    """Check every input and say what will be written, before anything is."""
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
            f"`{name}` is also the name of a role, and a route file with a role's name would turn that role's "
            "home page into a child page of this one. Fix: choose another name."
        )
    if any(s["id"] == kebab or s["to"] == f"/{kebab}" for s in known_screens):
        raise ScaffoldError(f"There is already a screen called `{kebab}` in nav.ts. Fix: choose another name.")
    links = (root / LINKS).read_text(encoding="utf-8")
    entities = re.findall(r'"([^"]+)"', _block(links, "// entities:begin", "// entities:end"))
    if entity:
        check_name(entity, "entity", reserved=set())
        if entity in entities:
            canonical = next((s["id"] for s in known_screens if s["canonicalFor"] == entity), "?")
            raise ScaffoldError(
                f"`{entity}` already has its one page, the screen `{canonical}`. "
                "Fix: link to that one with its helper in shared/links.ts instead of making a second."
            )
    if f"  {screens.SCREENS_END}" not in (root / screens.NAV).read_text(encoding="utf-8"):
        raise ScaffoldError(f"{screens.NAV} has no `{screens.SCREENS_END}` marker. Fix: put it back.")
    if entity and f"export function {helper(entity)}(" in links:
        raise ScaffoldError(f"`{helper(entity)}` already exists in shared/links.ts. Fix: choose another entity name.")
    files = [dest(name, kebab) for _, dest in FILES]
    check_free(root, files)
    return {"kebab": kebab, "entities": entities, "files": files}


def _block(text: str, begin: str, end: str) -> str:
    a, b = text.find(begin), text.find(end)
    if a < 0 or b < a:
        raise ScaffoldError(f"{LINKS.as_posix()} has no `{begin}` and `{end}` markers. Fix: put them back.")
    return text[text.index("\n", a) + 1 : b]


def create(root: Path, name: str, role_list: list[str], entity: str | None = None) -> list[Path]:
    """Write the screen; returns the files written. Nothing is written if any input is refused."""
    info = plan(root, name, role_list, entity)
    kebab = str(info["kebab"])
    tokens = {"NAME": name, "PASCAL": pascal(name), "KEBAB": kebab}
    written = [write_new(root, dest(name, kebab), fill(shape_text("screen", f"{src}"), tokens)) for src, dest in FILES]

    nav = root / screens.NAV
    text = nav.read_text(encoding="utf-8")
    marker = f"  {screens.SCREENS_END}"
    entry = nav_entry(kebab, title(name), f"/{kebab}", role_list, entity)
    nav.write_text(text.replace(marker, entry + "\n" + marker, 1), encoding="utf-8")

    if entity:
        links_path = root / LINKS
        links = links_path.read_text(encoding="utf-8")
        entities = [*info["entities"], entity]  # type: ignore[misc]
        old = f"{_block(links, '// entities:begin', '// entities:end')}"
        links = links.replace(old, entities_declaration(entities) + "\n", 1)
        function = (
            f"export function {helper(entity)}() {{\n  return {{ to: {json.dumps('/' + kebab)} }} as const;\n}}\n"
        )
        links = links.replace("// links:end", f"\n{function}// links:end", 1)
        links_path.write_text(links, encoding="utf-8")

    screens.write_role_screens(root)
    return written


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
            + (done.stdout + done.stderr)[-600:]
        )
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add a screen to the screen map, with its route and state stubs.")
    parser.add_argument("name", help="the screen's name, like orders")
    parser.add_argument("--roles", required=True, help="the roles that have it, comma separated, like owner,staff")
    parser.add_argument("--entity", help="the entity this is the one page for, like order")
    parser.add_argument("--no-build", action="store_true", help="don't rewrite the route tree (tests)")
    args = parser.parse_args(argv)
    role_list = [r.strip() for r in args.roles.split(",") if r.strip()]
    try:
        written = create(ROOT, args.name, role_list, args.entity)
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
    print(f"Next: replace the placeholder in features/{args.name}/use{pascal(args.name)}.ts with the real data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
