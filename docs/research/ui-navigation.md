# UI structure and navigation for agent-written apps (research, 13 Dec 2026)

Context: the first user's pilot (server-rendered templates + HTMX, ~236 templates, several roles) kept breaking when agents changed screens: stale links, missed role tabs, five different pages for the same entity, stale labels, HTMX targets coupled by string ids failing silently.

## Verdicts

1. **Frontend layout:** feature folders with one-way imports enforced by lint (bulletproof-react: shared → features → app, no cross-feature imports, no barrel files) help. Feature-Sliced Design works but brings "where does this go" ambiguity. Hexagonal on the frontend adds friction when the logic lives in the backend; keep one port only, the generated API client. Evidence on layout is weak; **enforcement matters more than layout**. Agents drift to training-data patterns and even weaken lint rules to get green, so rules must be lint errors run from a stop hook with a retry cap.
2. **Navigation:** TanStack Router type-checks links against the route tree and nav arrays (`linkOptions`). React Router's typed links need its framework mode. A public example of a single source of truth: Refine's `resources` drives routes, sidebar, breadcrumbs and access control. Hiding a menu item is not enforcement; guard the route and the API too. Playwright aria snapshots give per-role menu snapshots.
3. **Was Django + HTMX the cause?** Mostly missing structure (no single screen map, no canonical page per entity), but the stack makes the failures silent: string-id coupling between fragments, htmx only firing events on bad targets, Django templates rendering missing variables as empty, and no template type checker. Counterpoint: one benchmark found htmx the cheapest stack for agents to *build* a small app; it doesn't measure drift over time.

## What Rekha generates (React pack)

- `src/app/routes/`: TanStack Router file routes; `routeTree.gen.ts` committed and checked.
- `src/app/nav.ts`: one manifest entry per screen (id, label, link, allowed roles, canonical entity). Menus, tabs, breadcrumbs and route guards all come from it.
- `src/shared/links.ts`: one helper per entity (`patientLink(id)`); lint bans raw paths elsewhere.
- `src/features/<feature>/`: api hooks, components and tests together; screens only compose features.
- `src/shared/api/`: the generated client; CI fails on drift.

Checks: `tsc` and lint zones; manifest tests (every route has an entry and the reverse; one canonical screen per entity; every role has a home); per-role menu snapshots; Playwright per role clicking every nav item and running one full flow; visual regression at 390 and 1280 px; a dead-code check for duplicate screens; the server enforces the same role map (each API tested as each role).

If HTMX stays (other packs): turn `htmx:targetError` / `oobErrorNoTarget` into test failures; ids as shared constants; djLint D018 and H053; render every template in tests with a logging filter that raises on missing variables (not `string_if_invalid`).

## Sources

[bulletproof-react structure](https://github.com/alan2207/bulletproof-react/blob/master/docs/project-structure.md) · [Feature-Sliced Design](https://feature-sliced.design/docs/get-started/overview) · [Steyer on agents and architecture rules](https://www.angulararchitects.io/en/?p=33828) · [coding agents and project structure](https://dev.to/somedood/coding-agents-as-a-first-class-consideration-in-project-structures-2a6b) · [vertical slices and agents](https://dev.to/themassiveone/ai-agents-changed-my-opinion-on-vertical-slices-3k92) · [TanStack Router link options](https://tanstack.com/router/latest/docs/framework/react/guide/link-options) · [React Router href](https://reactrouter.com/api/utils/href) · [Refine resources](https://refine.dev/core/docs/guides-concepts/general-concepts/) · [Playwright aria snapshots](https://playwright.dev/docs/aria-snapshots) · [a big HTMX app needing islands](https://dev.to/awilderink/we-built-a-big-app-on-htmx-then-we-needed-islands-2dp2) · [Does hypermedia scale](https://htmx.org/essays/does-hypermedia-scale/) · [htmx events](https://htmx.org/events/) · [Adam Johnson on string_if_invalid](https://adamj.eu/tech/2023/08/09/django-perils-string-if-invalid/) · [djLint rules](https://www.djlint.com/docs/linter/) · [Django ticket 36955](https://code.djangoproject.com/ticket/36955) · [Nolan Lawson, AI cost of JS frameworks](https://nolanlawson.com/2026/10/28/the-ai-cost-of-javascript-frameworks/)
