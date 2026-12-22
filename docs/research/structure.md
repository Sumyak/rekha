# Is Rekha's structure good enough?

Argued on 22 Dec 2026 against the best alternative for each part, from three sources: the Opus 5.6 test (`opus-5-6.md`), the pilot's history (`pilot-lessons.md`, "Which problems came with size") and outside practice. Everything here is **proposed**: the owner chose to test a large app before Rekha changes (R102).

**Verdict:** keep the structure of the app Rekha writes; change how Rekha itself sits in the repo.

| Part | Verdict | Best argument against it | What decided it |
|---|---|---|---|
| Modules with enforced borders | Keep | Plain Django apps are simpler | The pilot's 22 modules never needed an exception |
| Several small files per feature | Keep; let a feature start as one file | More files to open per change | In `blank`, 30 of 45 such files had under 25 lines; no test shows harm |
| Spec pages and one file per decision | Keep | Small apps did fine without them | The pilot's one shared log clashed in 69 merges |
| About 15 kinds of document from day one | Cut to spec, decisions, facts, rules; add the rest when first needed | A fixed place for everything | Most start empty |
| Rekha's tools copied into every repo | Install them, at a locked version | Files in the repo reach everyone with no install | Below |
| One strictness level, set in the interview | Grow with the app | One choice is simpler | The problems began at different sizes |
| Interview first | Keep, short | Build now, ask later | Nothing else finds the owner's nevers |

## Rekha outweighs the app

A new repo at High holds about 100,000 lines without lock files: 53% Rekha's tools, 26% their tests, 7% skills and agents, 11% the app and its tests. Section 02 commits the tools so that they reach every clone without Rekha, which a plugin can't promise: a repo's `enabledPlugins` still needs each person to install it. A dependency locked by the repo does reach them, through `make setup`, as pytest and ruff do. Updating Rekha is then one line instead of a re-render, and much of the code that protects Rekha's own files from edits may no longer be needed.

To settle first: the guard runs no project code by design, so it can't simply live in the project's virtual environment; and a bad release would reach every repo that takes it, so versions stay pinned by hash and never update by themselves.

## The weight is in the wrong place

The guard on commands is about 17,800 lines without its tests. The parts that answer the pilot's large-app problems (context and impact reports, rule tests by path, the screen map) are roughly 5,000. Rule tests through every way in are required only at High (R046), and nothing yet finds copied helpers (planned in section 12).
