---
last_verified: 2026-12-20
---

# Orders

Purpose: the orders a shop takes, from placing to pickup.

The source of truth for how the orders module behaves. Change this page first, then the tests, then the code.

## What it does

Written from the interview on 2026-12-20; correct it as the module grows.

- The product: Corner Shop Orders: An ordering tool for small shops: owners take orders, staff pack them.
- Who uses it: staff, customer (the users the first flow's words name; the first screen is on their menus).
- Starts the first flow: Customer places an order → staff see it → staff mark it packed. Its first feature is `place_order` (`backend/modules/orders/place_order/`).
- Critical: yes. The owner named it a critical module, so its changes get extra review (AGENTS.md).

## Rules

One bullet per rule, each with an example (an input and what must happen).

- An order has a customer of the shop, at least one line, each with a quantity of 1 or more, and may have a pickup slot of the shop. An order with no lines is refused.
- The total is the sum of quantity times unit price, in cents: 2 × 150 is 300.
- Placing an order starts its payment (see [payments](payments.md)); the order keeps the payment's reference.
- Only an open order can be cancelled. A packed one is refused.
- Owners and staff place and cancel orders, only their own shop's.
- A pickup slot has a time and a capacity. Nothing uses the capacity yet.

The owner's nevers that touch this module (all of them are in `docs/rules.md`):

- Never change a signed agreement (R-NEVER-2)
- Never send an order reminder after 9 pm (R-NEVER-3)

## Current behaviour set by agents

Where this page didn't say and an agent chose (R068), one line each: "Current behaviour (agent default, YYYY-MM-DD, PR #n): what it does, and why". A line here grants nothing, and gives way to any owner decision on the same point.

None yet.

## Additions

A dated line for each change, with its decision number.
