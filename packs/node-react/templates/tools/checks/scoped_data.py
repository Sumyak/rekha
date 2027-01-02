"""The scoped-data check: every query is scoped to one organisation (section 05: R-TENANT and the owner's "never show
one organisation's data to another" rules).

The guard is the database's: inside `scoped(organisation)` row level security holds every query to that organisation's
rows (modules/core/db.ts), and backend/tests/database.test.ts checks every table. This says so earlier:
- every table of a module (accounts and core aside) has `organisationId: organisationId()` and `...inOrganisation(t)`,
  or is in the instance's `exempt` (module.Model, by decision);
- a link from one to another table is `sameOrganisation(t, t.orderId, orders)`, not a plain `.references(...)` or
  `foreignKey(...)`, which would accept another organisation's row (a link to an exempt table or to `organisations` may
  be plain);
- only core, config and the tests reach the database themselves (`pg` and the like), or say who the app is there
  (`set role`, `set_config`, `app.organisation`);
- nothing outside tasks.ts opens `unscoped(...)`: what answers a person sees one organisation. Work that is meant to
  cross them is in the instance's `across` (orders/totals/service.ts:thisMonth, by decision);
- no table has a second policy (Postgres shows a row that any one of them lets through);
- no migration takes the guard off: a policy dropped, row level security disabled, a view without `security_invoker`, or
  a `security definer` function, which both run as the tables' owner, whom no policy holds.
An owner's rule names its `models` instead: each must be there and scoped.

The [[instance]] in tools/checks/scoped_data.toml: `exempt` and `across` (R-TENANT) or `models` (an owner's rule),
`message`, `fix`.
Written by Rekha; standard library only, plus the repo's own TypeScript."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import checklib
import tsfacts
from report import Violation

sys.path.append(str(Path(__file__).resolve().parents[1]))
import context_stack  # noqa: E402 (tools/context_stack.py)

CAPABILITY = "scoped-data"
BACKEND, MODULES, MIGRATIONS = tsfacts.BACKEND, tsfacts.MODULES, f"{tsfacts.BACKEND}/migrations"
LABEL = re.compile(r"([a-z][a-z0-9_]*)\.([A-Z][A-Za-z0-9]*)")
PLACE = re.compile(r"[a-z][\w/]*\.ts:\w+")
CROSSES = "`{name}` reads every organisation's rows (`unscoped`)"
ASK = (
    "use `inMyOrganisation(request, ...)`, or scoped(...) with the signed-in user's organisation. Is it meant to cross "
    "organisations, like a head office's totals? Ask the owner; on a yes add `{}` to `across` in "
    "tools/checks/scoped_data.toml, with a decision that quotes them, and test that only those people get it"
)
SHARED = ("accounts", "core")  # their tables are checked by backend/tests/database.test.ts
ITS_OWN = (f"{MODULES}/core/", f"{BACKEND}/config/", f"{BACKEND}/tests/")
DRIVERS = re.compile(
    r"pg|pg-.+|postgres|drizzle-orm/(?:node-postgres|postgres-js|pg-proxy|neon.*)|@neondatabase/.+|knex|@prisma/client"
)
WHO = re.compile(
    r"(?i)\bset_config\s*\(|\b(?:re)?set\s+(?:local\s+|session\s+)?(?:role|session\s+authorization)\b|\bapp\.organisation\b"
)
OFF = re.compile(
    r"(?i)\bdrop\s+policy\b|\balter\s+policy\b|\bdisable\s+row\s+level\s+security\b|\bbypassrls\b|\bsecurity\s+definer\b"
    r"|\bcreate\s+policy\b(?!\s+\"?in_organisation\b)"
    r"|\bcreate\s+(?:or\s+replace\s+)?(?:materialized\s+)?view\b(?![^;]*\bsecurity_invoker\b)"
)
HOW = (
    "give the table `organisationId: organisationId()` and `...inOrganisation(t)`, and read and write it inside "
    "scoped(organisation) (all from #modules/core/api.ts)"
)


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    for key in ("exempt", "models"):
        for label in checklib.strings(instance.get(key), f"{where}: {key}"):
            if not LABEL.fullmatch(label):
                raise checklib.DataError(
                    f"{where}: `{label}` in {key} isn't module.Model. Fix: write it like orders.Receipt."
                )
    for place in checklib.strings(instance.get("across"), f"{where}: across"):
        if not PLACE.fullmatch(place):
            raise checklib.DataError(
                f"{where}: `{place}` in across isn't a file and its function. Fix: write it like orders/totals/service.ts:thisMonth."
            )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    models = checklib.strings(instance.get("models"), "models")
    return sorted({f"{MODULES}/{m.split('.')[0]}/**" for m in models}) or [f"{MODULES}/**"]


def missing(rel: str, facts: tsfacts.Facts, value: dict[str, Any], text: str) -> str | None:
    """What the table lacks to be scoped, or None."""
    columns = value["args"][1] if len(value["args"]) > 1 else {}
    own = columns.get("object", {}).get("organisationId", {}).get("call", "")
    if tsfacts.origin(rel, facts, own)[1] != "organisationId":
        return "its `organisationId: organisationId()`"
    if not re.search(r"\.\.\.\s*inOrganisation\(", text):
        return "`...inOrganisation(t)`"
    return None


def linked(call: dict[str, Any]) -> str | None:
    """What a link that doesn't look at the organisation points at: `.references(() => orders.id)`, or a
    `foreignKey({ foreignColumns: [orders.id] })`."""
    first = call["args"][0] if call["args"] else {}
    if call["method"] == "references":
        return (first.get("gives") or {}).get("path", "")
    if call["callee"] != "foreignKey":
        return None
    there = [each.get("path", "") for each in first.get("object", {}).get("foreignColumns", {}).get("list", [])]
    return None if any(each.endswith(".organisationId") for each in there) else next(iter(there), "")


def crossings(rel: str, facts: tsfacts.Facts) -> list[tuple[int, str]]:
    """(line, the function or constant at the top of the file) for each use of `unscoped`, under any name."""
    lines = {c["line"] for c in facts["calls"] if tsfacts.origin(rel, facts, c["callee"])[1] == "unscoped"}
    lines |= {
        b["line"] for b in facts["binds"] if tsfacts.origin(rel, facts, b["value"].get("name", ""))[1] == "unscoped"
    }
    found = []
    for line in sorted(lines):
        around = [(d["line"], name) for name, d in facts["defines"].items() if d["line"] <= line]
        found.append((line, max(around)[1] if around else "module"))
    return found


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """An owner's rule reads its tables on every run; R-TENANT reads `files` (all, by default)."""
    found: list[Violation] = []
    every = checklib.all_files(root)
    given = {f for f in (every if files is None else files) if (root / f).is_file()}
    code = tsfacts.read(root, [f for f in tsfacts.code(root) if f in given and not f.startswith(ITS_OWN)])
    tables = context_stack.tables(root)
    places = {(rel, name.partition(".")[2]): name for name, (rel, _, _) in tables.items()}
    for instance in instances:
        validate(instance)
        fix = instance["fix"]

        def broken(path: str, line: int | None, what: str, how: str, at: dict = instance) -> None:
            found.append(Violation(at["rule"], path, line, f"{at['message']}: {what}", how))

        def lacks(name: str) -> str | None:
            rel, _, value = tables[name]
            facts = tsfacts.read(root, [rel])[rel]
            return missing(rel, facts, value, facts["defines"][name.partition(".")[2]]["text"])

        models = checklib.strings(instance.get("models"), "models")
        for label in models:
            where = context_stack.model_at(label, root)
            name = next((n for n, (rel, line, _) in tables.items() if (rel, line) == where), None)
            if name is None:
                broken(
                    checklib.data_path(CAPABILITY),
                    None,
                    f"{label} isn't a table in {MODULES}/{label.split('.')[0]}",
                    "name the table as it is now (it may have been renamed), or take the rule out with a decision",
                )
            elif lack := lacks(name):
                broken(tables[name][0], tables[name][1], f"the table `{name}` lacks {lack}", fix)
        if models:
            continue
        exempt = {context_stack.model_at(label, root) for label in checklib.strings(instance.get("exempt"), "exempt")}
        for name, (rel, line, _) in tables.items():
            if rel not in code or name.split(".")[0] in SHARED or (rel, line) in exempt:
                continue
            if lack := lacks(name):
                broken(rel, line, f"the table `{name}` lacks {lack}", fix)
            last = line + code[rel]["defines"][name.partition(".")[2]]["text"].count("\n")
            for call in code[rel]["calls"]:
                to = linked(call) if line <= call["line"] <= last else None
                if to is None:
                    continue
                target = tsfacts.table_of(root, rel, code[rel], to.partition(".")[0])
                known = places.get(target)
                if target[1] == "organisations" or (known and tables[known][:2] in exempt):
                    continue
                what = f"`{name}` links to `{to or 'another table'}` and would accept another organisation's row"
                how = "take it out and add `sameOrganisation(t, t.<column>, <table>)` beside `...inOrganisation(t)`"
                broken(rel, call["line"], what, how)
        across = set(checklib.strings(instance.get("across"), "across"))
        for rel, facts in code.items():
            if rel.startswith(tuple(f"{MODULES}/{each}/" for each in SHARED)) or rel.endswith("/tasks.ts"):
                continue
            for line, name in crossings(rel, facts):
                place = f"{rel.removeprefix(MODULES + '/')}:{name}"
                if rel.startswith(f"{MODULES}/") and place not in across:
                    broken(rel, line, CROSSES.format(name=name), ASK.format(place))
        free = [
            (rel, range(line, line + code[rel]["defines"][name.partition(".")[2]]["text"].count("\n") + 1))
            for name, (rel, line, _) in tables.items() if rel in code and (rel, line) in exempt
        ]  # fmt: skip
        for rel, facts in code.items():
            shared = rel.startswith(tuple(f"{MODULES}/{each}/" for each in SHARED))
            for call in facts["calls"]:
                own = not shared and tsfacts.origin(rel, facts, call["callee"])[1] == "pgPolicy"
                if own and not any(rel == at and call["line"] in lines for at, lines in free):
                    what = "a policy of its own: Postgres shows a row that any one policy lets through"
                    broken(rel, call["line"], what, "leave only `...inOrganisation(t)`")
            for each in facts["imports"]:
                if DRIVERS.fullmatch(each["from"]) and not each["type"]:
                    broken(
                        rel,
                        each["line"],
                        f"`{each['from']}` reaches the database outside scoped(...)",
                        "use the `db` that scoped(...) gives",
                    )
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            for m in WHO.finditer(text):
                broken(
                    rel,
                    text.count("\n", 0, m.start()) + 1,
                    f"`{m[0].strip()}` says who the app is to the database",
                    "leave that to scoped(...) and unscoped(...)",
                )
        for rel in sorted(f for f in given if f.startswith(f"{MIGRATIONS}/") and f.endswith(".sql")):
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            bare = re.sub(r"--[^\n]*", lambda m: " " * len(m[0]), text)
            for m in OFF.finditer(bare):
                broken(
                    rel,
                    text.count("\n", 0, m.start()) + 1,
                    f"`{' '.join(m[0].split())}` lets rows past row level security",
                    "keep every table's policy; make a view `with (security_invoker = true)`, and a function without `security definer`",  # noqa: E501
                )
    return found


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    """Why `make rule-activate` can't switch `rule_id` on for `target` yet: the table isn't written."""
    if checklib.model_at(target, root) is None:
        return f"{target} isn't a table in {MODULES}/{target.split('.')[0]} yet"
    return None


