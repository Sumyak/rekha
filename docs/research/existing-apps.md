# Setting up apps that exist, with Opus 5.6

Tried on 1 January 2027, in the cloud, on separate copies of three open source apps (R128): [Plane](https://github.com/makeplane/plane) (Django and React), [Outline](https://github.com/outline/outline) (Node and React, Sequelize) and [Actual](https://github.com/actualbudget/actual) (TypeScript, SQL and JavaScript migrations). Five more were only read, for how apps name their commands, migrations and pages. The owner's answers were made up.

## The setup

- 13 to 14 files in each app; no product code, test or dependency. `rekha adopt plan` takes 1 to 3 seconds, `sh .rekha/check` about one.
- One new violation of each rule the app has was planted: all caught in all three. Harmless migrations were let through.
- The kept names were used 4, 34 and 38 times before, in other places than the made-up rule allows: none was reported.
- The apps' own format checks stayed green.

What the apps taught, each fixed: Plane checks a copyright line in every `*.py`, so Rekha's files don't carry that ending; formatters lay JSON and Markdown out their own way, so JSON is compared by what it says; Plane's git ignores `CLAUDE.md`, so the plan names what nobody else would get; a team's main branch is often not `main`.

**A fresh reviewer then tried to break it** and did, in 20 ways, each reproduced and fixed with a test: an import under another name went by, so did a file moved out of its allowed place, a data change through an ORM session, and a skip in Go or Ruby; the way back of a SQL migration was refused; and a guard of the app's own lost its hook. What stays open: an app's `settings.json` may come out laid out another way (its values stay), a plain password is not seen, and so is a migration in a new folder that isn't Django's.

## A real change, with and without the setup

One commit that each project made in December 2026 was given as a request in plain words, to a new Opus 5.6 agent in a copy from just before it: once as it was, once with the setup. The project's own tests from that commit were hidden and run afterwards.

| | Hidden tests | Tokens, in thousands | Minutes |
|---|---|---|---|
| Plane: a delete by somebody who isn't an admin keeps other people's work, without | 17 of 18 | 163 | 25 |
| with the setup | 17 of 18, the same one | 159 | 29 |
| Actual: enforcing OpenID blocks password logins, without | 57 of 57 | 198 | 25 |
| with the setup | 57 of 57 | 201 | 23 |

- **Equally right, and no dearer** in tokens: 2% under and 1% over. In time 14% over and 8% under, with four agents on one machine. The limit was 25%.
- The one test both miss wants a workspace admin treated as a member in one API. The request said the opposite, and both agents did what it said.
- With the setup, each agent also wrote the owner's decision down and ran the check. In both apps the agents without it found the same traps: Opus 5.6 needs no help to be right here. What the setup adds is what the code can't say, and the stops.
- **What an agent named as in its way:** "new behaviour goes out behind a switch" didn't say whether a repair counts. It now says that a repair needs none.

## A large, live app: how often it asks (2 January 2027)

A Django app in daily use, about 180 migrations, set up in a copy; the setup was then replayed over its last 54 merged changes.

| | Waited for a yes | of them for a migration |
|---|---|---|
| Rekha 0.4.2 | 16 of 54 | 11 |
| Rekha 0.4.3, the app's two own operations named | not counted again | 4 |

Most of the 11 changed no stored row: a lock timeout, a function or a trigger written out as SQL, and the app's own operation that forbids deleting. The other waits came from a rule on one file that nearly every feature adds to, which the plan now shows before the owner agrees. Of all 182 migrations 34 wait on 0.4.3: 16 run Python, 13 put their SQL together from another file, 5 change a column or rows.

## What it can't show

One run of each, in two apps. Agents started inside a cloud session run no hooks, so the guard didn't run in these four (it was tried by itself), and they were told to start no reviewer, which the page asks for: a change with the review costs more than measured here. No owner answered the questions, and no team has lived with it yet.
