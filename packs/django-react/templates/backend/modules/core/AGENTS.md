# core

Shared plumbing every module may use: the clock, the base class for outside services, events and (if the product has background jobs) the job helper. It sits at the bottom of the layer map and imports no other module.

- Import only from `modules.core.api`.
- Ask for the time with `now()` and `today()`; never call `datetime.now()` elsewhere. Tests move the clock with `time_machine`.
- An adapter needs a real class and a `fake()`; `Adapter.build()` picks the fake in tests and local runs.
- Events are synchronous: a failing handler raises to whoever called `notify`.
- Every log line passes through `logging.py`'s filter, which masks emails and phone numbers. Still log ids, never a person's details; `mask()` hides them where text must be shown.
