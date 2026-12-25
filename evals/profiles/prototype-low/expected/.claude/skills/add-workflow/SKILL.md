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
| `<feature>/workflow.py` | Calls each lower module through its `<module>/api.py`. |

### 1. Pick the kind
This repo has no background jobs, so one kind is here: `transaction`, one function in one `transaction.atomic` block: every step commits, or none does. A flow that must happen after the commit needs background jobs: ask the owner.

### 2. Name the owner module
- The owner module is the one that starts the flow. It must sit above every module it calls (`architecture/layers.toml`). A step in a peer module, or one above, is refused.
- If no module is above both, add one (`add-module`, with `ABOVE=`) or ask the owner to move a module up.

### 3. Order the steps
- List the steps as `module.function`, each a public name in that module's `<module>/api.py`.
- Put the ones that can't be undone last.

### 4. Find out what "give up" means
- The spec page and the owner's own words come first. If neither says, follow `docs/facts.md` › Decides: where it says ask, ask the owner, with your pick; where it says decide, write your pick as an agent default.
- The point to settle: what the customer sees when a step fails and nothing is saved.
- Record the answer on the module's spec page.

### 5. Scaffold it
Run `make new-workflow MODULE=<module> NAME=<name> KIND=<kind> STEPS=<module.function,...>`. `STEPS` is required. It works on a feature that exists (it adds `<feature>/workflow.py` and its tests and touches nothing else) and makes the feature first when it doesn't.
- If it refuses, read the fix it prints.
- A new `later:` way in is a new way in for any pending rule of this module: update the rule's `- Entry points:` line in `docs/rules.md` (or write `none apply yet (checked: …)`), or `make verify` fails.

### 6. Fill in the generated tests and see them fail
- Each generated test starts red and says `Fill in:` what it needs. Fill them in; keep each one failing for the right reason before you build.

### 7. Build
- The service calls the workflow. The workflow calls each lower module's `<module>/api.py`, never its internals.
- Business decisions stay in `<feature>/logic.py` as pure functions.

### 8. Write the spec page
- A line for the flow is already on `docs/spec/<module>.md`: fill it in, in plain words: what starts it, the steps in order, and the answer to step 4.
- Run `make verify`.
