# ai

The only module that talks to an AI provider. Prompts are versioned files; a live prompt version is never edited: a change is a new `v<N+1>.md`, checked against the eval cases before it goes live.

- Before changing `ai`: `make context MODULE=ai`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `modules.ai.api`. AI proposes; code and people decide. Never write an AI reply straight to a table or to a person.
- Add a job with `make new-ai-job NAME=...`. `live.toml` (each job's live version and the model, temperature and tools it runs at) is changed by the go-live wrapper after a passing eval run at those settings, not by hand; the ai-gate check holds it to the eval records in `evals/`. A record names the prompt text it ran (`prompt_sha256`), so a prompt is never reworded in place: add the next version.
- The provider package is imported in `adapters.py` and nowhere else.
