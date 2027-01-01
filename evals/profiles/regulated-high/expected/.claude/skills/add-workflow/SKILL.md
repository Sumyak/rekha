---
name: add-workflow
description: "Use when one action has to change several modules (for example cancelling an order refunds a payment), or something must happen after it commits."
---

# Add a workflow

A workflow is one feature calling several modules in a set order. Follow the numbers.

Where each thing lives, one answer:

| File | What it does |
|---|---|
| `<feature>/endpoint.py` | Parses the request, checks who is asking, returns the answer. |
| `<feature>/service.py` | The entry point of the use case. It calls `<feature>/workflow.py`. |
| `<feature>/logic.py` | Pure business decisions. |
| `<feature>/workflow.py` | Calls each lower module through its `<module>/api.py`, and records later actions. |

### 1. Pick the kind
| Kind | Use it when | What it is |
|---|---|---|
| `transaction` | Every step is a local write | One function in one `transaction.atomic` block: every step commits, or none does. |
| `later` | Something local must happen after the change commits, reliably | A later action per step: a row that is retried until done. |
| `external` | A step calls an outside service | Like `later`, and the step passes its `key` on as the provider's idempotency key. |

### 2. Name the owner module
- The owner module is the one that starts the flow. It must sit above every module it calls (`architecture/layers.toml`). A step in a peer module, or one above, is refused.
- If no module is above both, add one (`add-module`, with `ABOVE=`) or ask the owner to move a module up.

### 3. Order the steps
- List the steps as `module.function`, each a public name in that module's `<module>/api.py`.
- Put the ones that can't be undone last.

### 4. Find out what "give up" means
- The spec page and the owner's own words come first. If neither says, follow `docs/facts.md` › Decides: where it says ask, ask the owner, with your pick; where it says decide, write your pick as an agent default.
- For `later` and `external`: when the last try fails, the action waits for a person (`needs_person`). The point to settle: what the person does then, and what the customer sees meanwhile. Where the product shows it, build that as the step's `gave_up` (step 7).
- For `transaction`: what the customer sees when a step fails and nothing is saved.
- Record the answer on the module's spec page.

### 5. Scaffold it
Run `make new-workflow MODULE=<module> NAME=<name> KIND=<kind> STEPS=<module.function,...>`. `STEPS` is required. It works on a feature that exists (it adds `<feature>/workflow.py` and its tests and touches nothing else) and makes the feature first when it doesn't.
- If it refuses, read the fix it prints.
- A new `later:` way in is a new way in for any pending rule of this module: update the rule's `- Entry points:` line in `docs/rules.md` (or write `none apply yet (checked: …)`), or `make verify` fails.

### 6. Fill in the generated tests and see them fail
- Each generated test starts red and says `Fill in:` what it needs. Fill them in; keep each one failing for the right reason before you build.
- `later` and `external`: the job run twice does the work once; the same key twice is one action; an interrupted handler, run again, ends done with the effect once.
- `external`: the fake sees the same key twice and applies it once; a permanent error ends failed; the last try ends `needs_person`.
- With a `gave_up`: after the last try the feature's own row says so, and a retry that works sets it right.

### 7. Build
- The service calls the workflow. The workflow calls each lower module's `<module>/api.py`, never its internals.
- A step that changes something outside takes an idempotency key (`idempotency_key`) and is safe to run twice.
- `@later(..., gave_up=<function>)` is told when no more tries come: after the last try, `Permanent`, an unclear outcome or a dead worker. It writes what the customer or staff see then, so never count tries or hours yourself. Test it on the action itself: `monkeypatch` the step it calls so that it fails, then `run_job("later:<name>")` once for each try, with the clock two hours on each time (`time_machine`). A person's retry in a test: `call_command("later_actions", retry=<its id>)`, then `run_job` again.
- No later action records another: chains are not built in v0.
- Business decisions stay in `<feature>/logic.py` as pure functions.

### 8. Write the spec page
- A line for the flow is already on `docs/spec/<module>.md`: fill it in, in plain words: what starts it, the steps in order, and the answer to step 4.
- Run `make verify`.
