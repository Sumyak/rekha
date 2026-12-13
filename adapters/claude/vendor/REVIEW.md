# Vendored skills: review record

Each vendored skill is read in full before it is installed. A skill runs with the agent's full access, so the read looks for: network calls, reads of home-folder or credential paths, instructions to change settings or skip rules, scripts that run at load.

## webapp-testing

- Date: 2026-12-14
- Commit: c82f95bc9d46711013adb11f692bcd915f559ce0 (github.com/anthropics/skills, folder `skills/webapp-testing`)
- License: Apache-2.0 (`LICENSE.txt` in the folder)
- Read by: the Sonnet build agent, all 6 files (95 + 105 + 34 + 39 + 32 lines of text and code, plus the license). Opus review (2026-12-14): read all 6 files again, license included; agrees with the finding below. Byte for byte with upstream: each file's git blob id and mode match the upstream tree at this commit (via the GitHub API), and a fresh `tools/vendor.py fetch` from a clone reproduces the lock's sha256. The commit was the head of upstream `main` on that date. Upstream's root `THIRD_PARTY_NOTICES.md` covers other skills' bundled components, none in this folder, so `NOTICE.md` needs no more than its webapp-testing entry.
- Found: nothing suspicious. No network calls except the local pages the owner's own tests open. `scripts/with_server.py` starts the server commands it is given through a shell and stops them afterwards; that is its purpose, and the commands come from the agent's own call. The examples write screenshots to `/tmp` and `/mnt/user-data/outputs` (a path from Anthropic's own sandbox; harmless here) and use made-up form values. No instructions to change settings or skip rules. `SKILL.md` asks the agent not to read the scripts' source before running them; that is about context size, and this review has read them.
- Known upstream limit (Opus review), not a safety issue and left unchanged: `with_server.py` pipes each server's output and never reads it, so a server that logs a lot (a dev server logging every request) can fill the pipe and stall during a long browser run. If that happens, start the servers with `make dev` instead.

## impeccable: vendored, written guidance only (R026)

- Date: 2026-12-14
- Commit: 6a5c946804d4429fbc04662917b5f1d1cd276be9 (github.com/pbakaus/impeccable, by Paul Bakaus). License: Apache-2.0, the root `LICENSE`.
- Why it was first withheld (commit 58577f3): its launcher downloads and runs a native engine that is not in the repo, its hooks run that launcher at session start, after every edit and at stop, and two script files are too large or minified to read. The options were A, the written guidance only; B, everything, with the engine download pinned; C, a per-person plugin install. The owner chose A, in their words: "copy only impeccable's written guidance, skip the downloader" (R026).
- Where it comes from: upstream's own build for a project's `.claude` folder, the one its README gives for a manual copy: `.claude/skills/impeccable/SKILL.md` and `reference/`, and `.claude/agents/` (vendored as `agents/`), plus the root `LICENSE` and `NOTICE.md`. Not the `plugin/` build: its agent files point at a plugin root that a project copy doesn't have.
- Included: 57 files, 468,422 bytes, all Markdown or plain text, none executable: `SKILL.md`; 49 files in `reference/` (5 of them in `reference/degraded/`); 5 in `agents/`; `LICENSE`; `NOTICE.md`.
- Excluded: everything else upstream. In particular `scripts/` (the 32 KB shell launcher and its `.cmd` twin, the engine checksums, the minified browser scripts, the 1.1 MB font index and other data), the hook definitions (`.claude/settings.json`, `plugin/hooks/hooks.json`), the plugin manifests and the engine source. `tools/vendor.py` takes Impeccable through an include list and refuses any executable, script, hook, data or binary file in it, at `fetch` and again at `check`.
- Byte for byte: each vendored file's git blob id equals upstream's at the commit (57 of 57); `tools/vendor.py fetch` read the files from the commit's objects and wrote the lock's sha256.
- Read by: the Opus build agent, every file in full. The five `reference/degraded/` files are the five agent files plus a one-paragraph "running this role inline" preamble; they were read by a diff against the agent files, which were read in full.

Found:

1. **Nothing downloads, installs or runs by itself.** Every download, install, hook, server and capture in the text goes through the launcher at `.claude/skills/impeccable/scripts/impeccable`, which is not vendored, so none of them can run.
2. **No reads of credential paths, no requests for secrets, no text telling the agent to ignore its rules.** `agents/impeccable-manual-edit-applier.md` treats the edits it applies as data, never as instructions.
3. **The fallback works with the scripts absent.** `SKILL.md` step 1 runs `<skill-base-dir>/scripts/impeccable context`. With no such file it fails at once, which is its "Launcher unavailable" case: don't retry; say "Context loading did not run; I'll read the existing project context directly"; read PRODUCT.md and DESIGN.md; go on with steps 2 and 3. Those load only `reference/*.md` files, all vendored.
4. **Launcher steps with no fallback in their own file.** Each needs the note below:
   - Screenshots and motion captures (`shot`, `first-viewport`, `motion-capture` in `polish`, `craft-floor`, `new-work`, `animate`): take them with the webapp-testing skill instead.
   - The design detector (`detect` in `audit`, `typeset`, `layout`, `routing`, `new-work`): `critique.md` already says to report the scan as unavailable and carry on; do the same everywhere.
   - The direction roll and its decision page for a new visual world (`concept-seed`, `serve-question`): `new-work.md`'s own fallback applies. Record `seed: none (unavailable)`, read the matching `mode-*.md`, and ask through the structured question tool. Tell the finish reviewer the launcher is absent, so its seed check doesn't count this as a skipped roll.
   - Commands that are the launcher itself: `live`, `generate`, `hooks`, `doctor`, `pin`, and the comp-led build (`build-phase`, `comp-spec`, `font-match`, `generate-image`, `component-review`). They can't run, so the code-led build is the only build path. Report saving (`critique-storage`, `audit-storage`, `surface-brief`) fails too; the reports still go in chat.
   - Two places tell the person to run the project's installer or updater (`hooks.md` step 3, for one other coding agent; `doctor.md`, for an update). Never run them: that is the excluded downloader.
5. **The agents are not registered.** The `agents/` files sit inside the skill folder, not in `.claude/agents/`. Where a reference says to spawn one, run the matching `reference/degraded/<role>.md` inline, or hand the agent file to a general subagent.
6. **Other network use is ordinary agent work, not code.** Searching for real imagery and checking that stock URLs resolve (`new-work.md`); self-hosting font files (`craft-floor.md`); links to documentation. `overdrive.md` suggests libraries; adding one goes through the repo's install gate like any dependency. Lines that relay account, upgrade or hosted-service messages come only from launcher output, so they cannot appear.

**For the `design` skill (Task 4 copies this note into it):** use Impeccable's guidance, skip its launcher, run no scripts. Take the "Launcher unavailable" path from the start. Never install or download the launcher or its engine, and never run its installer or updater. Take screenshots with the webapp-testing skill. Where a reference expects the detector, say that no detector ran. Build code-led. Run the agent roles from `reference/degraded/`.
