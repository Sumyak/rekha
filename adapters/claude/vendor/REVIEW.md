# Vendored skills: review record

Each vendored skill is read in full before it is installed. A skill runs with the agent's full access, so the read looks for: network calls, reads of home-folder or credential paths, instructions to change settings or skip rules, scripts that run at load.

## webapp-testing

- Date: 2026-12-14
- Commit: c82f95bc9d46711013adb11f692bcd915f559ce0 (github.com/anthropics/skills, folder `skills/webapp-testing`)
- License: Apache-2.0 (`LICENSE.txt` in the folder)
- Read by: the Sonnet build agent, all 6 files (95 + 105 + 34 + 39 + 32 lines of text and code, plus the license). Opus review (2026-12-14): read all 6 files again, license included; agrees with the finding below. Byte for byte with upstream: each file's git blob id and mode match the upstream tree at this commit (via the GitHub API), and a fresh `tools/vendor.py fetch` from a clone reproduces the lock's sha256. The commit was the head of upstream `main` on that date. Upstream's root `THIRD_PARTY_NOTICES.md` covers other skills' bundled components, none in this folder, so `NOTICE.md` needs no more than its webapp-testing entry.
- Found: nothing suspicious. No network calls except the local pages the owner's own tests open. `scripts/with_server.py` starts the server commands it is given through a shell and stops them afterwards; that is its purpose, and the commands come from the agent's own call. The examples write screenshots to `/tmp` and `/mnt/user-data/outputs` (a path from Anthropic's own sandbox; harmless here) and use made-up form values. No instructions to change settings or skip rules. `SKILL.md` asks the agent not to read the scripts' source before running them; that is about context size, and this review has read them.
- Known upstream limit (Opus review), not a safety issue and left unchanged: `with_server.py` pipes each server's output and never reads it, so a server that logs a lot (a dev server logging every request) can fill the pipe and stall during a long browser run. If that happens, start the servers with `make dev` instead.

## impeccable: NOT vendored (stopped, needs the owner)

- Date: 2026-12-14
- Commit looked at: 6a5c946804d4429fbc04662917b5f1d1cd276be9 (github.com/pbakaus/impeccable), license Apache-2.0
- Read by: the Sonnet build agent: `plugin/skills/impeccable/SKILL.md`, the launcher script's download and cache logic, the hook definitions. The rest was not read in full (see below).
- Found, doubtful:
  1. `scripts/impeccable` (a 32 KB shell launcher) downloads a native engine binary from the project's GitHub releases at run time, checks it against `scripts/engine-checksums.txt` (shipped in the same folder), caches it under `~/.impeccable/`, and runs it. That is a network call plus running code that is not in the vendored tree and not at the pinned commit's hash.
  2. `SKILL.md` makes that launcher the required first step of every design task (`context`), and the project's plugin hooks run it at session start, after every Edit or Write, and at stop.
  3. The launcher also contains a one-time offer to install user-level hooks into another coding agent's home config folder, and writes state to `~/.impeccable/`.
  4. `scripts/live-browser.js` (567 KB, minified) and `scripts/data/font-index.json` (1.1 MB) cannot be read line by line; the whole folder is about 2.2 MB in 70 files.
- Not found: obfuscated instructions, requests for secrets, or text telling the agent to ignore rules, in the files that were read.
- Decision needed from the owner (plan 05 T1 step 4: "Anything doubtful: stop and ask the owner"). Options:
  - A. Vendor only the markdown (`SKILL.md`, `reference/**`, `agents/**`) and drop `scripts/`, hooks and the engine. The skill text names the launcher, so the `design` skill would carry a note that the launcher is absent and the fallback path in `SKILL.md` ("Launcher unavailable") applies.
  - B. Vendor everything and accept the run-time download, with the engine version and checksum pinned in the lock and the download host fixed.
  - C. Leave Impeccable a per-person plugin install, as spec section 09 does for share-alike skills, and have the `design` skill work without it.
  Recommendation: A.
