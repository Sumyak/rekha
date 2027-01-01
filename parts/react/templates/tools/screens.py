#!/usr/bin/env python3
"""The screen map, read from the frontend: list what points to a screen, and keep the server's copy in step.

    tools/screens.py NAME                  every screen named NAME (id, entity or label), what points to it, and
                                           the pages of one thing that are reached from it
    tools/screens.py --write-role-screens  write backend/modules/accounts/role_screens.json from frontend/src/app/nav.ts
    tools/screens.py --check-role-screens  exit 1 when that file is out of step with nav.ts

`frontend/src/app/nav.ts` is the one list of screens; `role_screens.json` is written from it so the
server enforces the same map the menu shows (hiding a menu item is not protection). `make api` runs
the write; `make verify` runs the check. Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TypedDict

sys.path.append(str(Path(__file__).resolve().parent))
import stack  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NAV = Path("frontend/src/app/nav.ts")
ROLES = Path("frontend/src/shared/roles.ts")
ROLE_SCREENS = Path(stack.MODULES, "accounts/role_screens.json")
SNAPSHOTS = Path("frontend/e2e/rules/__snapshots__")  # each role's menu, for e2e/rules/roles.spec.ts
RULE_SPECS = "frontend/e2e/rules"  # the browser tests that open every screen
SOURCES = Path("frontend/src")
ABOUT_SCREENS = re.compile(r"screen(?!\.)", re.IGNORECASE)  # not `screen.getByText`, a test's
SCREENS_BEGIN, SCREENS_END = "// screens:begin", "// screens:end"
SPREAD_ROLES = "...roles"  # `roles: [...roles]` means every role


class Tab(TypedDict):
    id: str
    to: str


class Screen(TypedDict):
    id: str
    label: str
    to: str
    roles: list[str]
    homeFor: list[str]
    canonicalFor: str | None
    under: str | None
    openedFrom: str | None
    movedFrom: list[str]
    tabs: list[Tab]


class ScreenMapError(Exception):
    """Something to tell the person in plain words, with its fix."""


# ---- reading nav.ts -----------------------------------------------------------------------------


def _split_top(text: str) -> list[str]:
    """Split `text` at the commas that are not inside brackets, braces, parentheses or strings."""
    parts, depth, quote, start = [], 0, "", 0
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch in "{[(":
            depth += 1
        elif ch in "}])":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _strings(text: str) -> list[str]:
    return [json.loads(m) for m in re.findall(r'"(?:[^"\\]|\\.)*"', text)]


def _object(text: str) -> dict[str, str]:
    """`{ a: 1, b: [..] }` -> {"a": "1", "b": "[..]"} (values stay as text)."""
    body = text.strip()
    if not (body.startswith("{") and body.endswith("}")):
        raise ScreenMapError(f"{NAV}: expected an object, found {body[:40]!r}.")
    out: dict[str, str] = {}
    for field in _split_top(body[1:-1]):
        key, sep, value = field.partition(":")
        if not sep:
            raise ScreenMapError(f"{NAV}: can't read the field {field[:40]!r}. Fix: write each field as `key: value`.")
        out[key.strip()] = value.strip()
    return out


def parse_roles(text: str) -> list[str]:
    match = re.search(r"export const roles = \[(.*?)\] as const;", text, re.S)
    if not match:
        raise ScreenMapError(f"{ROLES}: can't find `export const roles = [...] as const;`.")
    return _strings(match.group(1))


def parse_screens(text: str, roles: list[str]) -> list[Screen]:
    """Every screen in nav.ts, between the `screens:begin` and `screens:end` markers."""
    start, end = text.find(SCREENS_BEGIN), text.find(SCREENS_END)
    if start < 0 or end < start:
        raise ScreenMapError(
            f"{NAV}: the `{SCREENS_BEGIN}` and `{SCREENS_END}` markers are missing. Fix: put them back."
        )
    region = text[text.index("\n", start) + 1 : end]
    region = "\n".join(line for line in region.splitlines() if not line.strip().startswith("//"))
    screens: list[Screen] = []
    for chunk in _split_top(region):
        obj = _object(chunk)
        for needed in ("id", "label", "to", "roles"):
            if needed not in obj:
                raise ScreenMapError(f"{NAV}: a screen has no `{needed}`. Fix: add it.")
        screen_roles = list(roles) if SPREAD_ROLES in obj["roles"] else _strings(obj["roles"])
        tabs = []
        if "tabs" in obj:
            tabs = [_object(t) for t in _split_top(obj["tabs"].strip()[1:-1])]
        screens.append(
            Screen(
                id=_strings(obj["id"])[0],
                label=_strings(obj["label"])[0],
                to=_strings(obj["to"])[0],
                roles=screen_roles,
                homeFor=_strings(obj.get("homeFor", "[]")),
                canonicalFor=_strings(obj["canonicalFor"])[0] if "canonicalFor" in obj else None,
                under=_strings(obj["under"])[0] if "under" in obj else None,
                openedFrom=_strings(obj["openedFrom"])[0] if "openedFrom" in obj else None,
                movedFrom=_strings(obj.get("movedFrom", "[]")),
                tabs=[Tab(id=_strings(t["id"])[0], to=_strings(t["to"])[0]) for t in tabs],
            )
        )
    return screens


def read_map(root: Path = ROOT) -> tuple[list[str], list[Screen]]:
    for rel in (NAV, ROLES):
        if not (root / rel).is_file():
            raise ScreenMapError(f"{rel} doesn't exist. Fix: this repo has no frontend screen map yet.")
    roles = parse_roles((root / ROLES).read_text(encoding="utf-8"))
    return roles, parse_screens((root / NAV).read_text(encoding="utf-8"), roles)


# ---- role_screens.json ----------------------------------------------------------------------------


def role_screens(root: Path = ROOT) -> dict[str, list[str]]:
    """Role -> the ids of the screens it has, in map order."""
    roles, screens = read_map(root)
    return {role: [str(s["id"]) for s in screens if role in s["roles"]] for role in roles}


def role_screens_text(mapping: dict[str, list[str]]) -> str:
    lines = [
        f"  {json.dumps(role, ensure_ascii=False)}: {json.dumps(ids, ensure_ascii=False)}"
        for role, ids in mapping.items()
    ]
    return "{\n" + ",\n".join(lines) + "\n}\n"


def params(to: str) -> list[str]:
    """The `$` parts of an address: `/orders/$orderId` -> ["orderId"]. A screen with one is the page of one thing."""
    return re.findall(r"\$(\w+)", to)


def in_menu(screen: Screen) -> bool:
    """Whether its roles find it in their menu: not a page of one thing, and not one `under` another screen."""
    return screen["under"] is None and not params(screen["to"])


def menu_snapshots(root: Path = ROOT) -> dict[Path, str]:
    """Each role's menu as Playwright writes an aria snapshot: the committed menu roles.spec.ts compares. No menu
    holds a page that is reached from another (`under`)."""
    roles, screens = read_map(root)
    out: dict[Path, str] = {}
    for role in roles:
        lines = ["- list:"]
        for s in screens:
            if role in s["roles"] and in_menu(s):
                lines += [
                    "    - listitem:",
                    f"        - link {json.dumps(s['label'], ensure_ascii=False)}:",
                    f"            - /url: {s['to']}",
                ]
        out[SNAPSHOTS / f"menu.{role}.aria.yml"] = "\n".join(lines) + "\n"
    return out


def write_role_screens(root: Path = ROOT) -> bool:
    """Write the server's copy and each role's menu snapshot; True when any changed."""
    changed = False
    files = {ROLE_SCREENS: role_screens_text(role_screens(root)), **menu_snapshots(root)}
    for rel, text in files.items():
        path = root / rel
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        changed = True
    return changed


def check_role_screens(root: Path = ROOT) -> str | None:
    """None when in step; otherwise the message to show."""
    path = root / ROLE_SCREENS
    if not path.is_file():
        return f"{ROLE_SCREENS} is missing. Fix: run `make api`, which writes it from {NAV}."
    if path.read_text(encoding="utf-8") != role_screens_text(role_screens(root)):
        return f"{ROLE_SCREENS} doesn't match {NAV} (it is written from it, never by hand). Fix: run `make api`."
    for rel, text in menu_snapshots(root).items():
        if not (root / rel).is_file() or (root / rel).read_text(encoding="utf-8") != text:
            return f"{rel} doesn't match {NAV} (a role's menu is written from it, never by hand). Fix: run `make api`."
    return None


# ---- listing what points to a screen ----------------------------------------------------------------


def helper_name(entity: str) -> str:
    """The `links.ts` helper for an entity or a screen's id: count_item, count-item -> countItemLink."""
    first, *rest = re.split(r"[_-]", entity)
    return first + "".join(part.capitalize() for part in rest) + "Link"


