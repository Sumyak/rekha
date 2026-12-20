# 03 · The interview

## How it asks (taken from the best existing skills, all MIT)

1. **Look before asking.** Read the folder and any brief first; facts are Rekha's job, the owner only makes decisions. *(Superpowers brainstorming, Matt Pocock's grilling)*
2. **Describe first, options later.** Open questions come first, one at a time. *(Superpowers)*
3. **Then rounds of choices,** up to 4 per round. The tool's limits: 1–4 questions, 2–4 options each, a header of at most 12 characters. The recommended option comes first, labelled "(Recommended)", with one line on why it matters. *(grilling, Spec Kit clarify)*
4. **Only ask what's unlocked:** a question waits until the answers it depends on are in. *(grilling)*
5. **Derive, don't ask, where the risk level decides it.** The ask-first list, unattended agents and production access are proposed from B1 and shown in the playback for correction, not asked one by one. *(Critique: fewer questions, less fatigue.)*
6. **Write each answer at once** as `Q → A`, labelled "owner's words" or "Rekha default, because …". *(Spec Kit, Superpowers)*
7. **Play back each part** and ask "what's wrong or missing?" *(Superpowers)*
8. **Two depths:**
   - **Core:** 13 questions (the first is A0, the name), plus F1 and F2 when there's a UI (always, with the v0 pack). About 10 minutes. Always asked.
   - **Detailed:** in v0 every detailed question takes its recommendation and is listed as **Defaulted** in the playback. In v1 a depth question (G1) offers to ask them.

   "Skip" at any point takes the recommendations for the rest.
9. **Runs in the main session.** Subagents can't use the question tool; fact-finding can go to a subagent.

## Core questions (always asked)

"→" says what the answer changes. Options are listed recommended first; the actual recommendation is chosen from earlier answers.

