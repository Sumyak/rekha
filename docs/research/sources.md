# Sources

What each source taught us, and which spec section uses it. Private setups are described by pattern only (R006).

## Two setups this spec draws from

| Setup | Patterns taken | Used in |
|---|---|---|
| **The first user's pilot repo** (Django + HTMX, in production) | A safety-rules table where every rule has a test; module boundaries enforced by `import-linter`; append-only tables via database triggers; an eval gate before an AI prompt goes live; review agents (safety, migration, spec); a decisions log with the owner's words; tests first, seen failing; screenshots at phone and desktop width; a Stop hook that won't let the agent finish while checks fail (3 tries max); hooks blocking force-push, `--no-verify`, `.env` reads; a fake for every outside service. **Weak spots:** a 420-line root instruction file, Claude-only; CI not running; test-skipping not blocked; agents that read others' text also hold keys and merge rights. | 01, 05, 06, 07, 08 |
| **A private production repo** (React + backend) | One AGENTS.md for every agent (CLAUDE.md is `@AGENTS.md`); every layer rule is an architecture test that parses imports; a debt list that can only shrink, with no regenerate tool; the same file shape for every screen; a real and a stub version of every service; a throwaway box per task; a build skill that reproduces first, asks one question at a time and attaches evidence; a chat bot that holds no keys, goes through gated tools, can't push/PR/merge, and ships a redacted transcript with each PR. **Weak spots:** a 525-line AGENTS.md; lint not run in CI; test-skipping not blocked. | 01, 05, 06, 07 |

## Web

