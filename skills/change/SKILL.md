---
name: change
description: Change one of the setup's answers after /rekha:init, such as "we will take payments after all". Shows what it changes, and writes it on a branch after a yes.
argument-hint: "[what should change]"
disable-model-invocation: true
---

# /rekha:change: one setup answer changes

The owner says what changed (`$ARGUMENTS`, or ask). You find the answer it belongs to, show what follows from it, and after a clear yes write it as one pull request.

Rules:
- `rekha` in this skill, and in what its commands print, is `"${CLAUDE_PLUGIN_ROOT}/scripts/rekha"`: call it by that path, in quotes.
- Work in the repo Rekha set up, as its own `AGENTS.md` says. Never edit `.rekha/profile.json` or `docs/facts.md` by hand, and never pass `--overwrite-owned` to anything.
- The command decides what changes. Never leave out a part of what it prints, and never call an answer changed while work is left.
- Plain words to the owner: what they will see, what is checked from now on, what is no longer checked.

### 1. Find the answer

`rekha interview playback --text` shows every answer as it is now. The questions, by id:

| Id | What it holds |
|---|---|
| A0, A1, A3, A4 | The name; what it is and for whom; the first flow; special words |
| A2 | Who uses it: every role, as a JSON list |
| B2, B6 | The sensitive data it holds (a JSON list: `personal`, `health-children`, `payments`); how that is protected |
| B4, E3, E4 | The app calls AI itself; many organisations share it; work that runs later or on a schedule |
| B5, H1 | Records that never change (`orders.Receipt`); modules where a mistake is costly. Both JSON lists |
| C2, C3, E7 | Who merges; what an agent does where the spec is silent; a bot acts on the team's chat (only kept on record) |
| F1, F2, F3 | The look; the main device; how strict accessibility is |
| S1 | The stage |

A rule the owner wants ("it must never ...") is not an answer: that is the repo's `add-check` skill. A new module is `make new-module`. If two answers could be meant, ask which, once.

### 2. Show what it changes

Run `rekha change <id> '<the new answer>'`. It writes nothing. **A list is given whole:** to add payments to personal details, give `'["personal", "payments"]'`. A refusal says what to do; one that says this version can't build the answer yet is the end of it: tell the owner so.

Tell the owner, in this order and short: the answer before and after; any other answer it touches (where Rekha recommends another one now, ask it); what is at stake now; what is checked from now on and, just as plainly, **what is no longer checked**; the work left, naming what touches stored data. Leave the lists of files out unless they ask. Then ask: "Shall I change it?"

Only a clear yes goes on. Where the owner's own first sentence already said exactly this change and nothing above surprised it, that sentence is the yes.

### 3. Write it

1. Start from the newest `main`, on a branch of its own, with nothing uncommitted.
2. Run the same line with `--apply --words "<the owner's words>"`. It writes the answer, Rekha's own files, the lines in the team's files that Rekha wrote and nobody touched, a decision with those words, and a plan where work is left. If it stops on the way, every file is as it was: do what it says, and never make the change by hand instead. Where it reverses an earlier decision, name that one on a `- Supersedes:` line.
3. Do what "To change by hand" lists; a line about something the team has since removed needs nothing. Then write the migrations the plan names, and run the commands its last line names, in order: the app can't start before. `make setup` also migrates the local database.
4. Do the rest of the plan, one item at a time. Where an item changes or deletes stored data, or asks the owner something, ask first, all of it at once. What can't be finished now stays in the plan, and the plan stays open.
5. `make verify` until it passes, then the repo's usual review and pull request. Say in it which answer changed and what is left.

Never merge while `make verify` fails or while an item that must come first for stored data ("before this is live") is open.

### 4. Report

At most ten lines: what is different from now on, what they will see, what is still to do and who does it. If they change their mind before it is merged, the branch is simply dropped; after that, the same command changes the answer back, though tables and migrations stay.
