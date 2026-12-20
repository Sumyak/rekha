# 13 · File formats

The contracts between Rekha's parts: the interview writes these files, the render reads them, packs and adapters fill them in. One short example each. Every file carries a `schema_version`, so `upgrade` can migrate old ones.

## `.rekha/profile.json`: the interview's answers

```json
{
  "schema_version": 1,
  "rekha_version": "0.1.0",
  "pack": "django-react",
  "adapters": ["claude"],
  "answers": {
    "A0": "Corner Shop Orders",
    "A1": "An ordering tool for small shops: owners take orders, staff pack them.",
    "A2": ["owner", "staff", "customer"],
    "A3": "Customer places an order → staff see it → staff mark it packed",
    "S1": "pilot", "B1": "high", "B2": ["personal"], "B4": true,
    "C2": "person", "E3": true, "E4": true,
    "H1": ["orders", "payments"],
    "F1": "Linear for density; Stripe's dashboard for tables", "F2": "both"
  },
  "sources": { "A0": "owner", "A1": "owner", "E7": "default", "E8": "default" },
  "strictness": "high",
  "nevers": [
    { "id": "R-NEVER-1", "text": "Never call the payment provider outside payments",
      "capability": "banned-api",
      "params": { "pattern": "stripe", "allowed": ["backend/modules/payments/**"] } }
  ],
  "versions": { "python": "3.13", "django": "5.2", "node": "24", "typescript": "6" },
  "limits": { "question_budget": 3, "owner_wait_days": 7, "ci_rounds": 2 }
}
```

`sources` marks each answer as the owner's or a default, for the playback's **Defaulted** list. `.rekha/profile.draft.json` has the same shape, partly filled.

## `core/interview.toml`: the questions as data

```toml
schema_version = 1

[[question]]
id = "E3"
header = "Orgs"                  # at most 12 characters
text = "Do many organisations share one app, each seeing only its own data?"
options = ["No", "Yes"]
recommend = "No"                 # or a rule: recommend_if = { B1 = "high" }
depends_on = []                  # asked only after these are answered
tier = "core"                    # core | detailed
derives = { rules = ["R-TENANT"] }
```

## `packs/<stack>/pack.toml`: what a stack provides

```toml
schema_version = 1
name = "django-react"
detect = ["backend/manage.py", "frontend/package.json"]
requires = ["uv", "node", "docker", "gh"]
flags = { has_ui = true, has_db = true, has_api_contract = true }

[commands]                       # each make target → the stack's command
verify-fast = "tools/verify.py --fast"
api = "pnpm --dir frontend openapi-ts"

[capabilities.banned-api]        # capability → template and planted violation
template = "checks/banned_api.toml.j2"
planted = "planted/banned_api.py.j2"
prove = "templates/tools/checks/banned_api.py"   # optional: the check the interview tries a never on (R080)
```

## `.rekha/manifest.json`: every file Rekha wrote

```json
{
  "schema_version": 1,
  "files": {
    "Makefile":            { "kind": "owned",  "sha256": "…" },
    "AGENTS.md":           { "kind": "seeded", "sha256": "…" },
    ".claude/skills/impeccable/SKILL.md":
      { "kind": "vendored", "source": "github.com/pbakaus/impeccable", "commit": "…", "license": "Apache-2.0" }
  }
}
```

**Owned:** Rekha regenerates it; a team edit needs a decision. **Seeded:** the team's after `init`. **Vendored:** an outside skill at a pinned commit (section 09).

## `architecture/layers.toml`: the layer map

```toml
schema_version = 1
layers = [["reports"], ["orders", "payments"], ["accounts"], ["core"]]   # top to bottom
critical = ["orders", "payments"]                                       # from H1
public_api = "api.py"
```

Both import-linter and eslint-plugin-boundaries are generated from this, and a test checks they match it.

## `.rekha/roles.toml`: what each agent role gets

```toml
schema_version = 1

[role.builder]
reads_untrusted = true            # docs, search results, package files
holds = ["dev_db", "ai_key_capped", "git_agent_identity"]
can = ["push_branch", "open_pr"]
tools = ["Read", "Edit", "Bash(make *)", "Bash(tools/guard/*)"]
deny_read = [".env*", "~/.ssh/**", "~/.config/**"]
network = "sandbox-default"
task_source = "owner"

[role.chat_bot]                   # only if E7 = yes
reads_untrusted = true
holds = []
can = ["comment", "file_task"]
```

Section 07 says how each field becomes Claude Code settings, and what the role-split test counts.

## `docs/rules.md`: the rule registry

One entry per rule, read by `health`, the reviewers and the R-PURE check:

```markdown
### R-NEVER-1: Never call the payment provider outside payments
- Capability: banned-api (pattern `stripe`; allowed `backend/modules/payments/**`)
- Check: ruff banned-api, generated from the profile
- Planted violation: backend/tests/rules/planted/r_never_1.py
- Why: the owner, decision 0003
```

## `docs/decisions/NNNN-short-name.md`: one decision

```markdown
# 0003 · Payment calls stay inside the payments module
- Date: 2026-12-20
- The owner's words: "only payments should ever talk to stripe"
- What changed: R-NEVER-1 added; spec/payments.md Addition (0003)
```

The id comes from `make decision`, which takes the next free number.

## Addition (2026-12-14, R027): the product's name

- `answers.A0` holds the product's name: one line of text, 1 to 60 characters, with at least one visible character, no line break of any kind, no control character (a tab counts) and no text-direction code (U+202A to U+202E, U+2066 to U+2069). It is required in a profile (a draft may lack it) and has no default, so it can't be skipped. `rekha interview` trims spaces at its ends when it saves it, and always takes it as text (`rekha interview answer A0 2048` saves the name "2048"). A profile written before this question has no A0: the render refuses it and says to add the name to the profile's answers.
- `interview.toml` gains `A0`: header "Name", "What's it called?", open, core, first in the file.
- The render context gains `product_name` (the same text as `answers.A0`). Packs put it through `one_line` and the escaping for the place: HTML text with `e`, a JSX string expression with `tojson`, Markdown with `md_escape`.

## Addition (2026-12-15, R034): a decision as a go-ahead

A go-ahead for a risky step is a decision file too. The guard reads two of its lines:

- `- The owner's words:` must hold the owner's whole reply, typed by them in the chat, on one line (R078, section 05).
- `- What changed:` names each file (its path from the repo's top) or command the yes covers. The item is that line and the indented lines under it; the guard looks nowhere else in the file.

## Addition (2026-12-20, R086): `identities.github_checks`

The profile's `identities` may hold `github_checks: false`: GitHub's automatic checks don't run on this repository (section 05). Absent means they do, so a profile from before reads as it did. Only then may `agent_github_login` be missing. `rekha identities` writes both. The render copies it into `tools/guard/config.toml` (`[merge] github_checks = false`, and `agents`, C2's answer, when it lets agents merge), and the stack's steps for `make merge` into `tools/guard/stack.toml`: `[[merge.step]]`, each with `says` (the words the owner sees) and `run` (the program and its arguments). `[merge] ordinary` lists the product's own files, `[[merge.registers]]` the files where a new module is listed (`path`, with `line`, a whole line as a regular expression, or `layers`, the key of a list of lists), and `[merge.written_by]` the files a wrapper writes, each with that wrapper's name.
