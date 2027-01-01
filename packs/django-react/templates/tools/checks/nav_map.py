"""The screen-map checks (section 05: R-NAV and R-ROLES), both over the one screen map, `frontend/src/app/nav.ts`.

An [[instance]] in tools/checks/nav_map.toml has an `aspect`:

    aspect = "nav"    R-NAV: every screen is in the map and the reverse. Every screen and tab path has a route
                      file, and every route file a screen or tab; ids and paths are unique; every role has
                      one home screen it has; one screen per entity, and an entity for every canonical
                      screen; every screen is some role's; a page no menu shows (`/orders/$orderId`, or
                      `/orders/new` when it has `under`) names the screen it is reached from, shares a role with it,
                      and people can get to it: from what everyone gets (the shell, the public pages, the screens in
                      a menu), through the link helpers that the files of each page use, or from outside
                      (`openedFrom`); an old address that leads to a screen (`movedFrom`) is no page now, is
                      named once and has the same `$` parts as the new one; every link helper goes to a page and
                      is used; every file of src/features and src/shared is some page's; a route file with
                      others under it shows them (`<Outlet />`);
                      the menu and the tabs are built from the map (menuFor, `.tabs`); the manifest test
                      nav.test.ts is still there. And nothing else writes a screen's path or label: a string
                      that is a screen's path (or starts with it)
                      outside nav.ts and links.ts, and a screen's label written as a link's text or name, a
                      page heading (h1) or a `label:`/`title:` of a hand-made item, are refused, since that is
                      how a renamed screen leaves stale links and labels behind. A lazy half alone
                      (`x.lazy.tsx` with no `x.tsx`) is a route too: the router makes one from it.
    aspect = "roles"  R-ROLES: each screen names its roles (known ones, each once); the server's copy
                      (role_screens.json) is the map's, and the backend's Role enum is the frontend's; each
                      role's committed menu snapshot is what the map gives it; each route's `beforeLoad`
                      returns `requireScreen` for the screen that owns its path (the paths in `public_routes`
                      are open); and every route of the API is closed by default: no `auth=None` outside the
                      `public_api` functions and what a decision of the owner's opens to
                      anyone, only `require_screen("<a screen of the map>")` or `require_role(...)` where it
                      narrows, and no Django URL outside `django_urls`.

`public_routes` (frontend paths that are not screens), `public_api` (functions that may be open) and
`django_urls` (what urls.py may name) are the exceptions; a change to one is the owner's decision. The
live half (the menu in a browser, every API route as every role) is frontend/e2e/rules/roles.spec.ts and
backend/tests/rules/test_api_roles.py. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections.abc import Container
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import checklib
import uilib
from report import Violation

CAPABILITY = "nav-map"
ASPECTS = ("nav", "roles")
MENU, TABS = "frontend/src/app/shell/Menu.tsx", "frontend/src/app/shell/Tabs.tsx"
NAV_TEST = "frontend/src/app/nav.test.ts"
SNAPSHOTS = "frontend/e2e/rules/__snapshots__"
ROLES_PY = "backend/modules/accounts/roles.py"
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "api_operation"}
APIS, ROUTERS = ("NinjaAPI", "NinjaExtraAPI"), ("Router",)
GUARDS = ("require_screen", "require_role")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if instance.get("aspect") not in ASPECTS:
        raise checklib.DataError(f'{where}: aspect must be "nav" or "roles". Fix: set it.')
    for key in ("public_routes", "public_api", "django_urls"):
        checklib.strings(instance.get(key), f"{where}: {key}")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    out = [uilib.NAV, uilib.ROLES, f"{uilib.ROUTES}/**"]
    if instance["aspect"] == "nav":
        return [*out, MENU, TABS, NAV_TEST]
    return [*out, uilib.ROLE_SCREENS, ROLES_PY, "backend/**/*.py"]


def snapshot_text(screens: list[Any]) -> str:
    """A role's menu as Playwright's aria snapshot writes it (tools/screens.py writes the same text)."""
    lines = ["- list:"]
    for s in screens:
        lines += [
            "    - listitem:",
            f"        - link {json.dumps(s.label, ensure_ascii=False)}:",
            f"            - /url: {s.to}",
        ]
    return "\n".join(lines) + "\n"


# --- R-NAV ----------------------------------------------------------------------------------------------------


def routes_of(root: Path, universe: list[str]) -> list[uilib.Route]:
    """The routes, one per path: a `x.lazy.tsx` beside `x.tsx` is only the lazy half of that route, but alone it
    is the route (the router makes one from it, with nothing in `beforeLoad`)."""
    return uilib.routes(root, universe)


def check_nav(instance: dict[str, Any], root: Path, universe: list[str], scoped: list[str] | None) -> list[Violation]:
    found: list[Violation] = []

    def add(path: str, line: int | None, what: str, fix: str) -> None:
        found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix))

    mapped = uilib.read_map(root)
    exempt = set(checklib.strings(instance.get("public_routes"), "public_routes"))
    routes = routes_of(root, universe)
    by_path = {uilib.address(r.path) for r in routes if r.path and not uilib.layout_only(r.path)}

    # Every screen and tab has a route (the map side).
    seen_ids: dict[str, int] = {}
    seen_to: dict[str, str] = {}
    for s in mapped.screens:
        if s.id in seen_ids:
            add(uilib.NAV, s.line, f"the screen id `{s.id}` is used twice", "give each screen its own id")
        seen_ids[s.id] = s.line
        places = [(s.to, f"screen `{s.id}`")] + [
            (str(t.get("to", "")), f"tab `{t.get('id', '?')}` of `{s.id}`") for t in s.tabs
        ]
        for to, who in places:
            if not to.startswith("/"):
                add(
                    uilib.NAV,
                    s.line,
                    f"{who} goes to `{to}`, which isn't a path",
                    "write the path from the root: /orders",
                )
            elif uilib.normal(to) in seen_to and seen_to[uilib.normal(to)] != who:
                add(
                    uilib.NAV,
                    s.line,
                    f"{who} and {seen_to[uilib.normal(to)]} share the path `{to}`",
                    "give each its own page",
                )
            seen_to.setdefault(uilib.normal(to), who)
            if uilib.normal(to) not in by_path:
                add(
                    uilib.NAV,
                    s.line,
                    f"{who} has no route: nothing in {uilib.ROUTES}/ makes `{to}`",
                    "add the route (`make new-screen` writes both), or remove the screen from the map",
                )
    # Every route has a screen or tab (the route side).
    for r in routes:
        if scoped is not None and r.file not in scoped:
            continue
        base = Path(r.file).stem.split(".")[0]
        if r.path is None:
            if not (base in uilib.ROUTE_FILES_EXEMPT and r.file.count("/") == uilib.ROUTES.count("/") + 1):
                add(
                    r.file,
                    1,
                    "a file in the routes folder that makes no route (it has no createFileRoute)",
                    "put components in src/features, or start the file's name with `-` so the router skips it",
                )
            continue
        path = uilib.address(r.path)
        if path in exempt or uilib.layout_only(r.path):
            continue
        if path not in seen_to:
            add(
                r.file,
                r.line,
                f"the route `{r.path}` is in no screen's entry or tabs in nav.ts",
                "add the screen to nav.ts (`make new-screen`; the page of one thing too, with UNDER=<the screen it is "
                "reached from>), or give the route to a screen as a tab, or delete the file if nothing needs the page",
            )
    found += hidden_behind(instance, root, routes, universe, scoped)

    # A route made by hand (createRoute) is outside the route files, so the map never sees it.
    for rel in uilib.ui_files(universe):
        if (
            (scoped is not None and rel not in scoped)
            or not (root / rel).is_file()
            or rel.endswith("/routes/__root.tsx")
        ):
            continue
        code = uilib.code_of(root, rel)
        hand = re.search(r"(?<![\w.])(?:createRoute|createRootRoute|createLazyRoute)\s*\(|\.addChildren\s*\(", code)
        if hand:
            add(
                rel,
                code.count("\n", 0, hand.start()) + 1,
                "a route made by hand (createRoute/addChildren) instead of a file in the routes folder",
                "make the page a route file (`make new-screen`), so the screen map, the menu and the guards all see it",
            )

    # Every role has one home, one page per entity.
    for role in mapped.roles:
        homes = [s for s in mapped.screens if role in s.home_for]
        if len(homes) != 1:
            add(
                uilib.NAV,
                homes[1].line if len(homes) > 1 else 1,
                f"the role `{role}` has {len(homes)} home screens, not one",
                f'give exactly one screen homeFor: ["{role}"]',
            )
        elif role not in homes[0].roles:
            add(
                uilib.NAV,
                homes[0].line,
                f"`{homes[0].id}` is the home of `{role}`, which can't open it",
                "add the role to the screen's roles",
            )
    for s in mapped.screens:
        for role in s.home_for:
            if role not in mapped.roles:
                add(
                    uilib.NAV,
                    s.line,
                    f"`{s.id}` is the home of `{role}`, which isn't a role",
                    "use a role from src/shared/roles.ts",
                )
    canon: dict[str, list[uilib.Screen]] = {}
    for s in mapped.screens:
        if s.canonical_for:
            canon.setdefault(s.canonical_for, []).append(s)
    for entity, owners in canon.items():
        if entity not in mapped.entities:
            add(
                uilib.NAV,
                owners[0].line,
                f"`{owners[0].id}` is the page for `{entity}`, which src/shared/links.ts doesn't list",
                "add the entity and its link helper to links.ts",
            )
        if len(owners) > 1:
            add(
                uilib.NAV,
                owners[1].line,
                f"`{entity}` has {len(owners)} pages ({', '.join(o.id for o in owners)})",
                "one canonical page per entity: link to the first",
            )
    for entity in mapped.entities:
        if entity not in canon:
            add(
                uilib.LINKS,
                1,
                f"`{entity}` has a link helper but no screen is canonicalFor it",
                "give the entity's page canonicalFor, or remove the entity",
            )

    # Every screen is some role's, and can be reached: in a menu, or by a link to the page of one thing.
    for s in mapped.screens:
        if not s.roles:
            add(uilib.NAV, s.line, f"`{s.id}` is no role's, so nobody can reach it", "name the roles that have it")
    for line, what, fix in [*reached_from(mapped), *moved(mapped, {*by_path, *exempt}, exempt)]:
        add(uilib.NAV, line, what, fix)
    for rel, line, what, fix in cannot_be_reached(root, universe, mapped, routes, exempt):
        add(rel, line, what, fix)

    # The menu and the tabs are built from the map.
    for rel, needle, what in ((MENU, r"\bmenuFor\(", "menuFor"), (TABS, r"\.tabs\b", "the screen's tabs")):
        text = (root / rel).read_text(encoding="utf-8", errors="replace") if (root / rel).is_file() else None
        if text is None:
            add(rel, None, "the file is missing, so there may be no menu built from the map", "restore it from git")
        elif not re.search(needle, uilib.strip_comments(text)):
            add(
                rel,
                1,
                f"it no longer reads {what} from the screen map",
                f"build the links from {what} in nav.ts, never by hand",
            )
    if not (root / NAV_TEST).is_file():
        add(
            NAV_TEST,
            None,
            "the manifest test of the screen map is missing",
            "restore it from git; it compares the map with the router",
        )
    found += written_elsewhere(instance, root, universe, scoped, mapped)
    return found


# --- the page of one thing, and what leads to a page ----------------------------------------------------------


def reached_from(mapped: uilib.ScreenMap) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each screen whose `under`, `openedFrom`, `homeFor` or tabs don't fit it."""
    out: list[tuple[int, str, str]] = []
    by_id = {s.id: s for s in mapped.screens}
    for s in mapped.screens:
        parts = uilib.params(s.to)
        for tab in s.tabs:
            to = str(tab.get("to", ""))
            if sorted(uilib.params(to)) != sorted(parts):
                out.append(
                    (
                        s.line,
                        f"the tab `{tab.get('id', '?')}` of `{s.id}` goes to `{to}`, which hasn't the same `$` parts "
                        f"as `{s.to}`, so the tab can't open it",
                        "a page of one thing is a screen of its own, not a tab: "
                        f"`make new-screen NAME=<name> UNDER={s.id} ...`",
                    )
                )
        if s.opened_from is not None and (s.in_menu or not s.opened_from.strip()):
            out.append(
                (
                    s.line,
                    f"`{s.id}` has `openedFrom`, but " + ("it is in the menu" if s.in_menu else "it is empty"),
                    "remove `openedFrom`"
                    if s.in_menu
                    else 'say in words where the page opens from: openedFrom: "the order email"',
                )
            )
        if s.in_menu:
            continue
        if s.home_for:
            out.append(
                (
                    s.line,
                    f"`{s.id}` is the home of {', '.join(s.home_for)}, but no menu shows it"
                    + (" and its address needs a number, so nobody can land on it" if s.detail else ""),
                    "give homeFor to a screen in the menu (no `$` in its address, no `under`)",
                )
            )
        parent = by_id.get(s.under or "")
        if parent is None:
            out.append(
                (
                    s.line,
                    f"`{s.id}` is the page of one thing (`{s.to}`), and "
                    + (f"its `under` names `{s.under}`, which isn't a screen" if s.under else "it has no `under`"),
                    'write under: "<the id of the screen it is reached from>", which its breadcrumb leads back to',
                )
            )
            continue
        if s.roles and parent.roles and not set(s.roles) & set(parent.roles):
            out.append(
                (
                    s.line,
                    f"`{s.id}` is for {', '.join(s.roles)}, and `{parent.id}`, which it is under, is for "
                    f"{', '.join(parent.roles)}, so nobody who opens one can open the other",
                    "name a screen in `under` that its roles have, or give both a role in common",
                )
            )
        missing = [p for p in uilib.params(parent.to) if p not in parts]
        if missing:
            out.append(
                (
                    s.line,
                    f"`{s.id}` is under `{parent.id}` (`{parent.to}`), but `{s.to}` doesn't say which one, so its "
                    "breadcrumb can't lead back",
                    f"put {', '.join(f'${p}' for p in missing)} in its address, or name another screen in `under`",
                )
            )
        trail, at = [s.id], parent
        while at.under in by_id and at.id not in trail:
            trail.append(at.id)
            at = by_id[at.under]
        if at.id in trail:
            out.append(
                (
                    s.line,
                    f"`{s.id}` is under itself ({' > '.join([*trail, at.id])}), so no menu leads to it",
                    "name the screen in a menu that it is reached from",
                )
            )
    return out


