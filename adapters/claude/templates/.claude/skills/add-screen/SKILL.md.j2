---
name: add-screen
description: "Use when adding a screen, a page, or a tab to the app."
---

# Add a screen

The screen map is the source of truth. Run the scaffold, then do the parts a script cannot.

### 1. Scaffold
Run `make new-screen NAME=<name> ROLES=<role>,<role>`; add `ENTITY=<entity>` if it is the one canonical page for an entity. It writes the route, the entry in `frontend/src/app/nav.ts`, the helper in `frontend/src/shared/links.ts` and the state stubs.

### 2. The parts that are yours
- **The route:** the label and the link live in `frontend/src/app/nav.ts` only. Never write a label or a path anywhere else. Read a label with `screenById(id)?.label`; never type it. Its words are the task's, or your pick: a label needs no yes (`task`, step 2).
- **Imports:** relative imports only (R029). The boundary check refuses an import alias (`paths`, `baseUrl`, `alias`).
- **The link helper:** reach the screen only through its helper in `frontend/src/shared/links.ts`. Raw paths are banned.
- **The roles:** list only the roles that should see it. The server enforces the same map; hiding a menu item is not protection.
- **The role snapshot:** each role's menu snapshot (under `frontend/e2e/`) and the server's copy of the screen map are written from `frontend/src/app/nav.ts`: the scaffold writes them, and `make api` writes them again after you change a screen's roles. They are generated (R-GEN), so never by hand: read the diff instead, and check the screen shows only in the menus of the roles you listed. A browser test fails when a screen appears for the wrong role.
- **The three states:** loading, empty and error, each declared in its entry in `frontend/src/app/nav.ts` and each built. Also long text and many items.
- **Impact:** run `make screens NAME=<name>` to list every screen and link that points here, and put it in the PR.

### 3. Design it
Use the `design` skill for the look, the accessibility points and the screenshots.

### 4. Check
- Run `make verify`, and `make e2e` for the flow.

When it passes, hand back to the `task` skill.
