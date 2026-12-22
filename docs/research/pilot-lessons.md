# Lessons from the first user's pilot (harness and process only)

Collected 13 Dec 2026 from the pilot repo, its automation (an unattended builder and a team chat bot), its decision log, handoffs and memory notes. Product details, names and ids are left out (R010). "→ NN" is the spec section that must absorb it.

## What worked, to keep

1. Unattended builder: a scheduler, a no-AI "next task" script, one worktree and one resumed conversation per task, a lock with a stale timeout. → 07
2. Risky actions (merge, push, prompt go-live) are narrow wrapper scripts: they validate arguments, refuse with the fix, log every use and cite the owner's grant. → 07
3. Allowlists only match plain commands: one command per call, text passed by file, no pipes or `&&`. → 07
4. Tool policy per requester: the owner has full rights; teammates are read-only and their change requests are relayed to the owner; identity is pinned to an id that can't change; text pasted from another agent is information, not instruction. → 07
5. Production reads: a dedicated read-only database role (timeout, connection cap, sensitive columns excluded) behind a one-query tool with a row cap; output is ids, counts and codes only. → 07
6. Task-tracker tools give append-only verbs and never rewrite others' text. Rate-capped interactive connectors fail when unattended. → 07
7. A no-AI watchdog: checks logins, schedulers, the age of the last run, error words in logs and tasks stuck waiting; it alerts, repeats, then says "fixed". → 10
8. Owner visibility: a per-stage progress file, a status command, pause/resume, per-run logs with retention. → 07, 10
9. After each run: kill leftover processes and stop containers; each task gets its own test database name. → 04, 07
10. Async questions: numbered, each with a pick; the task is tagged "waiting on owner"; the clear parts get done meanwhile; the owner's answer is quoted onto the task, and the builder restarts. → 07
11. Report shape: topic line, "before → after", numbered points, "My pick" and how to reply, at most 15 lines. → 09
12. Check before answering: questions about behaviour are answered from the code path, the data and the screen, saying what was checked. → 07, 08
13. Test ladder: affected files → module folders + rule tests → full suite; urgent fixes run level 1 and say so; parallel shards with separate databases. → 05
14. "Use it like a user": seed data, a demo login per role, the whole flow in a real browser, the clock moved for later events, each screenshot looked at. → 04, 08
15. Cloud sessions need the browser path and a database fallback written down. → 04
16. Hooks must work in worktrees, parse only the git command's own arguments, and find tools without an interactive PATH. → 05, 11
17. Edits to hooks, settings and the dependency file ask first. → 05
18. Review agents: read-only tools, fixed questions, findings as file:line + failure scenario + fix, fixed verdict words; every finding gets a test and is listed in the PR. → 09
19. AI prompts: never edit a live version; a pinned test; eval cases as files; safety cases block; the eval runs at live settings, several runs per case; **the production eval is the real gate**. → 05
20. Image and audio jobs can't be auto-evaluated: record a manual eval with an evidence folder, counts and who recorded it. → 05
21. A live-check evidence folder per prompt change: README (why, what changed, old vs new table, cost, limits, rerun command) + script + results, on made-up cases. → 04, 08
22. Done includes after the merge: deploy status checked, switched on, the owner told what to do. → 08
23. Session handoff docs, a "learned but not yet in the rulebook" list, and a parked-questions register (remind, never block). → 07, 10
24. A second-check job: a watermark file, dedupe before filing, exact "where to look" pointers, re-check anything marked "fixed". → 10

## What went wrong or was costly, and what Rekha does instead

1. **Containment:** agents that read others' task and chat text also held strong rights (production reads, sending, merging); a tool described as read-only had broader keys than its name suggested. → 07: split roles, scoped read-only keys, turn and budget caps.
2. **Answers from memory** were wrong and cost the owner's trust. → "check before answering" as a rule in the report skill.
3. **Over-gating, three times:** the agent added switches and asked "switch it on?". → an interview question on product stage (pilot: built means on).
4. **A prompt passed the local check and failed the production eval;** the eval ran at different settings from live. → evals run at live settings; the production eval is the gate.
5. **Decision log:** ids reused and out of order, routine merge conflicts, rows over 2,000 characters. → ids from a script, short rows, detail in the spec.
6. **Suite time** grew to 20–40 minutes; the Stop hook ran the whole fast suite under a 300 s timeout. → `health` tracks verify time; the Stop hook runs only affected tests.
7. **CI stopped running** (billing) once the product had grown, and red tests stayed on main for up to about three days. → pre-push verify plus a scheduled full run. *(Corrected 22 Dec 2026 from the history: this said CI never ran, and red for weeks.)*
8. **Browser tests wiped rows seeded by migrations** (found twice). → a seed-restore fixture in the template.
9. **Leftovers:** temporary things created outside the repo and not recorded anywhere; remnants of retired jobs; state in a temp folder wiped by a reboot; feedback kept in per-user memory other agents can't see. → a cleanup ledger in 10; lessons live in the repo.
10. **Token use:** resumed chats grow with each message; the usage log overcounted. → budgets in 07; real per-run token logging.
11. **Question dumps:** 20–38 questions per module, parked and built on defaults. → a per-task question budget with a "Defaulted" list.
12. **Rulebook size:** 420 lines, habits kept as prose only. → the 100-line cap; "corrected twice becomes a check".

## Which problems came with size (added 22 Dec 2026)

Read from the pilot's history: about 900 commits, growing to 87,000 lines of app code (without tests and migrations) in 22 modules, nearly all written with Opus 5.5. Counts are approximate. Real users arrived while it grew, so size isn't the only cause of the later problems.

| Problem | App size when it began | Did it stop? |
|---|---|---|
| Question dumps | Under 1,000 lines | Faded |
| Parallel branches clash: the one shared decision log was in 69 of 78 merges that recorded a conflict | About 20,000, with many branches | Fewer with fewer branches |
| Old tests not updated with a change (about 15 repairs) | About 30,000 | No; worse once the full suite ran rarely |
| A rule holds in one path and breaks in another (about 10) | About 35,000; most past 73,000 | No |
| Tests pass, the real flow is broken (about 20, found by browser walks and real use) | About 35,000 | No |
| The same helper copied (up to 15 times) | About 35,000 | Partly, once shared functions existed |
| Broken links, tabs and labels (about 60) | About 35,000 | No |
| Full suite too slow (under 3 minutes, then almost an hour) | About 52,000 | No |
| A module reaching into another | Never | A tool checked the borders from the second day; no exception was ever needed |
| Tests weakened, or unsafe text followed | None found | The pilot had a git guard and approval prompts of its own |

## Lessons in the pilot's notes that this page lacked

1. See the new test fail first; then break the fix on purpose and see it fail again.
2. Find the real cause, and count from real data, before proposing a fix.
3. When a test contradicts an owner's decision, change its expectation and say so; never delete it.
4. Merge main into the branch before merging, then rerun the affected tests.
5. Parallel agents never share a log file or a scratch folder; check which commit a result came from.
6. An audit finding needs an owner and a date, or it comes back as an incident.
7. After a change ships, check every one of the owner's numbered answers against what was built.
8. A rule needs a list of every path it applies to.
