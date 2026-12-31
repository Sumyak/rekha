---
last_verified: 2026-12-20
---

# Payments

Purpose: the money for each order, as the payment provider reports it.

The source of truth for how the payments module behaves. Change this page first, then the tests, then the code.

## What it does

Written from the interview on 2026-12-20; correct it as the module grows.

- The product: Corner Shop Orders: An ordering tool for small shops: owners take orders, staff pack them.
- Who uses it: not said yet. The product's users are owner, staff, customer.
- The first flow starts in `orders`; this module's part in it is unknown.
- Critical: yes. The owner named it a critical module, so its changes get extra review (AGENTS.md).

## Rules

One bullet per rule, each with an example (an input and what must happen).

- A payment starts as `pending`, with the order's total and a reference the provider uses for it.
- `paid` when the provider says the money came in; `refunded` once all of it went back. `refunded_cents` is what went back so far.
- Owners and staff see their own shop's payments.

The owner's nevers that touch this module (all of them are in `docs/rules.md`):

- Never call the payment provider outside payments (R-NEVER-1)

## Current behaviour set by agents

Where this page didn't say and an agent chose (R068), one line each: "Current behaviour (agent default, YYYY-MM-DD, PR #n): what it does, and why". A line here grants nothing, and gives way to any owner decision on the same point.

None yet.

## Additions

A dated line for each change, with its decision number.
