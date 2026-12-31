---
last_verified: 2026-12-20
---
# Data safety

How Corner Shop Orders protects the sensitive data it holds. The owner decides; the team keeps this page true. Where nobody has decided, it says so: never fill a point with a guess.

**Agents, before the first model or field that stores sensitive data:** what is decided here, build that way. What isn't is the owner's choice, not a spec gap: ask them once, in plain words, with your pick. Write their answer under its heading with the date, also when they want to decide it another day.

## What the owner said

"How should the app protect the sensitive data it holds?" (2026-12-20; the owner skipped this question, or wasn't asked, so this is the default)

> The basics

## What this protects, and what it doesn't

- **Protects from, once the points below are done:** someone listening in on the connection; a person who signs in and tries to see more than their role allows; and a disk or backup stolen from the host.
- **Doesn't protect from:** a copy of the database that gets out another way (a leaked password, an export left lying around): all of it can be read. Someone who takes over the running app, and anyone on the team with access to the host, can still read the data too. Never tell a customer that your team can't read their data.

## What we hold, and where

Kinds: personal details, health or children's data.

- **People who sign in** (`accounts`): their email address, not encrypted by the app, and their password as a one-way hash, never the password itself.

- **What AI jobs answered** (`ai`): the checked answer, emptied after the days `backend/modules/ai/live.toml` names (30 unless changed). What was sent isn't kept. It does go to the AI provider: email addresses and phone numbers are masked first, unless a job's settings say it needs them; names and everything else in the text are sent as they are.

Nothing else is stored yet: add each table and field here when it is built.

## What is encrypted, and how

- **Between people and the site:** HTTPS only, set in `backend/config/settings/production.py`. The link between the app and its database is the host's: not checked yet.
- **Disks and backups:** encryption switched on at the host. Not checked yet: look at the host, then write here what it said and the date.
- **Single fields, encrypted by the app:** none. Only for data whose leak would hurt most: such a field can't be searched or sorted in the usual way, and if its key is lost, so is the data. The owner decides which, if any.

## Who holds the keys, and how they are changed

Keys are only in the host's settings, never in the database or this repo. Who can open those settings, and when and how a key is changed: not decided yet.

## Who can see what

Each role sees only what its work needs, checked on the server and not only on the screen. Write here what each role may see, as it is built.

## Who looked at it

The app writes this down by itself. A table that says something about a person is a `SensitiveModel` (`modules.core.api`), and each of its rows that a request reads leaves a line: who, which record, when, and which part of the app. The line is written before the answer leaves; if it can't be, nothing is shown. The app refuses to change or delete a line, and a line holds ids, never the details. `make seen RECORD=patients.Patient:12` says who was shown one record, and `make seen USER_ID=5` what one person was shown.

- **`make verify` stops a table that looks like it is about a person and isn't one:** it links to a sensitive table, or is one user's own, or has a column like a date of birth or a diagnosis. Other tables about a person are for whoever writes them to mark.
- **It says what the app read for somebody, not what they read on the screen.** A list shows as all its records. A count or a sum leaves no line, and neither do ids alone, even the ids of everyone with one illness.
- **It doesn't see** background jobs, someone who opens the database itself, a thread that a request starts, rows kept in a cache for the next request, database views and some raw SQL: the notes in `backend/modules/core/seen/sensitive.py` say which. A file made for somebody by a job, like an export: make its table a `SensitiveModel`, and who fetched it is written down.
- **How long the lines are kept:** not decided yet. Until the owner decides, all of them.

## How long it is kept

Not decided yet. The owner sets the rule.

## How it is deleted

Not decided yet. The owner sets the rule: what happens when the time is up, when a person asks, and in the backups.

## Which outside services receive it

None yet, as nothing is built. List each one here, the host included, with what it receives, before it gets any.

## Using the data to improve the product

Not decided yet. Until the owner decides, the data isn't used that way: not to study trends, and not to train or test AI models. Building the product doesn't wait for this.

If the owner says yes:

- Work from a separate copy with names, contact details and ID numbers taken out.
- Free text, like notes and messages, can hold a name too: check it as well, or leave it out.
- What is left can still point to one person when it is rare, like an unusual illness in a small town. Leave such rows out, or group them.
- The customer's contract, and the consent text people agree to, must say so first.

## Not decided yet

Take a line out once its answer is written above.

- Who can open the host's settings, and when and how a key is changed.
- How long each kind of data is kept.
- How it is deleted, in the backups too.
- Whether any single field needs encrypting by the app.
- Whether the data may be used to improve the product.

## Legal texts

Privacy policy, consent and data protection law: agents can draft the texts; the owner and a lawyer approve them. Nothing on this page says that the product meets a law.
