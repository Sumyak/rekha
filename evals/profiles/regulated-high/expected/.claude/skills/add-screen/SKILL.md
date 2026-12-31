---
name: add-screen
description: "Use when adding a screen, a page, or a tab to the app."
---

# Add a screen

1. **Scaffold:** `make new-screen NAME=<name> ROLES=<role>,<role>` (`ENTITY=<entity>` when it is the one canonical page for something). It writes the route, the entry in `frontend/src/app/nav.ts`, the link helper in `frontend/src/shared/links.ts` and the states.
2. **One source:** a screen's label, path and roles live in `frontend/src/app/nav.ts` only. Read a label with `screenById(id)?.label`; link with the helper. Relative imports only: the boundary check judges a file by its path.
3. **Roles:** list only those that should see it. The server enforces the same map, and hiding a menu item protects nothing. `make api` rewrites the generated menu snapshots after you change a screen's roles: check the diff shows it only where you meant it.
4. **States:** loading, empty and error, each built; long text and many items too. An open screen asks the server again every half minute: show the error state for `isLoadingError`, so one failed refresh never wipes the page, and never let new data overwrite what somebody is typing. The `design` skill has the rest.
5. **Impact:** `make screens NAME=<name>` lists every link that points here.
