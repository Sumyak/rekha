# 08 · The task flow

How one task goes from "picked up" to "done". It is written into the repo as its own `task` skill (`.claude/skills/task/`), with a pointer in AGENTS.md for other agents. So a teammate without Rekha installed follows the same flow.

**Where it comes from:**
- The first user's task loop, which ran for months.
- A private production repo's build skill: reproduce first, one question at a time, attach evidence.
- The requirements → design → tasks pattern in GitHub Spec Kit and Kiro, kept lighter here: a spec page per module, not a new spec per task.

## Kinds of task

| Kind | Differences from the full flow |
|---|---|
| **Feature** | The full flow below |
| **Bug** | Step 2 starts by **reproducing**: a failing test that shows the bug, before any fix |
| **Urgent fix** | `make verify-fast` only (section 05's ladder); the PR and the report say so |
| **Question** | No code: answer from facts (section 07): check the code path, the data and the screen, and say what was checked |
| **Dependency alert** | Triage per R-CVE: is the vulnerable code used? Fix, or record an exception with an expiry |

## A task is ready when it has

Rekha writes a task template (a GitHub issue form, or the same headings for another tracker):

- **Goal:** one or two sentences, in the user's words.
- **Acceptance criteria:** checkable lines. The QA agent works from these alone.
- **Out of scope.**
- **Who decides,** if not the owner.

A task without acceptance criteria isn't started. The agent drafts them and asks the owner to confirm, as its first question.

## The steps

**1. Pick it up**
- Say so on the task.
- One branch and one worktree per task, named after the task id. The worktree gets its own database and port (section 04).

**2. Understand it before building**
- Read, in this order:
  1. the task;
  2. the last ~20 decisions;
  3. the module's spec page and its AGENTS.md;
  4. the code path.
- **Impact list:** what else uses what will change: callers, and screens and links (`make screens <name>`). It goes in the PR.
- **Ask what's open,** within the question budget (3; section 07). Each question comes with a recommended pick. Anything beyond the budget gets its default and is listed under **Defaulted**.
- **While waiting,** do the parts that are already clear. Never guess product behaviour.

**3. Plan, when it's more than a small change**
- A short plan in the draft PR: steps, files, tests.
- **Plans that touch a critical module** are checked before building: by a review agent on a different model, or by a person at High strictness.
- **One task, one PR.** If the plan grows past about 400 changed lines (generated files excluded), split the task. Size is one of the main reasons agent PRs get rejected (a study of 567 Claude Code PRs), and review quality drops past a few hundred lines.

**4. Record the decision**
- Behaviour the owner decided gets a decision file: `docs/decisions/NNNN-short-name.md`.
  - The id comes from `make decision`, never typed by hand. The first user's log reused ids and collided on merges.
  - It holds the date, the owner's words quoted, and what was built.
- **The spec page** gets a dated "Addition (NNNN)".
- **The commit and the PR** carry the decision id. The branch stays named after the task id (step 1).

**5. Tests first, seen failing**
- Write the tests, run them, and keep the failing output.
- Then build.
- The PR shows both: fail before, pass after.

**6. Build**
- Small steps, inside one module where possible, through public APIs (section 04).

**7. Verify**
- **The ladder** (section 05): `make verify-fast` always; `make verify` for shared code, migrations or critical modules; `make verify-full` for big changes.
- **Use it like a user,** for anything a person sees:
  1. Seed data, a demo login per role.
  2. The whole flow in a real browser, as each role it touches.
  3. Screenshots at phone and desktop width.
  4. **Every screenshot looked at.** The first user caught missing buttons and old labels only this way.
  5. Later events (tomorrow's reminder, the nightly job): move the clock and run the job, then look again.
- **AI changes:** a live check, old vs new, on made-up cases, at live settings (R-AI). An evidence folder under `docs/research/`.

**8. Review**

Which reviewers run depends on what changed:

| What changed | Reviewer |
|---|---|
| Anything | Spec reviewer: does the code match the spec, with nothing invented? |
| A critical module | Safety reviewer |
| A migration | Migration reviewer |
| Dependencies, sign-in, permissions, secrets handling | Security reviewer |
| Anything a person sees *(as R016 allows)* | QA agent, from the acceptance criteria alone |

- **Reviewers are read-only.** They report findings as file:line, a failure scenario and the fix.
- **Every must-fix and should-fix finding is fixed with a test,** and listed in the PR.
- **A different model reviews from the one that built,** where the owner's Claude plan includes more than one model.

**9. Open the PR**

The PR template's sections are required: a check fails the PR if one is empty (`pr-shape` capability).

- **Decision:** the id and the owner's words.
- **What changed,** in plain words, and the impact list.
- **Tests:** what ran (which ladder level), the counts, the fail-first proof.
- **Checked as a user:** the steps clicked, and the screenshots.
- **Reviews:** who checked what, and what was fixed.
- **Defaulted:** questions answered with the recommendation, for the owner to overturn.

**10. Merge, then finish**

Who merges follows C2. "Merged" isn't "done". Done means:

1. The deploy succeeded (the agent checks the deploy status, not just the merge).
2. It's switched on:
   - **Pilot:** it's on (S1);
   - **Production:** the flag rollout plan has started;
   - **AI:** the prompt is live after its recorded eval.
3. The owner is told what to do in the app, if anything, e.g. "fill in Settings › Payment details, or checkout stays disabled".

**11. Report**

The `report` skill, in the C4 style. At most 15 lines:

- a topic line;
- before → after;
- numbered points: what changed and where to see it, test counts, the screenshots, anything the owner must do;
- open questions, each with "My pick" and how to reply.

**12. Learn**

- **A correction made twice becomes a check** (section 05), proposed to the owner as a decision. Not a new line of prose.
- **The session ends with a handoff note** in `docs/handoffs/`: what's done, what's open, what was learned that isn't yet in a rule. The next session starts from it.

## When the agent stops and hands back

- An ask-first item (section 03) needs a yes.
- CI failed after 2 fix rounds.
- The task's usage or turn cap is reached.
- The plan grew past one PR and the owner hasn't agreed to the split.

It hands back with what it tried, the last error, and its pick for what to do next.

## What Rekha writes for this

| File | What |
|---|---|
| `.claude/skills/task/SKILL.md` | This flow, with links into the repo's own docs |
| `.claude/skills/report/SKILL.md` | The report shape, in the C4 style |
| `.github/ISSUE_TEMPLATE/task.yml` | Goal, acceptance criteria, out of scope |
| `.github/pull_request_template.md` | The required sections |
| `make decision` | The next decision id and a file from the template |
| A `pr-shape` check | Fails a PR with an empty required section |
