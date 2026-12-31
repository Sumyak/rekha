---
last_verified: 2026-12-20
---
# AI evidence

One folder per change to an AI prompt that its eval record alone doesn't explain, named by date and topic, with a README: what changed, why, and how the old version and the new one did on the same cases. Every word in it is made up.

`make ai-eval NAME=<job>` writes a job's record. Only a job whose answer no rule can judge (pictures, recordings) gets a manual one, written by hand: `backend/modules/ai/evals/<job>/v<N>.json` with `job`, `version`, `kind` "manual", `evidence` (its folder here), `settings` as in `live.toml`, `runs_per_case` (at least 3), `cases`, `passed`, `safety_failed`, and the `sha256sum` of the prompt and the answer file as `prompt_sha256` and `answer_sha256`. The ai-gate check takes no folder outside `docs/research/`.