| Source | What it says | Used in |
|---|---|---|
| [OpenAI, Harness engineering (Feb 2026)](https://openai.com/index/harness-engineering/) | AGENTS.md as a ~100-line table of contents; `docs/` as the system of record (design docs, active and finished plans, generated schema doc); recurring cleanup by agents | 01, 04, 09 |
| [Stripe, Minions part 1](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents) and [part 2](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) | "Blueprints": fixed code steps mixed with agent steps; isolated devboxes with no production data or open network, so agents run without prompts; capped CI retries, then hand to a human; one rule file shared by every agent tool | 01, 06, 07 |
| [Simon Willison, The lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) | Private data + untrusted content + a way out = exploitable; keys visible to agents should be non-production with spending limits | 01, 06 |
| [Martin Fowler, Agentic AI and security](https://martinfowler.com/articles/agentic-ai-security.html) | Same framing, wider summary | 06 |
| [Spec-driven tools compared](https://stuartleo.com/articles/spec-driven-development-tools-compared), [another](https://felipefontoura.com/articles/spec-driven-development-tools-compared/), [SDD benchmark](https://uvik.net/blog/spec-driven-development-benchmark/) | Spec Kit, OpenSpec, BMAD, Agent OS: process strong, enforcement advisory | 01 |
| [Agent OS](https://github.com/buildermethods/agent-os), [review](https://codemyspec.com/blog/agent-os-review) | Standards injected into context; `plan-product` interview; enforcement advisory | 01, 03 |
| [Superpowers](https://claudemarketplaces.com/plugins/obra-superpowers), [Matt Pocock's skills](https://claude.com/plugins/mattpocock-skills), [grill-me](https://www.aihero.dev/use-the-grill-me-skill-k029d) | TDD, debugging, one-question-at-a-time interviewing | 03, 08 |
| Agent-ready templates: [1](https://github.com/JoelA510/agent-ready-template), [2](https://github.com/xms61/agentic-repo-template), [3](https://github.com/piergiorgio1999/agent-template), [4](https://github.com/Joguisa/agentic-repo-template), [5](https://github.com/MohamedMedhat21/agentic-enabled-template) | AGENTS.md, hooks, CI gates, bootstrap scripts; generic, no interview | 01, 04 |
| [Claude Code plugin docs](https://code.claude.com/docs/en/plugins/create); [a plugin's CLAUDE.md isn't loaded into projects](https://dev.to/promptmaster/moving-your-claude-code-setup-into-a-plugin-three-things-stay-behind-4l7m) | Plugin layout; rules must be written into each repo | 02, 04 |
| [Django + React typed client via OpenAPI](https://platform-django-template.readthedocs.io/en/latest/4-guides/type-safe-api-integration.html), [type-safe APIs for agents](https://encore.dev/articles/type-safe-apis-ai-agents) | Generated client turns contract drift into compile errors; guard generated files, check drift in CI | 04, 05 |
| [Matt Pocock, grilling skill](https://github.com/mattpocock/skills/blob/main/skills/productivity/grilling/SKILL.md) (MIT) | Design tree; ask the whole "frontier" of unlocked decisions per round; recommendation on each, worded so "yes" accepts; facts are the agent's job | 03 |
| [Spec Kit, clarify](https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/clarify.md) (MIT) | Coverage list (Clear/Partial/Missing); "Recommended: option X"; hard question budget; each answer logged as `Q → A`; unresolved items deferred | 03 |
| [Superpowers, brainstorming](https://github.com/obra/superpowers/blob/main/skills/brainstorming/SKILL.md) (MIT) | Look before asking; describe first, options later; play back and ask "what's wrong or missing"; owner's words vs agent's proposals kept apart | 03 |
| [Agent OS, plan-product](https://buildermethods.com/agent-os/product-planning) (MIT) | Mission → roadmap → tech stack question blocks; "brief answers are fine" | 03 |
| Claude Code docs: [skills](https://code.claude.com/docs/en/skills.md), [plugin manifest](https://code.claude.com/docs/en/plugins/manifest-reference.md), [hooks](https://code.claude.com/docs/en/hooks.md), [memory and AGENTS.md](https://code.claude.com/docs/en/memory.md), [plugin evals](https://code.claude.com/docs/en/plugin-evals.md), [publishing](https://code.claude.com/docs/en/plugins/publish.md), [question tool limits](https://code.claude.com/docs/en/agent-sdk/user-input.md) | Commands are skills; `${CLAUDE_PLUGIN_ROOT}` is filled in skill text, not in Bash; `disable-model-invocation`; project hooks reach teammates; exit code 2 blocks; AGENTS.md safest via `@AGENTS.md` in CLAUDE.md; 1–4 questions × 2–4 options; evals in `evals/<case>/` | 02, 03, 10 |

## Added 13 Dec: second read of the private production repo, and public practice

Private repo, more patterns (named by pattern only, R006): the layer map kept as data and mirrored between frontend and backend; a `nonEmpty()` guard so a rule matching no files fails instead of passing forever; a service graph derived from real imports, with a drift test that prints the line to change; time passed into pure code (the clock is banned there); environment differences in one file only; "run the project's scripts, never the bare tools"; read the docs for the exact framework version first; team plugins loaded by path from the repo, with a personal sandbox that graduates to the team; for the chat bot: session types (draft, triage, build) with a tool policy per type and ticket state, Edit/Write off in read-only sessions, concurrency caps, and a redacted transcript in each PR.

| Source | What it says | Used in |
|---|---|---|
| [Vercel: AGENTS.md beat skills in their evals](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals) | An 8 KB docs index always loaded scored 100%; a skill scored 79% and was never invoked in 56% of runs | 04, 08 |
| [ETH Zurich study on context files](https://arxiv.org/abs/2602.11988) | No general success gain, over 20% more cost; they help mainly for non-standard practices | 04, 09 |
| [Anthropic best practices](https://code.claude.com/docs/en/best-practices) | Under 200 lines; put in exact commands, places the code misleads, decisions not in the code, anything corrected twice; a rule that keeps being missed belongs in a hook | 04, 05 |
| [Anthropic: harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps) | Agents grade their own work too kindly; use a separate evaluator that drives the app | 07, 08 |
| [ImpossibleBench](https://arxiv.org/html/2510.20270v1) | About 50% test-gaming on conflicting tasks | 05 |
| [Notion's ratchet](https://www.notion.com/blog/how-we-evolved-our-code-notions-ratcheting-system-using-custom-eslint-rules) | Allowed-violation counts per file and rule; CI blocks increases | 05 |
| [Shopify River](https://shopify.engineering/under-the-river) | Reproducible environment; "agent-friendly roughly equals human-friendly" | 04 |
| [agents.md](https://agents.md/) | Plain Markdown; the nearest file in the tree wins | 04 |
| [Claude Code permission modes](https://code.claude.com/docs/en/permission-modes) | Bypass permissions only in isolated environments; headless runs with `--allowedTools`, `--max-turns`, `--max-budget-usd` | 06 |
| [django-allauth headless](https://django-allauth.readthedocs.io/en/latest/headless/installation.html) | Browser mode for same-domain SPAs: session cookie + CSRF; Google via provider redirect | 04 |
| [Django + React typed client with hey-api](https://platform-django-template.readthedocs.io/en/latest/4-guides/type-safe-api-integration.html), [hey-api/openapi-ts](https://cdn.jsdelivr.net/gh/hey-api/openapi-ts@main/README.md) | Types, SDK and TanStack Query hooks generated from the Django schema | 04, 05 |
| [eslint-plugin-boundaries](https://github.com/javierbrea/eslint-plugin-boundaries), [dependency-cruiser](https://xebia.com/blog/taking-frontend-architecture-serious-with-dependency-cruiser/) | Layer rules in the editor vs whole-graph checks in CI | 04, 05 |
| [Biome vs ESLint 2026](https://betterstack.com/community/guides/scaling-nodejs/biome-eslint/) | Biome faster; ESLint keeps deeper typed rules and custom plugins | 04 |
