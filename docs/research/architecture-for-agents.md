# Which architecture works best when agents write the code (research, 13 Dec 2026)

## Verdict

No study shows hexagonal / clean architecture helping agents more than a modular monolith or vertical slices. The measured evidence for everyday feature work points the other way: layers and ports cost more tokens and time, and pass rates stay the same. Ports pay off when a change lands exactly on a boundary, such as swapping a provider.

The best-supported shape is **a modular monolith of feature-local modules, with dependency rules enforced by tooling, ports only at outside services, and pure functions where rules are dense.** Enforcement, fast checks and consistency matter more than the named pattern.

Caveats: the head-to-head experiments are small, single-app and single-model, and two are by authors with a stake. "Functional core, imperative shell" is argued, not measured, for agents.

## Evidence

| # | Source | Finding |
|---|---|---|
| 1 | [OpenAI, Harness engineering](https://openai.com/index/harness-engineering/) | ~1M agent-written lines; business domains, each with fixed layers (Types → Config → Repo → Service → Runtime → UI); cross-cutting concerns through one Providers interface; enforced by linters whose errors carry the fix. "Strict boundaries and predictable structure." Domains first, layers inside; not hexagonal. |
| 2 | [Stoyanov, flat vs hexagonal](https://dev.to/kstoyanovai/how-does-clean-architecture-impact-token-costs-and-execution-times-5g1g) | Hexagonal: +37.8% time and +71% input tokens on features; +30% over 15 growth steps; 45% faster on a database swap. Both passed all tests; 239 vs 84 files. One run each. |
| 3 | [Jovanovic, clean vs vertical slices, 50 runs](https://milanjovanovic.tech/blog/vertical-slices-vs-layered-architecture-ai-agents) | All runs passed; $3.70 vs $3.33; 144 vs 81 files read; 52 vs 28 files changed. Small app; the author sells a slice template. |
| 4 | [SWE-Bench Pro](https://arxiv.org/html/2509.16941v2) | Agents are stable on single-file problems and drop sharply as the number of files grows. |
| 5 | [SonarSource minimal pairs, 660 trials](https://arxiv.org/html/2605.20049v1) | Cleaner code: same pass rate, −7% tokens, −34% file revisits. Extracting helpers helps only when it makes the edit point easy to find by search; otherwise +8% tokens. |
| 6 | [The Working Set of a Coding Agent](https://arxiv.org/abs/2608.16630) (abstract) | Whether a fact is available decides the outcome, not how far away it is; missing facts make agents invent; a stale convention file is worse than none. |
| 7 | [ETH Zurich context files, v3](https://arxiv.org/abs/2602.11988) | Generated context files: −0.5% to −2% success, +20–23% cost; hand-written: +2.4% (not significant); repo overviews not helpful. |
| 8 | [Evil Martians on types](https://evilmartians.com/chronicles/type-errors-cost-our-coding-agents-under-one-percent-of-their-time) | Typed and dynamic languages tie (~65%) on benchmarks; types are contracts, not a measured success boost. |
| 9 | [Coding agents propagate vulnerabilities](https://arxiv.org/abs/2611.11455) | Agents copy nearby code: insecure context cut secure results by up to 35%; 76.5% cited "following another code site". |
| 10 | [RepoReuse](https://arxiv.org/abs/2609.35357) | By turn 5, half of task chains contain duplicated logic. |
| 11 | [Efficient interns or senior engineers](https://arxiv.org/abs/2511.20933) | Agents' reasoning about coupling is brittle; don't rely on judgment to keep coupling low. |
| 12 | [Stripe Minions part 2](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) | Rules scoped to subdirectories; global rules sparingly; deterministic linters before CI; at most 2 CI rounds. |
| 13 | [Factory Agent Readiness](https://factory.com/news/agent-readiness) | Its readiness pillars (lint/types, build, tests, docs, environment…) include none about architecture. |
| 14 | [InfoQ, Skeleton architecture](https://www.infoq.com/articles/skeleton-architecture/) | Slices give locality but don't coordinate between slices; fix with a human-owned skeleton and architecture tests: "prompts are soft, architecture is hard". |

## Recommendations taken into the spec

1. Organise by feature or domain first; most changes should touch 1–3 files.
2. Each module has one small public entry point; the dependency direction is enforced by an import linter and architecture tests, with fix-instruction messages.
3. Ports and adapters only at outside services, each with a fake; no interfaces in front of internal code with one implementation.
4. The same shape in every module; fix bad examples fast (agents copy them); regular duplicate clean-ups.
5. Dense rules in pure functions with plain data in and out.
6. Names that are easy to search for, and explicit wiring: direct imports and registration, no container magic.
7. Fast, deterministic checks before CI; types as boundary contracts.
8. Context files short, hand-written, scoped per directory, checked for staleness.
9. Parse data at boundaries.
