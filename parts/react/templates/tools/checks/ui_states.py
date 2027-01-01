"""The screen-states check (section 05: R-STATES): a screen that shows data handles loading, empty and error.

For each route (`frontend/src/app/routes`), the check follows its imports (the route file and its lazy half
`x.lazy.tsx` if it has one, its feature folder, the shared components, not the shell's guard, the map or the
router) and asks two things:

- Does the screen show data? Yes when what the route reaches calls `useQuery`, `useSuspenseQuery`,
  `useInfiniteQuery`, `useQueries`, `useLoaderData`, `fetch`, has a `loader:`, or imports the generated API
  client (`shared/api`) or `shared/http`. A page that only sends (a form with a mutation and no query) shows none:
  a type, a `...Mutation` or `...QueryKey`, or a client function that isn't a GET is no sign of data.
- Which states does it handle? (On the page of one thing, "empty" is: there is no such thing.)
  A state is handled when the screen renders the shared component for it
  (`LoadingState` or `Skeleton`, `EmptyState`, `ErrorState`, imported from `src/shared/ui`), and, for a
  screen that shows data, reads the query's error and loading (`isError`, `error`, `status`, `isPending`, ...).

A screen that shows data must declare all three states in its `states` entry in nav.ts and handle all three. Any
other screen must handle each state its entry declares, and nothing else is required of it. A route that
shows data but isn't a screen of the map is judged the same way, as a screen that declares nothing.

The live half is frontend/src/app/states.test.tsx: each screen rendered with the server slow, answering an
empty list and answering 500. The [[instance]] in tools/checks/ui_states.toml: `shared_ui`, the component names
for each state, `stop` (files that are the shell's own), `message`, `fix`. Written by Rekha; standard library
only, plus Node (ui_facts.mjs).
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import checklib
import uilib
from report import Violation

CAPABILITY = "ui-states"
STATES = ("loading", "empty", "error")
QUERY_HOOKS = {
    "useQuery",
    "useSuspenseQuery",
    "useInfiniteQuery",
    "useSuspenseInfiniteQuery",
    "useQueries",
    "useSuspenseQueries",
}
ERROR_READS = {"isError", "error", "status", "isLoadingError", "isRefetchError", "failureReason"}
LOADING_READS = {"isPending", "isLoading", "status", "isInitialLoading", "fetchStatus"}
SDK = "frontend/src/shared/api/sdk.gen.ts"
DATA_SOURCES = ("frontend/src/shared/api", "frontend/src/shared/http")
# Packages that fetch: a screen that imports one shows data. The query client's own fetching methods count too.
DATA_PACKAGES = (
    "axios",
    "ky",
    "swr",
    "@apollo/client",
    "urql",
    "@urql/",
    "graphql-request",
    "@trpc/",
    "react-query",
    "got",
)
FETCH_CALLS = {"ensureQueryData", "fetchQuery", "prefetchQuery", "ensureInfiniteQueryData", "fetchInfiniteQuery"}


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    for key in STATES:
        if not checklib.strings(instance.get(key), f"{where}: {key}"):
            raise checklib.DataError(f"{where}: `{key}` names the components that show that state. Fix: set it.")
    for key in ("shared_ui", "stop"):
        checklib.strings(instance.get(key), f"{where}: {key}")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [uilib.NAV, f"{uilib.ROUTES}/**", *checklib.strings(instance.get("shared_ui"), "shared_ui")]


def shared_local_names(
    importer: str, by_file: dict[str, dict[str, Any]], universe: set[str], shared: list[str], seen: tuple[str, ...] = ()
) -> dict[str, str]:
    """local name -> the shared component's own name, for what this file imports from src/shared/ui, directly or
    through a file of the product that re-exports it (followed three files deep)."""
    prefixes = tuple(g.split("*")[0].rstrip("/") + "/" for g in shared)
    out: dict[str, str] = {}
    for imp in by_file.get(importer, {}).get("imports", []):
        target = uilib.target_path(importer, imp["source"])
        if target is None:
            continue
        if target.startswith(prefixes):
            out.update({n["local"]: n["imported"] for n in imp["names"]})
        elif len(seen) < 3:
            file = uilib.resolve(importer, imp["source"], universe)
            if file and file not in seen:
                inner = shared_local_names(file, by_file, universe, shared, (*seen, importer))
                out.update({n["local"]: inner[n["imported"]] for n in imp["names"] if n["imported"] in inner})
    return out


def renders(
    importer: str, by_file: dict[str, dict[str, Any]], names: list[str], shared: list[str], universe: set[str]
) -> bool:
    """Whether the file renders one of `names` as a JSX element, imported from the shared components."""
    local = {k for k, v in shared_local_names(importer, by_file, universe, shared).items() if v in names}
    return any(el["name"] in local for el in by_file[importer]["jsx"])


GENERATED = re.compile(r"^export const (\w+)\b", re.M)


def sending_functions(root: Path) -> set[str]:
    """The generated client's functions that send: each asks with one method (`.post<`), and it isn't GET."""
    path = root / SDK
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    starts = list(GENERATED.finditer(text))
    out = set()
    for m, after in itertools.zip_longest(starts, starts[1:]):
        methods = set(
            re.findall(r"\bclient\)\.(?:sse\.)?(\w+)<", text[m.start() : after.start() if after else len(text)])
        )
        if methods and not methods & {"get", "request"}:
            out.add(m.group(1))
    return out


def brings_data(imp: dict[str, Any], sends: set[str]) -> bool:
    """Whether an import from the API client can bring data in: anything but types and what only sends."""
    if imp.get("type"):
        return False
    names = [n["imported"] for n in imp["names"]]
    return not names or any(n not in sends and not n.endswith(("Mutation", "QueryKey")) for n in names)


def data_signals(
    fact: dict[str, Any], importer: str, text: str, sends: set[str], tops: list[dict[str, Any]]
) -> list[str]:
    """What shows that the statements a page uses of a file (`tops`) bring data in."""
    out = []
    names = {ref for top in tops for ref in top["refs"]}
    for imp in fact["imports"]:
        if imp["names"] and not imp.get("from"):
            imp = {**imp, "names": [n for n in imp["names"] if n["local"] in names]}
            if not imp["names"]:
                continue
        if imp["source"].startswith("@tanstack/react-query") and any(
            n["imported"] in QUERY_HOOKS for n in imp["names"]
        ):
            out.append("calls a query hook")
        target = uilib.target_path(importer, imp["source"])
        if target and target.startswith(DATA_SOURCES) and brings_data(imp, sends):
            out.append("imports the API client")
        if imp["source"] == "axios" or imp["source"].startswith(DATA_PACKAGES):
            out.append(f"imports {imp['source']}")
    for call in fact["calls"]:
        if not any(top["start"] <= call["line"] <= top["end"] for top in tops):
            continue
        if call["name"] in QUERY_HOOKS | FETCH_CALLS | {"useLoaderData"} or (
            call["name"] == "fetch" and call["object"] in (None, "window", "globalThis", "self")
        ):
            out.append(f"calls {call['name']}()")
    if re.search(r"(?<![\w.])loader\s*:", uilib.strip_comments(text)):
        out.append("has a route loader")
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    everything = checklib.checked(checklib.all_files(root))
    universe_list = sorted({*everything, *(f for f in (files or []) if (root / f).is_file())})
    ui = [f for f in uilib.ui_files(universe_list) if (root / f).is_file()]
    ui_set = set(ui)
    mapped = uilib.read_map(root)
    owners = {uilib.normal(s.to): s for s in mapped.screens}
    owners |= {uilib.normal(str(t.get("to", ""))): s for s in mapped.screens for t in s.tabs}
    found: list[Violation] = []
    by_file = uilib.facts(root, ui)
    sends = sending_functions(root)
    routes = uilib.routes(root, universe_list)
    # `orders.tsx` beside `orders.index.tsx` is the frame around the screen; the index file is the screen.
    indexed = {uilib.address(r.path) for r in routes if r.path and r.path.endswith("/")}
    for instance in instances:
        shared = checklib.strings(instance.get("shared_ui"), "shared_ui")
        stop = tuple(checklib.strings(instance.get("stop"), "stop"))
        names = {state: checklib.strings(instance[state], state) for state in STATES}

        def add(path: str, line: int | None, what: str, fix: str, instance: dict[str, Any] = instance) -> None:
            found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix))

        # A fast run names the changed files: a screen is checked again when anything it reaches changed (its
        # View, a hook, a shared component), and every screen when the map did.
        changed = None if files is None or uilib.NAV in files else set(files)
        for route in routes:
            # The route file and its lazy half (`x.lazy.tsx`, which the router joins to it) are one screen.
            parts = [f for f in route.parts if f in by_file]
            if route.path is None or uilib.layout_only(route.path):
                continue
            at = uilib.address(route.path)
            if at in ("/", "/sign-in") or (at in indexed and not route.path.endswith("/")):
                continue
            if not parts:
                continue
            reach = list(dict.fromkeys(f for part in parts for f in uilib.closure(part, ui_set, by_file, stop)))
            if changed is not None and not changed & set(reach):
                continue
            screen = owners.get(at)
            texts = {f: (root / f).read_text(encoding="utf-8", errors="replace") for f in reach}
            used = uilib.parts_in_use(parts, ui_set, by_file, stop)
            signals = sorted(
                f"{s} in {f.removeprefix('frontend/')}"
                for f in reach
                for s in set(data_signals(by_file[f], f, texts[f], sends, used.get(f, [])))
            )
            handled = {state: any(renders(f, by_file, names[state], shared, ui_set) for f in reach) for state in STATES}
            reads = {n for f in reach for n in by_file[f]["members"]}
            declared = [] if screen is None or screen.states is None else screen.states
            who = f"the screen `{screen.id}`" if screen else f"the route `{route.path}`"
            for state in declared:
                if state not in STATES:
                    add(
                        uilib.NAV,
                        screen.line if screen else 1,
                        f"`{screen.id if screen else '?'}` declares `{state}`, not one of loading, empty, error",
                        "declare only loading, empty and error",
                    )
            if signals:
                where = ", ".join(signals[:2])
                if screen is None:
                    add(
                        route.file,
                        route.line,
                        f"{who} shows data ({where}) but isn't a screen of the map, so no entry says how it handles it",
                        "add it to nav.ts (`make new-screen`) with all three states, and render all three",
                    )
                else:
                    for state in STATES:
                        if state not in declared:
                            add(
                                uilib.NAV,
                                screen.line,
                                f"{who} shows data ({where}) but its entry doesn't declare `{state}`",
                                'declare all three: states: ["loading", "empty", "error"], and render each',
                            )
                if not reads & ERROR_READS:
                    add(
                        route.file,
                        route.line,
                        f"{who} shows data but never reads the query's error (isError, error or status)",
                        "read isLoadingError from the query and show an ErrorState with a way to try again",
                    )
                if not reads & LOADING_READS:
                    add(
                        route.file,
                        route.line,
                        f"{who} shows data but never reads the query's loading state (isPending or status)",
                        "read isPending from the query and show a LoadingState",
                    )
                required = list(STATES)
            else:
                required = [s for s in declared if s in STATES]
            for state in required:
                if not handled[state]:
                    comp = " or ".join(f"`{n}`" for n in names[state])
                    add(
                        route.file,
                        route.line,
                        f"{who} never renders {comp} from src/shared/ui, so the {state} state isn't shown",
                        f"render {names[state][0]} from src/shared/ui when the screen is {state}",
                    )
    return found


EXAMPLE = (
    'import { useQuery } from "@tanstack/react-query";\n'
    'import { createFileRoute } from "@tanstack/react-router";\n\n'
    'export const Route = createFileRoute("/@PATH@")({ component: Planted });\n\n'
    "function Planted() {\n"
    '  const query = useQuery({ queryKey: ["planted"], queryFn: () => Promise.resolve([] as string[]) });\n'
    "  return <ul>{(query.data ?? []).map((item) => <li key={item}>{item}</li>)}</ul>;\n}\n"
)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A route that shows data and handles none of loading, empty and error (and is no screen of the map)."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    return {f"{uilib.ROUTES}/{tag}.tsx": EXAMPLE.replace("@PATH@", tag.replace("_", "-"))}
