---
last_verified: 2026-12-20
---
# AI evidence

One folder per change to an AI prompt, named by date and topic. Each holds a README (what changed and why), the script that ran the cases, and its results. A prompt goes live only after its evals pass: see `docs/rules.md` for the rule and `make new-ai-job` for the shape of a job. A manual eval's record (image and audio jobs) names its folder here as its `evidence`; the ai-gate check takes no folder outside `docs/research/`.
