# Rekha spec

Written one section at a time; each is reviewed by the owner before the next. Status: ✏️ draft · 👀 in review · ✅ agreed.

| # | Section | What it answers | Status |
|---|---|---|---|
| 01 | [What Rekha is](01-what-rekha-is.md) | The problem, who it's for, what makes it different, what it won't do, design rules, how we know v0 works | ✅ (R011; audit fixes 👀) |
| 02 | [Commands](02-commands.md) | `init` (interview + render) and `health` in v0; `rule`, `adopt` and `upgrade` later | ✅ (R011; audit fixes 👀) |
| 03 | [The interview](03-interview.md) | Core and detailed questions, strictness levels, derived answers, what each changes | ✅ (R011; audit fixes 👀) |
| 04 | [The repo it writes](04-repo-it-writes.md) | Architecture (with research), tools, tree, shapes, the screen map, AGENTS.md | 👀 |
| 05 | [Enforcement](05-enforcement.md) | Each rule and its check, time budgets, the verify ladder, hook safety | 👀 |
| 06 | [Extension](06-extension.md) | Core, stack packs, agent adapters, monorepos, bigger teams | 👀 |
| 07 | [Agent roles and containment](07-roles-and-containment.md) | Who holds which keys and tools; the "lethal trifecta" split; agents' GitHub identity; sandboxes; budgets; asking the owner | ✅ (R019; audit fixes 👀) |
| 08 | [The task flow](08-task-flow.md) | The fixed steps from task to merged and switched-on; decisions; evidence; impact list | 👀 |
| 09 | [Skills and review agents](09-skills-and-reviewers.md) | What ships, what is vendored or installed, licenses, which reviewer runs when, the QA agent, UI and design | ✅ (R020, R021; audit fixes 👀) |
| 10 | [Health and cleanup](10-health-and-cleanup.md) | Health levels, the nightly job, the watchdog, the cleanup ledger, the weekly cleanup | ✅ (R022; audit fixes 👀) |
| 11 | [Testing Rekha](11-testing-rekha.md) | Sample-profile renders, plugin evals, the first-user acceptance run | 👀 |
| 12 | [Roadmap](12-roadmap.md) | v0, v1, later | 👀 |
| 13 | [File formats](13-file-formats.md) | The profile, interview data, pack, manifest, layers, roles, rule registry and decision files, one example each | 👀 |

Decisions: [../decisions.md](../decisions.md). Research: [../research/](../research/).
