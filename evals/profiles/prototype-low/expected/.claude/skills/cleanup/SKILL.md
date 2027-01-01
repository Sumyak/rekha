---
name: cleanup
description: "Use when asked to clean up, or to remove dead code or unused packages; also what a weekly scheduled run starts."
---

# Clean up

One small pull request with what nothing uses any more, and a short list for the owner. At most five items, so that somebody can read it in a few minutes.

1. **The one before:** is a pull request "Cleanup" still open? Then stop and say so: the owner reads that one first. What the owner closed without merging isn't offered again.
2. **List:** on a new branch from the newest `main`, run `make cleanup`.
3. **Pick at most five** from "An agent can take these out", the surest first; what goes along with an item counts with it. If that list has none, change nothing, and only report.
4. **Check each before it goes.** The list sees only this repo. Look for its name as text, for how it came here (`git log -S<name>`), and for a plan that is still to use it: also a commit that says "for later" is one. A name that the database, a job already waiting, an old link or another program may still hold stays, with the reason. Any doubt: it stays.
5. **Take it out whole,** with its text, its imports and what only it used. Run `make cleanup` again: nothing new may hang loose.
6. **Never here:** anything from the other two lists; a migration, or a model or field (that changes the database); a decision, a spec page or a rule; stored data; anything outside this repo; a change in what the app does.
7. **Check:** `make verify`, then `make e2e`. If taking an item out breaks something, put it back and say what still needs it.
8. **One pull request, "Cleanup",** in the repo's template. For each item: what went, and why that is safe. Under "For you to do", in plain words: what you left and why, what in "Look at these first" is worth a task of its own, and each `TODO(<task>)` in the code whose task is closed (`gh api` tells it). Don't merge it yourself.

What the owner wants to keep gets a line with its name under "Kept on purpose" in `docs/cleanup.md`, with the reason: then `make cleanup` no longer offers it. Branches and databases left on the owner's own computer show only there: remind them to run `make cleanup` on it now and then.
