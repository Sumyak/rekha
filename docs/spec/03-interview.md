# 03 · The interview

## How it asks (taken from the best existing skills, all MIT)

1. **Look before asking.** Read the folder and any brief first; facts are Rekha's job, the owner only makes decisions. *(Superpowers brainstorming, Matt Pocock's grilling)*
2. **Describe first, options later.** An open question is asked alone, in plain chat. *(Superpowers)*
3. **Then rounds of choices,** up to 4 per round: 2–4 options each, a header of at most 12 characters. The recommended option comes first with one line on why it matters; every other option says in one line what choosing it means. *(grilling, Spec Kit clarify)*
4. **Only ask what's unlocked:** a question waits until the answers it depends on are in. *(grilling)*
5. **Derive, don't ask.** What is at stake follows from the answers. Nobody picks a risk level.
6. **Write each answer at once,** as the owner's words or as a default. *(Spec Kit, Superpowers)*
7. **Play it back** and ask "what's wrong or missing?" *(Superpowers)*
8. **Three tiers:** core (always asked), 6 more (only if the owner says yes to G1), and the rest, which take their recommendation. Everything not asked is listed under **Defaulted**. "Skip" at any point takes the recommendations for the rest, with the exceptions in the tables.
9. **Runs in the main session.** Subagents can't use the question tool.

The questions, their options and what waits for what are data: `core/interview.toml`. `rekha interview next` returns the next round, and the init skill asks only that.

## Core questions

11, or 10 when B6 isn't asked; then G1. Options are listed recommended first.