def find(name: str, screens: list[Screen]) -> list[Screen]:
    wanted = name.strip().lower()
    return [
        s
        for s in screens
        if wanted
        in {
            str(s["id"]).lower(),
            str(s["label"]).lower(),
            str(s["to"]).strip("/").lower(),
            str(s["canonicalFor"] or "").lower(),
            str(s["canonicalFor"] or "").replace("_", "-").lower(),
        }
    ]


def browser_tests(names: list[str], root: Path = ROOT) -> tuple[str, str]:
    """For `make e2e SCREENS=`: the folder of the browser tests that open every screen, and the pattern that finds the
    ones about these screens by their names."""
    listed = read_map(root)[1]
    wanted: set[str] = set()
    if not names:
        raise ScreenMapError(f"no screen is named. Fix: give ids from {NAV.as_posix()}, with commas between them.")
    for name in names:
        found = find(name, listed) or [s for s in listed if name in {t["id"] for t in s["tabs"]}]  # opened with it
        if not found:
            raise ScreenMapError(
                f"{NAV.as_posix()} has no screen `{name}`. Fix: give ids from it, with commas between them."
            )
        wanted.update(str(s["id"]) for s in found)
    ids = "|".join(re.escape(i) for i in sorted(wanted))
    # The three ways a test there names its screen. The id alone would also find a role, a file or a word of the
    # title (`menu`, `links`) that is written the same.
    return RULE_SPECS, rf"(^| )({ids}) as [^:]+: loads |: ({ids})(,| opens )|: the links on ({ids}) lead "


