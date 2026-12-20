# Filled files for the sample run

What an agent writes in `prototype-low` (tests/samples/steps.py, the `plan08` step), at the same paths as in the repo.
Made-up names only. `regulated-high` uses `tests/fixtures/flows/` and `tests/scenarios/reminders.py`.

- `flow/`: the `billing` module (after `make new-module NAME=billing`), and the one kind of flow a product without
  background jobs can have (`make new-workflow MODULE=bookings NAME=close_booking KIND=transaction
  STEPS=billing.charge,billing.fee`).
- `rule/`: the rule "never take a booking for a time that has passed", with its table test and nothing else: at Low
  no test through a way in is asked for.
