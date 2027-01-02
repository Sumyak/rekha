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

- **AI jobs:** say here what each one sends to the AI provider and what of its answer is kept, when the first is built.

Nothing else is stored yet: add each table and field here when it is built.

## What is encrypted, and how

- **Between people and the site:** HTTPS only, set in `backend/config/app.ts`. The link between the app and its database is the host's: not checked yet.
- **Disks and backups:** encryption switched on at the host. Not checked yet: look at the host, then write here what it said and the date.
- **Single fields, encrypted by the app:** none. Only for data whose leak would hurt most: such a field can't be searched or sorted in the usual way, and if its key is lost, so is the data. The owner decides which, if any.

## Who holds the keys, and how they are changed

Keys are only in the host's settings, never in the database or this repo. Who can open those settings, and when and how a key is changed: not decided yet.

## Who can see what

Each role sees only what its work needs, checked on the server and not only on the screen. Write here what each role may see, as it is built.

## Who looked at it

Not built yet, and the law may ask for it: a record of who was shown which person's data, when, and through which part of the app. Build it with the first table about a person: a row in an append-only table (`select app_append_only('...')` in its migration) for each record an endpoint gives out, written in the same transaction as the read, with ids and never the details. Ask the owner how long the lines are kept.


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
