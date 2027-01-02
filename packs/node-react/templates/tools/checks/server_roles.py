"""The server's half of R-ROLES for Fastify, which nav_map.py asks: the roles the code knows, and every route that lets
in more than it should. backend/modules/accounts/guard.ts closes each route by default and backend/tests/access.test.ts
calls them all; this reads the same in the code, and holds what is open to anyone to the owner's decisions. Written by
Rekha; standard library only."""

from __future__ import annotations

import re
from collections.abc import Container
from pathlib import Path
from typing import Any

import checklib
import tsfacts

ROLES = "backend/modules/accounts/roles.ts"
APP = "backend/config/app.ts"
CODE = ("backend/**/*.ts",)
KEYS = ("public_api", "public_files")  # what the rule's instance says for this half
# The files that say how a route is closed, and the sign-in itself, which nobody can be signed in for.
ITS_OWN = (
    "backend/modules/accounts/guard.ts",
    "backend/modules/accounts/api.ts",
    "backend/modules/accounts/signin/endpoint.ts",
)
# A route's own `config: { open: true }`; `open` elsewhere is only a word.
OPEN = re.compile(r"\bconfig\b[^={}]{0,40}[:=]\s*\{[^{}]*?\b(open\s*:\s*true)\b")
# `across: true` in a route's `config` (guard.ts), however the key is written; what is given in a roundabout way,
# backend/tests/access.test.ts sees in the running app.
ACROSS = re.compile(r"""\b(across)["'\]]*\s*[:=]\s*true\b""")
COMMENT = re.compile(r"""/\*.*?\*/|//[^\n]*|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\\n]|\\.)*`""", re.S)
METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "all", "route")
FIX = 'leave `config` off (every route needs a signed-in role) or narrow it with `config: requireScreen("<screen id>")`'


def roles(root: Path) -> list[str] | None:
    made = tsfacts.read(root, [ROLES]).get(ROLES, tsfacts.NOTHING)["defines"].get("ROLES", {}).get("value", {})
    return [each["text"] for each in made["list"] if "text" in each] if "list" in made else None


def is_code(rel: str) -> bool:
    return rel.startswith("backend/") and rel.endswith(".ts") and not tsfacts.is_test(rel)


def hits(
    instance: dict[str, Any],
    rel: str,
    text: str,
    screen_ids: set[str],
    opened: Container[str],
    across: Container[str],
    root: Path,
) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each way into the API in this file that the roles don't guard."""
    if rel in ITS_OWN or not re.search(r"\bopen\b|\bacross\b|requireScreen|requireRole|\bfastify\b", text):
        return []
    facts = tsfacts.read(root, tsfacts.code(root)).get(rel, tsfacts.NOTHING)
    public = set(checklib.strings(instance.get("public_api"), "public_api")) if rel == APP else set()
    given_out = checklib.strings(instance.get("public_files"), "public_files") if rel == APP else []
    out: list[tuple[int, str, str]] = []
    allowed: list[range] = []
    for call in facts["calls"]:
        home, real = tsfacts.origin(rel, facts, call["callee"])
        if home == "fastify" and real in ("default", "fastify", "Fastify") and rel != APP:
            what = "a server of its own, whose routes no role guards"
            out.append((call["line"], what, f"add the routes to the one app, in {APP} (`make new-feature`)"))
        if real == "requireScreen" and not (call["args"] and call["args"][0].get("text") in screen_ids):
            said = call["args"][0].get("text") if call["args"] else None
            what = f"`requireScreen({said!r})` names a screen that isn't in nav.ts" if said else None
            out.append((call["line"], what or "`requireScreen` needs the screen's id written out as text", FIX))
        if call["method"] in METHODS and call["args"]:
            address, operation = _route(call, facts)
            if address in public or (operation and operation in opened):
                allowed.append(range(call["line"], call["end"] + 1))
    bare, code, lines = _without(text, texts=False), _without(text, texts=True), text.split("\n")
    for n in sorted({text.count("\n", 0, each.start(1)) + 1 for each in OPEN.finditer(bare)}):
        if any(n in those for those in allowed) or any(said in lines[n - 1] for said in given_out):
            continue
        route = next((c for c in facts["calls"] if c["method"] in METHODS and c["line"] <= n <= c["end"]), None)
        named, operation = _route(route, facts) if route else (None, None)
        out.append((
            n,
            f"{f'the route `{named}`' if named else '`open: true`'} lets in anyone, signed in or not",
            f"{FIX}. If it has to be open (an outside service calls it), the owner decides: give the route an "
            "`operationId` in its schema, then `make decision`, with their words and a `- What changed:` that starts with "  # noqa: E501
            f"open to anyone: `{operation or '<operation id>'}`, and add it to OPEN in backend/tests/access.test.ts",
        ))  # fmt: skip
    for n in sorted({text.count("\n", 0, each.start(1)) + 1 for each in ACROSS.finditer(code)}):
        route = next((c for c in facts["calls"] if c["method"] in METHODS and c["line"] <= n <= c["end"]), None)
        named, operation = _route(route, facts) if route else (None, None)
        if operation and operation in across:
            continue
        out.append((
            n,
            f"{f'the route `{named}`' if named else '`across`'} reads every organisation's rows for who is signed in",
            "leave `across` off and use `inMyOrganisation(request, ...)`. Is it meant to, like a head office's totals? "
            "The owner decides: write `across: true` in the route's own `config`, give it an `operationId` in its "
            "schema, then `make decision`, with their words and a `- What changed:` that starts with "
            f"reads across organisations: `{operation or '<operation id>'}`",
        ))  # fmt: skip
    return out


def _without(text: str, *, texts: bool) -> str:
    """The code with its comments blanked, and with `texts` its strings too (a key such as "across" stays)."""

    def blank(m: re.Match[str]) -> str:
        comment = m[0].startswith(("//", "/*"))
        keep = not comment and (not texts or m[0][1:-1] == "across")
        return m[0] if keep else re.sub(r"[^\n]", " ", m[0])

    return COMMENT.sub(blank, text)


def _route(call: dict[str, Any], facts: tsfacts.Facts) -> tuple[str | None, str | None]:
    """(the route's address, its operation id), as far as they are written out."""
    options = [a["object"] for a in call["args"] if "object" in a]
    given = options[0] if options else {}
    address = given.get("url") if call["method"] == "route" else call["args"][0]
    schema = given.get("schema", {}).get("object", {})
    return tsfacts.text_of(address, facts), tsfacts.text_of(schema.get("operationId"), facts)


HEAD = 'import type { Routes } from "#modules/core/api.ts";\n'
ROUTE = '\nexport const routes: Routes = async (app) => {{\n  app.get("/planted", {{ config: {0} }}, async () => ({{}}));\n}};\n'  # noqa: E501


def planted(tag: str) -> dict[str, str]:
    """Routes that anyone, or a screen that doesn't exist, lets in, and a server of its own."""
    at = f"backend/modules/core/_{tag}"
    return {
        f"{at}_open.ts": HEAD + ROUTE.format("{ open: true }"),
        f"{at}_screen.ts": 'import { requireScreen } from "#modules/accounts/api.ts";\n'
        + HEAD + ROUTE.format('requireScreen("no-such-screen")'),
        f"{at}_across.ts": HEAD + ROUTE.format("{ across: true }"),
        f"{at}_other.ts": 'import Fastify from "fastify";\n\nexport const planted = Fastify();\n',
    }  # fmt: skip