| # | Header | Question | Options | What it changes |
|---|---|---|---|---|
| A0 | Name | What's it called? | (open; one line, at most 60 characters; no default) | The app header, the tab title, `AGENTS.md`, `docs/product.md` |
| A1 | Product | In two or three sentences: what are you building, and for whom? | (open) | `docs/product.md`, the first line of `AGENTS.md` |
| A2 | Users | Who uses it? | (open; plain words become code names; a word in another script is refused, never dropped: the agent gives it a name in a to z) | Roles; a demo login per role |
| B2 | Data | What sensitive data will it hold? (several) | Personal details · Health or children's data · Payments · None | R-PII; what is at stake |
| B6 | Data safety | How should the app protect the sensitive data it holds? | The basics · The basics plus extra locks · Only the customer can open it · In my own words | `docs/data-safety.md` (below) |
| B4 | AI | Will the product itself call AI models? | Yes · No | R-AI: one module calls providers and checks what comes back, prompts are versioned, evals run at live settings |
| C2 | Merge | How do finished changes get into the product? | They go in by themselves, risky ones ask me · Small ones go in by themselves, I approve the rest · I approve every change | Who merges (below) |
| C3 | Spec gaps | When the spec doesn't say what to do, should agents ask you first or decide? | Ask me first · Decide, note it in the spec and the PR, carry on (recommended when an agent merges) | One line in `docs/facts.md` |
| E3 | Orgs | Do several organisations share one app (customers' companies, or your own branches), each seeing only its own data? | No · Yes | R-TENANT: scoped queries and a leak test |
| E4 | Jobs | Any work that runs later or on a schedule? | Yes · No | A job queue and a worker |
| B3 | Never | What must never happen? Rekha proposes 3–5; you edit, remove or add. | (open, with proposals) | Each becomes a rule with a check and a planted violation (section 05) |
| G1 | 6 more | Answer 6 more now, so agents ask less later? | Skip for now · Answer 6 more | Asks the next table |

**The 6 more**

| # | Header | Question | Default when skipped |
|---|---|---|---|
| A3 | First flow | Which one flow must work first? | Left out: a made-up flow would read as the owner's |
| S1 | Stage | Pilot with real users · Prototype · Production at scale | Pilot: what is built is on when it ships (R-STAGE). The other two change nothing in v0 |
| H1 | Critical | Which modules hold your critical rules? | The modules the nevers name and those that hold records that must never change, shown as proposed |
| F1 | Look | 1–3 products whose look you like, and why | "Not named yet": Rekha's plain look |
| F2 | Device | Both · Phone first · Desktop first | Both |
| A4 | Words | Words that mean something special in your field | None |

**Defaulted in v0:** B5 Records (none; B3's text asks for them too), C1 Decider (you, in the session), C4 Reports (plain words), D1 Tasks (GitHub issues), D4 Workspace (this machine), E1 Stack (the pack), E2 Sign-in (email and password), E5 Hosting (decide later), E6 Languages (English), E7 Chat bot (no), E8 Alerts (a GitHub issue), F3 Access (WCAG AA). Where v0 builds only the default, the playback lists it under "Fixed in this version", from the same source the refusal uses.

**The stack** is Django + React, and nobody is asked. Where the owner's words ask for Node or TypeScript, the first answer is saved with `--pack node-react`, and the draft keeps it up to the profile (R137).

**The module map** (layers from top to bottom, the first module, its first feature, the modules that take part in the first flow) is proposed by the agent and saved like an answer, as soon as G1 is skipped or right after A3. `rekha interview next` gives the names the stack already uses, so they aren't proposed.

## What is at stake

There is no risk question and no strictness level (R104). The questions it used to answer are answered by what the product holds, from `core/stakes.toml`:

| At stake | When |
|---|---|
| Real people's data | B2 names any |
| Money | B2 names payments |
| Health or children's data | B2 names it |
| Modules where a mistake is costly | H1 names any |

With nothing on the list, a repo has every rule, the guard, `make verify`, the one reviewer and the ask-first list. With something on it, section 05 says what is added. It never depends on the size of the app or on a level somebody set: the large-app test found size changes what can break, not how much it matters (`docs/research/large-app.md`). `make health` proposes an item when the code outgrows the answers (section 10).

**The ask-first list is the same for everyone** and short (section 05). In the tests the longer lists made agents stop for harmless work, and once leave out a protection a table needed.

## The nevers (B3)

- The skill proposes 3 to 5 from A1 and B2, one clear sentence each. The render copies the sentence word for word.
- Each maps to a kind of check with parameters, from a fixed menu (section 05), or is saved as "prose only" with a reason in words.
- **Each check is tried before it is saved** (R080), on examples that break it. When it catches none, or the pattern can't be what code holds (a brand, a file path, a name code uses everywhere, a folder without `/**`), nothing is saved and the refusal says which, why, and what to give instead.
- A rule about an outside service is two nevers with one sentence: its web address and its package.
- After confirm and before the first commit, `rekha interview never` changes one never's kind of check on the owner's word. Later it takes a decision. Any other answer changes with `rekha change` (section 02).

## Who merges (C2, R086)

Always asked, and never answered for the owner. The recommendation is that changes go in by themselves after the checks, with risky ones asked; its line says what the owner gives up: they see most changes only after they are in. **Silence keeps control:** skipped, the owner approves every change, and the playback says Rekha suggests the other. The owner can change it later by saying so (section 05).

## How sensitive data is protected (B6, R083, R084)

| Answer | What it means |
|---|---|
| The basics | HTTPS, disk and backup encryption switched on at the host and checked there, keys only in the host's settings, each role sees only what it needs, and a keeping and deletion rule the owner sets |
| The basics plus extra locks | The app also encrypts the few fields whose leak hurts most, with keys kept apart from the database. Such a field is found again by its exact value only. Whoever takes over the running app, and staff with access to the keys, can still read it |
| Only the customer can open it | The customer holds the key: no search, AI, reports or support on that part, and a lost key means lost data. Rarely for everything; never recommended |
| In my own words | The owner's own plan, word for word |

- **Asked only when** B2 names health, children's or payment data; the extra locks are recommended there. Otherwise, and on a skip, it is the basics, marked as a default: a skip doesn't agree to the extra work.
- It changes one page, `docs/data-safety.md`, which agents read before they store the first sensitive data. No check, no library, no encryption code, and no claim that a law is met.

## The playback

One short page (`rekha interview playback --text`), which reads back every answer the owner gave: the product, its modules, the first flow, the stage, what is at stake and what that adds, how the data is protected, each never with what keeps it in plain words (a test in one module says "and in no other"; a record nobody can change says that a mistake needs a new one), what it looks for and what it can't see, who merges and what is asked first, the stack, then **Defaulted** and **Fixed in this version**. Rekha's standard rules are one line.

- What the agent proposed on the skip path (nevers, module map) shows as proposed, "say if wrong", never as the owner's (R073).
- Only a clear yes to "What's wrong or missing? If nothing is, say yes and I set it up. After that an answer can still change, with more work" confirms.

## Saving answers

- A several-choice answer, A4, H1 and the nevers are JSON lists. A refusal says the fix as a whole command to copy; one that follows "like:" is only an example.
- Role, module and feature names are at most 40 characters, words joined by one `_`, and not a name the stack uses.
- Once `.rekha/profile.json` exists, `next`, `answer` and `confirm` refuse. A draft beside a profile is never read.
