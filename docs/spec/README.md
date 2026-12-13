# Rekha spec

Written one section at a time; each is reviewed by the owner before the next. Status: ✏️ draft · 👀 in review · ✅ agreed.

| # | Section | What it answers | Status |
|---|---|---|---|
| 01 | [What Rekha is](01-what-rekha-is.md) | The problem, who it's for, what makes it different, what it won't do, design rules, how we know v0 works | ✅ |
| 02 | [Commands](02-commands.md) | `init`, `feature`, `rule`, `health` (`adopt` later): what each does, step by step | ✅ |
| 03 | [The interview](03-interview.md) | Every question, its order, its recommendation, what each answer changes in the repo | ✅ |
| 04 | [The repo it writes](04-repo-it-writes.md) | Folder tree and every file `init` creates for Django + React | 👀 |
| 05 | [Enforcement](05-enforcement.md) | Each rule and the check that enforces it: tests, lint, hooks, ratchet, the one verify command, CI fallback | 👀 |
| 06 | Agent roles and containment | Who holds which keys and tools; the "lethal trifecta" split; sandboxes | — |
| 07 | The task flow | The fixed steps from task to merged PR; decisions log; evidence | — |
| 08 | Skills and review agents | What ships inside Rekha, what is installed from elsewhere, licenses | — |
| 09 | Health and cleanup | What `/rekha:health` checks; the weekly cleanup job | — |
| 10 | Testing Rekha | Plugin evals; the first-user acceptance run | — |
| 11 | Roadmap | v0, v1, later | — |

Decisions: [../decisions.md](../decisions.md). Sources: [../research/sources.md](../research/sources.md).
