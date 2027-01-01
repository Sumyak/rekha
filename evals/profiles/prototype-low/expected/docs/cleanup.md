---
last_verified: 2026-12-20
---
# Cleanup ledger

Anything made outside the repo for a while (test data, an open port, a temporary key, a one-off job) gets a row here the moment it is made. The day is written like 2027-01-31; `make health` lists each row whose day has passed. Agents never delete anything in production: they remind the owner.

What is left over in the code itself needs no row: `make cleanup` lists it and removes nothing, and `/cleanup` has an agent take out at most five things in one pull request. To get that every week, the owner makes a scheduled task at claude.ai/code/routines: this repo, weekly, with the prompt "Run the cleanup skill".

| What it is | Where it is | Made by | Remove by |
|---|---|---|---|

## Kept on purpose

Code that looks unused and stays: its name as `code`, and why.
