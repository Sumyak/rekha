# ai

The only module that talks to an AI provider. Prompts are versioned files; a live prompt version is never edited: a change is a new `v<N+1>.md`, checked against the eval cases before it goes live.

- Import only from `modules.ai.api`. AI proposes; code and people decide. Never write an AI reply straight to a table or to a person.
- Add a job with `make new-ai-job NAME=...`. `live.toml` is changed by the go-live wrapper after a passing eval run, not by hand.
- The provider package is imported in `adapters.py` and nowhere else.
