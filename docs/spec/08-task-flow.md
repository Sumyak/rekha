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
| **Dependency alert** | Triage per R-CVE: is the vulnerable code used? Fix, or record an exception with an expiry (at most 90 days, section 05) |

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
- **Plans that touch a critical module** are checked before building by the safety reviewer at High (section 09), and by a person too if the owner asks.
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

Which reviewers run depends on what changed and the strictness level: the one table is in section 09.

- **Reviewers are read-only.** They report findings as file:line, a failure scenario and the fix.
- **Every must-fix and should-fix finding is fixed with a test,** and listed in the PR.
- **A different model reviews from the one that built,** where the owner's Claude plan includes more than one model.

**9. Open the PR**

The PR template's sections are required: a check fails the PR if one is empty (`pr-shape` capability). Bots get no exemption: Renovate's pull requests fill them too (see the addition below).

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
| `make decision-ask` | The lines a question to the owner needs, from a drafted decision (2026-12-19, R075, R078) |
| `make merge` | Checks a PR on this computer and merges it, only where GitHub's checks don't run: the owner's command, or an agent's too where C2 lets agents merge (2026-12-20, R086) |
| A `pr-shape` check | Fails a PR with an empty required section |

## Addition (2026-12-15, R038): Renovate's pull requests fill the six sections

`renovate.json` sets `prBodyTemplate`, so every pull request Renovate opens (security fixes too) has the six sections, and R-PR checks it like any other: no bot is exempt.

- **Decision:** dependency updates under the cooldown (R-COOLDOWN), as decision 0001 set up.
- **What changed:** the cooldown (the level's days; a security fix can come sooner, and a release still inside the cooldown passes only with a per-package exception), then Renovate's header, updates table, warnings and notes.
- **Tests:** the verify workflow runs on the pull request (`make verify` and `make e2e`); merge only once both pass.
- **Checked as a user:** not by hand; the browser tests walk the screens, and whoever merges tries the app when the release notes change what people see.
- **Reviews:** no agent reviewed it; whoever merges reads the release notes first.
- **Defaulted:** None.
- **From Renovate**, after the six: the release notes, the configuration note, the rebase box and the footer. The release notes come last because a body over GitHub's limit is cut there, so the six sections are never what goes.

A security fix skips Renovate's own wait (`vulnerabilityAlerts` waits for nothing by default), but uv and pnpm still refuse a release inside the cooldown, and so do the locked installs and `dep-cooldown`, until it has a per-package exception.

## Addition (2026-12-16, R068; corrected by R070, 2026-12-17): what the spec doesn't say

`AGENTS.md` (Who decides) and step 2 of the task skill state one rule, the same text whatever the owner chose; the choice (C3, ask or decide) is a line in `docs/facts.md` › Decides, whose Ask first names a new migration at Medium and High (the guard asks for one; from R071, only one that does more than add tables or columns), so no instruction template reads the answer (R033). For each open point, in this order:
1. The spec answers it: no question.
2. Turning stated behaviour into checkable criteria: not a question. This is how a task's acceptance criteria are drafted; no confirmation is asked for them.
3. A real gap that adds or changes behaviour follows C3. **Ask:** ask, with the recommended pick; the gaps go to the owner in one batch. **Decide:** make the pick, add "Current behaviour (agent default, YYYY-MM-DD, PR #n): …" to the module's spec page, list it in the PR under **Picks made for you**, and carry on. An agent default grants nothing and gives way to any owner decision; one the owner changes becomes a normal decision.
4. An ask-first action: always ask for the approval, separately from any question, even when the spec answers the product question. Under decide the gaps become agent defaults and only the approval is asked; under ask the approval is asked on its own beside the batch. An approval is never defaulted, inferred, capped or satisfied by a complete spec.

A decision record (`make decision`) is needed only for the owner's words, a grant, an ask-first item, or a change that contradicts or narrows an owner decision; anything else is a spec line with its origin. A pull request that only adds an agent-default line passes R052's check with no decision named.

The PR template and R-PR get a seventh section, **Picks made for you**, which may say None, like **Defaulted**. Renovate's body writes "None" there. Plan 06's `make health` lists the picks made since the owner last looked.

## Addition (2026-12-17, the try-fixes review): a pull request with no decision

The task skill and the PR template no longer imply that every change carries a decision id. Where the owner decided nothing (a fix that makes the code match the spec, or a change whose only picks are agent defaults), no decision file is written, the commit ends without an id, and the PR's **Decision** section says so in one line.

## Addition (2026-12-17, the second hands-on try): under decide, no product question

In the try, an agent under C3 = decide read "at most 3 questions per task" as leave to ask. Now `docs/facts.md` › Limits names no question budget under decide ("No questions on spec gaps"; approvals are asked whatever the count), and › Decides says a gap is never a question there. The task skill, the same for both answers, says a product question exists only where Decides says to ask, and the budget only caps those. A plan that grows past one PR is split by the same rule: asked under ask, decided and listed under **Picks made for you** under decide. Step 2 starts with `make context MODULE=<module>`. On review, two more places read as leave to ask: › Decides opened with "ask them in the session", so its who-decides part now names only where a question goes ("reach them in the session"); and Impeccable's references say to ask with the AskUserQuestion tool and wait, so the design skill sends those questions to › Decides too (under decide: the recommended pick, written in `docs/design.md` and listed under **Picks made for you**).

## Addition (2026-12-19, R071): migrations that only add

- Ask first names a new migration **that does more than add tables or columns**. One that only adds is built, reviewed and merged with no question; the approval batch leaves it out.
- The pull request's **Reviews** section then has the line `migration-reviewer: PASS`, once the reviewer gave it. CI fails without it (section 05).

## Addition (2026-12-19, try 3): how a turn ends with a question

A message that stops for the owner's answer ends with the line `Waiting for your answer: <the question>?`, under the batch of questions. The stop hook then lets the turn end with red checks and tells the owner they are red (section 05's addition of the same date). The agent keeps its draft in the repo and asks once. A finished task never ends with that line.

