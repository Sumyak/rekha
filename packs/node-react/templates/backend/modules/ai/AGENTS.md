# ai

The only module that talks to an AI provider.

- Before changing `ai`: `make context MODULE=ai`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Other modules call `run(job, text, ...)` from `#modules/ai/api.ts`, outside a transaction, and get a `Proposal` or a `Fallback`, never an error. AI proposes; code and people decide. A `Fallback` means "no answer", never "nothing wrong", and an AI may raise an alarm but never clear one.
- A job is files: `prompts/<job>/v<N>.md`, `answers/<job>_v<N>.ts` (the answer's shape and its tools), `eval_cases/<job>.json`, and its lines in `live.toml`. Start one with `make new-ai-job NAME=...`, and its next version with `NEXT=1`: a version that was evaluated is never edited, and its answers file is complete in itself (it imports `#modules/ai/provider.ts` and no other module of ours).
- `make ai-eval NAME=...` asks every case at the settings in `live.toml` and writes the record the ai-gate check wants. It costs money and needs the provider's key. Never write a record by hand, except for a manual eval (`docs/research/README.md`).
- The provider's package is imported in `adapters.ts` and nowhere else. `provider.ts`, `versions.ts`, `runs.ts` and `evaluate.ts` are Rekha's.