def moved(mapped: uilib.ScreenMap, live: set[str], public: set[str]) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each old address (`movedFrom`) that can't lead to its screen. The name of a `$` part
    doesn't tell two addresses apart: `/stock/$id` is `/stock/$productId`."""

    def shape(path: str) -> str:
        return re.sub(r"\$\w*", "$", uilib.normal(path))

    now = {shape(p): p for p in live}
    claimed: dict[str, str] = {}
    out: list[tuple[int, str, str]] = []
    for s in mapped.screens:
        for old in s.moved_from:
            at = shape(old)
            if not old.startswith("/") or re.search(r"[?#%\s]", old):
                what, fix = "isn't an address", 'write it as it was, from the root: movedFrom: ["/stock"]'
            elif at in now:
                what = f"is a page now (`{now[at]}`), so nobody is sent on from it"
                fix = "take it out of `movedFrom`, or delete the old page: its route file, its screen and its helper"
            elif taken := next((p for p in sorted(public) if re.fullmatch(at.replace("$", "[^/]+"), p)), None):
                what = f"fits `{taken}` too, a page anyone opens, so nobody could open that one"
                fix = "leave it out: an old address that is only a `$` at that place can't be told apart"
            elif at in claimed:
                what = f"is in `movedFrom` of `{claimed[at]}` already"
                fix = "leave it at the one screen it leads to"
            elif sorted(uilib.params(old)) != sorted(uilib.params(s.to)):
                what = f"hasn't the same `$` parts as `{s.to}`, so it can't say which one to open"
                fix = (
                    "give its parts the names they have in the new address, or put it at the screen that has the "
                    "same ones"
                )
            else:
                claimed[at] = s.id
                continue
            out.append((s.line, f"the old address `{old}` of `{s.id}` {what}", fix))
    return out