TABLE = (
    'import {{ bigint, pgTable }} from "drizzle-orm/pg-core";\n\nimport {{ {names} }} from "#modules/core/api.ts";\n\n'
    'export const {name} = pgTable("{sql}", {{ {columns} }}{rest});\n'
)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """R-TENANT: a table with no organisation, one without its policy, one with a plain link, the driver used in a
    module, and a migration that makes a view. An owner's rule: each of its tables, written again without its
    organisation."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    if models := checklib.strings(instance.get("models"), "models"):
        out = {}
        for at, label in enumerate(models):
            if (where := context_stack.model_at(label, root)) is None:
                raise checklib.DataError(f"{instance['rule']}: {label} isn't a table yet. Fix: write it first.")
            out[where[0]] = root / where[0] if at == 0 or where[0] not in out else None
        return {
            rel: re.sub(r"organisationId:\s*organisationId\(\),?", "", path.read_text(encoding="utf-8"))
            for rel, path in out.items() if path
        }  # fmt: skip
    module = next((m.name for m in sorted((root / MODULES).iterdir()) if m.is_dir() and m.name not in SHARED), None)
    if module is None:
        raise checklib.DataError(
            f"{instance['rule']}: there's no module outside accounts and core to plant in. Fix: add one with `make new-module`."  # noqa: E501
        )
    at, row = f"{MODULES}/{module}/{tag}", "id: id()"
    own = f"{row}, organisationId: organisationId()"
    link = f'{own}, userId: bigint({{ mode: "number" }}).references(() => storedFiles.id)'
    return {
        f"{at}_open.ts": TABLE.format(names="id", name="plantedOpen", sql="planted_open", columns=row, rest=""),
        f"{at}_bare.ts": TABLE.format(names="id, organisationId", name="plantedBare", sql="planted_bare", columns=own, rest=""),  # noqa: E501
        f"{at}_link.ts": TABLE.format(
            names="id, inOrganisation, organisationId, storedFiles", name="plantedLink", sql="planted_link", columns=link,  # noqa: E501
            rest=", (t) => [...inOrganisation(t)]",
        ),
        f"{at}_across.ts": 'import { unscoped } from "#modules/core/api.ts";\n\nexport const planted = () => unscoped("a list", async () => []);\n',  # noqa: E501
        f"{at}_driver.ts": 'import pg from "pg";\n\nexport const planted = new pg.Client();\n',
        f"{MIGRATIONS}/9999{tag}.sql": "CREATE VIEW planted AS SELECT 1;\n",
    }  # fmt: skip
