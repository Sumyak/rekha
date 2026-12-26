---
name: add-ai-job
description: "Use when adding or changing an AI job: a prompt, a model, or anything that calls an AI provider."
---

# Add an AI job

Only `backend/modules/ai/` calls AI providers.

1. **Scaffold:** `make new-ai-job NAME=<job>` writes the job, its first prompt version and its eval cases.
2. **Never edit a live prompt version:** add the next one beside it.
3. **Output** is checked against a strict shape; a failed or malformed answer leads to a safe fallback, never a guess. Tests use the fake provider.
4. **Eval cases** hold the ones where a wrong answer is dangerous, with made-up data only.
5. **Before it goes live:** run the evals at the live settings (model, temperature, tools), several times per case, old version against new. Image and audio jobs get a manual evaluation with its evidence in `docs/research/`. The key comes from a file named in a variable, so it never shows in a command or a log.
6. **Going live** is an edit of `backend/modules/ai/live.toml`. `make verify` refuses it without a passing eval record, or with a failed safety case.