def uses(root: Path, screen: str, needles: list[str]) -> list[str]:
    """`path:line  text` for each source line that names the screen or holds a needle (not generated code or nav.ts)."""
    found: list[str] = []
    skip = {NAV.as_posix()}
    for path in sorted((root / SOURCES).rglob("*.ts*")):
        rel = path.relative_to(root).as_posix()
        if "/shared/api/" in rel or rel in skip or rel.endswith("routeTree.gen.ts"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # `"orders"` is also a list's cache key or a word in a sentence. It means the screen in src/app, in a line
            # about screens, and in links.ts, where a page that goes leaves its name behind.
            names = rel.endswith("shared/links.ts") or ("/src/app/" in rel and ".test." not in rel)
            if any(n in line for n in needles) or (f'"{screen}"' in line and (names or ABOUT_SCREENS.search(line))):
                found.append(f"{rel}:{number}  {line.strip()}")
    return found


def describe(name: str, root: Path = ROOT) -> str:
    roles, screens = read_map(root)
    hits = find(name, screens)
    if not hits:
        ids = ", ".join(str(s["id"]) for s in screens)
        raise ScreenMapError(
            f"No screen is called {name!r}. Fix: use an id, an entity or a label from the map ({ids})."
        )
    out: list[str] = []
    for s in hits:
        out.append(f'Screen {s["id"]}: "{s["label"]}" at {s["to"]}')
        out.append(
            f"  roles: {', '.join(map(str, s['roles']))}  (menus, breadcrumbs and route guards are built from the map)"
        )
        if s["under"]:
            kind = "the page of one thing" if params(s["to"]) else "in no menu"
            out.append(f"  {kind}, reached from {s['under']} (its breadcrumb leads back there)")
        if s["openedFrom"]:
            out.append(f"  opened from outside the app's pages: {s['openedFrom']}")
        if s["movedFrom"]:
            out.append(f"  old addresses that lead here: {', '.join(s['movedFrom'])}")
        if s["homeFor"]:
            out.append(f"  home screen for: {', '.join(map(str, s['homeFor']))}")
        helper = helper_name(str(s["canonicalFor"] or s["id"]))
        link = f"{helper}({', '.join(params(s['to']))})"
        if s["canonicalFor"]:
            out.append(f"  the one page for {s['canonicalFor']}: link to it with {link}")
        elif not in_menu(s):
            out.append(f"  link to it with {link}")
        for tab in s["tabs"]:
            out.append(f"  tab {tab['id']} at {tab['to']}")
        for child in screens:
            if child["under"] == s["id"]:
                out.append(f'  page under it: {child["id"]} ("{child["label"]}") at {child["to"]}')
        needles = [f'"{s["to"]}"']
        if s["canonicalFor"] or not in_menu(s):
            needles.append(f"{helper}(")
        pointing = uses(root, str(s["id"]), needles)
        out.append("  points to it from:" if pointing else "  nothing outside the map points to it")
        out.extend(f"    {line}" for line in pointing)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="The screen map: what points to a screen, and the server's copy of it."
    )
    parser.add_argument("name", nargs="?", help="a screen id, entity or label")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write-role-screens", action="store_true", help="write role_screens.json from nav.ts")
    group.add_argument("--check-role-screens", action="store_true", help="exit 1 if role_screens.json is out of step")
    args = parser.parse_args(argv)
    try:
        if args.write_role_screens:
            print(f"{ROLE_SCREENS}: {'written' if write_role_screens() else 'already up to date'}")
        elif args.check_role_screens:
            problem = check_role_screens()
            if problem:
                print(problem, file=sys.stderr)
                return 1
        elif args.name:
            print(describe(args.name))
        else:
            parser.error("give a screen name, or --write-role-screens, or --check-role-screens")
    except ScreenMapError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
