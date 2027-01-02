---
name: add-job
description: "Use when adding a background job or a scheduled task."
---

# Add a job

1. **Scaffold:** `make new-job MODULE=<module> NAME=<job>` adds it to `backend/modules/<module>/tasks.ts`, declared through the one shared helper; for one that runs at set times add `CRON="0 6 * * *"` (the product's time zone, `TIME_ZONE`). Never import the job library directly.
2. **Safe to run twice:** a job runs again after a failure, so a second run must do no harm. What changes the outside takes an idempotency key and goes through the gateway file of the rule that guards it, if there is one.
3. **Time and failure:** pass the time in, never read the clock inside the logic; `job(name, { tries: 3 }, ...)` runs one that failed again; decide what the last failure does.
4. **Test** the rule in `<feature>/logic.ts` as a table, the job against the fakes, and a repeat run. For "tomorrow" or "nightly", move the clock.
