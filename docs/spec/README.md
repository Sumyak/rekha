# Rekha spec

Written one section at a time; each is reviewed by the owner before the next. Status: ✏️ draft · 👀 in review · ✅ agreed. Every section was rewritten for the lighter Rekha (R104, R106, R107) on 2026-12-26: 👀 until the owner has read it.

| # | Section | What it answers | Status |
|---|---|---|---|
| 01 | [What Rekha is](01-what-rekha-is.md) | The problem, who it's for, what makes it different, what it won't do, design rules, how we know v0 works | 👀 |
| 02 | [Commands](02-commands.md) | `init` (interview + render) and `health` in v0; `change` and `upgrade`; `adopt` for an app that exists; `rule` later; the tools as one locked file | 👀 |
| 03 | [The interview](03-interview.md) | Core questions, 6 more, the rest; what is at stake; what each answer changes | 👀 |
| 04 | [The repo it writes](04-repo-it-writes.md) | Architecture (with research), tools, tree, shapes, the screen map, AGENTS.md | 👀 |
| 05 | [Enforcement](05-enforcement.md) | Each rule and its check, the ask-first list, the guard, `make verify` and merging | 👀 |
| 06 | [Extension](06-extension.md) | Core, stack packs, agent adapters, monorepos, bigger teams | 👀 |
| 07 | [Containment](07-containment.md) | No agent holds untrusted text, secrets and a way out at once; asking the owner; answering from facts | 👀 |
| 08 | [The task flow](08-task-flow.md) | From task to merged; decisions; evidence; the impact list | 👀 |
| 09 | [Skills and the reviewer](09-skills-and-reviewer.md) | What ships, what is vendored, licenses, the one reviewer, UI and design | 👀 |
| 10 | [Health and cleanup](10-health-and-cleanup.md) | Health levels, the night run, cleanup, the readiness score | 👀 |
| 11 | [Testing Rekha](11-testing-rekha.md) | Render tests, sample repos, guard tests, plugin evals, trials | 👀 |
| 12 | [Roadmap](12-roadmap.md) | v0, v1, later | 👀 |
| 13 | [File formats](13-file-formats.md) | The questions, stakes, pack, profile, manifest, guard, layers, rules, decisions and plans, one example each | 👀 |

Decisions: [../decisions.md](../decisions.md). Research: [../research/](../research/).
