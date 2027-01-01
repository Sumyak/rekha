"""Has the code outgrown what the answers say is at stake? (docs/facts.md, "At stake"; the owner's answer B2.)

Protection grows with what is at stake, and nobody has to remember to say so: when the code starts to hold people's
data, health data or payments that no answer mentions, this proposes it. It is a proposal, never part of a level: names
in code can mislead, and only the owner knows. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re

from health.model import Finding
from health.registry import check
from health.repo import PROFILE, Repo
from health.rulelist import CHECKLIB

ID = "rules.stakes"
OWN_MODULES = ("accounts", "core", "ai")  # Rekha's: every app has people who sign in
PEOPLE = re.compile(
    r"(first|last|full|family|customer|contact)_name|(e_?mail|phone|mobile|postal)(_\w+)?|(\w+_)?address(_\w+)?|"
    r"dob|(date_of_birth|birth_?da(te|y))|(national|tax)_id|passport(_\w+)?|ssn"
)
HEALTH = re.compile(
    r"patient(_\w+)?|diagnos[ei]s|prescriptions?|medications?|allerg(y|ies)|symptoms?|blood_(group|type|pressure)|"
    r"medical_\w+|guardian(_\w+)?|child_name|\w*parental_consent"
)
PAYMENTS = re.compile(r"(stripe|razorpay|braintree|adyen|paypal\w*|squareup|mollie\S*|checkout-sdk|cashfree\S*)", re.I)
COLUMN = re.compile(r"^\s+(\w+): (?:\w+\.)?\w+\(", re.M)  # of a table written in TypeScript
PINS = re.compile(r'"(?:@([a-z0-9-]+)/)?([A-Za-z0-9._-]+)(?:\[[^]]*\])?(?:==[^"]*"|":)')


@check(ID, "rules", None)
def outgrown(repo: Repo) -> list[Finding]:
    held = (repo.profile.get("answers") or {}).get("B2") or []
    fields = _fields(repo)
    out = []
    for value, wanted, said in (
        ("health-children", HEALTH, "health or children's data"),
        ("personal", PEOPLE, "real people's data"),
    ):
        found = [(name, where) for name, where in fields if wanted.fullmatch(name)]
        if found and value not in held and (value != "personal" or not held):
            out.append(_proposal(value, said, f"`{found[0][0]}`", found[0][1]))
    if "payments" not in held:
        for rel in ("pyproject.toml", *(f"{folder}/package.json" for folder in repo.node_folders())):
            path = repo.root / rel
            text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
            names = [m.group(1) or m.group(2) for m in PINS.finditer(text)]
            if name := next((n for n in names if PAYMENTS.fullmatch(n)), None):
                out.append(_proposal("payments", "money", f"the package `{name}`", rel))
                break
    return out


def _proposal(value: str, said: str, seen: str, where: str) -> Finding:
    what = f"{said} may be at stake here now ({seen}), and the answers don't say so, so what that adds isn't on"
    fix = (
        f"if it is so, have the agent add `{value}` to B2 in {PROFILE} and run `rekha render --profile {PROFILE}`; "
        "if it isn't, there is nothing to do"
    )
    return Finding(ID, "rules", None, "info", what, where, fix)


def _fields(repo: Repo) -> list[tuple[str, str]]:
    """The name of every field on the app's own models, and where it is."""
    out = []
    lib, stack = repo.tool(CHECKLIB), repo.stack
    for rel in lib.all_files(repo.root):
        if not lib.matches(rel, stack.STACK["tables"]) or rel.startswith(
            tuple(f"{stack.MODULES}/{m}/" for m in OWN_MODULES)
        ):
            continue
        if not rel.endswith(".py"):
            text = (repo.root / rel).read_text(encoding="utf-8", errors="replace")
            for m in COLUMN.finditer(text):
                name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", m.group(1)).lower()
                out.append((name, f"{rel}:{text.count(chr(10), 0, m.start(1)) + 1}"))
            continue
        try:
            tree = ast.parse((repo.root / rel).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue  # the checks say so
        for model in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            for node in model.body:
                if not isinstance(node, ast.Assign | ast.AnnAssign):
                    continue
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Call):
                    out.append((target.id, f"{rel}:{node.lineno}"))
    return out
