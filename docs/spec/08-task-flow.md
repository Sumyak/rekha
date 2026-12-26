# 08 · The task flow

How one task goes from "picked up" to "done". It is a few lines in the repo's `AGENTS.md`, "How to work", which every session reads. There is no task skill: a capable agent already knows how to build, and in the tests a long written flow cost three times as much for the same result (`docs/research/opus-5-6.md`).

## The page

`AGENTS.md` is one page, seeded and then the team's. It holds only what a capable newcomer would get wrong without it: where things are, the few commands that can't be guessed, how to work, and nothing about the setup's answers (those are in `docs/facts.md`, which the root `CLAUDE.md` loads beside it). Its working rules, in short:

1. **A branch per task,** committed when done.
2. **The spec and the decisions first.** What they settle needs no question. What they don't follows the owner's answer to C3: ask, with a pick, or pick, note it in the spec and the pull request, and carry on.
3. **Ask first only for what `docs/facts.md` lists** (section 05).
4. **Every way in.** A rule can be reached through a screen, an API, a job or an import: hold it in all of them, with a test.
5. **Test what you touch while building.** Then one fresh reviewer, never a second (section 09). Then `make verify` once. Done means it passed.
6. **Write down what changed:** the spec page, and the owner's decisions in their words.
7. **Report in plain words,** at most 15 lines: what changed, what was checked, what was picked, what the owner must do.

## What a task needs

The issue form (`.github/ISSUE_TEMPLATE/task.yml`) asks for the goal in the user's words, how to tell it works, and what is out of scope. An agent drafts what is missing.

## `make context`: what applies to what you are changing

- `make context MODULE=<m> [FEATURE=<f>]`: the module's rules, decisions, callers, ways in and tests.
- `make context CHANGED=1`: the impact of the change so far, and which checks it calls for. It writes a snapshot the reviewer can read; `CHECK=1` says whether that is still the change.

It measures from where the branch left `origin/main`, or the local `main` when there is no remote. What it can't see it calls "not known", never "nothing changed".

## Decisions

- `make decision NAME=<short-name> MODULES=<module or repo>` writes the next file in `docs/decisions/`, with `SUPERSEDES=<id>` when it changes an earlier one. The id is one more than the highest on any branch the clone knows, so parallel branches don't collide.
- A decision holds the date, the owner's words quoted, and what was built. It is needed for the owner's words, an ask-first item, or a change to an earlier decision. Anything else an agent picks is a line on the spec page: "Current behaviour (agent default, YYYY-MM-DD): what it does, and why". Such a line gives way to any owner decision.
- A merged decision is never edited (R-MIGR's check). A newer one replaces it.
- When two current decisions disagree, the agent asks.

## Work of more than one pull request

`make plan NAME=<name> MODULES=<…>` writes a plan file in `docs/plans/active/`: acceptance criteria, each with the test that proves it, and the slices. `make plan-clarify` lists its open points, `make plan-resume` re-runs the evidence and says where a fresh session starts, `make plan-done` files it. A task of one pull request has no plan. A session that ends in the middle leaves a note in `docs/handoffs/`, which `make context` lists.

A feature that crosses modules, or does something after the change commits, uses `make new-workflow` and the `add-workflow` skill (section 04).

## The pull request

Four sections, each filled in (R-PR): **What changed**, **How it was checked**, **Picks made for you**, **For you to do**. The last two may say "None". Renovate's pull requests have them too (`prBodyTemplate`).

Who merges follows C2, as `docs/facts.md` says. Where GitHub's checks don't run, `make merge PR=<n>` runs them first (section 05). Without a remote the task ends committed on its branch, and the agent says which.

A correction made twice becomes a check, with the `add-check` skill, not another line of prose.

## One home per kind of information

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
