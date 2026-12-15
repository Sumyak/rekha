# Outside review brief: the final v0 plan (third pass)

For an outside reviewer (another model) checking that Rekha v0's plan and structure are sound before the last big build. Read-only.

## Where things stand (15 Dec 2026)

- **Merged to `main`:**
  - core (plan 01), the Django + React pack (02), the guards (04);
  - the guards follow-up: spoken approvals, the clicks that remain, up-to-date merges, review fixes (R034–R036, R047).
- **Merging now:** the checks (plan 03, PR #6): every rule as a check with planted violations (R029–R032, R037–R040).
- **Built, not merged:** skills and reviewers (plan 05 T1–T6), branch `v0-05-skills`.
- **Planned, not built:**
  - plan 05 T7–T9;
  - plan 06 (health);
  - plan 07 (Rekha's CI, samples, evals);
  - **plan 08 (new):** one source for facts, `make context` and impact, flows across modules, rule wiring tests, feature plans, and a with/without proof.
- **Being researched:** R051, production access as a 3-way choice: automatic through a separate production reader, a click each time, or none. This pass doesn't cover it; it gets its own write-up.

## Read, in this order

1. `docs/plans/v0/review-notes.md` (branch `v0-build`): every cross-plan note and owner decision since the plans were written. It wins over the plans.
2. `docs/decisions.md` on `main`: the owner's decisions R001–R047, with the owner's words. R041–R046 and R048–R051 are approved and recorded in review-notes. Their rows land with plan 08.
3. `docs/plans/v0/08-context-and-continuity.md` (`v0-build`): the new plan. It was already critiqued once; the critique's fixes are in.
4. `docs/plans/v0/00-overview.md` and plans 05, 06, 07: what plan 08 changes in them.
5. `docs/research/context-and-workflows.md` and `docs/research/no-two-truths.md`: the research behind plan 08.
6. The spec, `docs/spec/` on `main`. Additions are dated and carry R numbers.
7. The built code on `main`, to check the plan against it: `core/`, `adapters/claude/`, `packs/django-react/`. You may render samples with `bin/rekha` into a scratch folder outside the repo.

## What to check

1. **Plan versus built code.** Does plan 08 name real files, functions and formats as they exist on `main` (and on `v0-03-checks` until it merges)? List every mismatch with `file:line`.
2. **Plan versus owner decisions.** Does anything in plans 05–08 contradict a decision row or a review-notes decision? Quote both.
3. **Order and dependencies.** Can the remaining work (plans 05 T7–T9, 06, 07, 08) be built in the stated order without rework? Is anything missing between them?
4. **Structure of the rendered repo.** After plan 08, will a fresh agent with no chat history know, for any task:
   - where to put code;
   - what is currently true;
   - what its change affects;
   - how to prove it broke nothing;
   - how to pick up half-done work?

   Point to the file or command that answers each, or say what's missing.
5. **Better, not worse.** Plan 08's "Better, not worse" section and the proof (T15):
   - Is the cost to an agent on a small task really small?
   - Is the proof's keep-or-cut rule sound?
6. **Overbuild.** What could be cut from v0 with no loss to an owner decision?

## How to answer

- Findings ranked by impact. Each one gives: `file:line` or the plan task, the problem, a concrete fix, and v0 / v0.1 / skip.
- Separate "must fix before building" from "nice to have".
- Use web search where a claim depends on a tool's current behaviour (Claude Code, Procrastinate, GitHub, Renovate, uv, pnpm), and cite it.

## Ground rules

- Read-only. No edits, commits or branch switches in this checkout. Other agents work from linked worktrees.
- `git show <branch>:<path>` reads another branch without switching.
- Rekha is public. Don't bring in another project's code or data.
