# 03 · The interview

## How it asks (taken from the best existing skills, all MIT)

1. **Look before asking.** Read the folder and any brief first. Never ask what is already answered. Facts are Rekha's job; the owner only makes decisions. *(Superpowers brainstorming, Matt Pocock's grilling)*
2. **Describe first, options later.** Open questions ("what are you building?") come first and one at a time, because options steer. *(Superpowers)*
3. **Then rounds of choices.** Related choices are asked together, up to 4 per round (the question tool's limit, 2–4 options each). The recommended option is listed first and labelled "(Recommended)". Each question carries one line on why it matters. Accepting the recommendation is one keypress. *(grilling's "yes accepts", Spec Kit's clarify)*
4. **Only ask what's unlocked.** A question waits until the answers it depends on are in. *(grilling's "frontier")*
5. **Write each answer at once,** as `Q → A`, labelled either "owner's words" or "Rekha default, because …". *(Spec Kit's clarifications log, Superpowers' theirs-vs-proposal)*
6. **Play back each part** in a few lines and ask "what's wrong or missing?" *(Superpowers)*
7. **Budget:** about 20 decisions, about 15 minutes. "Skip" at any point takes the recommendations for the rest, and those are listed as **Defaulted** in the final playback so nothing is silently decided.

## The questions

Six parts, in order. "→" says what the answer changes in the repo.

### A · The product (open, one at a time)

| # | Question | → Changes |
|---|---|---|
| A1 | In two or three sentences: what are you building, and for whom? | `docs/product.md`; the first lines of AGENTS.md |
| A2 | Who uses it? List the kinds of users (e.g. admin, staff, customer). | Roles in the sign-in setup; test users; who each screen is for |
| A3 | Which one flow must work first? Walk me through it. | The first module and its spec page; the first browser test, as a placeholder |
| A4 | Any words that mean something special in your field? (skip is fine) | `docs/glossary.md`; agents use these words in code and docs |

Then: a playback of A.

### B · Risk: what a mistake costs

| # | Question | Options (first = recommended, chosen from A1) | → Changes |
|---|---|---|---|
| B1 | What does a mistake cost? | Low: it annoys someone · Medium: money, lost data or trust · High: health, safety, legal, or money moved | The **strictness level** (table below) |
| B2 | What sensitive data will it hold? (pick several) | Personal details · Health · Payments · Children's data · None | Rules: no personal data in logs, fixtures or prompts (a check scans for it); never copy production data into tests |
| B3 | What must **never** happen? Rekha proposes 3–5 from A1 and B2, and you edit, remove or add. | e.g. "never log a phone number", "never send AI-written text to a user unapproved", "never show one customer's data to another" | Each becomes a rule in `docs/rules.md` with a check and a planted-violation test. The owner confirms the check type for each: test, lint, hook or database trigger. |
| B4 | Will the product itself call AI models? | No · Yes | If yes: one module is the only code that calls AI providers (enforced by boundary lint); prompts are versioned files; each prompt has test cases; an eval gate before a prompt goes live; "AI proposes, people decide" as a default rule |
| B5 | Is there anything that, once written, must never change or be deleted (audit trail, approved records)? | No · Yes: name them | Append-only tables, enforced by database triggers, with tests |

**Strictness levels (B1).** Each level includes the one above it.

| Level | Adds |
|---|---|
| Low | AGENTS.md map; one verify command; Stop hook; tests can't be skipped or deleted; one review agent; evidence in PRs |
| Medium | Module boundaries enforced; debt ratchet; every "never" rule tested; migration review agent; a person merges |
| High | Safety review agent on anything touching a rule; append-only triggers; AI eval gate; ask-first list enforced by hooks; no production access for agents; a second agent reviews every change |

Then: a playback of B, with the rules listed and their checks.

### C · Who decides, who merges

| # | Question | Options (first = recommended) | → Changes |
|---|---|---|---|
| C1 | Who decides how the product behaves, and where should agents ask them? | You, in the session · You, on the GitHub issue · Someone else (name) | AGENTS.md "Who decides"; where agents post questions |
| C2 | Who merges PRs? | A person · An agent, after checks and reviews pass · An agent for low-risk changes, a person for the rest | If a person: a hook blocks agents from merging |
| C3 | What must always ask you first? (pick several; the recommendations follow from B1) | Changes to existing data (migrations) · Anything users receive, including wording · Sign-in and permissions · Payments · Deleting anything · New dependencies · Production settings | The ask-first list in AGENTS.md; hooks where it's mechanical (e.g. a new migration file asks first) |
| C4 | How should agents report to you? | Plain words, no code · Technical | The reporting skill's style |

### D · How agents work

| # | Question | Options (first = recommended) | → Changes |
|---|---|---|---|
| D1 | Where does work come from? | GitHub issues · Linear · ClickUp · Chat only | The task source in AGENTS.md; `/rekha:feature` reads from it |
| D2 | Will any agent run on its own, unattended (a bot, a scheduled builder)? | Not now · Yes | If yes: the role split in section 06 (an agent reading others' text holds no keys); a sandbox is required |
| D3 | Can agents read production? | No · Read-only, counts and ids only | If read-only: a read-only database user and a rule on what may be printed |
| D4 | Where do agents work? | This machine, one worktree per task · Cloud sessions · Both | The worktree script; a cloud setup section in AGENTS.md |

### E · Stack (v0 is fixed to Django + React; these fill in the details)

| # | Question | Options (first = recommended) | → Changes |
|---|---|---|---|
| E1 | Confirm the stack? | Python 3.13, Django, Django Ninja for the API, PostgreSQL; React, TypeScript, Vite; typed client generated from the API | The templates |
| E2 | How do people sign in? (several) | Email and password · Google · Phone OTP | Sign-in done by the backend (django-allauth); React only shows the buttons |
| E3 | Do many organisations share one app, each seeing only its own data? | No · Yes | If yes: every query goes through one scoping helper, enforced by a check; a cross-organisation leak test |
| E4 | Any work that runs later or on a schedule (reminders, nightly jobs)? | Yes · No | A Postgres-backed job queue (no Redis) and a worker |
| E5 | Where will it be hosted? | Decide later · Railway · Render · Fly | A Dockerfile either way; a deploy page for the chosen host |
| E6 | Which languages will the UI show? | English only · More (name them) | Translation setup from day one |

### F · Look and feel (short)

| # | Question | Options | → Changes |
|---|---|---|---|
| F1 | Name 1–3 products whose look you like, and why. (open) | — | `DESIGN.md` seed; the design skill gets these as references |
| F2 | Main device? | Both phone and desktop · Phone first · Desktop first | Screenshot widths required in PR evidence (390 and 1280 px by default) |
| F3 | Accessibility level? | WCAG AA · Basic | Automatic accessibility checks in browser tests |

## The end

1. **Final playback, one page:**
   - the product;
   - the strictness level;
   - the rules and their checks;
   - who decides and who merges;
   - the ask-first list;
   - the stack;
   - **Defaulted:** everything taken without asking.
2. "What's wrong or missing?" Change anything; then confirm.
3. Only then does `init` write the repo (section 02, step 5).

## Notes for building it

- **Test early:** that a skill reliably uses the question tool, and how "(Recommended)" shows. Both are undocumented.
- **Subagents can't ask questions,** so the interview runs in the main session. Fact-finding (reading the brief, the folder) can go to a subagent.
- **Unknown answers:** an answer that doesn't fit any option is kept in the owner's words and handled in the playback. It is never forced into an option.