## Addition (2026-12-19, try 3): a decision's id is the next one over every branch

`make decision` takes one more than the highest id found on origin/main, on every local branch, on every remote branch the clone has fetched and in every checked-out worktree's `docs/decisions/` folder (a file written there and not yet committed counts). Two branches cut from the same main therefore no longer both take 0006. Where two ids still clash (two clones that never saw each other's branches), `make decision`'s check names the later one for renumbering, as before.

## Addition (2026-12-19, try 4, R075): how a yes is asked for, and a repo without GitHub

- **The order:** draft the decision (`make decision`, the owner's words empty), print the line (`make decision-ask ID=<id>`), ask, then quote the typed yes. A no deletes the draft.
- **The question:** plain words first, with no paths or commands; then the `For the record: …` line; then `Waiting for your answer: <the question>?`. That one line is let off the ban on paths in reports (`docs/facts.md` › Decides).
- **No GitHub** (`git remote` prints nothing; `docs/facts.md` › Merge says when no repository is recorded): the task ends committed on its branch. The agent asks for no yes for merging, promises no pull request and offers no push, and tells the owner the branch's name and how to see it (`git switch <name>`, then `make dev`).
- **Open handoff notes** are listed by `make context`; no file tells an agent to run a script with a bare `python3` except the guard's wrappers, which find a newer Python themselves.

## Addition (2026-12-19, try 4): the change in a repo without GitHub

`make context CHANGED=1` measures the change from where the branch left origin/main. Without origin/main it took HEAD, so once the work was committed the report said "nothing changed" and the reviewers had nothing to read. It now measures from where the branch left the local `main` (the header says `main, no origin/main`). On `main` itself only uncommitted work is the change, as before. With no `main` at all (a clone of one branch), or a local `main` that shares no commit with the branch, the branch's commits can't be seen: the report says so, and is "not known", never "nothing changed". `make verify` compares with origin/main, then the local `main`, already.

## Addition (2026-12-19, R078): the whole reply, and only a plain yes

The agent quotes the owner's whole reply, word for word, and asks a question that a plain yes settles in full. After a yes to a part, or a yes with a condition, it cuts the draft down to exactly that and asks again. The question stands alone in its message and has two lines above the last one, as `make decision-ask` prints them: `For the record: …`, and `Reply "yes" to agree to all of it, or tell me what to change.` `make plan-clarify` says the same for a feature's yeses. Section 05's addition has the rule.

## Addition (2026-12-19, R079): the owner says stop after a yes

The agent stops at once, in whatever words the owner says it, and does what they ask. The yes no longer counts: before doing the step after all, it asks again and gets a new yes. The guard refuses the call after the stops it can read; the agent obeys the others too. Work already done stays done. Section 05's addition has the rule.

## Addition (2026-12-19, R082): the words on a screen are a pick

Step 2 of the task skill, and `AGENTS.md` beside the ask-first rule, say it: labels, headings, buttons, and help, empty, error, loading and status text (an API's error message shown there too) are the task's words or the agent's pick, with no question, no yes and no decision file, under ask and under decide. A pick that isn't obvious is listed under **Picks made for you**. Text sent to people, and legal, consent or price text, follows `docs/facts.md` › Ask first as before. Section 03's addition has the line, with examples.

On a pull request, an edited comment gives no yes: the owner posts a new one (section 05's addition).

## Addition (2026-12-20, R086): a pull request where GitHub's checks don't run

`docs/facts.md` › Merge says when that is. The agent doesn't wait for the checks and doesn't try to turn a red mark green. It runs `make verify-full` on the commit it pushes, puts the summary under **Tests**, and takes `main`'s latest changes into the branch, since a branch that is behind is refused. Then one command checks the pull request again and merges it: `git switch main && git pull --ff-only && make merge PR=<number>`. No comment on the pull request is asked for.

- **The owner approves every change (C2 = person):** the agent hands them the command, with the number filled in. Their typed yes in it is the approval. If it refuses, the owner pastes what it printed and the agent fixes that.
- **Agents merge:** the agent runs it itself, in the background, in the main folder, and reads what it printed. It merges; or it says which yes in chat is missing, and the agent asks for that one; or it prints a few lines for the owner with the command for their terminal, which the agent passes on as they are; or a check failed, and the agent fixes it.
- **The owner changes their mind about who merges:** section 05's addition of this date. From the moment they say they want to approve every change, the agent merges nothing.

## Addition (2026-12-21, R041, R046, R049, R050): two paths, and one home per kind of information

Recorded with plan 08 T14; built in plan 08 T4, T5, T10 and T12 (pull requests #18, #23, #28). The `task` skill holds all of it.

- **Two paths.** *A small task* is one pull request in one module that touches no rule, flow or critical module. Its steps up to the verify level: read the task; `make context MODULE=<module>`; the module's spec page and the code it names; tests first, seen failing, then build; `make context CHANGED=1` once; the verify level it prints. The other steps (the branch, the four cases for an open point, a decision when one is needed, the check as a user, review to learn) apply as written; there is no plan. If `CHANGED=1` shows a second module, a rule, a flow or a critical module, the task switches to *the full path*, which is every step.
- **Step 1:** if the task names a plan, or `make context` lists one, `make plan-resume NAME=<name>` first; fix or report what it says now fails, and start from "Continue from". With no plan, an open handoff note for the task or branch (`make context` lists them).
- **Step 2** replaces "the last ~20 decisions": `make context` when the task names no module (it lists them), then `make context MODULE=<m> [FEATURE=<f>]` for each module to be touched, before the first edit there; then the spec page and `AGENTS.md` it names; then the code path. A rule marked PENDING under Must read is activated if the change adds a way in it applies to (`add-check`), or its `- Entry points:` line says it doesn't apply. The impact list is what `make context CHANGED=1` prints; the agent adds only what it can't know.
- **When two current decisions disagree,** or `make context` prints "Unresolved": ask the owner, with a pick, and add a line to `docs/parked.md` while waiting. Neither the newer file nor the code wins by default. Which instruction wins otherwise is one line in `docs/facts.md` › Decides: a rule in `docs/rules.md` or a fact in `docs/facts.md` beats a skill or an `AGENTS.md` line; a current decision beats an older spec line; anything else, ask the owner.
- **Step 3:** a feature of more than one pull request gets a plan file (`make plan`, then `make plan-clarify` for its open points and approvals) and the owner agrees the slices. A one-PR task has none.
- **Step 4:** `make decision NAME=<name> MODULES=<module or repo>`, with `SUPERSEDES=<id>` when it changes an earlier decision.
- **Step 6:** a feature that spans modules uses the `add-workflow` skill.
- **Step 7's ladder** is what `make context CHANGED=1` prints under VERIFY WITH, with the reason: `make verify-full` for a change over the size limit in `docs/facts.md` › Limits (generated files left out); `make verify` when shared code (`backend/modules/core/`, any `api.py`, `architecture/`, `tools/`, `backend/config/`, `frontend/src/shared/`, the routes and navigation, `.github/` and the repo's own configuration and lockfiles), a migration or a critical module changed; `make verify-fast` otherwise. An urgent fix runs `make verify-fast` only, and the PR and the report say so.
- **Step 8:** right before the reviewers, `make context CHECK=1`; each reviewer gets the snapshot's path and that one freshness line.
- **Step 9:** the PR's "What changed" carries the `Context:` line and, with a plan, `Plan: <file>, slice n of m`; the slice's PR updates the plan's row, evidence, `Next step` and `Last verified commit`.
- **Step 12:** a handoff note starts with four lines (`- Task:`, `- Branch:`, `- Status:`, `- Next step:`) and, with a plan, `Plan: <file>`; it never restates the plan.

**One home per kind of information,** a new part (`docs/plans/README.md` in the repo holds the same table):

| Kind of information | Its one home |
|---|---|
| A setup fact | `docs/facts.md` |
| A rule, and whether it is active | `.rekha/profile.json` for the owner's nevers; `docs/rules.md` for its entry; `tools/checks/rules.json` is rebuilt from them |
| What the product does | `docs/spec/<module>.md` |
| Why, and the owner's words | `docs/decisions/` |
| What applies to a module; the impact of a change | Nowhere: `make context` computes it |
| A multi-PR feature's acceptance state, slices and next step | `docs/plans/active/<name>.md` |
| A one-PR task's goal and acceptance | The task |
| What one session did and learned; an interrupted one-PR task's next step | `docs/handoffs/` (it points to the plan, never restates it) |
| A trap | The module's `AGENTS.md` |