| # | Header | Question | Options | → Changes |
|---|---|---|---|---|
| A0 | Name | What's it called? | (open; one line, at most 60 characters; no default, so it can't be skipped) | The app header, the browser tab title, `AGENTS.md` and `docs/product.md` |
| A1 | Product | In two or three sentences: what are you building, and for whom? | (open) | `docs/product.md`; the first lines of AGENTS.md |
| A2 | Users | Who uses it? List the kinds of users. | (open) | Roles; a demo login per role in the seed data |
| A3 | First flow | Which one flow must work first? Walk me through it. | (open) | The first module and its spec page; the first browser test, as a placeholder |
| S1 | Stage | What stage is it at? | Pilot with real users · Prototype · Production at scale | **Pilot:** built means on, no new switches or "off by default" (R-STAGE; the pilot's lesson: agents kept adding switches). In v0, Prototype and Production render as their B1 level. Their own effects (lighter checks; flags with gradual rollout) come in v1. |
| B1 | Risk | What does a mistake cost? | High: health, safety, legal, money moved · Medium: money, lost data or trust · Low: it annoys someone | The strictness level (table below) |
| B2 | Data | What sensitive data will it hold? (several) | Personal details · Health or children's data · Payments · None | No personal data in logs, fixtures or prompts; production data never copied into tests |
| B3 | Never | What must **never** happen? Rekha proposes 3–5 from A1, B1 and B2; you edit, remove or add. | (open, with proposals) | Each becomes a rule with a check and a planted-violation test; the owner confirms each check type |
| B4 | AI | Will the product itself call AI models? | Yes · No | If yes: one module is the only caller of AI providers; prompts are versioned; test cases; evals run at live settings; the production eval is the gate |
| C2 | Merge | How do finished changes get into the product? | They go in by themselves, risky ones ask me · Small ones go in by themselves, I approve the rest · I approve every change | Branch protection settings; review requirements |
| E3 | Orgs | Do many organisations share one app, each seeing only its own data? | No · Yes | If yes: scoped queries, enforced, plus a leak test |
| E4 | Jobs | Any work that runs later or on a schedule? | Yes · No | A job queue and a worker |
| H1 | Critical | Which modules hold your critical rules? Rekha proposes them from B3 (e.g. the ones that decide what users receive or flag risk). | (open, with proposals) | Those modules get stricter checks, not more layers: rules only in `logic.py`, a table test for every rule, the safety reviewer on every change (section 04). Full hexagonal is not offered: research found it costs agents more and fights Django |

**When the product has a UI,** F1 Look and F2 Device are asked here too; F3 defaults to WCAG AA (R020).

Then a playback of the core. The derived parts (ask-first list, unattended agents, production access, security, QA agent) are shown here for correction.

## Strictness levels (B1)

Each level includes the one above it.

| Level | Adds |
|---|---|
| Low | AGENTS.md map; the verify commands; Stop hook; tests can't be skipped or deleted; every "never" has a check and a planted violation; the spec reviewer on every PR; evidence in PRs; branch protection where the GitHub plan allows it (otherwise pre-push and the nightly run, section 05) |
| Medium | Module boundaries enforced; the migration, security and safety reviewers when their area changes (section 09); code owners on guard files; a hook asking before new migration files (that do more than add tables or columns: 2026-12-19, R071) |
| High | The whole ask-first list enforced where a path or command identifies it (production settings, new packages via `make add-dep`), with the async route for unattended agents; no production access for agents; a person approves every new package; the security reviewer on every critical-module change |

Rules that follow an answer, not a level, apply at every level when the answer is yes: R-AI (B4), R-APPEND (B5), R-TENANT (E3), R-PII (B2). **Merging:** C2 decides, at every level. Rekha recommends that an agent merges after the checks and reviews, at High too; a skipped or missing answer is a person (2026-12-20, R086).

## Derived from B1 (shown in the playback, not asked)

| Item | Low | Medium | High |
|---|---|---|---|
| Ask-first list | Deleting anything, an outside service the owner hasn't named (2026-12-19, R071) | + a new migration that does more than add tables or columns (2026-12-19, R071; was: migrations that change existing data) | + new dependencies, anything users receive (wording, legal, consent and price text) but not a screen's other text (labels, headings, buttons, errors, status) (2026-12-19, R082; was: anything users receive (wording included)), sign-in and permissions, payments, production settings |
| Unattended agents | Only in a container or VM, at health level 4 (section 10) | Same | Same, and ask-first items go through the async route (section 07) |
| Production access for agents | Read-only, counts and ids | Read-only, counts and ids | None |
| Dependency and code security | Warn on new packages, 1-day cooldown, weekly CVE audit | Block unknown packages, 3-day cooldown, audit every PR, Semgrep | A person approves new packages, 7-day cooldown, no source builds, nightly audit, security review on critical modules (section 05) |
| QA agent | Off | Opt-in, with a usage cap | On, with a usage cap |

## Detailed questions (defaulted in v0; asked in v1 if G1 = Yes)

| # | Header | Question | Options (recommended first) | → Changes |
|---|---|---|---|---|
| A4 | Words | Any words that mean something special in your field? | (open; skip is fine) | `docs/glossary.md` |
| B5 | Records | Anything that, once written, must never change or be deleted? | No · Yes: name them | Append-only tables via database triggers, with tests |
| C1 | Decider | Who decides product behaviour, and where should agents ask? | You, in the session · You, on the GitHub issue · Someone else | AGENTS.md "Who decides" |
| C4 | Reports | How should agents report to you? | Plain words, no code · Technical | Report skill style |
| D1 | Tasks | Where does work come from? | GitHub issues · Linear · ClickUp · Chat only | Task source in AGENTS.md |
| D4 | Workspace | Where do agents work? | This machine, one worktree per task · Cloud sessions · Both | Worktree script (own database and port each); cloud setup notes |
| E1 | Stack | Confirm the stack? | Django + React pack as written (section 04) · Change something | The pack |
| E2 | Sign-in | How do people sign in? (several) | Email and password · Google · Phone OTP | django-allauth setup |
| E5 | Hosting | Where will it be hosted? | Decide later · Railway · Render · Fly | Dockerfile; a deploy page |
| E6 | Languages | Which languages will the UI show? | English only · More | Translation setup |
| E7 | Chat bot | Will a bot read your team chat, issues or tasks and act on them? | No · Yes | If yes: the chat-bot role in section 07 (no keys, checked append-only outputs). If no: that role isn't written |
| E8 | Alerts | Where should the watchdog and nightly failures alert you? | A GitHub issue · Email · Team chat | The watchdog's alert route (section 10) |
| F1 | Look *(core when there's a UI)* | Name 1–3 products whose look you like, and why. | (open) | `docs/design.md` seed |
| F2 | Device *(core when there's a UI)* | Main device? | Both · Phone first · Desktop first | Screenshot widths for evidence |
| F3 | Access | Accessibility level? | WCAG AA · Basic | Accessibility checks in browser tests |

The v0 pack (Django + React) always has a UI and a database. Later packs without them skip the F questions and the screenshot rules, or E3, B5 and the migration rules (section 06: pack capabilities).

## The end

1. **Final playback, one page:**
   - product and stage;
   - strictness;
   - rules and their checks;
   - who decides and merges;
   - ask-first list;
   - stack;
   - **Defaulted**.
2. "What's wrong or missing?" Change anything, then confirm.
3. Only then does the render run.

## To test first when building

- That a skill reliably opens the question tool, and how "(Recommended)" shows.
- That the core takes under 10 minutes for someone who knows their product.

## Addition (2026-12-14, R027): the name question

The core starts with A0, "What's it called?": a short free-text answer, one line of at most 60 characters. The core is now 13 questions. The name shows in the playback, the profile (`answers.A0`), the app header, the browser tab title, `AGENTS.md` ("What this is" and its title) and `docs/product.md`. It has no default and can't be skipped, like F1.

## Addition (2026-12-15, R057): production access is off for now

In "Derived from B1", the row "Production access for agents" reads "Not available yet" at every level, and the High row of "Strictness levels" is true of Low and Medium too: no production access for agents. Today's reader leaked, so it is off until the new production reader is in (section 07's R057 addition). The playback shows this text; no answer or correction there turns the old reader on. The owner's three-way choice comes with the new reader.

## Addition (2026-12-16, R068, R069): a shorter interview, and what agents do when the spec is silent

- **Asked:** A0, A1, A2, B1, B2, B3, B4, C2, C3, E3, E4, then G1. Everything else keeps its default and shows under **Defaulted**.
- **C3, "When the spec doesn't say":** "Ask me first" or "Decide, note it in the spec and the PR, carry on". The recommendation is "Decide" when an agent merges (C2 = agent), else "Ask me first". There is no silent option. The task skill follows it (section 08's R068 addition).
- **G1, "Answer 6 more now?":** default skip. A yes asks the first flow (A3), the stage (S1), the critical modules (H1), the look (F1), phone or desktop first (F2) and the field's words (A4). Languages (E6) stay a detailed default, since v0 builds English only.
- **H1 when not asked:** Rekha proposes the modules the owner's nevers name (by their parameters), in layer order, and the playback says it was proposed.
- **B5** stays a settable detailed question: B3's text now asks for records that must never change, and a B5 answer still gives R-APPEND.
- **A2** asks for short code names and accepts plain words: "Shop owners, staff" becomes `shop_owners` and `staff`.
- **B3** says the init skill proposes 3–5 nevers from the answers; `rekha interview` alone proposes none.
- **The playback** has a readable page (`rekha interview playback --text`, and `page` in its JSON) for the init skill to show: the answers, the critical modules and where they came from, who sees the first screen, the spec-gaps setting, the rules and what was defaulted, ending "What's wrong or missing?".

## Addition (2026-12-17, the try-fixes review): the playback and H1

- **H1 when G1 is yes:** it is asked like the other five. The proposal from the nevers stands in only when G1 is skipped; `--source default` accepts it.
- **The playback's ask-first list** is the one `docs/facts.md` shows, "a new migration" included at Medium and High.
- **The readable page** writes lists as words ("none" when empty) and says "pending: …" for a rule whose target isn't built yet.
- **C3** changes one file, `docs/facts.md` (R070).

## Addition (2026-12-17, the second hands-on try): skipping the 6 more always renders

- **F1 has a default** for when G1 is skipped: "Not named yet: Rekha's plain, neutral look until someone names 1-3 products here." `docs/design.md` says where its words came from. Before, skipping G1 (its recommended answer) stopped the render. A3, the first flow, still stays out when skipped: a made-up flow would read as the owner's, and the spec pages say the flow isn't described yet.
- **H1's proposal** is every module the owner's nevers name, by their parameters or as a word in their text (the same nevers each spec page lists), plus every module holding a record that must never change (B5). A never about consent names the module that holds consent, so that module is proposed critical. The owner keeps or changes the proposal in the playback.

## Addition (2026-12-18, the init and health skills' review): how the init skill saves answers

- **An open question** is asked alone, in plain chat; only rounds of choices go to the question tool. The skill asks only what `rekha interview next` returns.
- **Lists.** A several-choice answer (B2) is saved as a JSON list of labels; A4 and H1 are lists too. A never that no kind of check fits is saved as `"capability": "prose-only"` with a `reason`.
- **The module map is saved before H1 is asked** (right after A3, or as soon as G1 is skipped): H1's proposal is worked out from the map and the nevers.
- **`modules.first_flow`** holds only the modules the owner names when asked which others take part in the first flow (asked only when A3 was answered). **`modules.first_roles`** records the owner's correction of whose menus show the first screen.

## Addition (2026-12-18, the init skill's CLI fixes): refusals, the options and the playback

- **A refused list answer** (B2 and E2, the several-choice questions; A4 and H1; B5 and E6 when the owner names them; B3, the nevers) ends with a whole command to copy, `rekha interview answer <id> '<json>'`, whose value is valid JSON and is an answer the interview takes. The labels in a refusal are written in straight quotes, as typed.
- **The playback shows the module map:** the layers, top to bottom (R087; first: "lowest first", while the repo read the same list top to bottom), then the first module, its first feature and the modules the owner named as taking part in the first flow (`modules.first_flow`). The skill proposes the map without asking when G1 is skipped, so this is where the owner sees it and corrects it.
- **The playback's rules:** the owner's nevers are listed in full, each with its check. Rekha's standard rules (the ones the level and the answers bring) are one line: how many, how many wait for code, and that `docs/rules.md` lists them once the repo is written. This keeps the page to one short page as section 02 asks; the JSON still lists every rule.
- **Every option has a description** in `rekha interview next`, as the question tool needs: the recommended option keeps its one line on why it matters, and each other option says in one line what choosing it means (`descriptions` in `core/interview.toml`).

## Addition (2026-12-18, the review of the init skill's CLI fixes): what a refusal's command holds

- **The command holds what was given, all of it,** wherever Rekha can read it as the list: several choices as the question tool gives them (the labels joined by commas, with or without "(Recommended)"), the critical modules as words (H1, turned into code names like the users), the field's words one to a line (A4), and a named list as words between commas (B5, E6). Copying it saves what the owner said, or gets the next refusal about exactly that (a detailed answer v0 doesn't build, a module that isn't in the map).
- **Where Rekha can't read it,** the command's value is Rekha's own example, and it follows "like:" (never "Fix:" alone), so nobody saves the example as the owner's answer. The examples for A4 and H1 are in `core/interview.toml` (`example`), beside those of B5 and E6.
- **A prose-only never's reason has words in it.** A reason of only spaces is refused, in B3 and in `rekha interview never`: the reason is all that the rules page says about a never nothing checks.

## Addition (2026-12-18, R073): what the agent proposed is shown as proposed

- **Owner's decision (R073, "yes mark them proposed"):** on the skip path, the nevers and the module map the agent proposed (saved with `--source default`) show in the playback as proposed by the agent, with "say if wrong", never as the owner's own ("Your nevers"). The owner's own answers keep their wording.
- **The page:** proposed nevers sit under "Nevers proposed by the agent (say if wrong), and how each is checked:", and the critical modules worked out from them read "proposed from the agent's nevers"; the owner's own nevers keep "Your nevers, and how each is checked:". The module map reads "Modules, top to bottom (each may use only the ones below it; proposed by the agent, say if wrong): ..." and its "First module" line ends "(proposed by the agent, say if wrong)".
- **The JSON:** each rule has `proposed` (true for a never saved with `--source default`), and `product.modules_proposed` says the same of the module map. B3 is saved as one list, so its nevers are all proposed or all the owner's.
- **Before and after confirm:** `rekha interview answer modules '<json>' --source default` records `sources.modules = "default"` (the owner's own map has no entry, as before); it is kept in the profile, and the schema's `sources` keys allow `modules`. When the owner corrects the map, or any never in the list they were shown, the saved answer is theirs: the map, or the whole list.

## Addition (2026-12-19, R071): what the ask-first list says, and what 0001 records

- **The ask-first list**, in the playback and in `docs/facts.md`, says "a new migration that does more than add tables or columns" at Medium and High (it replaces both "a new migration" and "migrations that change existing data": one that only adds needs no yes, section 05). At every level it also has "an outside service the owner hasn't named", which the add-adapter skill already asked. It is one list now, `core/levels.toml`.
- **Decision 0001** records a fingerprint of each never that waits for code, when the owner gave the nevers. `make rule-activate` then switches an unchanged one on with no new yes (section 05). When the agent proposed them, 0001 says so, has no fingerprints, and calls them "the proposed never rules", not the owner's words.
- **A never whose check the owner changes after the first render** (`rekha interview never`) no longer matches 0001, so switching it on asks. The playback comes before the render so that this is rare.

## Addition (2026-12-19, try 3): a longest name

A role, module or first-feature name is at most 40 characters (`CODE_NAME_MAX`): the refusal says the length and offers the name cut to 40. Longer names would make lines in the repo's own files too long for its own format check; see spec 04. Words are joined by one `_`, with none at the end: the frontend's router drops a last `_`, so the role `staff_` would lose its home page. A name the stack already uses (a module `messages`, a feature `loader`) is refused when the users or the module map are saved, not first at `confirm`, after the owner's yes.

## Addition (2026-12-19, try 3): the nevers come after "many organisations"

B3 (the nevers) waits for E3 (does one app serve many organisations?), so the commonest never for such a product, one that keeps one organisation's data from another (`scoped-data`), can be saved when it is proposed. A question the pack lacks (E3 exists only with a database) never holds back what waits for it. When a `scoped-data` never is saved before E3 was asked, the refusal says so ("it isn't known yet whether many organisations share the app (E3 hasn't been asked)") and tells the agent to ask E3 first, not "E3 is no".

## Addition (2026-12-19, try 3): the playback lists what v0 won't change apart

"Defaulted (say if any is wrong)" invited changes that v0 then refused ("not supported in v0"). The playback now has a second list, **"Fixed in this version (v0 builds only these; they can't be changed yet)"** (`fixed` in the JSON), holding the defaulted answers v0 refuses another answer to. The list is computed from `v0_defaults()`, the same source the refusal uses, not written by hand; the answers that can still be changed stay under "Defaulted". "Records: No" (B5) is not shown as defaulted when a never has the `immutable-record` kind of check: that never already names the records.

## Addition (2026-12-19, try 4): the agent is told the taken names before it proposes the module map

The init agent proposed a module called `ai`, which the save then refused: the pack writes that module itself. `rekha interview next` now carries `names_taken` until the module map is saved: `modules` (what the pack's stack and Rekha's own modules use) and `first_feature` (the files and folders every module has, the frontend's own routes and, in a pack with screens, the users' code names). The save refuses a name from the same function (`names_taken` in `core/rekha/profile.py`), so the two can't differ. The init skill reads it before it proposes.

## Addition (2026-12-19, R080): a never whose check can't keep it isn't saved as checked

Saving the nevers (`rekha interview answer B3`), changing one (`rekha interview never`) and `rekha interview confirm` now try each never's check on examples that break it. When it catches none, or the pattern can't be what code holds, nothing is saved and the agent is told at once which never, why, and what to give instead. Refused, for example:

- `banned-api`: a package's install name where code imports another, a file's path, several things in one, a regular expression, words for people ("the message provider", a brand), an address with other words beside it, a letter that only looks like the right one, a name that code everywhere uses (`send`, `client`), an allowed place that is a folder without `/**` or that allows everything;
- `immutable-path`, `generated-path`, `ask-gate`: a folder without `/**`, a path with `./`, quotes, braces or a leading `/`, a command described in words;
- `pii-guard`: a whole sentence, a place that isn't `logs`, `fixtures` or `prompts`, and a detail that can't be told from a made-up one in test data (only emails, phone numbers, ID and card numbers can).

The choice left is always the same: name it as code has it, or save it as `prose-only` with the reason. What needs the installed repo (the frontend's half, ruff) is proved there by the planted test.

The playback says what each `banned-api` never looks for and where, so the owner sees a wrong reading: "(banned-api: looks in the backend and the frontend for the web address `graph.example.com`, allowed in backend/modules/messaging/**)". In the JSON it is `looks_for`. Under it stands what that check can't see ("What it can't see: an address that isn't in the code …"; `cant_see` in the JSON), so the owner doesn't take the rule for more than it is. A never for a service's package says that a call to its web address needs one more never, and the other way round, until a never with the same sentence looks for it. `rekha interview answer B3` prints both lines as soon as it has saved, so the agent adds the missing one before the playback. The init skill proposes both for a rule about a service. A profile already in a repo stays valid: only the interview asks this.

## Addition (2026-12-19, R082): the words on a screen need no yes

High's item "anything users receive (wording included)" made an agent ask for a typed yes to rename one menu label, and write a decision for it. The owner was asked whether a screen's labels and button text can go without one, and said "yes to al". The item now says "anything users receive (wording, legal, consent and price text), but not a screen's other text (labels, headings, buttons, errors, status)", in the playback and in `docs/facts.md` (one list, `core/levels.toml`). Both put semicolons between the items: with the commas the playback had, "but not … labels" ran on into sign-in and payments. Low and Medium never listed any text, and still don't.

**Where the line is:**

| Needs the owner's yes (High) | Needs no yes, at any level |
|---|---|
| The WhatsApp message, SMS, email, notification or letter that says an order is ready | The menu label "Orders" renamed to "Deliveries" |
| The consent sentence beside a tick box, or the terms page | The heading, the help line under a field, or a "Save" button |
| A price on a screen, also on a button ("Pay £20") | "No deliveries yet", "Loading", "Something went wrong", "Try again", or the API's error message a screen shows |

- **A label is the task's, or a pick.** When the task gives the words, they are used. Otherwise the agent chooses, whatever C3 says, and lists the pick under "Picks made for you" (R068) when it isn't obvious. No question, no yes, no decision file.
- **A text used in both places is a sent one:** a notification that a screen shows too.
- **Words the owner fixed stay:** a never, or an owner decision that names a text, still holds.
- **Error, loading and status text need no yes either.** The owner was asked about labels and button text; that their answer covers all of a screen's own text is our reading of it, not their words. An error or a status that is sent to people (an SMS that a payment failed) is a sent text.
- **Nothing else got looser:** text sent to people, legal and consent text, and prices stay on the list.
- **No code checks this line.** No path or command identifies a text, so the guard never asked for it; agents and the spec reviewer follow `docs/facts.md`.
- **The facts file stays within 4,000 characters.** The longer item left no room in the longest file a profile can ask for, so a few lines say the same in fewer words ("Done means what you build is on when it ships: no new switch, nothing off by default.").

## Addition (2026-12-19, R083): how the sensitive data is protected

*(Who is asked, the answers and what a skip records are changed by R084, below.)*

The core gains one question, **B6 Data safety: "How should the app protect the sensitive data it holds?"** The core is now 12 questions, 11 when B2 is None, then G1. B6 waits for B2 and comes at the top of the next round. It exists only when B2 names some sensitive data (`only_if_answer` in `core/interview.toml`); when B2 is changed to None, an answer given before is dropped.

| Answer | Stored | What it means |
|---|---|---|
| The basics (recommended) | `basics` | HTTPS, disk and backup encryption switched on at the host and checked there, keys only in the host's settings, each role sees only what it needs, and a keeping and deletion rule the owner sets. No single field is encrypted by the app until the owner names one: such a field can't be searched or sorted in the usual way |
| Decide later | `later` | Nothing is promised: agents ask once, with a pick, before the first sensitive data is stored |
| In my own words | the words, as given | The owner's own plan, as flexible as they like. An option's label typed by hand is that option |

- **A skip records "Decide later", not the recommendation** (`default` beside the options): a skip agrees to nothing for the owner. It shows under Defaulted. A draft or a profile from before this question gets the same, and stays valid.
- **The playback** has one line: "Data safety: The basics", or "Data safety (your words): …".
- **It changes** one page, `docs/data-safety.md` (section 04), and where agents meet it (section 09). No check, no library and no encryption code. Rekha doesn't say that the product meets a law.

## Addition (2026-12-19, R084): data safety in three levels

B6 keeps its words, "How should the app protect the sensitive data it holds?", and now offers three levels and the owner's own words. "Decide later" is gone: everyone gets the basics.

| Answer | Stored | What it means |
|---|---|---|
| The basics | `basics` | As in R083: HTTPS, disk and backup encryption switched on at the host and checked there, keys only in the host's settings, each role sees only what it needs, and a keeping and deletion rule the owner sets |
| The basics plus extra locks | `locked` | The app itself also encrypts the few fields whose leak hurts most (names, contact details, ID numbers, clinical or financial notes), with keys of its own for each customer organisation, held in a key service apart from the database. A locked value is found again by its exact value only, and the database shows which rows hold the same one. Whoever takes over the running app, and staff with access to the keys, can still read it |
| Only the customer can open it | `customer-keys` | The customer holds the key, so the team can't read that part: no search, AI, reports or support on it, and a lost key means lost data. For a chosen part, rarely everything |
| In my own words | the words, as given | As in R083 |

- **Who is asked:** only where it matters (`ask_if` in `core/interview.toml`): B2 names health, children's or payment data, or B1 is High and B2 names any. Personal details alone, below High, aren't asked about. B6 therefore waits for B1 and B2. The core is 12 questions, 11 when B6 isn't asked, then G1.
- **Recommended:** the basics; the extra locks when B1 is High and B2 names health, children's or payment data. "Only the customer can open it" is never recommended.
- **Not asked, or skipped: the basics, marked as a default.** A skip doesn't agree to the work of the extra locks. The playback has one line under Defaulted that says what the basics are and, after a skip where the extra locks are recommended, that Rekha suggests them. The owner can still pick any answer there, asked or not.
- **"Decide later", typed now or saved in a draft or a profile before this, is read as a skip:** the basics, as a default. Nothing was released with it, so there is no other conversion.
- **The question stays short and plain:** no word of the trade in it (the key service, the fingerprint and the rest are in `docs/data-safety.md`, section 04), and each option's line fits in 120 characters.
- **Using the data to improve the product** isn't asked: the page says it is not decided, and what must hold if the owner says yes.
- Still no check, no library and no encryption code.

## Addition (2026-12-20, R086): who merges is a choice, and automatic is what Rekha recommends

The owner, asked to paste a merge command: "why me? automated?", then "try to make it as automated with security and guradrails as possible, fro a vibe coder", and "unless they want control". So:

- **C2 is always asked, and never answered for the owner.** Its three answers say what the owner will notice, not who presses what: changes go in by themselves and risky ones ask; small ones go in by themselves and the owner approves the rest; the owner approves every change. The stored values stay `agent`, `agent-low-risk` and `person`.
- **The recommendation is `agent` at every level,** where it was a person. Its line says what the owner gives up: they see most changes only after they are in, and the checks can miss something. It is one line for every level, since C2 comes in the same round as the risk (B1); the playback repeats it.
- **Silence keeps control.** A skip, or a profile without the answer, is `person`, as before. The playback then says so, and that Rekha suggests the other.
- **It can change later, both ways,** with the owner's words to the agent ("from now on I want to approve every change"; "from now on let changes go in by themselves"), which the playback shows. There is no command for it: section 05's addition of this date has the steps.
