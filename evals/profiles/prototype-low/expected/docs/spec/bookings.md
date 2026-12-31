---
last_verified: 2026-12-20
---

# Bookings

Purpose: unknown

The source of truth for how the bookings module behaves. Change this page first, then the tests, then the code.

## What it does

Written from the interview on 2026-12-20; correct it as the module grows.

- The product: Shelf Booking: A booking page for one shop: customers pick a time to collect an order.
- Who uses it: owner, customer (the users the first flow's words name; the first screen is on their menus).
- Starts the first flow: Customer picks a time → owner sees the booking → owner confirms it. Its first feature is `book_slot` (`backend/modules/bookings/book_slot/`).
- Critical: no.

## Rules

One bullet per rule, each with an example (an input and what must happen).

The owner's nevers that touch this module (all of them are in `docs/rules.md`):

- Never call the slot-calendar service outside the bookings module (R-NEVER-1)
- Never take a booking for a time that has passed (R-NEVER-3)

## Current behaviour set by agents

Where this page didn't say and an agent chose (R068), one line each: "Current behaviour (agent default, YYYY-MM-DD, PR #n): what it does, and why" (leave the PR out when there is none yet). A line here grants nothing, and gives way to any owner decision on the same point.

None yet.

## Additions

A dated line for each change, with its decision number.