# --- what people can get to -----------------------------------------------------------------------------------

MANIFEST = ".rekha/manifest.json"
FEATURES, SHARED = "frontend/src/features/", "frontend/src/shared/"


@dataclass
class Walk:
    """What a person can get to by clicking, and what is there that nobody can. It starts from what everyone gets
    (main.tsx, the root route with the shell, the public pages, each screen in a menu) and what opens from outside
    (`openedFrom`), follows the imports of each page's route file, and opens the pages that the link helpers used
    in those files go to, until nothing is added."""

    opened: set[str]  # the addresses it got to
    uses: dict[str, set[str]]  # file -> the link helpers it uses, whether or not anyone sees it
    pages: dict[str, list[str]]  # file -> the screens nobody can get to whose page holds it
    left_over: list[str]  # files of src/features and src/shared that no route or entry file imports


def helpers_used(fact: dict[str, Any], rel: str, names: set[str], universe: set[str]) -> set[str]:
    """The link helpers a file uses in its code: imported and used, not only imported or named in a text."""
    if "words" in fact:
        return names & fact["words"]
    refs, out = fact["refs"], set()
    for imp in fact["imports"]:
        if imp.get("type") or not imp["source"].startswith("."):
            continue
        for n in imp["names"]:
            if imp.get("from"):  # passed on: under the same name it counts where that is used, else here
                out |= {n["imported"]} & names if n["local"] != n["imported"] else set()
            elif n["local"] in refs:
                whole = n["imported"] == "*" and uilib.resolve(rel, imp["source"], universe) == uilib.LINKS
                out |= names & set(fact["members"]) if whole else names & {n["imported"]}
    return out


def entry_files(root: Path, ui: set[str]) -> list[str]:
    """What the browser starts: the scripts index.html names."""
    page = root / "frontend" / "index.html"
    text = page.read_text(encoding="utf-8", errors="replace") if page.is_file() else ""
    named = ["frontend" + s for s in re.findall(r"""<script[^>]*\bsrc=["'](/src/[^"']+)""", text)]
    return [f for f in dict.fromkeys(["frontend/src/main.tsx", *named]) if f in ui]


