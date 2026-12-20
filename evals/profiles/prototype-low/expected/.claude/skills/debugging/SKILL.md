---
name: debugging
description: "Use when something fails (a test, a build, a screen, an unexpected result), before proposing a fix: reproduce it, find the root cause, then fix it with a test."
---

<!-- Adapted from obra/superpowers (systematic-debugging), MIT License, credited in NOTICE.md. -->

# Find the cause before the fix

No fix until you can say what causes the failure and why.

## 1. Reproduce

- Read the whole error: message, stack, file and line. Don't skim.
- Find the exact steps that trigger it, and run them. If you can't make it happen every time, gather more facts; don't guess.
- Check what changed: `git log`, `git diff`, new dependencies, settings.
- Across several parts (screen, API, job, database), log what goes in and out at each boundary. One run shows where it breaks.

## 2. Find the root cause

- Trace the bad value backwards, from where it shows up to where it starts. Fix at the start, not where it shows.
- Find similar code that works. List every difference, however small.
- State one hypothesis: "I think X is the cause, because Y." Test it with the smallest change, one thing at a time. If it's wrong, form a new one; don't stack fixes.
- Say "I don't understand X" when you don't. Look it up or ask the owner.

## 3. Fix, with a test

- First write the test that reproduces the failure (see `tdd`). Run it and see it fail.
- Make one change that fixes the cause. No clean-ups on the side.
- Run the test, then the level of the verify ladder the `task` skill names for this change (at least `make verify-fast`). Both pass, and the original steps no longer fail.

## After three failed fixes

Stop. Each fix showing a new problem somewhere else means the design is wrong, not the last guess. Write what you learned and ask the owner before a fourth try, with `Waiting for your answer: <your question>?` as the last line.

## Caught thinking this? Go back to step 1

"Quick fix now, look later." "Just try changing X." "I don't get it, but this might work." "One more try" (after two).

When the fix is verified, go back to the `task` skill for the next step.
