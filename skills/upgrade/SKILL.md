---
name: upgrade
description: Bring a repo an older Rekha set up to the Rekha that is installed now. Says what changes, then makes it one pull request with the team's own changes kept.
disable-model-invocation: true
---

# /rekha:upgrade: bring this repo up to the newer Rekha

The owner asks for the newer Rekha's setup in a repo an older one wrote. You show what changes, write it on a branch, finish by hand what the command couldn't place, and open one pull request.

Rules:
- `rekha` in this skill, and in what its commands print, is `"${CLAUDE_PLUGIN_ROOT}/scripts/rekha"`: call it by that path, in quotes.
- Work in the repo Rekha set up, as its own `AGENTS.md` says. The command decides what changes: never copy Rekha's files over by hand, and never pass `--overwrite-owned` to anything.
- The team's changes win. Where the newer Rekha and the team want different things in one place, keep what the team's does and carry in what is new.
- Nothing else goes in this pull request: no feature, no clean-up of the team's code.

### 1. Show what it changes

From the newest `main`, run `rekha upgrade`. It writes nothing. A refusal says what to do. Two need the owner:
- **A file of Rekha's was changed by hand.** Look up why (`git log -- <file>`, `docs/decisions/`). Ask whether the change stays. If it does, add `--keep-edits` here and below; if not, take the edit back first, in a pull request of its own.
- **A new question without an answer.** Ask it in the owner's words, and pass `--answer <id>='<answer>'`.

If it says there is nothing to bring up to date, tell the owner that and stop.

Otherwise tell the owner, in a few lines: "Rekha <version> changes these things in your repo", with what it lists under "What changes for you" (leave out a line this repo has already: an older version can hold part of it), any rule that is checked from now on or no longer, any question it answered for them (ask that one), and how many places are left to do by hand. Leave the lists of files out. They asked for the upgrade, so go on without waiting for another yes, unless the work left changes or deletes stored data.

### 2. Write it

1. Start a branch of its own from the newest `main`, with nothing uncommitted. Run the same line with `--apply`. If it stops on the way, every file is as it was: do what it says.
2. Commit what it wrote before you touch anything, so that your own changes can be read apart from it.
3. Do what "To change by hand" lists. The file it names holds each of those places in full: `-` is what Rekha wrote before, `+` what it writes now. Below them is everything Rekha changes in each of those files, for the lines around a place. Read the team's version first, then carry the new lines in where they belong, and take out what the team wrote for the same thing if the new lines replace it. A place the team solved its own way, or removed on purpose, needs nothing. Then read the diff of the command's commit for each file the team had changed: the new lines must also make sense beside theirs.
4. Run the commands its last line names, in that order.
5. Do what "Work left" lists, or ask the owner about it. `make verify` until it passes, then `make e2e`. A check that is new may name code that was there before: fix it if it is small. If it is more than that, say so in the pull request and ask the owner; never switch a check off or weaken a test to get through.
6. If it wrote a plan, mark each item there `passing` with its evidence (`file:` and a file is enough) and run `make plan-done NAME=<its name>`. Then the repo's usual review and pull request. In it: the two versions, what changes for the owner, what you did by hand and why, and what is left.

### 3. Report

At most ten lines: what is different from now on, what was done by hand, what is still to do and who does it. Until it is merged, dropping the branch undoes all of it but the local database, where a new table stays and does no harm.