def walk(
    root: Path,
    universe: list[str],
    mapped: uilib.ScreenMap,
    routes: list[uilib.Route],
    exempt: set[str],
    helpers: list[Helper],
) -> Walk:
    ui = {f for f in uilib.ui_files(universe) if (root / f).is_file()}
    by_file = uilib.link_facts(root, sorted(ui))
    names = {h.name for h in helpers}
    uses = {f: helpers_used(by_file[f], f, names, ui) for f in ui if f != uilib.LINKS}
    goes_to: dict[str, set[str]] = {}
    for h in helpers:
        goes_to.setdefault(h.name, set()).add(h.to)
    owner = owners(mapped)
    by_id = {s.id: s for s in mapped.screens}
    stems = {uilib.stem(r.file): r for r in routes}

    def files_of(address: str) -> list[str]:
        """The route files that make the page at an address, with the frames around it."""
        own = [r for r in routes if r.path and uilib.address(r.path) == address]
        around = [f for s, f in stems.items() if any(uilib.stem(r.file).startswith(s + ".") for r in own)]
        return [part for r in (*own, *around) for part in r.parts]

    opened: set[str] = set()
    seen: dict[str, None] = {}
    todo = [
        uilib.normal(s.to) for s in mapped.screens if s.opened_from or (s.in_menu and s.roles)
    ]  # the menu of any role
    always = [r for r in routes if r.path is None or uilib.layout_only(r.path) or uilib.address(r.path) in exempt]
    start = [*entry_files(root, ui), *(part for r in always for part in r.parts)]
    while start or todo:
        before = len(seen)
        for f in start:
            if f not in seen:
                seen[f] = None
                uilib.follow([f], seen, ui, by_file, types=False)
        start = []
        for f in list(seen)[before:]:
            todo += [to for name in uses.get(f, ()) for to in goes_to[name]]
        while todo:
            address = todo.pop()
            if address in opened:
                continue
            opened.add(address)
            start += files_of(address)
            screen = owner.get(address)
            if screen:  # its tabs are links on it, and its breadcrumb leads back to what it is under
                todo += [uilib.normal(to) for to in (screen.to, *(str(t.get("to", "")) for t in screen.tabs))]
                if screen.under in by_id:
                    todo.append(uilib.normal(by_id[screen.under].to))

    pages: dict[str, list[str]] = {}
    for s in mapped.screens:
        if uilib.normal(s.to) not in opened:
            own = dict.fromkeys(files_of(uilib.normal(s.to)))
            uilib.follow(list(own), own, ui, by_file, types=False)
            for f in own:
                pages.setdefault(f, []).append(s.id)
    everything = dict.fromkeys([*entry_files(root, ui), *(part for r in routes for part in r.parts)])
    uilib.follow(list(everything), everything, ui, by_file)
    written_by_rekha = manifest_files(root)
    left = [
        f
        for f in sorted(ui - set(everything))
        if f.startswith(FEATURES) or (f.startswith(SHARED) and f not in written_by_rekha)
    ]
    return Walk(opened, uses, pages, left)


