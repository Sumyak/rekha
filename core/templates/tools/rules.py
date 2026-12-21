#!/usr/bin/env python3
"""`make rules`: rebuild what the profile says about the rules (plan 08 T0 and T3).

    tools/rules.py sync      rebuild the never rows of tools/checks/rules.json and the `## Never` block of
                             docs/facts.md from .rekha/profile.json, update their hashes in .rekha/manifest.json,
                             and print each never's check data as the profile gives it where it differs
    tools/rules.py check     fail when `sync` would change anything, when a derived file was edited (even with
                             a decision), when a never's check data doesn't follow the profile (its `profile`
                             fingerprint, or a key its params give), when an `activated` row isn't carried out by
                             the rule list, or when a rule active on main went back to pending here (the `rules`
                             verify step)
    tools/rules.py activate --rule R --target T [--decision NNNN]
                             make a pending rule active for one target (`make rule-activate`, plan 08 T9); no
                             decision for a "never" the owner gave in the interview, unchanged since

A rule's state has one home: the profile. A rule that waits for code (a module's table test, a model) lists
its targets in `waiting`; a target with an `activated` row in the profile is written. The rule is active when
nothing waits, or when at least one of its targets is activated; the checks then skip only the instances whose
target still waits.

`activate` is the one way from pending to active, all or nothing, in this order: the target is really written
(the model exists, or the module's table test is one pytest runs); the owner's yes is there: the decision is
current, quotes the owner and names the rule, the target and the profile on its `- What changed:` line, or, for a
never the owner gave in the interview and nobody changed since, it is the setup decision, 0001, and nothing new is
asked (R071.1; tools/guard/interview.py says which, for this and for CI); the `activated` row goes into
the profile; the rule's planted test is written and its `- Planted violation:` line in docs/rules.md names it
(a never's fixed three lines are written here; a default rule's instance and planted test are the pack's own
files, so `rekha render` writes them, and refuses to start without `rekha` on PATH); `make rules` runs; the use
is logged to .rekha/logs/wrappers.jsonl as the guard's wrappers log theirs. A failure or a stop (Ctrl-C, the
session ending) after the row is written puts every file back; after a hard kill, running the command again with
the decision finishes it. Nothing turns a rule back: `check` compares the `activated` rows with main's (origin/main
and the local main, as the guard counts what is merged), and a row that is gone fails unless the rule (or the
target) is gone too and a current decision that isn't on that main yet names it on its `- Rules:` line: a decision
already merged was the yes for an earlier change (the one that switched the rule on, for one).

Rekha's render imports this file (the rows of rules.json, the never fingerprint, `top_nevers`, the facts file's
Never block and the escaping of owner text in Markdown, the profile's hash), so the plugin and the repo run the
same code, and what `sync` writes is byte for byte what a render of the same profile writes. Written by Rekha;
standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ".rekha/profile.json"
MANIFEST = ".rekha/manifest.json"
RULES_JSON = "tools/checks/rules.json"
FACTS = "docs/facts.md"
# The capabilities whose rules wait for code, and the parameter that names what they wait for. Rekha's
# core/capabilities.toml says the same with `target` (a Rekha test keeps the two equal).
TARGETS = {"rule-test": "module", "immutable-record": "table", "scoped-data": "models"}
KEYS = ("id", "slug", "text", "source", "state", "capabilities", "waiting", "fingerprint")
# The profile's keys in Rekha's order (rekha/profile.py KEY_ORDER; a Rekha test keeps the two equal): `activate`
# writes the profile as Rekha does.
PROFILE_KEYS = (
    "schema_version",
    "rekha_version",
    "pack",
    "adapters",
    "answers",
    "sources",
    "strictness",
    "nevers",
    "activated",
    "modules",
    "versions",
    "limits",
    "created",
    "identities",
)
RULES_MD = "docs/rules.md"
PLANTED = "backend/tests/rules/planted"
LOG_SCRIPT = "rule_activate"  # its name in .rekha/logs/wrappers.jsonl
# A decision's optional lines (plan 08 T1 adds them to `make decision`): the rules it is about, and the decisions it
# replaces. Read here until the guard reads `Supersedes` itself (plan 08 T1's `guard.decisions.replaced`).
RULES_LINE = re.compile(r"^- Rules:[ \t]*(.*)$", re.MULTILINE)
SUPERSEDES = "- Supersedes:"  # every such line counts, in any decision file (as the guard reads it, plan 08 T1)
DECISIONS = "docs/decisions"
MAIN_REFS = ("refs/remotes/origin/main", "refs/heads/main")


class RulesError(Exception):
    """Something this script can't work with. The message says what and how to fix it. `said` is what was
    done before it was found (`sync` rebuilds the never rows, then reports what it couldn't put right)."""

    def __init__(self, message: str, said: list[str] | None = None):
        super().__init__(message)
        self.said = said or []


# --- the shapes, shared with Rekha's render ------------------------------------------------------------------------


def slug(rule_id: str) -> str:
    """`R-NEVER-1` -> `r_never_1`."""
    return rule_id.lower().replace("-", "_")


def targets_of(capability: str, params: dict[str, Any]) -> list[str]:
    """What a check of `capability` with these parameters waits for: the module, the model or each model."""
    key = TARGETS.get(capability)
    if key is None or key not in params:
        return []
    value = params[key]
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def waiting_and_state(targets: list[str], activated: set[str]) -> tuple[list[str], str]:
    """The targets still waiting, and the state: pending only when there are targets and none is activated."""
    waiting = [t for t in targets if t not in activated]
    return waiting, "pending" if targets and len(waiting) == len(targets) else "active"


def activated_targets(activated: list[dict[str, Any]], rule_id: str) -> set[str]:
    return {str(a.get("target")) for a in activated if isinstance(a, dict) and a.get("rule") == rule_id}


def fingerprint(never: dict[str, Any]) -> str:
    """The SHA-256 of a never's id, text, capability, params and reason, as canonical JSON (sorted keys, no
    spaces, UTF-8). A data file's instance for the never carries it, so a changed never is seen (plan 08 T3)."""
    data = {
        "id": never["id"],
        "text": never["text"],
        "capability": never["capability"],
        "params": never.get("params") or {},
        "reason": never.get("reason"),
    }
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def row(
    rule_id: str,
    rule_slug: str,
    text: str,
    source: str,
    state: str,
    capabilities: list[str],
    waiting: list[str],
    rule_fingerprint: str | None,
) -> dict[str, Any]:
    """One entry of rules.json, keys in their fixed order."""
    values = (rule_id, rule_slug, text, source, state, list(capabilities), list(waiting), rule_fingerprint)
    return dict(zip(KEYS, values, strict=True))


def never_row(never: dict[str, Any], activated: list[dict[str, Any]]) -> dict[str, Any]:
    """The rules.json entry of one of the owner's nevers, from the profile alone."""
    capability = never["capability"]
    if capability == "prose-only":
        return row(never["id"], slug(never["id"]), never["text"], "never", "prose-only", [], [], fingerprint(never))
    targets = targets_of(capability, never.get("params") or {})
    waiting, state = waiting_and_state(targets, activated_targets(activated, never["id"]))
    return row(never["id"], slug(never["id"]), never["text"], "never", state, [capability], waiting, fingerprint(never))


def dumps(rows: list[dict[str, Any]]) -> str:
    """rules.json's text: two-space indent, Unicode as is (DEL escaped), one trailing newline."""
    return json.dumps(rows, ensure_ascii=False, indent=2).replace("\x7f", "\\u007f") + "\n"


def top_nevers(rules: list[dict[str, Any]], n: int = 5) -> list[dict[str, Any]]:
    """The rules to show first: the owner's nevers in id order (R-NEVER-2 before R-NEVER-10), then Rekha's
    defaults in table order, to fill up to `n`."""

    def number(rule: dict[str, Any]) -> int:
        tail = str(rule["id"]).rsplit("-", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    owners = sorted((r for r in rules if r.get("source") == "never"), key=number)
    defaults = [r for r in rules if r.get("source") != "never"]
    return (owners + defaults)[:n]


# --- owner text as Markdown (Rekha's templates use these too: rekha/templating.py takes them from here) ---------

# Everything `str.splitlines()` breaks on besides "\n". Tools read the rendered files line by line,
# so each of these must count as a line break, never as a way to start a line unseen.
LINE_BREAKS = re.compile("\r\n|[\r\x0b\x0c\x1c\x1d\x1e\x85  ]")
LINE_START = re.compile(
    r"^(\s*)(#|>|[-+*](?=\s|$)|=+\s*$|-+\s*$|\*{3,}\s*$|_{3,}\s*$|\d+[.)](?=\s|$)|~~~|```|\[[^\]]*\]:)"
)


def one_line(value: Any) -> str:
    """Text on one line: every run of spaces and line breaks (of any kind) becomes one space.
    Use it before `md_escape` in a heading or bullet, and for owner text in a code comment."""
    return " ".join(str(value).split())


def md_escape(value: Any) -> str:
    """Owner text as Markdown text: word for word, but it can't open a heading, list, quote,
    table, code block, code span, link definition or HTML tag. A line break of any kind becomes a plain newline."""
    text = LINE_BREAKS.sub("\n", str(value))
    text = text.replace("\\", "\\\\").replace("`", "\\`").replace("<", "\\<")
    lines = []
    for line in text.split("\n"):
        m = LINE_START.match(line)
        if m:
            line = m.group(1) + "\\" + line[len(m.group(1)) :]
        lines.append(line.replace("|", "\\|"))
    return "\n".join(lines)


def shown(rule: dict[str, Any]) -> str:
    """A rule's text as docs/rules.md and docs/facts.md show it: an owner's never on one line, escaped; a
    default rule's text is Rekha's own Markdown, as is."""
    return md_escape(one_line(rule["text"])) if rule.get("source") == "never" else str(rule["text"])


# --- docs/rules.md's anchors and docs/facts.md's `## Never` block (plan 08 T3) ------------------------------------

RULES_MD_LINK = "docs/rules.md#"
LONG_NEVER = 300  # past this many characters, as the facts file would show it, a never is a pointer (OQ6)
NEVER_HEADING = "## Never"


def anchor(rule_id: str) -> str:
    """`R-NEVER-4` -> `r-never-4`: the name of the anchor above the rule's entry in docs/rules.md
    (`<a name="r-never-4"></a>`), so `docs/rules.md#r-never-4` reaches it on GitHub. The heading's own anchor
    is made from its whole text (`r-never-4-never-call-…`) and changes with the wording."""
    return rule_id.lower()


def anchor_line(rule_id: str) -> str:
    """The line just above a rule's `### <ID>: <text>` heading in docs/rules.md."""
    return f'<a name="{anchor(rule_id)}"></a>'


def never_block(rules: list[dict[str, Any]]) -> str:
    """The `## Never` section of docs/facts.md, from its heading to the end of the file: the top five rules
    (`top_nevers`) word for word, each one too long to show whole as a required pointer to its entry. The
    render writes it (the facts template calls this) and `make rules` rebuilds it, so the two are one text."""
    lines = [NEVER_HEADING]
    for rule in top_nevers(rules):
        said = shown(rule)
        if len(said) > LONG_NEVER:
            said = f"a long rule. Read it whole: `{RULES_MD_LINK}{anchor(rule['id'])}` (required)"
        lines.append(f"- `{rule['id']}`: {said}")
    lines.append("All of them, with their checks: `docs/rules.md`.")
    return "\n".join(lines) + "\n"


def github_anchor(heading: str) -> str:
    """The anchor GitHub makes for a heading's text: lower case, spaces to hyphens, other punctuation and
    whitespace removed (GitHub's "Section links"). Markdown escapes and code-span backticks are left out first.
    A second heading with the same text gets `-1`, which `anchors()` adds."""
    text = re.sub(r"\\(.)", r"\1", heading.strip()).replace("`", "").lower()
    return "".join(c for c in text.replace(" ", "-") if c.isalnum() or c in "-_")


def anchors(text: str) -> set[str]:
    """Every anchor a Markdown file has on GitHub: each heading's (outside fenced code), and each
    `<a name="…"></a>`."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    fence = False
    for line in text.splitlines():
        if line.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            slug = github_anchor(m.group(1))
            n = seen.get(slug, 0)
            seen[slug] = n + 1
            found.add(slug if n == 0 else f"{slug}-{n}")
        found.update(re.findall(r"<a\s+name=\"([^\"]+)\"\s*>\s*</a>", line))
    return found


# --- the profile's hash, which `render-fresh` compares (plan 08 T3) -----------------------------------------------

# Left out of the hash: the never fingerprints and `make rules` cover the first two, and `modules` is the init-time
# seed (the live map is architecture/layers.toml).
UNHASHED = ("nevers", "activated", "modules")


def profile_sha256(profile: dict[str, Any]) -> str:
    """The SHA-256 of the profile's data as canonical JSON (sorted keys, no spaces, UTF-8) without `UNHASHED`.
    The render records it in .rekha/manifest.json; `doc-fresh`'s `render-fresh` instance compares."""
    kept = {k: v for k, v in profile.items() if k not in UNHASHED}
    text = json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- what a never's check data must say (plan 08 T3) --------------------------------------------------------------

# For each capability a never may use, the keys of its check data whose values follow from the never's `params`
# alone (Rekha's core/capabilities.toml says the same with `derived`; a Rekha test keeps the two equal). The rest
# (the message, the fix) a person writes, and the instance's `profile` fingerprint covers them.
DERIVED: dict[str, tuple[str, ...]] = {
    "banned-api": ("side", "pattern", "allowed"),
    "boundary": ("from", "to"),
    "immutable-record": ("table",),
    "scoped-data": ("models",),
    "pii-guard": (),
    "rule-test": ("module",),
    "immutable-path": ("globs",),
    "generated-path": ("globs",),
    "ask-gate": ("paths", "commands"),
}
# The hook's capabilities keep a never in tools/guard/config.toml, under these tables, not in a data file.
GUARD_CONFIG = "tools/guard/config.toml"
GUARD_TABLES = {
    "immutable-path": ("immutable", "never"),
    "generated-path": ("generated", "never"),
    "ask-gate": ("ask", "never"),
}


def data_file(capability: str) -> str:
    """`banned-api` -> `tools/checks/banned_api.toml`; a hook capability -> tools/guard/config.toml."""
    return GUARD_CONFIG if capability in GUARD_TABLES else f"tools/checks/{capability.replace('-', '_')}.toml"


# Endings that make `a.b` a web address for certain, not a name in code (tools/checks/never_patterns.py has the same
# list and reads a pattern the same way; a Rekha test keeps the two equal).
_WEB_ENDINGS_TEXT = (
    "com org net edu gov mil int io co ai app dev cloud info biz me tv in uk us eu de fr au ca jp cn br sg ae za nz "
    "nl es it ch se no pl ie xyz tech online site store shop icu gg sh ly cc so la ph vn th kr tw hk pk lk bd np ng "
    "ke gh example invalid localhost internal lan"
)
WEB_ENDINGS = frozenset(_WEB_ENDINGS_TEXT.split())
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_WEB = re.compile(
    rf"(?:(?P<slashes>(?:[a-z][a-z0-9+.-]*:)?//(?:[^/@\s]*@)?)?(?P<wild>(?:\*\.|\.)?)"
    rf"(?P<host>{_LABEL}(?:\.{_LABEL})*)\.?(?P<port>:(?:\d+|\*))?(?:[/?#]\S*)?)",
    re.IGNORECASE,
)


def web_address(pattern: str) -> bool:
    """Whether what a never bans is a web address for certain (`graph.example.com`, `https://api.example.com/v1`):
    either half of the repo can call one, so both are checked, wherever it is allowed (R080)."""
    text = one_line(pattern).replace("\\.", ".")
    while len(text) > 1 and text[0] in "\"'`“‘" and text[-1] in "\"'`”’":
        text = text[1:-1].strip()
    if re.search(r"https?://[^\s'\"`<>]", text, re.IGNORECASE):
        return True
    found = _WEB.fullmatch(text)
    if found is None:
        return False
    host = found["host"].lower()
    if found["slashes"] or found["port"] or re.fullmatch(r"\d+(?:\.\d+){3}", host):
        return True
    labels = host.split(".")
    in_code = labels[0] in ("modules", "django", "self", "settings", "os")
    return len(labels) > 1 and not in_code and bool(labels[-1] in WEB_ENDINGS or found["wild"])


def derived_instances(never: dict[str, Any]) -> list[dict[str, Any]]:
    """The derived keys of each entry the never's check data holds, from its params alone, as the render writes
    them. A banned-api never has one entry per side of the repo its allowed paths name (both when none does, or
    when the pattern is a web address: either half can call one)."""
    capability, params = never["capability"], never.get("params") or {}
    if capability == "banned-api":
        allowed = params.get("allowed") or []
        allowed = [allowed] if isinstance(allowed, str) else list(allowed)
        backend = [g for g in allowed if g.startswith("backend/")]
        frontend = [g for g in allowed if g.startswith("frontend/")]
        both = web_address(str(params.get("pattern", "")))
        sides = ([("backend", backend)] if backend or not frontend or both else []) + (
            [("frontend", frontend)] if frontend or not backend or both else []
        )
        return [{"side": s, "pattern": one_line(params.get("pattern", "")), "allowed": a} for s, a in sides]
    if capability == "boundary":
        return [{"from": one_line(params.get("from", "")), "to": one_line(params.get("to", ""))}]
    if capability in ("immutable-path", "generated-path"):
        return [{"globs": [params.get("glob")]}]
    if capability == "ask-gate":
        return [{"paths": list(params.get("paths", [])), "commands": list(params.get("commands", []))}]
    if capability in DERIVED:
        return [{key: params.get(key) for key in DERIVED[capability]}]
    return []


def _defaults(capability: str, entry: dict[str, Any]) -> dict[str, Any]:
    """The derived keys of an entry as the check reads them: a key the render leaves out when empty is []."""
    out = {key: entry.get(key) for key in DERIVED.get(capability, ())}
    if capability == "banned-api" and out.get("allowed") is None:
        out["allowed"] = []
    return out


def _shown_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def check_data(root: Path, capability: str) -> tuple[list[dict[str, Any]], str | None]:
    """(every entry of the capability's check data, a problem reading it). For a hook capability, the
    `[[<table>.never]]` items of tools/guard/config.toml."""
    import tomllib

    rel = data_file(capability)
    path = root / rel
    if not path.is_file():
        return [], None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [], f"{rel} can't be read ({e})"
    if capability in GUARD_TABLES:
        table, key = GUARD_TABLES[capability]
        items = data.get(table, {}).get(key, []) if isinstance(data.get(table), dict) else []
    else:
        items = data.get("instance", [])
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else [], None


def instance_problems(root: Path, nevers: list[dict[str, Any]] | None = None) -> list[tuple[str, str, str]]:
    """(rule, what, fix) for each never whose check data no longer follows the profile:
    - an instance in a data file whose `profile` isn't the never's fingerprint (the never changed since the
      instance was looked at; the message and the fix are a person's, so only this can say so);
    - a derived key (the pattern, the paths, the module, …) that isn't what the profile's params give, whatever
      the `profile` line says: a fingerprint set by hand over an old parameter is caught here.
    A pending rule's data is compared too: it runs the moment the rule is switched on."""
    if nevers is None:
        nevers = _profile(root)[0]
    found: list[tuple[str, str, str]] = []
    by_capability: dict[str, list[dict[str, Any]]] = {}
    for never in nevers:
        capability = never["capability"]
        if capability == "prose-only" or capability not in DERIVED:
            continue
        rel = data_file(capability)
        if capability not in by_capability:
            items, problem = check_data(root, capability)
            if problem:
                found.append((never["id"], problem, f"restore {rel} from git"))
            by_capability[capability] = items
        mine = [i for i in by_capability[capability] if i.get("rule") == never["id"]]
        want = derived_instances(never)
        fp = fingerprint(never)
        set_from = f"set its keys from {PROFILE}: `make rules` prints them"
        if not mine:
            found.append((never["id"], f"{rel} has nothing for it", f"add its entry ({set_from})"))
            continue
        if capability not in GUARD_TABLES:
            stale = [i for i in mine if i.get("profile") != fp]
            if stale:
                found.append(
                    (
                        never["id"],
                        f"{never['id']} changed in {PROFILE} since its instance in {rel} was written (its "
                        "`profile` fingerprint is another)",
                        f"update the instance, then set its `profile` to {fp} (what `make rules` prints)",
                    )
                )
        have = sorted(_shown_value(_defaults(capability, i)) for i in mine)
        should = sorted(_shown_value(_defaults(capability, w)) for w in want)
        if have != should:
            keys = DERIVED[capability]
            differ = [
                k
                for k in keys
                if sorted(_shown_value(_defaults(capability, i).get(k)) for i in mine)
                != sorted(_shown_value(_defaults(capability, w).get(k)) for w in want)
            ] or list(keys)
            said = "; ".join(
                f"{k} {', '.join(sorted({_shown_value(_defaults(capability, i).get(k)) for i in mine}))} where the "
                f"profile gives {', '.join(sorted({_shown_value(_defaults(capability, w).get(k)) for w in want}))}"
                for k in differ
            )
            found.append((never["id"], f"{rel} has {said}", set_from))
    return found


def expected_entries(never: dict[str, Any]) -> list[str]:
    """What `make rules` prints for a never with a check: the derived keys of each entry, and the fingerprint
    its instances carry as `profile`."""
    capability = never["capability"]
    if capability == "prose-only" or capability not in DERIVED:
        return []
    rel = data_file(capability)
    out = []
    for entry in derived_instances(never):
        keys = ", ".join(f"{k} = {_shown_value(v)}" for k, v in entry.items())
        out.append(f"{never['id']} in {rel}: {keys}" if keys else f"{never['id']} in {rel}")
    if capability not in GUARD_TABLES:
        out.append(f"{never['id']} in {rel}: profile = {_shown_value(fingerprint(never))}")
    return out


# --- make rules ----------------------------------------------------------------------------------------------------


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RulesError(f"{what} is missing. Fix: restore it from git.") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RulesError(f"{what} isn't valid JSON ({e}). Fix: restore it from git.") from None


def _is_never(entry: dict[str, Any]) -> bool:
    return entry.get("source") == "never" or str(entry.get("id", "")).startswith("R-NEVER-")


def _profile(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the nevers, the activated rows) of the profile, each checked for the shape this script reads. The full
    check is Rekha's (`rekha check profile`); this one only keeps a slip from ending in a traceback."""
    profile = _read_json(root / PROFILE, PROFILE)
    fix = f"Fix: correct it; `rekha check profile {PROFILE}` says what is wrong."
    if not isinstance(profile, dict):
        raise RulesError(f"{PROFILE} isn't shaped as Rekha writes it. {fix}")
    nevers, activated = profile.get("nevers", []), profile.get("activated", [])
    for key, value in (("nevers", nevers), ("activated", activated)):
        if not isinstance(value, list):
            raise RulesError(f"{PROFILE}: {key} must be a list. {fix}")
    for n, never in enumerate(nevers):
        ok = (
            isinstance(never, dict)
            and all(isinstance(never.get(key), str) and never[key] for key in ("id", "text", "capability"))
            and isinstance(never.get("params") or {}, dict)
        )
        if not ok:
            raise RulesError(
                f"{PROFILE}: nevers[{n}] needs an id, a text and a capability, and params as a table. {fix}"
            )
    for n, row in enumerate(activated):
        if not (isinstance(row, dict) and all(isinstance(row.get(key), str) for key in ("rule", "target"))):
            raise RulesError(f"{PROFILE}: activated[{n}] needs a rule and a target. {fix}")
    return nevers, activated


def rebuilt(root: Path) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """(rules.json's new text, its rows now, its rows after). Default rows stay as the render wrote them."""
    nevers, activated = _profile(root)
    now = _read_json(root / RULES_JSON, RULES_JSON)
    if not isinstance(now, list) or not all(isinstance(r, dict) for r in now):
        raise RulesError(f"{RULES_JSON} isn't shaped as Rekha writes it. Fix: restore it from git.")
    after = [r for r in now if not _is_never(r)] + [never_row(n, activated) for n in nevers]
    return dumps(after), now, after


def out_of_step(root: Path, rows: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(what, fix) for each `activated` row the rule list `rows` doesn't carry out. `sync` rebuilds a never's row,
    so a never's activation always shows. A default rule's row is the render's, and the profile's hash leaves
    `activated` out: without this, a default rule activated in the profile and not rendered since would stay
    pending, its check not running, with nothing to say so."""
    nevers, activated = _profile(root)
    never_by_id = {n["id"]: n for n in nevers}
    row_by_id = {r.get("id"): r for r in rows}
    found: list[tuple[str, str]] = []
    for a in activated:
        rule, target = a["rule"], a["target"]
        row = row_by_id.get(rule)
        if row is None:
            found.append(
                (f"{rule} is activated, and this repo has no such rule", "remove the row, or correct its rule")
            )
        elif rule in never_by_id:
            never = never_by_id[rule]
            targets = targets_of(never["capability"], never.get("params") or {})
            if target not in targets:
                waits = ", ".join(targets) or "nothing (it waits for no code)"
                found.append((f"{rule} waits for {waits}, not {target}", "correct the row's target, or remove it"))
        elif target in (row.get("waiting") or []):
            found.append(
                (
                    f"{rule}'s target {target} is activated, and {RULES_JSON} still has it waiting, so its check "
                    "doesn't run",
                    f"run `rekha render --profile {PROFILE}`: a default rule's row and planted test are the render's",
                )
            )
    return found


def _manifest(root: Path) -> dict[str, Any]:
    data = _read_json(root / MANIFEST, MANIFEST)
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise RulesError(f"{MANIFEST} isn't a manifest this script reads. Fix: restore it from git.")
    return data


DERIVED_FILES = (RULES_JSON, FACTS)  # rebuilt from the profile, never edited: not even with a decision


def _hand_edited(root: Path, manifest: dict[str, Any], rel: str = RULES_JSON) -> bool:
    entry = manifest["files"].get(rel)
    if not isinstance(entry, dict):
        raise RulesError(f"{MANIFEST} doesn't list {rel}. Fix: run `rekha render --profile {PROFILE}`.")
    if not (root / rel).is_file():
        raise RulesError(f"{rel} is missing. Fix: restore it from git (git checkout -- {rel}), then run `make rules`.")
    return hashlib.sha256((root / rel).read_bytes()).hexdigest() != entry.get("sha256")


def _has_facts(root: Path, manifest: dict[str, Any]) -> bool:
    """Whether the facts file is one of this repo's: there, or listed in the manifest (then a missing file is a
    problem, never "not there yet"). Only a repo rendered before the facts file existed has neither."""
    return (root / FACTS).is_file() or isinstance(manifest["files"].get(FACTS), dict)


def _decided(manifest: dict[str, Any]) -> list[str]:
    """The derived files whose manifest entry carries a decision (a decided edit, recorded with accept_edit):
    a later render would keep that edit, so a rule changed in the profile would never reach the file."""
    return [
        rel
        for rel in DERIVED_FILES
        if isinstance(manifest["files"].get(rel), dict) and manifest["files"][rel].get("decision")
    ]


def facts_text(root: Path, rows: list[dict[str, Any]]) -> str:
    """docs/facts.md with its `## Never` block (from the heading to the end of the file) rebuilt from `rows`."""
    text = (root / FACTS).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    at = [n for n, line in enumerate(lines) if line.rstrip("\n") == NEVER_HEADING]
    if len(at) != 1:
        raise RulesError(
            f"{FACTS} has {'no' if not at else 'more than one'} `{NEVER_HEADING}` heading, so its block can't be "
            f"rebuilt. Fix: run `rekha render --profile {PROFILE}`, which writes the whole file."
        )
    return "".join(lines[: at[0]]) + never_block(rows)


def _record(manifest: dict[str, Any], rel: str, text: str) -> None:
    """The manifest entry for a file `make rules` wrote: the render's bytes, so no decision."""
    entry = {k: v for k, v in manifest["files"][rel].items() if k != "decision"}
    entry["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    manifest["files"][rel] = entry


def _write(path: Path, text: str) -> None:
    """Write beside, then rename, keeping the file's mode."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _changes(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[str]:
    old = {r.get("id"): r for r in before if _is_never(r)}
    new = {r["id"]: r for r in after if _is_never(r)}
    lines = [f"{rid}: removed" for rid in old if rid not in new]
    for rid, entry in new.items():
        was = old.get(rid)
        if was is None:
            lines.append(f"{rid}: added ({entry['state']}), fingerprint {entry['fingerprint']}")
            continue
        what = [key for key in KEYS if key != "fingerprint" and was.get(key) != entry[key]]
        if was.get("fingerprint") != entry["fingerprint"]:
            what.append(f"fingerprint {entry['fingerprint']}")
        if what:
            lines.append(f"{rid}: " + ", ".join(what))
    return lines


def _refuse_edits(root: Path, manifest: dict[str, Any], facts: bool) -> None:
    """`sync` writes nothing over a hand edit of a derived file: it would be recorded as the render's."""
    for rel in (RULES_JSON, FACTS) if facts else (RULES_JSON,):
        if _hand_edited(root, manifest, rel):
            raise RulesError(
                f"{rel} was changed by hand since Rekha or `make rules` wrote it, so nothing was written. "
                f"Fix: restore it (git checkout -- {rel}), then run `make rules`; what it says comes from {PROFILE}."
            )


def sync(root: Path = ROOT) -> list[str]:
    """`make rules`. Returns what it says; raises RulesError for anything it won't do."""
    manifest = _manifest(root)
    facts = _has_facts(root, manifest)
    _refuse_edits(root, manifest, facts)
    text, before, after = rebuilt(root)
    said: list[str] = []
    path = root / RULES_JSON
    wrote = False
    if path.read_text(encoding="utf-8") == text and "decision" not in manifest["files"][RULES_JSON]:
        said.append(f"{RULES_JSON}: already up to date.")
    else:
        if path.read_text(encoding="utf-8") != text:
            _write(path, text)
        _record(manifest, RULES_JSON, text)
        wrote = True
        said.append(f"{RULES_JSON}: rebuilt from {PROFILE}.")
        said += [f"- {line}" for line in _changes(before, after)]
    if facts:
        new_facts = facts_text(root, after)
        if (root / FACTS).read_text(encoding="utf-8") == new_facts and "decision" not in manifest["files"][FACTS]:
            said.append(f"{FACTS}: its `{NEVER_HEADING}` block is already up to date.")
        else:
            if (root / FACTS).read_text(encoding="utf-8") != new_facts:
                _write(root / FACTS, new_facts)
            _record(manifest, FACTS, new_facts)
            wrote = True
            said.append(f"{FACTS}: its `{NEVER_HEADING}` block rebuilt from {PROFILE}.")
    else:
        said.append(f"{FACTS} isn't there yet, so its `{NEVER_HEADING}` block was skipped.")
    if wrote:
        _write(root / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    nevers, _ = _profile(root)
    stale = instance_problems(root, nevers)
    if stale:
        said.append("Each never's check data, as the profile gives it (set the entries that differ):")
        for never in nevers:
            if any(rule == never["id"] for rule, _, _ in stale):
                said += [f"- {line}" for line in expected_entries(never)]
    left = out_of_step(root, after)
    if left:
        lines = "\n".join(f"- {what}. Fix: {fix}." for what, fix in left)
        raise RulesError(f"{PROFILE} and {RULES_JSON} are still out of step:\n{lines}", said)
    back = went_back(root)
    if back:
        lines = "\n".join(f"- {what}. Fix: {fix}." for what, fix in back)
        raise RulesError(f"a rule active on main is pending here:\n{lines}", said)
    return said


def check(root: Path = ROOT) -> list[str]:
    """Problems, in section 05's shape; empty when `make rules` would change nothing and every never's check
    data follows the profile."""
    fix = f"Fix: run `make rules`, which rebuilds it from {PROFILE}. Why: docs/rules.md#r-map"
    manifest = _manifest(root)
    facts = _has_facts(root, manifest)
    problems: list[str] = []
    for rel in (RULES_JSON, FACTS) if facts else (RULES_JSON,):
        if not (root / rel).is_file():
            problems.append(
                f"R-MAP broken in {rel}: {rel} is missing; what it says comes from {PROFILE}.\n"
                f"Fix: restore it (git checkout -- {rel}), then run `make rules`. Why: docs/rules.md#r-map"
            )
        elif _hand_edited(root, manifest, rel):
            problems.append(
                f"R-MAP broken in {rel}: it was changed by hand; what it says comes from {PROFILE}.\n"
                f"Fix: restore it (git checkout -- {rel}), then run `make rules`. Why: docs/rules.md#r-map"
            )
    for rel in _decided(manifest):
        problems.append(
            f"R-MAP broken in {MANIFEST}: {rel} is recorded as a decided edit (decision "
            f"{manifest['files'][rel]['decision']}), and it is rebuilt from {PROFILE}, never edited, so a later "
            f"change to the rules would not reach it.\n{fix}"
        )
    if problems and any("changed by hand" in p or "is missing" in p for p in problems):
        return problems
    text, before, after = rebuilt(root)
    if (root / RULES_JSON).read_text(encoding="utf-8") != text:
        named = ", ".join(line.split(":", 1)[0] for line in _changes(before, after)) or "its never rows"
        problems.append(f"R-MAP broken in {RULES_JSON}: it doesn't match {PROFILE} ({named}).\n{fix}")
    if facts:
        try:
            if (root / FACTS).read_text(encoding="utf-8") != facts_text(root, after):
                problems.append(
                    f"R-MAP broken in {FACTS}: its `{NEVER_HEADING}` block isn't the top five of {PROFILE}'s "
                    f"rules.\n{fix}"
                )
        except RulesError as e:
            problems.append(f"R-MAP broken in {FACTS}: {e}")
    for rule, what, how in instance_problems(root):
        problems.append(f"{rule} broken in {data_file_of(root, rule)}: {what}.\nFix: {how}. Why: docs/rules.md#r-map")
    for what, how in out_of_step(root, after) + went_back(root):
        problems.append(f"R-MAP broken in {PROFILE}: {what}.\nFix: {how}. Why: docs/rules.md#r-map")
    return problems


def data_file_of(root: Path, rule: str) -> str:
    """Where a never's check data lives, for a message."""
    never = next((n for n in _profile(root)[0] if n["id"] == rule), None)
    return data_file(never["capability"]) if never else PROFILE


# --- no going back (plan 08 T9) ------------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def main_profiles(root: Path) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """((ref, its profile) for each main to compare with, the mains whose profile is there and can't be read).

    The mains are origin/main and the local main, as the guard counts what is merged. A local main that is
    behind origin/main (the usual state of a clone) is left out: origin/main says all it says, and later. A
    local main that is ahead of it, or apart from it, is compared too: a remote main that wasn't fetched since,
    or was pointed back, doesn't hide a rule the local one has active. No main at all, or none with a profile:
    nothing was merged that could go back.

    The profile read is the one at the commit this branch left that main at (their merge base). A branch can
    only take away what it started from: a rule switched on and merged since isn't one this branch turned back
    (merging main brings its row), and a lane that is merely behind isn't told to "restore" a row it never had.
    In CI the change is checked out merged with main, so that commit is main's tip. With no commit in common
    (an orphan branch), it is main's tip too."""
    refs = []
    for ref in MAIN_REFS:
        there = _git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
        if there is not None and there.returncode == 0:
            refs.append(ref)
    if len(refs) == 2:
        behind = _git(root, "merge-base", "--is-ancestor", refs[1], refs[0])
        if behind is not None and behind.returncode == 0:
            refs = refs[:1]
    found: list[tuple[str, dict[str, Any]]] = []
    unread: list[str] = []
    for ref in refs:
        base = _git(root, "merge-base", "HEAD", ref)
        at = base.stdout.strip() if base is not None and base.returncode == 0 and base.stdout.strip() else ref
        shown = _git(root, "show", f"{at}:{PROFILE}")
        if shown is None or shown.returncode != 0:
            # no profile on that main yet (before the first render was merged) is nothing to compare with; a
            # profile that is listed and can't be shown is a main this can't read, which is not the same
            listed = _git(root, "ls-tree", "--name-only", at, "--", PROFILE)
            if listed is None or listed.returncode != 0 or listed.stdout.strip():
                unread.append(ref)
            continue
        try:
            data = json.loads(shown.stdout)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            found.append((ref, data))
    return found, unread


def _decision_files(root: Path) -> list[tuple[str, str, str]]:
    """(id, file name, text) of every decision file in docs/decisions: plain files named `<id>-<name>.md`."""
    from guard.decisions import DECISION_FILE

    found: list[tuple[str, str, str]] = []
    folder = root / DECISIONS
    for path in sorted(folder.iterdir()) if folder.is_dir() and not folder.is_symlink() else []:
        m = DECISION_FILE.fullmatch(path.name)
        if m is None or path.is_symlink() or not path.is_file():
            continue
        try:
            found.append((m.group(1), path.name, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return found


def replaced(root: Path) -> dict[str, str]:
    """Each replaced decision -> the decisions that replace it ("0012", or "0012, 0015"). The guard's own reading
    (`guard.decisions.replaced`, plan 08 T1) once it has one. Until then the same reading, here: every
    `- Supersedes:` line of every decision file, whether or not that file quotes the owner yet, so a decision
    is never counted current here and replaced there."""
    import guard.decisions

    theirs = getattr(guard.decisions, "replaced", None)
    if theirs is not None:
        return dict(theirs(root))
    by: dict[str, set[str]] = {}
    for number, _, text in _decision_files(root):
        for line in text.splitlines():
            if line.startswith(SUPERSEDES):
                for old in re.findall(r"(?<![0-9])[0-9]{4,}(?![0-9])", line[len(SUPERSEDES) :]):
                    by.setdefault(old, set()).add(number)
    return {old: ", ".join(sorted(new, key=int)) for old, new in by.items()}


def retiring(root: Path) -> dict[str, list[tuple[str, str]]]:
    """rule -> (id, file name) of each current decision (it quotes the owner, and none replaces it) that names
    the rule on its `- Rules:` line."""
    from guard.decisions import OWNER_WORDS

    gone = replaced(root)
    out: dict[str, list[tuple[str, str]]] = {}
    for number, name, text in _decision_files(root):
        if number in gone or not OWNER_WORDS.search(text):
            continue
        for m in RULES_LINE.finditer(text):
            for rule in {part.strip() for part in re.split(r"[,\s]+", m.group(1)) if part.strip()}:
                out.setdefault(rule, []).append((number, name))
    return out


def _on(root: Path, ref: str, rel: str) -> bool:
    """Whether `ref` has the file. When git can't say, it counts as there: a decision is new only when main is
    seen not to have it."""
    done = _git(root, "cat-file", "-e", f"{ref}:{rel}")
    return done is None or done.returncode == 0


def _targets_here(root: Path, rule: str, nevers: list[dict[str, Any]], was_never: bool) -> list[str] | None:
    """What `rule` waits for in this tree (written or not): a never's from the profile, a default rule's from the
    check data files the render wrote. None when the rule isn't in this repo at all."""
    never = next((n for n in nevers if n["id"] == rule), None)
    if never is not None:
        return targets_of(never["capability"], never.get("params") or {})
    if was_never:  # the profile is a never's one home: gone from it is gone
        return None
    import tomllib

    found: list[str] = []
    listed = False
    for capability, key in TARGETS.items():
        path = root / "tools/checks" / f"{capability.replace('-', '_')}.toml"
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for instance in data.get("instance", []):
            if isinstance(instance, dict) and instance.get("rule") == rule:
                listed = True
                value = instance.get(key)
                found += [str(v) for v in value] if isinstance(value, list) else [str(value)] if value else []
    return found if listed else None


def went_back(root: Path) -> list[tuple[str, str]]:
    """(what, fix) for each target that was active on main and isn't here. A rule never goes back to pending: it
    may only leave, with the rule (or the target) gone from this tree and a current decision naming it that the
    main it was active on doesn't have yet (the yes arrives with the removal)."""
    mains, unread = main_profiles(root)
    found: list[tuple[str, str]] = [
        (
            f"main's {PROFILE} can't be read ({ref.removeprefix('refs/')}), so nothing says which rules were "
            "active on it",
            "fetch main again (git fetch origin main), or repair the repository (git fsck says what is missing); "
            "a rule's state on main is what this compares with",
        )
        for ref in unread
    ]
    if not any(isinstance(main.get("activated"), list) and main["activated"] for _, main in mains):
        return found
    nevers, activated = _profile(root)
    here = {(a["rule"], a["target"]) for a in activated}
    named = retiring(root)
    for ref, main in mains:
        rows = main.get("activated")
        before = (
            [r for r in rows if isinstance(r, dict) and isinstance(r.get("rule"), str)]
            if isinstance(rows, list)
            else []
        )
        main_nevers = main.get("nevers")
        was_never = (
            {n.get("id") for n in main_nevers if isinstance(n, dict)} if isinstance(main_nevers, list) else set()
        )
        for row in before:
            rule, target = row["rule"], str(row.get("target"))
            if (rule, target) in here:
                continue
            targets = _targets_here(root, rule, nevers, rule in was_never)
            if targets is not None and target in targets:
                problem = (
                    f"{rule} was active for {target} on main and is pending for it here",
                    f'restore its row in {PROFILE} ({{"rule": "{rule}", "target": "{target}", ...}} under '
                    '"activated"). To retire the rule, remove it with a decision that names it on its `- Rules:` line',
                )
            elif any(not _on(root, ref, f"{DECISIONS}/{name}") for _, name in named.get(rule, [])):
                continue  # gone, with a decision that arrives with the removal
            else:
                merged = ", ".join(number for number, _ in named.get(rule, []))
                why = (
                    f"the only decision that names it on its `- Rules:` line ({merged}) is already on main: it was "
                    "the yes for an earlier change"
                    if merged
                    else "no current decision names it on its `- Rules:` line"
                )
                problem = (
                    f"{rule} was active for {target} on main and is gone here, and {why}",
                    f"a rule leaves only with the owner's decision: record it (make decision, with RULES={rule}), "
                    f"or restore the rule and its row in {PROFILE}",
                )
            if problem not in found:
                found.append(problem)
    return found


# --- make rule-activate (plan 08 T9) -------------------------------------------------------------------------------

FIX_DECISION = (
    "ask the owner in chat (the rule, what it now applies to, and why), then record their yes with make decision, "
    "naming the rule, the target and .rekha/profile.json on its `- What changed:` line"
)
# Folders a snapshot leaves out: installed packages, caches, Rekha's logs and the night run's copy (R099; activate
# never writes there).
SNAPSHOT_SKIP = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
SNAPSHOT_SKIP_PATHS = {".rekha/logs", ".rekha/venvs", ".rekha/nightly"}


def _tools_on_path(root: Path) -> None:
    """The repo's own guard (tools/guard) and checks (tools/checks) importable, as their scripts import them."""
    for folder in (root / "tools", root / "tools/checks"):
        if str(folder) not in sys.path:
            sys.path.append(str(folder))


def _snapshot(root: Path) -> tuple[dict[str, tuple[bytes, int]], set[str]]:
    """Every file (its bytes and mode) and folder of the tree, to put back if a step fails."""
    files: dict[str, tuple[bytes, int]] = {}
    folders: set[str] = set()
    for here, dirs, names in os.walk(root):
        rel_here = Path(here).relative_to(root).as_posix()
        dirs[:] = [
            d
            for d in dirs
            if d not in SNAPSHOT_SKIP and (Path(rel_here) / d).as_posix().removeprefix("./") not in SNAPSHOT_SKIP_PATHS
        ]
        for d in dirs:
            folders.add((Path(rel_here) / d).as_posix().removeprefix("./"))
        for name in names:
            path = Path(here) / name
            if path.is_symlink() or not path.is_file():
                continue
            files[path.relative_to(root).as_posix()] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return files, folders


def _restore(root: Path, kept: tuple[dict[str, tuple[bytes, int]], set[str]]) -> None:
    """Put the tree back as `_snapshot` saw it: changed files rewritten, new files and folders removed."""
    files, folders = kept
    now_files, now_folders = _snapshot(root)
    for rel in now_files.keys() - files.keys():
        (root / rel).unlink(missing_ok=True)
    for rel, (data, mode) in files.items():
        path = root / rel
        if now_files.get(rel) != (data, mode):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            os.chmod(path, mode)
    for rel in sorted(now_folders - folders, key=len, reverse=True):
        with contextlib.suppress(OSError):
            (root / rel).rmdir()


STOPS = tuple(getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name))


@contextlib.contextmanager
def _signals(handler: Any, also: tuple[int, ...] = ()) -> Any:
    """SIGTERM and SIGHUP (and `also`) handled by `handler` for as long as this is open. Outside the main thread
    Python doesn't allow it, and the handlers stay as they were."""
    kept: dict[int, Any] = {}
    try:
        for number in (*STOPS, *also):
            kept[number] = signal.signal(number, handler)
    except ValueError:
        pass
    try:
        yield
    finally:
        for number, old in kept.items():
            signal.signal(number, old)


def _stop(number: int, frame: Any) -> None:
    """A stop while the tree is half written ends the run as Ctrl-C does: by raising, so the tree is put back."""
    raise SystemExit(128 + number)


def _run_group(cmd: list[str], cwd: Path, timeout: float) -> subprocess.CompletedProcess[str]:
    """Run `cmd` (the render) in a process group of its own, and if this is cut short (a stop, the timeout, any
    error) end the whole group and wait until it is gone. The plugin's `rekha` is a launcher whose Python is a
    child of its own: with only the launcher ended, that child would go on writing after the tree is put back."""
    run = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = run.communicate(timeout=timeout)
    except BaseException:
        _end_group(run)
        raise
    return subprocess.CompletedProcess(cmd, run.returncode, out, err)


def _end_group(run: subprocess.Popen[str]) -> None:
    """Kill every process of `run`'s group, then wait (up to ten seconds) until none is left."""
    killpg = getattr(os, "killpg", None)
    if killpg is None:  # no process groups here: the process itself
        run.kill()
        run.wait()
        return
    with contextlib.suppress(OSError):
        killpg(run.pid, signal.SIGKILL)
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        run.wait(timeout=10)
    for _ in range(200):
        try:
            killpg(run.pid, 0)
        except OSError:  # nobody is left in the group
            return
        time.sleep(0.05)


def _planted_tests(root: Path, rule: str) -> list[str]:
    """The planted tests that name `rule`, under backend/tests/rules/planted."""
    folder = root / PLANTED
    return sorted(
        p.relative_to(root).as_posix()
        for p in (folder.glob("*.py") if folder.is_dir() else [])
        if p.is_file() and f'"{rule}"' in p.read_text(encoding="utf-8", errors="replace")
    )


def _carried_out(root: Path, rule: str, target: str) -> bool:
    """Whether an `activated` row for (rule, target) has everything behind it: the rule list has the rule active
    and no longer waiting for the target, its planted test is written, and its entry's line names it. False is
    what a run cut short by a hard kill leaves (the row, written first, and nothing after it)."""
    rows = _read_json(root / RULES_JSON, RULES_JSON)
    row = (
        next((r for r in rows if isinstance(r, dict) and r.get("id") == rule), None) if isinstance(rows, list) else None
    )
    if row is None or row.get("state") != "active" or target in (row.get("waiting") or []):
        return False
    if not _planted_tests(root, rule):
        return False
    rules_md = root / RULES_MD
    lines = rules_md.read_text(encoding="utf-8").splitlines() if rules_md.is_file() else []
    span = _entry_span([line + "\n" for line in lines], rule)
    return span is not None and not any(lines[n].startswith("- Planted violation: pending") for n in range(*span))


def _entry_span(lines: list[str], rule: str) -> tuple[int, int] | None:
    """(the heading's index, the index after its last bullet) of `rule`'s entry in docs/rules.md."""
    start = next((n for n, line in enumerate(lines) if line.startswith(f"### {rule}: ")), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and lines[end].startswith("- "):
        end += 1
    return start, end


def _planted_line(text: str, rule: str, planted: list[str]) -> str | None:
    """docs/rules.md with `rule`'s `- Planted violation: pending (...)` line naming its planted tests (a line that
    names them already stays). None when the entry or its line isn't there."""
    lines = text.splitlines(keepends=True)
    span = _entry_span(lines, rule)
    if span is None:
        return None
    for n in range(*span):
        if lines[n].startswith("- Planted violation: "):
            if lines[n].startswith("- Planted violation: pending") and planted:
                lines[n] = f"- Planted violation: {', '.join(planted)}\n"
            return "".join(lines)
    return None


def _write_profile(root: Path, data: dict[str, Any]) -> None:
    ordered = {k: data[k] for k in PROFILE_KEYS if k in data}
    ordered |= {k: v for k, v in data.items() if k not in ordered}
    _write(root / PROFILE, json.dumps(ordered, indent=2, ensure_ascii=False) + "\n")


def _what_it_waits_for(root: Path, rule: str) -> tuple[str, list[str], bool]:
    """(its capability, every target it has, whether it is one of the owner's nevers) for a rule that waits for
    code. Refuses a rule this repo doesn't have and one that waits for none."""
    nevers, activated = _profile(root)
    never = next((n for n in nevers if n["id"] == rule), None)
    if never is not None:
        capability = never["capability"]
        return capability, targets_of(capability, never.get("params") or {}), True
    rows = _read_json(root / RULES_JSON, RULES_JSON)
    row = (
        next((r for r in rows if isinstance(r, dict) and r.get("id") == rule), None) if isinstance(rows, list) else None
    )
    if row is None:
        raise RulesError(
            f"{rule} isn't a rule of this repo ({PROFILE} has no such never and {RULES_JSON} no such rule). "
            f"Fix: name the rule as {RULES_MD} does."
        )
    capability = next((c for c in row.get("capabilities") or [] if c in TARGETS), "")
    targets = [str(t) for t in row.get("waiting") or []] + sorted(activated_targets(activated, rule))
    return capability, targets, False


def why_not_interview(root: Path, rule: str, target: str) -> str | None:
    """Why the owner's yes in the interview (decision 0001) doesn't cover switching `rule` on for `target`, or
    None when it does: tools/guard/interview.py's answer for this checkout and for each main, so a branch can't
    make a never the owner's by editing the profile or 0001. CI reads the base branch's own files."""
    from guard import interview, paths
    from guard.decisions import DECISION_FILE
    from guard.decisions import replaced as taken_back

    try:
        gone = taken_back(root, paths.main_refs(root, ("main",)))
    except paths.GitUnavailable as e:
        return f"git can't say what is merged ({e})"
    found = [
        p for p in sorted((root / DECISIONS).glob("*.md"))
        if (m := DECISION_FILE.fullmatch(p.name)) and m.group(1) == interview.SETUP
    ]  # fmt: skip
    ok = len(found) == 1 and not found[0].is_symlink() and found[0].is_file() and interview.SETUP not in gone
    setup = found[0].read_text(encoding="utf-8", errors="replace") if ok else None
    mains, unread = main_profiles(root)
    if unread:
        return f"{unread[0].removeprefix('refs/heads/').removeprefix('refs/remotes/')}'s {PROFILE} can't be read"
    for ref, _ in mains if ok else []:
        rel = found[0].relative_to(root).as_posix()
        same = _git(root, "diff", "--quiet", ref, "--", rel)
        if same is None or same.returncode != 0:
            return f"decision {interview.SETUP} isn't as main has it"
    for data in [_read_json(root / PROFILE, PROFILE), *(data for _, data in mains)]:
        why = interview.why_not_covered(data, setup, rule, target)
        if why is not None:
            return why
    return None


def activate(root: Path, rule: str, target: str, decision: str | None) -> list[str]:
    """`make rule-activate`: the six steps, all or nothing. Returns what it says; raises RulesError for a refusal,
    with nothing written."""
    if not rule or not target:
        raise RulesError(
            "this needs the rule and what it now applies to. Fix: make rule-activate RULE=R-NEVER-3 TARGET=orders, "
            "with DECISION=<id> unless the owner gave the rule in the interview."
        )
    capability, targets, is_never = _what_it_waits_for(root, rule)
    _, activated = _profile(root)
    done = activated_targets(activated, rule)
    if capability not in TARGETS or not targets:
        raise RulesError(
            f"{rule} waits for no code: it is active from the start, so there is nothing to switch on. "
            f"Fix: nothing to do; its check already runs."
        )
    # The row is there already. With everything behind it, there is nothing to do. With something missing, an
    # earlier run was cut short after writing the row (a hard kill): this run finishes it, decision first.
    again = target in done
    if again and _carried_out(root, rule, target):
        raise RulesError(f"{rule} is already active for {target}. Fix: nothing to do; its check already runs.")
    waiting = [t for t in targets if t not in done]
    if target not in targets:  # a never's are the profile's; a row can't name another
        raise RulesError(
            f"{rule} waits for {', '.join(waiting or targets) or 'nothing more'}, not {target}. "
            "Fix: name what it waits for as docs/rules.md's entry does."
        )

    # 1. the target is really written
    _tools_on_path(root)
    try:
        checklib = importlib.import_module("checklib")  # tools/checks/checklib.py
        runner = checklib.runner(capability)
    except Exception as e:  # noqa: BLE001  (a missing or broken check: said, not a traceback)
        raise RulesError(f"the {capability} check can't be loaded ({e}). Fix: restore tools/checks from git.") from None
    unwritten = getattr(runner, "unwritten", None)
    reason = unwritten(rule, target, root) if unwritten is not None else f"the {capability} check can't tell"
    if reason:
        raise RulesError(
            f"{rule} can't be switched on for {target} yet: {reason}. Fix: write it first (the rule's check runs "
            "on it from the moment it is active), then run this again."
        )

    # 2. the owner's yes: in the interview, or a decision that is current, quotes them and names the rule, the
    # target and the profile
    from guard.interview import SETUP
    from guard.wrappers._common import Refused, require_decision

    if not decision or decision == SETUP:
        why = why_not_interview(root, rule, target)
        if why is not None:
            raise RulesError(
                f"switching {rule} on for {target} needs the owner's yes: {why}. Fix: {FIX_DECISION}, and run this "
                "again with DECISION=<id>."
            )
        decision = SETUP
    else:
        try:
            require_decision(root, decision, [rule, target, PROFILE], require_all=True)
        except Refused as e:
            raise RulesError(f"{e.message}. Fix: {e.fix}.") from None
        newer = replaced(root).get(str(decision))
        if newer:
            raise RulesError(f"decision {decision} was replaced by {newer}. Fix: cite {newer}, or ask the owner.")

    # what steps 4 and 5 need, before anything is written
    rules_md = root / RULES_MD
    if not rules_md.is_file() or _planted_line(rules_md.read_text(encoding="utf-8"), rule, []) is None:
        raise RulesError(
            f"{RULES_MD} has no entry for {rule} with its `- Planted violation:` line, so nothing was changed. "
            f"Fix: restore the entry (git checkout -- {RULES_MD}), then run this again."
        )
    rekha = shutil.which("rekha")
    if not is_never and rekha is None:
        raise RulesError(
            f"`rekha` isn't on PATH, so the render that writes {rule}'s check data and planted test can't run, and "
            "nothing was changed. Fix: run this in a Claude Code session with the Rekha plugin loaded (it puts "
            "`rekha` on PATH), or ask the owner to."
        )

    try:
        kept = _snapshot(root)
    except OSError as e:
        raise RulesError(
            f"a file of this repo can't be read ({type(e).__name__}: {e}), so nothing was changed. Fix: put that "
            "right, then run this again."
        ) from None
    said = [f"{rule} activated for {target}, with decision {decision}:"]
    try:
        with _signals(_stop):
            said += _write_activation(root, rule, target, decision, capability, is_never, again, rekha, checklib)
    except BaseException as e:  # a refusal, a failure, a bug or a stop: every file goes back
        with _signals(signal.SIG_IGN, also=(signal.SIGINT,)):  # a second stop doesn't cut the putting back short
            _restore(root, kept)
        if not isinstance(e, OSError | RulesError):
            raise
        what = e.args[0] if isinstance(e, RulesError) else f"{type(e).__name__}: {e}"
        raise RulesError(
            f"{rule} wasn't switched on, and nothing was changed: {what}. Fix: put that right, then run this again."
        ) from None
    return said


def _write_activation(
    root: Path,
    rule: str,
    target: str,
    decision: str | None,
    capability: str,
    is_never: bool,
    again: bool,
    rekha: str | None,
    checklib: Any,
) -> list[str]:
    """Steps 3 to 5 of `activate`, which puts the tree back if any of this raises. Returns what it says."""
    rules_md = root / RULES_MD
    said: list[str] = []
    # 3. the profile's `activated` row
    if again:
        said.append(f"- {PROFILE}: its `activated` row was there (an earlier run was cut short); the rest follows.")
    else:
        data = _read_json(root / PROFILE, PROFILE)
        data["activated"] = [*data.get("activated", []), {"rule": rule, "target": target, "decision": decision}]
        _write_profile(root, data)
        said.append(f"- {PROFILE}: its `activated` row.")
    # 4. the planted test and the entry's line
    if is_never:
        rel, text = checklib.planted_test(capability, rule)
        path = root / rel
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            _write(path, text)
        manifest = _manifest(root)
        manifest["files"][rel] = {
            "kind": "owned",
            "mode": "644",
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
        }
        _write(root / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        said.append(f"- {rel}: its planted test.")
    else:
        assert rekha is not None
        try:
            ran = _run_group([rekha, "render", "--profile", PROFILE], root, 900)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RulesError(f"`rekha render --profile {PROFILE}` couldn't run ({type(e).__name__})") from None
        if ran.returncode != 0:
            why = (ran.stderr or ran.stdout).strip().splitlines()
            raise RulesError(f"`rekha render --profile {PROFILE}` failed: {why[-1] if why else ran.returncode}")
        said.append(f"- `rekha render --profile {PROFILE}`: {rule}'s check data and planted test.")
    planted = _planted_tests(root, rule)
    if not planted:
        raise RulesError(f"no planted test for {rule} was written under {PLANTED}")
    text = _planted_line(rules_md.read_text(encoding="utf-8"), rule, planted)
    assert text is not None
    _write(rules_md, text)
    said.append(f"- {RULES_MD}: {rule}'s `- Planted violation:` line names {', '.join(planted)}.")
    # 5. make rules
    said += sync(root)
    return said


def log_use(root: Path, argv: list[str], decision: str | None, result: str) -> None:
    """6. The use, in .rekha/logs/wrappers.jsonl, as the guard's wrappers log theirs."""
    _tools_on_path(root)
    try:
        from guard.wrappers._common import log_use as log
    except ImportError as e:
        print(f"warning: the use couldn't be logged (the guard can't be loaded: {e})", file=sys.stderr)
        return
    log(root, LOG_SCRIPT, argv, decision, result)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(prog="tools/rules.py", description="Rebuild the rule list from the profile.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync", help="rebuild rules.json's never rows (make rules)")
    sub.add_parser("check", help="fail when make rules would change anything")
    act = sub.add_parser("activate", help="make a pending rule active (make rule-activate)")
    act.add_argument("--rule")
    act.add_argument("--target")
    act.add_argument("--decision", help="not needed for a never the owner gave in the interview")
    args = parser.parse_args(argv)
    _tools_on_path(root)  # `python -P` leaves them off it
    if args.command == "activate":
        given = ["--rule", args.rule or "", "--target", args.target or "", "--decision", args.decision or ""]
        try:
            said = activate(root, args.rule or "", args.target or "", args.decision)
        except RulesError as e:
            log_use(root, given, args.decision, "refused")
            print(f"tools/rules.py activate: {e}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            log_use(root, given, args.decision, "stopped")
            print("tools/rules.py activate: stopped, and nothing was changed. Fix: run it again.", file=sys.stderr)
            return 130
        log_use(root, given, args.decision or "0001", "activated")
        print("\n".join(said))
        return 0
    try:
        if args.command == "sync":
            print("\n".join(sync(root)))
            return 0
        problems = check(root)
    except RulesError as e:
        if e.said:
            print("\n".join(e.said))
        print(f"tools/rules.py: {e}", file=sys.stderr)
        return 1
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
