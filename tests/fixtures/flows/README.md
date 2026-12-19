# Filled flows (plan 08 T8)

What an agent writes after `make new-workflow`, for the sample run (`tests/pack/test_scaffolds.py`, and plan 08
T13's `plan08` step). Made-up names only. In a `full-high` render, after `make new-module NAME=billing` and
`make new-adapter MODULE=billing NAME=card_gateway`:

- `billing/`: the module the flows call. `charge` and `fee` are local writes; `refund` calls the card gateway
  with an idempotency key. Then `make new-migration MODULE=billing`.
- `close_order/` (`KIND=transaction STEPS=billing.charge,billing.fee`): the endpoint, the service that calls the
  workflow, and the filled tests.
- `charge_later/` (`KIND=later STEPS=billing.charge,billing.fee`): the filled tests.
- `refund_order/` (`KIND=external STEPS=billing.refund,billing.fee`): the filled tests.

Each file goes to the same place under `backend/modules/` (`billing/…`) or `backend/modules/orders/` (the three
features). The generated `workflow.py` files are used as they are.

A flow adds ways in to `orders` (the endpoint, the later actions), so the pending rule R-NEVER-3 is looked at
again: its `- Entry points:` line names them, as the rule check's fix says (plan 08 T9).

`tests/scenarios/refunds.py` (plan 08 T17, scenarios 4 and 6) builds its two refund flows from `billing/` too.