def manifest_files(root: Path) -> set[str]:
    """The files Rekha wrote: a shared part it gives every app (the dialog, the table) may wait for its first use."""
    try:
        return set(json.loads((root / MANIFEST).read_text(encoding="utf-8"))["files"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def owners(mapped: uilib.ScreenMap) -> dict[str, uilib.Screen]:
    """address -> the screen it belongs to, tabs included."""
    out = {uilib.normal(str(t.get("to", ""))): s for s in mapped.screens for t in s.tabs}
    return out | {uilib.normal(s.to): s for s in mapped.screens}


def short(rel: str) -> str:
    return rel.removeprefix("frontend/")


def cannot_be_reached(
    root: Path, universe: list[str], mapped: uilib.ScreenMap, routes: list[uilib.Route], exempt: set[str]
) -> list[tuple[str, int, str, str]]:
    """(file, line, what, fix) for each page nobody can get to, each link helper that goes to no page or that nothing
    uses, and each file no page shows. A helper named for its screen's entity may wait for its first use when the
    page is reached without it, in a menu or from outside: `make new-screen` has just written it."""
    helpers = link_helpers(root)
    seen = walk(root, universe, mapped, routes, exempt, helpers)
    called = {name for names in seen.uses.values() for name in names}
    for _ in helpers:  # one that calls another: orderLink is used when a used openOrderLink calls it
        called |= {c for h in helpers if h.name in called for c in h.calls}
    owner = owners(mapped)
    out: list[tuple[str, int, str, str]] = []
    for s in mapped.screens:
        at = uilib.normal(s.to)
        if s.in_menu or at in seen.opened:
            continue
        own = [h for h in helpers if h.to == at]
        link = next((h.name for h in own if not h.calls), helper_name(s.canonical_for or s.id))
        only = where_linked(s, own, seen, called)
        what = f"`{s.id}` (`{s.to}`) is in no menu, and " + (only or "no page links to it") + ", so nobody can reach it"
        args = ", ".join(uilib.params(s.to))
        fix = (
            ("" if own else f"add the helper `{link}` to src/shared/links.ts, and ")
            + f"link to it on a page people get to (`{s.under or 'its list'}`): <Link {{...{link}({args})}}>. "
            'If it opens from outside the app, say where in nav.ts: openedFrom: "the order email". If nobody needs '
            "the page any more, remove the screen, its route file, its helper and its feature folder"
        )
        out.append((uilib.NAV, s.line, what, fix))
    told: set[str] = set()
    for h in helpers:
        screen = owner.get(h.to)
        if screen is None:
            if h.to not in exempt:
                out.append(
                    (
                        uilib.LINKS,
                        h.line,
                        f"`{h.name}` goes to `{h.to}`, which is no screen or tab in nav.ts",
                        "remove the helper and what still uses it, or add the screen (`make new-screen`)",
                    )
                )
            continue
        if h.name in called or h.name in told or (h.to not in seen.opened and not h.calls):
            continue  # used, or said above: nobody can reach its page
        if screen.in_menu and screen.canonical_for and h.name == helper_name(screen.canonical_for):
            continue
        if screen.opened_from and h.name == helper_name(screen.canonical_for or screen.id):
            continue  # the scaffold wrote it, and nothing in the app needs it
        told.add(h.name)
        out.append(
            (
                uilib.LINKS,
                h.line,
                f"nothing uses `{h.name}`, so it is left over",
                "remove it, or link to the page with it",
            )
        )
    return out + leftovers(root, universe, seen.left_over)


def where_linked(s: uilib.Screen, own: list[Helper], seen: Walk, called: set[str]) -> str | None:
    """Where the links to a page nobody can reach are, in words; None when there is none."""
    names = {h.name for h in own}
    files = sorted(f for f, used in seen.uses.items() if used & names)
    if not files:
        waiting = [h.name for h in own if h.calls and h.name not in called]
        return f"only `{waiting[0]}` in links.ts leads to it, which nothing uses" if waiting else None
    first = files[0]
    if len(files) == 1:
        start = f"the only link to it is in {short(first)}"
    else:
        start = f"the links to it are in {', '.join(short(f) for f in files[:3])}{' and more' if files[3:] else ''}"
    pages = list(dict.fromkeys(p for f in files for p in seen.pages.get(f, [])))
    others = [p for p in pages if p != s.id]
    if not pages:
        return f"{start}, which no page shows"
    if not others:
        return f"{start}, on the page itself"
    return f"{start}, on {', '.join(f'`{p}`' for p in others)}, which nobody can reach either"


def leftovers(root: Path, universe: list[str], files: list[str]) -> list[tuple[str, int, str, str]]:
    """One line for a feature folder that no page uses at all, else one for each file."""
    out: list[tuple[str, int, str, str]] = []
    left = set(files)
    advice = "or use it on a page. What only tests need goes in src/test/"
    folders: dict[str, list[str]] = {}
    for f in uilib.ui_files(universe):
        if f.startswith(FEATURES) and f.count("/") > FEATURES.count("/") and (root / f).is_file():
            folders.setdefault("/".join(f.split("/")[:4]), []).append(f)
    for folder, inside in folders.items():
        if set(inside) <= left:
            left -= set(inside)
            view = next((f for f in inside if f.endswith("/View.tsx")), inside[0])
            out.append(
                (
                    view,
                    1,
                    f"no page uses anything in {short(folder)}/, so the folder is left over",
                    f"delete the folder with its tests, {advice}",
                )
            )
    for f in sorted(left):
        out.append((f, 1, "no page uses this file, so it is left over", f"delete it with its test, {advice}"))
    return out


def hidden_behind(
    instance: dict[str, Any], root: Path, routes: list[uilib.Route], universe: list[str], scoped: list[str] | None
) -> list[Violation]:
    """A route file with others under it (`orders.tsx` beside `orders.$orderId.tsx`) is the frame around them: when
    it has no `<Outlet />`, the address of an order shows the list."""
    everything = set(universe)
    stems = {uilib.stem(r.file): r.file for r in routes if r.path}
    found: list[Violation] = []
    for r in routes:
        own = uilib.stem(r.file)
        under = sorted(f for s, f in stems.items() if s.startswith(own + "."))
        if r.path is None or not under or (scoped is not None and not {r.file, *under} & set(scoped)):
            continue
        if uilib.shows_pages_under(root, r.parts, everything):
            continue
        base = Path(r.file)
        found.append(
            Violation(
                instance["rule"],
                r.file,
                r.line,
                f"{instance['message']}: `{base.name}` is the frame around {', '.join(Path(f).name for f in under)}, "
                "and it has no <Outlet />, so their addresses show this page instead",
                f'rename it to {base.stem}.index{base.suffix} with createFileRoute("{uilib.normal(r.path)}/"), so it '
                "is a page of its own; or, when it should stay around them, put <Outlet /> where they go",
            )
        )
    return found


# --- nothing else writes a screen's path or label -------------------------------------------------------------

LINKISH = ("Link", "NavLink", "a")
NAMING_ATTRS = ("aria-label", "title")
NAMING_PROPS = ("label", "title")
TOP_LEVEL = re.compile(r"^(export\s+)?(?:async\s+)?(?:function|const)\s+(\w+)", re.M)
ADDRESS = re.compile(r"([\"'`])(/(?:(?!\$\{|\1)[^\n])*)\1")


def fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def helper_name(entity: str) -> str:
    """The link helper of an entity or a screen id: `count_item` -> `countItemLink` (tools/screens.py says the same)."""
    first, *rest = re.split(r"[_-]", entity)
    return first + "".join(part.capitalize() for part in rest) + "Link"


@dataclass
class Helper:
    name: str
    to: str
    line: int
    calls: set[str]  # the other helpers it calls, when it has no address of its own


def link_helpers(root: Path) -> list[Helper]:
    """Each function links.ts exports with the addresses written in it (`orderLink`, `/orders/$orderId`), however it
    is written: any text in it that starts with `/` is one. One that calls another goes where that one goes. One that
    puts its address together (`homeLink`) isn't here."""
    path = root / uilib.LINKS
    text = uilib.strip_comments(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else ""
    starts = list(TOP_LEVEL.finditer(text))
    bodies: dict[str, str] = {}
    for m, after in zip(starts, [*starts[1:], None], strict=True):
        bodies[m.group(2)] = text[m.end() : after.start() if after else len(text)]
    direct = {n: [uilib.normal(g.group(2)) for g in ADDRESS.finditer(b)] for n, b in bodies.items()}
    calls = {n: {o for o in bodies if o != n and re.search(rf"\b{re.escape(o)}\b", b)} for n, b in bodies.items()}

    def goes_to(name: str, seen: tuple[str, ...] = ()) -> list[str]:
        further = [to for o in sorted(calls[name]) if o not in seen for to in goes_to(o, (*seen, name))]
        return list(dict.fromkeys(direct[name] + further))

    exported = {m.group(2) for m in starts if m.group(1)}
    return [
        Helper(m.group(2), to, text.count("\n", 0, m.start()) + 1, calls[m.group(2)] & exported)
        for m in starts
        if m.group(1)
        for to in goes_to(m.group(2))
    ]


def helper_for(text: str, page: str, helpers: list[Helper]) -> str | None:
    """The helper for a path written by hand: `/orders/` (the start of a template) is the page of one order."""
    at = uilib.normal(text)
    one = [h.name for h in helpers if h.to == at] or [h.name for h in helpers if h.to.startswith(at + "/$")]
    named = one if text != page else []
    return next(iter(named or [h.name for h in helpers if h.to == page]), None)


def written_elsewhere(
    instance: dict[str, Any],
    root: Path,
    universe: list[str],
    scoped: list[str] | None,
    mapped: uilib.ScreenMap,
) -> list[Violation]:
    """A screen's path or label written outside nav.ts (and, for paths, links.ts): the pilot's stale links and
    labels came from exactly this. Paths are found in the strings; labels where they name a place: a link's text
    or name, a page heading, or a hand-made menu item's `label:`/`title:`."""
    found: list[Violation] = []
    seen: set[tuple[str, int, str]] = set()

    def add(path: str, line: int, what: str, fix: str) -> None:
        if (path, line, what) not in seen:
            seen.add((path, line, what))
            found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix))

    paths: dict[str, str] = {}
    labels: dict[str, list[str]] = {}
    # A page no menu shows is often called what it holds ("Order"): only a link or a heading that says just that.
    common = {fold(s.label) for s in mapped.screens if not s.in_menu}
    common -= {fold(s.label) for s in mapped.screens if s.in_menu}
    for s in mapped.screens:
        paths.setdefault(uilib.normal(s.to), s.id)
        labels.setdefault(fold(s.label), []).append(s.id)
        for tab in s.tabs:
            to, label = str(tab.get("to", "")), str(tab.get("label", ""))
            who = f"{s.id}, tab {tab.get('id', '?')}"
            if to.startswith("/"):
                paths.setdefault(uilib.normal(to), who)
            if label.strip():
                labels.setdefault(fold(label), []).append(who)
    paths = {p: who for p, who in paths.items() if p != "/"}
    helpers = link_helpers(root)
    # A route file names its own path in createFileRoute (or createLazyFileRoute, in a lazy half).
    own = {
        r.file: uilib.address(r.path)
        for r in (uilib.read_route(root, f) for f in uilib.route_files(universe) if (root / f).is_file())
        if r.path
    }
    # Which files to read closely (with Node): a label in a naming attribute or property, as JSX text, or as a
    # string in braces. Anything else (`kind: "home"`) can't be one of the places a label is refused.
    words = "|".join(re.escape(" ".join(label.split())).replace(r"\ ", r"\s+") for label in labels)
    maybe_label = (
        re.compile(
            rf"(?:\b(?:label|title|aria-label)\s*[:=]\s*\{{?\s*|\{{\s*)([\"'`])\s*(?:{words})\s*\1|>\s*(?:{words})\s*[<{{]",
            re.IGNORECASE,
        )
        if words
        else None
    )

    candidates = [
        f
        for f in uilib.ui_files(universe)
        if f not in (uilib.NAV, uilib.LINKS) and (scoped is None or f in scoped) and (root / f).is_file()
    ]
    need_facts: list[str] = []
    for rel in candidates:
        code = uilib.code_of(root, rel)
        if any(p in code for p in paths):
            for value, line in uilib.string_literals(code):
                text = value.strip()
                for p, who in paths.items():
                    if (text == p or text.startswith((p + "/", p + "?", p + "#"))) and uilib.normal(text) != own.get(
                        rel
                    ):
                        helper = helper_for(text, p, helpers)
                        add(
                            rel,
                            line,
                            f"the path `{text}` of the screen `{who}` is written here; a screen's path is written "
                            "only in nav.ts and src/shared/links.ts",
                            f"use {helper}(...) from src/shared/links.ts"
                            if helper
                            else "add a helper for it to src/shared/links.ts and use that (or read `to` from nav.ts)",
                        )
                        break
        if maybe_label is not None and maybe_label.search(code):
            need_facts.append(rel)

    for rel, fact in uilib.facts(root, need_facts).items():
        hits: list[tuple[int, str, str]] = []
        for el in fact["jsx"]:
            attrs = el["attrs"]
            linkish = el["name"] in LINKISH or "to" in attrs or "href" in attrs
            if (linkish or el["name"] == "h1") and fold(el.get("text", "")) in labels:
                hits.append((el["line"], el["text"], "a link's text" if linkish else "the page heading"))
            if linkish:
                for name in NAMING_ATTRS:
                    a = attrs.get(name)
                    if a and a["kind"] == "str" and fold(a["value"]) in labels.keys() - common:
                        hits.append((el["line"], a["value"], f"a link's {name}"))
        for prop in fact.get("props", []):
            if prop["key"] in NAMING_PROPS and fold(prop["value"]) in labels.keys() - common:
                hits.append((prop["line"], prop["value"], f"a hand-made item's `{prop['key']}`"))
        for line, text, where in hits:
            ids = labels[fold(text)]
            read = f'screenById("{ids[0].split(",")[0]}")?.label'
            add(
                rel,
                line,
                f"the label `{' '.join(text.split())}` of `{', '.join(ids)}` is written here as {where}, so renaming "
                "the screen in nav.ts leaves it stale",
                (
                    f"pass it in from the route file, which reads it from the map ({read}; src/features and "
                    "src/shared can't), "
                    if rel.startswith((FEATURES, SHARED))
                    else f"read it from the map: {read} (the menu, tabs and breadcrumbs already do), "
                )
                + "or word it so it isn't only the screen's name",
            )
    return found


# --- R-ROLES --------------------------------------------------------------------------------------------------


def backend_roles(root: Path) -> list[str] | None:
    path = root / ROLES_PY
    if not path.is_file():
        return None
    tree = checklib.parse(path.read_text(encoding="utf-8"))
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Role":
            return [
                n.value.value
                for n in node.body
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
            ]
    return None


def guard_problem(route: uilib.Route, text: str, screen_ids: dict[str, str], owner: str | None) -> str | None:
    """Why a route's guard isn't one, or None."""
    code = uilib.strip_comments(text)
    if route.lazy:
        return (
            "it is a lazy half with no route file beside it, and a lazy half can't hold a `beforeLoad`, "
            "so any signed-in role can open it"
        )
    if not route.guards:
        return "no `requireScreen(...)` in its `beforeLoad`, so any signed-in role can open it"
    if not re.search(r"(?:=>|\breturn|\bawait)\s*requireScreen\(", code):
        return "`requireScreen(...)` is called but its answer is dropped, so it never sends anyone away"
    if "beforeLoad" not in code:
        return "`requireScreen(...)` isn't in a `beforeLoad`, so it never runs before the page"
    for guard in route.guards:
        if guard not in screen_ids:
            return f"`requireScreen` names `{guard}`, which isn't a screen id in nav.ts"
    if owner is not None and owner not in route.guards:
        return f"it guards `{', '.join(route.guards)}`, but `{route.path}` belongs to the screen `{owner}`"
    return None


def check_frontend_roles(
    instance: dict[str, Any], root: Path, universe: list[str], scoped: list[str] | None
) -> list[Violation]:
    found: list[Violation] = []

    def add(path: str, line: int | None, what: str, fix: str) -> None:
        found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix))

    mapped = uilib.read_map(root)
    for s in mapped.screens:
        if not s.roles:
            add(
                uilib.NAV, s.line, f"the screen `{s.id}` names no roles", "add roles: [...] with the roles that have it"
            )
        for role in s.roles:
            if role not in mapped.roles:
                add(
                    uilib.NAV,
                    s.line,
                    f"`{s.id}` names `{role}`, which isn't a role",
                    "use the roles in src/shared/roles.ts",
                )
        if len(set(s.roles)) != len(s.roles):
            add(uilib.NAV, s.line, f"`{s.id}` names a role twice", "list each role once")

    # The server's copy is the map's.
    expected = {role: [s.id for s in mapped.screens if role in s.roles] for role in mapped.roles}
    served_path = root / uilib.ROLE_SCREENS
    if not served_path.is_file():
        add(
            uilib.ROLE_SCREENS,
            None,
            "the server's copy of the screen map is missing",
            "run `make api`, which writes it from nav.ts",
        )
    else:
        try:
            served = json.loads(served_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            served = None
        if not isinstance(served, dict):
            add(uilib.ROLE_SCREENS, 1, "the server's copy of the screen map isn't a JSON object", "run `make api`")
        else:
            for role in sorted(set(expected) | set(served)):
                if served.get(role) != expected.get(role):
                    add(
                        uilib.ROLE_SCREENS,
                        1,
                        f"the server and the menu disagree for `{role}`: the menu shows {expected.get(role)}, "
                        f"the server lets it use {served.get(role)}",
                        "run `make api`, which writes role_screens.json from nav.ts; never edit it by hand",
                    )
    backend = backend_roles(root)
    if backend is not None and sorted(backend) != sorted(mapped.roles):
        add(
            ROLES_PY,
            1,
            f"the backend's roles {backend} aren't the frontend's {mapped.roles}",
            "keep Role in roles.py and `roles` in src/shared/roles.ts the same",
        )

    # Each role's committed menu.
    for role in mapped.roles:
        rel = f"{SNAPSHOTS}/menu.{role}.aria.yml"
        want = snapshot_text([s for s in mapped.screens if role in s.roles and s.in_menu])
        if not (root / rel).is_file():
            add(rel, None, f"no menu snapshot for `{role}`", "run `make api`, which writes one per role from nav.ts")
        elif (root / rel).read_text(encoding="utf-8") != want:
            add(
                rel,
                1,
                f"`{role}`'s menu snapshot isn't what the map gives that role",
                "run `make api`, then look at what changed in the menu",
            )
    known = {f[len(SNAPSHOTS) + 1 :] for f in universe if f.startswith(SNAPSHOTS + "/")}
    for name in sorted(known - {f"menu.{r}.aria.yml" for r in mapped.roles}):
        add(f"{SNAPSHOTS}/{name}", None, "a menu snapshot for no role", "delete it")

    # Each route's guard.
    exempt = set(checklib.strings(instance.get("public_routes"), "public_routes"))
    owners = {uilib.normal(s.to): s.id for s in mapped.screens}
    owners |= {uilib.normal(str(t.get("to", ""))): s.id for s in mapped.screens for t in s.tabs}
    ids = {s.id: s.id for s in mapped.screens}
    for r in routes_of(root, universe):
        if scoped is not None and r.file not in scoped:
            continue
        if r.path is None or uilib.address(r.path) in exempt or uilib.layout_only(r.path):
            continue
        problem = guard_problem(
            r, (root / r.file).read_text(encoding="utf-8", errors="replace"), ids, owners.get(uilib.address(r.path))
        )
        if problem:
            guard = (
                "beforeLoad: ({ context, location }) => "
                'requireScreen(context.queryClient, "<the screen\'s id>", location.href)'
            )
            add(
                r.file,
                r.line,
                f"the route `{r.path}`: {problem}",
                f'add {lazy_partner(r.file)} beside it with createFileRoute("{r.path}") and {guard}'
                if r.lazy
                else f"write {guard}",
            )
    return found


def lazy_partner(rel: str) -> str:
    """`routes/reports.lazy.tsx` -> `reports.tsx`: the route file a lazy half belongs beside."""
    return Path(rel).name.replace(".lazy.", ".")


# --- the API: closed by default ---------------------------------------------------------------------------------


def _name(node: ast.expr) -> str | None:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def _kw(call: ast.Call, name: str) -> ast.keyword | None:
    return next((k for k in call.keywords if k.arg == name), None)


def auth_problem(value: ast.expr, bound: dict[str, ast.expr], screen_ids: set[str], depth: int = 0) -> str | None:
    """Why `auth=` isn't `require_screen(...)` or `require_role(...)` (or a list of them), or None."""
    if isinstance(value, ast.Call) and _name(value.func) in GUARDS:
        if _name(value.func) == "require_screen":
            arg = value.args[0] if value.args else None
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                return "`require_screen` needs the screen id written out as text"
            if arg.value not in screen_ids:
                return f"`require_screen({arg.value!r})` names a screen that isn't in nav.ts"
        elif not value.args and not value.keywords:
            return "`require_role()` names no role"
        return None
    if isinstance(value, ast.List | ast.Tuple) and value.elts:
        for item in value.elts:
            problem = auth_problem(item, bound, screen_ids, depth + 1)
            if problem:
                return problem
        return None
    if isinstance(value, ast.Name) and value.id in bound and depth < 5:
        return auth_problem(bound[value.id], bound, screen_ids, depth + 1)
    if isinstance(value, ast.Constant) and value.value is None:
        return "`auth=None` opens it to anyone, signed in or not"
    return "its `auth=` isn't `require_screen(...)` or `require_role(...)`, so the roles aren't the app's"


def ninja_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The names this file gives `NinjaAPI` and `Router`, with `from ninja import Router as R`."""
    apis, routers = set(APIS), set(ROUTERS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "ninja":
            for alias in node.names:
                if alias.name in APIS:
                    apis.add(alias.asname or alias.name)
                elif alias.name in ROUTERS:
                    routers.add(alias.asname or alias.name)
    return apis, routers


def _operation_id(route: ast.Call) -> str | None:
    """The route's operation id, when it is written out."""
    given = _kw(route, "operation_id")
    value = given.value if given is not None else None
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def opened_by_a_decision(root: Path) -> dict[str, str]:
    """The operation ids a decision of the owner's opens to anyone (tools/decision.py)."""
    tools = str(Path(__file__).resolve().parents[1])
    if tools not in sys.path:
        sys.path.append(tools)
    import decision  # tools/decision.py

    return decision.open_to_anyone(root)


def scan_api(
    text: str, rel: str, screen_ids: set[str], public: set[str], in_config: bool, opened: Container[str] = ()
) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each route or router of this file that isn't closed by the roles."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    apis, routers = ninja_names(tree)
    out: list[tuple[int, str, str]] = []
    fix_auth = (
        "leave `auth=` off (the API's default is a signed-in role) "
        'or narrow it with auth=require_screen("<screen id>")'
    )
    bound: dict[str, ast.expr] = {}
    makers: dict[str, ast.Call] = {}  # name -> the Router(...) or NinjaAPI(...) it holds
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            value = node.value
            if isinstance(value, ast.Call) and _name(value.func) in (*apis, *routers):
                makers[node.targets[0].id] = value
            elif isinstance(value, ast.Call) and _name(value.func) in GUARDS:
                bound[node.targets[0].id] = value
    for name, call in makers.items():
        kind = "NinjaAPI" if _name(call.func) in apis else "Router"
        auth = _kw(call, "auth")
        for k in call.keywords:
            if k.arg == "csrf" and isinstance(k.value, ast.Constant) and k.value.value is False:
                out.append(
                    (
                        call.lineno,
                        f"`{name} = {kind}(csrf=False)` turns off CSRF checks for the session cookie",
                        "remove csrf=False",
                    )
                )
        if kind == "NinjaAPI" and (
            auth is None or not (isinstance(auth.value, ast.Call) and _name(auth.value.func) == "require_role")
        ):
            out.append(
                (
                    call.lineno,
                    f"`{name} = {kind}(...)` isn't closed by default (no `auth=require_role(*Role)`)",
                    "set auth=require_role(*Role) on the API, so a route that forgets `auth=` is still closed",
                )
            )
        elif kind == "Router" and auth is not None:
            problem = auth_problem(auth.value, bound, screen_ids)
            if problem:
                out.append((call.lineno, f"`{name} = Router(auth=...)`: {problem}", fix_auth))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for deco in node.decorator_list:
                if (
                    isinstance(deco, ast.Call)
                    and isinstance(deco.func, ast.Attribute)
                    and deco.func.attr in ROUTE_METHODS
                ):
                    auth = _kw(deco, "auth")
                    if auth is None:
                        continue
                    if isinstance(auth.value, ast.Constant) and auth.value.value is None:
                        if (in_config and node.name in public) or (_operation_id(deco) or "") in opened:
                            continue
                        out.append(
                            (
                                node.lineno,
                                f"the route `{node.name}` has `auth=None`, so anyone can call it, signed in or not",
                                f"{fix_auth}. If it has to be open (an outside service calls it), the owner decides: "
                                "give the route an `operation_id`, then `make decision`, with their words and a "
                                "`- What changed:` that starts with "
                                f"open to anyone: `{_operation_id(deco) or '<operation id>'}`",
                            )
                        )
                        continue
                    problem = auth_problem(auth.value, bound, screen_ids)
                    if problem:
                        out.append((node.lineno, f"the route `{node.name}`: {problem}", fix_auth))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("add_router", "add_api_operation")
        ):
            auth = _kw(node, "auth")
            if auth is not None:
                problem = auth_problem(auth.value, bound, screen_ids)
                if problem:
                    out.append((node.lineno, f"`{node.func.attr}(...)`: {problem}", fix_auth))
    return out


