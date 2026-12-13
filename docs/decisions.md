# Decisions

Every product decision about Rekha, with the owner's words. Newest at the bottom. Agents never invent behaviour for something not decided here or in the spec: they ask.

| # | Date | Decision | The owner's words |
|---|---|---|---|
| R001 | 2026-12-13 | Rekha is an open-source Claude Code plugin that sets up an agent-native repo. | "this is gonna be an open source product" |
| R002 | 2026-12-13 | Build the plugin first; the owner's own product is its first user and acceptance test. | "it will be better if we create the plugin first and then onboard [it] as the first user, so that we can see how well it works" |
| R003 | 2026-12-13 | v0 time box: 1–2 days, two people. | "We can do it in maybe 1 or 2 days. We have 2 people" |
| R004 | 2026-12-13 | v0 stack pack: Python + Django backend, plain React (Vite) frontend, one repo, typed API client generated from the backend. No Next.js. Other stacks later. | "Python plus Django first, and front end the plain React app" · "later on we can extend it to others tech stack" |
| R005 | 2026-12-13 | Sign-in with Google is done by the backend (Django); React only shows the button. | "login with google will be needed later, but if you think react can also do that, then okay react only" |
| R006 | 2026-12-13 | Copy patterns that worked, never code or private details. Private sources are named only as "a private production repo". Outside skills are installed from their own repos unless their license allows copying, with credit. | "we are not gonna copy company code, only the way they and us made agent native setup" |
| R007 | 2026-12-13 | Name: Rekha (from *Lakshman Rekha*, the line you don't cross). | "yes go with rekha" |
| R008 | 2026-12-13 | MIT license; a person merges PRs by default (the interview can relax it); one AGENTS.md for every agent, the plugin itself Claude Code first. | "yes go ahead" (to: MIT, person merges by default, Claude Code first) |
| R009 | 2026-12-13 | The setup health check is `/rekha:health` (not "doctor"). | (proposed, accepted with R008) |
| R010 | 2026-12-13 | The public repo never names the first user's product, its company or its people. It is "the first user" only. | "no dont name [it]" |
| R011 | 2026-12-13 | Sections 01–03 agreed. | "yes to all" |
| R012 | 2026-12-13 | *(Superseded by R016.)* A separate QA agent, given only the acceptance criteria, drives the app and passes or fails the work; on by default at medium and high strictness. | "yes to all" |
| R013 | 2026-12-13 | Measuring agents (merge rate, reverts, fix rounds, time to merge) comes in v1, after the first user's setup. | "yes to all" |
| R014 | 2026-12-13 | AGENTS.md holds only what the code can't tell; a "when you do X, read Y" index lives there; critical steps are scripts or checks, not skills. | "yes to all" |
| R015 | 2026-12-13 | *(Question count updated by R025: 12 core questions, H1 included.)* v0 scope: `init` plus a basic `health`; the Django + React pack and the Claude Code adapter only; all three strictness levels (the first user needs High); the 12 core questions plus H1 Critical, the rest defaulted. `adopt`, `upgrade` and other packs come later. | "your calls" |
| R016 | 2026-12-13 | QA agent: off at Low, opt-in at Medium, on at High, always with a usage cap. Replaces R012's "on by default at medium". | "your calls" |
| R017 | 2026-12-13 | Background jobs: Procrastinate, declared through one `core` helper so moving to `django.tasks` later touches one file. | "your calls" |
| R018 | 2026-12-13 | Dependency and code security is part of the setup: install gate, release cooldown, locked installs, CVE triage, code checks, all scaled by the risk answer. Rekha wires free tools; it is not a scanner and never claims "no gaps". | "yes next" (to the security proposal) |
| R019 | 2026-12-13 | The chat-bot role is written only when the interview (E7) says the team uses one. Section 07 otherwise agreed. | "yes chat bot only if used" · "perfect, looks good" |
| R020 | 2026-12-14 | UI and design are part of the setup: `docs/design.md`, the `design` skill (Impeccable installed), a design reviewer, checks R-A11Y, R-TOKENS, R-STATES; when there's a UI, F1 Look and F2 Device are core questions and F3 defaults to WCAG AA. | "yes to both" |
| R021 | 2026-12-14 | Superpowers' TDD and debugging skills are adapted into the repo with credit (MIT), not installed whole, so its workflow doesn't compete with `task`. | "yes to both" |
| R022 | 2026-12-14 | Watchdog and nightly alerts go to a GitHub issue by default; email or team chat if the interview (E8) names one. Section 10 otherwise agreed. | "yes github issue default" |
| R023 | 2026-12-14 | v0 is built by agents with the owner watching. The owner onboards the first user's final product with `init`, sorts what Rekha got wrong into "missed" (fix Rekha now) and "not reached yet" (roadmap), then builds the first flow and feeds lessons back, flow by flow. Replaces R003's two-person split. | "i will onboard [it] as the first for final project using rekha, and will see how it looks like, then will give my learnings and all, and will update the rekha setup" |
| R024 | 2026-12-14 | The second user is an existing repo (React + Node). A read-only readiness score for existing repos comes in v0.1; full `adopt` with a Node pack in v1. | "and then will onboard [the second] using rekha, rekha tells [its] score or something right? already made repos" |
| R025 | 2026-12-14 | Fixes from the full spec audit, all applied: v0's core is 12 questions with H1 (G1 and the detailed block wait for v1); unattended agents only in a container or VM at health level 4, at every level; agents push as their own GitHub identity with no admin rights; protection is set after the first push, with a stated fallback on free private repos; `bin/rekha` and guards are Python via uv, templates Jinja2; a fixed menu turns each "never" into a check; one reviewer-by-level table; skills are seeded, Apache/MIT outside skills vendored; health logic lives in the repo (`make health`); file formats in section 13; neutral examples; no cost figures. | "wait for audit then fix everything" |
