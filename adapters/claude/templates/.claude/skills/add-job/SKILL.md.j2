---
name: add-job
description: "Use when adding a background job or a scheduled task."
---

# Add a job

### 1. Scaffold
Run `make new-job MODULE=<module> NAME=<job>`. It adds the job to `backend/modules/<module>/tasks.py`, declared through the one shared helper.

### 2. The parts that are yours
- **Declare it only through the shared helper.** Never import the job library directly.
- **Safe to run twice:** a job can run again after a failure. Make a second run do nothing harmful. A call that changes something outside takes an idempotency key, and a job reaches the outside only through the gateway file of the rule that guards it (`docs/rules.md`, if the repo has such a rule).
- **Time and failure:** take the time as an argument, not from the clock inside the logic. Set a retry limit and decide what a final failure does.
- **Tests:** the rule in the feature's `backend/modules/<module>/<feature>/logic.py` as a table; the job itself against the fake adapters; a repeat run.
- **Later events:** when the job runs "tomorrow" or "nightly", test it by moving the clock.

### 3. Check
- Run `make verify`.

When it passes, hand back to the `task` skill.