def scan_urls(text: str, allowed: list[str]) -> list[tuple[int, str, str]]:
    """Django URLs outside the API. Each `path(...)` and `re_path(...)` must be one the owner listed."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) in ("path", "re_path", "url") and node.args:
            first = node.args[0]
            route = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
            seen = ast.unparse(node)
            if not any(a in seen for a in allowed):
                out.append(
                    (
                        node.lineno,
                        f"a Django URL `{route or seen[:40]}` that is not the API: the roles don't guard it",
                        "make it a route of the API with `auth=require_screen(...)`, "
                        "or ask the owner to list it in tools/checks/nav_map.toml",
                    )
                )
    return out


def check_api(instance: dict[str, Any], root: Path, universe: list[str], scoped: list[str] | None) -> list[Violation]:
    mapped = uilib.read_map(root)
    ids = {s.id for s in mapped.screens}
    public = set(checklib.strings(instance.get("public_api"), "public_api"))
    django_urls = checklib.strings(instance.get("django_urls"), "django_urls")
    opened = opened_by_a_decision(root)
    found: list[Violation] = []
    for rel in universe:
        if not rel.startswith("backend/") or not rel.endswith(".py") or "/tests/" in rel or "/migrations/" in rel:
            continue
        if scoped is not None and rel not in scoped:
            continue
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if rel.endswith("urls.py"):
            hits = scan_urls(text, django_urls)
        elif re.search(r"\bninja\b|\badd_router\b|\badd_api_operation\b", text):
            hits = scan_api(text, rel, ids, public, rel == "backend/config/api.py", opened)
        else:
            continue
        for line, what, fix in hits:
            found.append(Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", fix))
    return found


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    everything = checklib.checked(checklib.all_files(root))
    universe = sorted({*everything, *(f for f in (files or []) if (root / f).is_file())})
    wide = {uilib.NAV, uilib.ROLES, uilib.LINKS, uilib.ROLE_SCREENS}  # a change here can change every route's result
    whole = files is None or wide & set(files) or any(f.startswith("docs/decisions/") for f in files)
    scoped = None if whole else checklib.checked(files or [])
    found: list[Violation] = []
    for instance in instances:
        if instance["aspect"] == "nav":
            found += check_nav(instance, root, universe, scoped)
        else:
            found += check_frontend_roles(instance, root, universe, scoped)
            found += check_api(instance, root, universe, scoped)
    return found


# --- the planted examples ------------------------------------------------------------------------------------------

ROUTE = (
    'import { createFileRoute } from "@tanstack/react-router";\n\n'
    'export const Route = createFileRoute("/@PATH@")({\n  component: () => null,\n});\n'
)
OPEN_ROUTE = (
    "from ninja import Router\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=None)\ndef planted(request):\n    return {"planted": True}\n'
)
OTHER_AUTH = (
    "from ninja import Router\nfrom ninja.security import HttpBearer\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=HttpBearer())\ndef planted(request):\n    return {"planted": True}\n'
)
UNKNOWN_SCREEN = (
    "from ninja import Router\n\nfrom modules.accounts.api import require_screen\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=require_screen("no-such-screen"))\n'
    'def planted(request):\n    return {"planted": True}\n'
)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """R-NAV: a route no screen has, one more of those under a layout with no address, and a screen's label and path
    written outside the map. R-ROLES: a route with no guard, and API routes anyone, or a foreign
    check, or a screen that doesn't exist, lets in."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    route = f"{uilib.ROUTES}/{tag}.tsx"
    files = {route: ROUTE.replace("@PATH@", tag.replace("_", "-"))}
    if instance["aspect"] == "nav":
        first = uilib.read_map(root).screens[0]
        files[f"{uilib.ROUTES}/_{tag}.page.tsx"] = ROUTE.replace("@PATH@", f"_{tag}/{tag.replace('_', '-')}-page")
        files[f"frontend/src/features/{tag}/written.tsx"] = (
            f"export const Planted = () => <h1>{{{json.dumps(first.label)}}}</h1>;\n"
            f"export const where = {json.dumps(first.to)};\n"
        )
    if instance["aspect"] == "roles":
        files |= {
            f"backend/modules/core/_{tag}_open.py": OPEN_ROUTE,
            f"backend/modules/core/_{tag}_other.py": OTHER_AUTH,
            f"backend/modules/core/_{tag}_screen.py": UNKNOWN_SCREEN,
        }
    return files
