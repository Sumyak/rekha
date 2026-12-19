"""The rules area (level 2): is every rule in force proven by a run, and what has no check?

A proof is asked for by rule, capability and type, and looked up the same way, so two proofs of one rule never
cover another that has none. `required` says what is needed, `found` what a run showed:

    planted         its planted test in backend/tests/rules/planted/ ran and caught the example
    guard-planted   the guard's hook stopped its planted tool calls (tools/guard/planted.py)
    table           the behaviour rule's table test ran and passed
    wiring          (High) each way in the rule applies to has its `blocked`, `allowed` and `boundary` test, and
                    each of them ran and passed

An `immutable-path` rule asks for `planted` only: that test merges an example in a scratch repo and sends the edit
through the hook, which holds before this repo has any file the rule protects. A guard case that was missed is a
failure whatever it is asked for. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any, NoReturn

from health import gitread, proof
from health.model import Finding, Status
from health.proof import Proof, Triple
from health.registry import check
from health.repo import CantCheck, Repo, RepoFileError

AREA = "rules"
RULES_MD, RULES_JSON = "docs/rules.md", "tools/checks/rules.json"
CHECKLIB, RULE_TEST = "tools/checks/checklib.py", "tools/checks/rule_test.py"
BEHAVIOUR = "rule-test"
TOOL_S = 300
CASES = ("blocked", "allowed", "boundary")
UNKNOWN_KIND = "a kind of check this repo doesn't run"


@dataclass(frozen=True)
class Kinds:
    """Which capabilities this repo's checks run, and which the guard's hook holds (tools/checks/checklib.py)."""

    checked: frozenset[str]
    by_hook: frozenset[str]
    elsewhere: frozenset[str]


@dataclass(frozen=True)
class Behaviour:
    """A behaviour rule in force: the module its entry names, its tests, and the cases its ways in need."""

    rule: str
    module: str
    table: tuple[str, int, str] | None  # (path, line, test id)
    table_problem: str
    cases: list[tuple[str, str, str | None, str]]  # way in, case, the test's id, or why there is none
    line: int


# --- reading the repo's own lists ------------------------------------------------------------------------------------


def finding(id_: str, status: Status, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 2, status, what, where, fix)


def _unreadable(exc: Exception, rel: str) -> NoReturn:
    """A checker's own complaint about its data (its message ends with `Fix: …`), as a finding."""
    what, _, fix = str(exc).partition(" Fix: ")
    raise RepoFileError(rel, what.rstrip("."), fix.rstrip(".") or f"put {rel} back from git") from None


def _data(exc: Exception) -> bool:
    return type(exc).__name__ in ("DataError", "GuardMissing", "RulesError", "RegistryError", "ConfigError")


def kinds(repo: Repo) -> Kinds:
    lib = repo.tool(CHECKLIB)
    return Kinds(frozenset(lib.CHECKED), frozenset(lib.GUARDED_BY_HOOK), frozenset(lib.ELSEWHERE))


def rows(repo: Repo) -> list[dict[str, Any]]:
    """tools/checks/rules.json, read by the checks' own reader."""

    def work() -> list[dict[str, Any]]:
        lib = repo.tool(CHECKLIB)
        try:
            return lib.load_rules(repo.root)
        except Exception as exc:
            if not _data(exc) and not isinstance(exc, OSError | ValueError):
                raise
            return _unreadable(exc, RULES_JSON)

    return repo.once("rules.json", work)


def strictness(repo: Repo) -> str:
    return str(repo.profile.get("strictness", "high"))  # unsaid: ask for the most, never the least


def active(repo: Repo) -> list[dict[str, Any]]:
    return [r for r in rows(repo) if r["state"] == "active"]


# --- what is needed --------------------------------------------------------------------------------------------------


def is_behaviour(row: dict[str, Any], capability: str) -> bool:
    """The owner's own behaviour rule; R-RULES, with the same capability, checks the others and has no table."""
    return capability == BEHAVIOUR and row.get("source") == "never"


def required(rules: Iterable[dict[str, Any]], level: str, kinds: Kinds) -> set[Triple]:
    """Every proof the rules in force need: (rule id, capability, proof type). A capability in neither of the
    checks' lists still needs its planted test, which nothing runs, so the rule is reported, never left out."""
    need: set[Triple] = set()
    for row in rules:
        if row["state"] != "active":
            continue
        for capability in row["capabilities"]:
            if capability in kinds.checked or capability not in kinds.elsewhere:
                need.add((row["id"], capability, "planted"))
            hooked = capability in kinds.by_hook and capability != "immutable-path"
            if hooked or capability in kinds.elsewhere or capability == "guard-owners":
                need.add((row["id"], capability, "guard-planted"))
            if is_behaviour(row, capability):
                need.add((row["id"], capability, "table"))
                if level == "high":
                    need.add((row["id"], capability, "wiring"))
    return need


# --- behaviour rules, as they are written ----------------------------------------------------------------------------


def _test_id(repo: Repo, rel: str, line: int) -> str | None:
    """pytest's id for the test function on `line` of a file (inside a Test class, with the class)."""
    tree = ast.parse((repo.root / rel).read_text(encoding="utf-8", errors="replace"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.lineno == line:
                    return f"{rel}::{node.name}::{item.name}"
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.lineno == line:
            return f"{rel}::{node.name}"
    return None


def behaviours(repo: Repo) -> dict[str, Behaviour]:
    """Each behaviour rule in force, with its table test and the case each of its ways in needs. The ways in are
    the entry's own and any the module has that the entry doesn't speak of."""

    def work() -> dict[str, Behaviour]:
        mine = [r["id"] for r in active(repo) if any(is_behaviour(r, c) for c in r["capabilities"])]
        if not mine:
            return {}
        lib, tool = repo.tool(CHECKLIB), repo.tool(RULE_TEST)
        files = lib.checked(lib.all_files(repo.root))
        tables, wired = tool.table_tests(repo.root, files), tool.wiring_tests(repo.root, files)
        entries = {e.id: e for e in repo.rules}
        found: dict[str, Behaviour] = {}
        for rule in mine:
            entry = entries.get(rule)
            params = next((p for c, p in entry.checks if c == BEHAVIOUR and "module" in p), None) if entry else None
            if entry is None or params is None:
                found[rule] = Behaviour(rule, "", None, "docs/rules.md has no entry that names its module", [], 0)
                continue
            module = params["module"] if isinstance(params["module"], str) else params["module"][0]
            table, why = None, f"there is no test_{tool.slug(rule)}_table"
            for path, line, problems in tables.get(tool.slug(rule), []):
                test = _test_id(repo, path, line)
                if problems or test is None:
                    why = "; ".join(problems) or "pytest never collects it"
                else:
                    table = (path, line, test)
            excused = {*entry.not_applicable, *(entry.checked or [])}
            named = list(entry.entry_points or [])
            ways = named + [w for w in tool.ways_in(repo.root, module) if w not in named and w not in excused]
            cases = []
            for way in ways:
                for case in CASES[:2] if entry.no_boundary else CASES:
                    test, why_not = None, "there is no test for it"
                    for t in (t for t in wired if (t.rule, t.entry, t.case) == (rule, way, case)):
                        if t.problems:
                            why_not = "; ".join(t.problems)
                        elif (test := _test_id(repo, t.path, t.line)) is None:
                            why_not = "pytest never collects it"
                        else:
                            break
                    cases.append((way, case, test, why_not))
            found[rule] = Behaviour(rule, module, table, why, cases, entry.line)
        return found

    return repo.once("behaviours", work)


def shown(way: str) -> str:
    kind, _, name = way.partition(":")
    return f"{kind} `{name}`"


# --- what a run showed -----------------------------------------------------------------------------------------------


def proofs(repo: Repo) -> tuple[dict[Triple, Proof], CantCheck | None]:
    """The proof of every required triple a run showed, from the runs themselves; and why the tests that need the
    database couldn't run, when they couldn't: their triples are left out, and the others still count."""
    need = required(active(repo), strictness(repo), kinds(repo))
    out: dict[Triple, Proof] = {}
    planted = proof.planted_tests(repo)
    guard = proof.guard_planted(repo)
    mine = behaviours(repo) if any(kind in ("table", "wiring") for _, _, kind in need) else {}
    wiring = any(kind == "wiring" for _, _, kind in need)
    ids = [b.table[2] for b in mine.values() if b.table]
    ids += [test for b in mine.values() if wiring for _, _, test, _ in b.cases if test]
    off: CantCheck | None = None
    ran: dict[str, str] = {}
    try:
        ran = proof.evidence(repo, sorted(set(ids)))
    except CantCheck as exc:
        off = exc
    for rule, capability, kind in need:
        got: Proof | None = None
        if off is not None and kind in ("table", "wiring"):
            continue
        if kind == "planted":
            got = planted.get((rule, capability))
        elif kind == "guard-planted":
            got = guard.rules.get(rule)
        elif rule in mine and kind == "table":
            table = mine[rule].table
            got = Proof(ran[table[2]]) if table else Proof("skipped", mine[rule].table_problem)
        elif rule in mine:
            got = _wiring(mine[rule], ran)
        if got is not None:
            out[rule, capability, kind] = got
    return out, off


def _wiring(b: Behaviour, ran: dict[str, str]) -> Proof:
    missing = []
    for way, case, test, why in b.cases:
        outcome = ran.get(test, "skipped") if test else None
        if outcome != "passed":
            reason = why if outcome is None else outcome if outcome == "failed" else "its test didn't run"
            missing.append(f"no passed `{case}` case for {shown(way)} ({reason})")
    return Proof("failed", "; ".join(missing)) if missing else Proof("passed")


def found(repo: Repo) -> dict[Triple, str]:
    """(rule id, capability, proof type) -> "passed", "failed" or "skipped"; a triple no run showed isn't there."""
    return {triple: p.outcome for triple, p in proofs(repo)[0].items()}


# --- the checks ------------------------------------------------------------------------------------------------------


@check("rules.registry-readable", AREA, 2)
def registry_readable(repo: Repo) -> list[Finding]:
    """docs/rules.md reads as the rule list; a line that doesn't is named by the reader (RepoFileError)."""
    if not repo.rules:
        return [
            finding(
                "rules.registry-readable",
                "fail",
                "the rule list has no rule in it, so nothing says what this repo holds to",
                RULES_MD,
                _back(repo, RULES_MD),
            )
        ]
    return []


def _back(repo: Repo, rel: str) -> str:
    command = gitread.restore(repo, rel)
    return f"put it back: `{command}`" if command else "re-render the repo (`rekha render`), which writes it again"


@check("rules.every-rule-has-a-check", AREA, 2)
def every_rule_has_a_check(repo: Repo) -> list[Finding]:
    lib, known = repo.tool(CHECKLIB), kinds(repo)
    id_ = "rules.every-rule-has-a-check"
    out: list[Finding] = []

    def bad(rule: str, capability: str, what: str, where: str, fix: str) -> None:
        out.append(finding(id_, "fail", f"{rule} ({capability}): {what}", where, fix))

    planted = _planted_files(repo)
    in_guard = set(repo.guard_config.get("rules") or [])
    for row in active(repo):
        rule = row["id"]
        for capability in row["capabilities"]:
            if capability in known.elsewhere:
                if rule not in in_guard:
                    where = "tools/guard/config.toml"
                    bad(
                        rule,
                        capability,
                        "the guard's settings leave it out, so no hook enforces it",
                        where,
                        _back(repo, where),
                    )
                continue
            data = lib.data_path(capability)
            if capability not in known.checked or not lib.has_runner(capability, repo.root):
                where = f"tools/checks/{lib.module_name(capability)}.py"
                bad(rule, capability, f"it is {UNKNOWN_KIND}, so nothing enforces it", where, _add_check(repo, where))
                continue
            if not _instances(repo, capability, rule):
                where = "tools/guard/config.toml" if capability in known.by_hook else data
                bad(
                    rule,
                    capability,
                    f"{where} has nothing for this rule, so its check never looks for it",
                    where,
                    _add_check(repo, where),
                )
            if (rule, capability) not in planted:
                out.append(replace(_unproven(repo, (rule, capability, "planted"), None), id=id_))
            if is_behaviour(row, capability) and behaviours(repo)[rule].table is None:
                out.append(replace(_unproven(repo, (rule, capability, "table"), None), id=id_))
    return out


def _table_fix(repo: Repo, b: Behaviour) -> str:
    name = f"test_{repo.tool(RULE_TEST).slug(b.rule)}_table"
    return f"have the agent write `{name}` in the module's tests, one row for each case (the add-check skill says how)"


def _add_check(repo: Repo, rel: str) -> str:
    command = gitread.restore(repo, rel)
    return f"put it back: `{command}`" if command else "have the agent add the missing part with the add-check skill"


def _planted_files(repo: Repo) -> dict[tuple[str, str], str]:
    """(rule, capability) -> the planted file that tests it, for each file with the fixed three lines."""
    shapes = repo.tool("backend/tests/rules/test_registry.py")
    files: dict[tuple[str, str], str] = {}
    for path in sorted((repo.root / proof.PLANTED_DIR).glob("r_*.py")):
        rel = path.relative_to(repo.root).as_posix()
        try:
            capability, rule = shapes.three_lines(path, rel)
        except (AssertionError, SyntaxError):
            continue
        files[rule, capability] = rel
    return files


def planted_file(repo: Repo, rule: str, capability: str) -> str:
    """Where a rule's planted test is: r_clock.py, and r_secrets_scan.py for a capability with a file of its own."""
    name = _SPLIT.get((rule, capability)) or repo.tool(RULE_TEST).slug(rule)
    return f"{proof.PLANTED_DIR}/{name}.py"


_SPLIT = {("R-SECRETS", "secret-scan"): "r_secrets_scan", ("R-AI", "ai-gate"): "r_ai_gate"}


def _instances(repo: Repo, capability: str, rule: str) -> bool:
    """Whether the check has something to look for under this rule: its data file's instances, or the guard's."""
    lib = repo.tool(CHECKLIB)
    try:
        runner = repo.tool(f"tools/checks/{lib.module_name(capability)}.py")
        if hasattr(runner, "HOOK_ONLY"):
            return bool(runner.instances(rule, repo.root))
        return bool(lib.active_instances(capability, repo.root, rule))
    except Exception as exc:
        if not _data(exc):
            raise
        return _unreadable(exc, lib.data_path(capability))


@check("rules.planted-still-caught", AREA, 2)
def planted_still_caught(repo: Repo) -> list[Finding]:
    id_ = "rules.planted-still-caught"
    need = required(active(repo), strictness(repo), kinds(repo))
    guard = proof.guard_planted(repo)
    out: list[Finding] = []
    if guard.broken:
        out.append(
            finding(
                id_,
                "fail",
                f"the guard's planted cases couldn't be run to the end ({guard.broken}), so nothing shows its hooks "
                "work",
                proof.GUARD_PLANTED,
                f"run `uv run python {proof.GUARD_PLANTED} --via {proof.HOOKS}` to read why; if the guard was changed, "
                + _back(repo, proof.GUARD_PLANTED),
            )
        )
    asked = {rule for rule, _, kind in need if kind == "guard-planted"}
    for rule, got in sorted(guard.rules.items()):
        if got.outcome == "failed" and rule not in asked:
            out.append(_unproven(repo, (rule, "the guard", "guard-planted"), got))
    if not (repo.root / ".venv/bin/python").exists():  # the guard's half is known, the tests' isn't
        guard_only = {t: guard.rules.get(t[0]) for t in need if t[2] == "guard-planted"}
        out += [_unproven(repo, t, p) for t, p in sorted(guard_only.items()) if p is None or p.outcome != "passed"]
        try:
            proof.python_of(repo)
        except CantCheck as exc:
            return [*out, finding(id_, "unknown", exc.what, exc.where, exc.fix)]
    got_all, off = proofs(repo)
    if off is not None:
        out.append(finding(id_, "unknown", off.what, off.where, off.fix))
        need = {t for t in need if t[2] not in ("table", "wiring")}
    for triple in sorted(need):
        got = got_all.get(triple)
        if got is None or got.outcome != "passed":
            out.append(_unproven(repo, triple, got))
    return out


def _unproven(repo: Repo, triple: Triple, got: Proof | None) -> Finding:
    rule, capability, kind = triple
    name = (
        f"{rule} ({capability}, {kind})" if kind in ("planted", "guard-planted") else f"{rule} ({capability}, {kind})"
    )
    detail = f" ({got.detail})" if got and got.detail else ""
    if kind == "guard-planted":
        where = proof.GUARD_PLANTED
        what = {
            None: "the guard has no planted case for it, so nothing shows its hook works",
            "failed": f"the guard's hook let a planted case through{detail}",
            "skipped": f"the guard's planted case was skipped{detail}",
        }[got.outcome if got else None]
        fix = (
            f"run `uv run python {where} --via {proof.HOOKS} --rule {rule}` to see it; if the guard's files were "
            "changed, put them back as `make health ONLY=owned-unchanged` says"
        )
    elif kind == "planted":
        where = planted_file(repo, rule, capability)
        if got is None:
            what = "it has no planted test, so nothing shows its check works"
            fix = _add_check(repo, where)
        else:
            run = f"uv run python tools/verify.py --evidence {where}::test_{repo.tool(RULE_TEST).slug(rule)}_is_caught"
            what = (
                f"its planted test failed: the check no longer catches the example it must catch{detail}"
                if got.outcome == "failed"
                else f"its planted test was skipped{detail}, so nothing shows its check works"
                if "never run" not in got.detail
                else "its planted test was never run, so nothing shows its check works"
            )
            fix = f"run `{run}` to read why, then undo what changed the check or skips the test"
    elif kind == "table":
        b = behaviours(repo)[rule]
        where = (
            f"{b.table[0]}:{b.table[1]}"
            if b.table
            else (f"backend/modules/{b.module}/tests/" if b.module else RULES_MD)
        )
        what = "its table test failed" if got and got.outcome == "failed" else f"its table test didn't run{detail}"
        if b.table is None:
            what = f"it has no table test that runs ({b.table_problem})"
        fix = (
            f"run `uv run python tools/verify.py --evidence {b.table[2]}` and fix what it reports"
            if b.table
            else _table_fix(repo, b)
        )
    else:
        b = behaviours(repo)[rule]
        where = f"{RULES_MD}:{b.line}" if b.line else RULES_MD
        what = got.detail if got else "its tests through the module's ways in didn't run"
        fix = (
            "have the agent write or repair each test named: it goes through that way in, marked "
            f'`@harness.wired("{rule}", entry=…, case=…)` (the add-check skill says how)'
        )
    return finding("rules.planted-still-caught", "fail", f"{name}: {what}", where, fix)


_BROKEN = re.compile(r"^(R-[A-Z0-9-]+) broken in (.+?): (.*)$")


def tool_findings(repo: Repo, id_: str, *argv: str) -> list[Finding]:
    """One of the repo's checkers, run: each problem it prints (section 05's shape) as a finding with its own fix."""
    done, where = repo.script(*argv, timeout=TOOL_S), argv[0]
    if done.returncode == 0:
        return []
    out: list[Finding] = []
    for block in re.split(r"\n(?=R-[A-Z0-9-]+ broken in )", done.stdout.strip()):
        text = " ".join(block.split())
        head, _, fix = text.partition(" Fix: ")
        if m := _BROKEN.match(head):
            fix = fix.split(" Why: docs/rules.md")[0].rstrip(".")
            out.append(
                finding(id_, "fail", f"{m.group(1)}: {m.group(3).rstrip('.')}", m.group(2), fix or "undo the change")
            )
    if out:
        return out
    said = " ".join((done.stderr.strip() or done.stdout.strip()).split())
    what, _, fix = said.partition(" Fix: ")
    why = "it didn't finish in time" if done.timed_out else what[:300].rstrip(".") or f"exit code {done.returncode}"
    return [finding(id_, "fail", f"the check itself stopped: {why}", where, fix.rstrip(".") or _back(repo, where))]


@check("rules.in-step", AREA, 2)
def in_step(repo: Repo) -> list[Finding]:
    return tool_findings(repo, "rules.in-step", "tools/rules.py", "check")


@check("rules.none-empty", AREA, 2)
def none_empty(repo: Repo) -> list[Finding]:
    return tool_findings(repo, "rules.none-empty", "tools/checks/run.py", "empty")


@check("rules.lifecycle", AREA, 2)
def lifecycle(repo: Repo) -> list[Finding]:
    """A rule that waits for code fails from the day the code is there, by the checks' own tests of "there"."""
    lib, tool = repo.tool(CHECKLIB), repo.tool(RULE_TEST)
    id_, out = "rules.lifecycle", []
    waiting = [r for r in rows(repo) if r["waiting"] and r["state"] != "prose-only"]

    def late(rule: str, target: str, what: str, where: str) -> None:
        command = f"make rule-activate RULE={rule} TARGET={target}"
        said = f"have the agent run `{command}` ({lib.ACTIVATE_YES})"
        out.append(
            finding(id_, "fail", f"{rule} still waits for {target}, {what}, so nothing checks it there", where, said)
        )

    for row in waiting:
        for rule, model, path, line in lib.waiting_models(row["capabilities"], repo.root, row["id"]):
            late(rule, model, "which is written now", f"{path}:{line}")
        if BEHAVIOUR in row["capabilities"]:
            for target in row["waiting"]:
                if tool.unwritten(row["id"], target, repo.root) is None:
                    late(row["id"], target, "whose table test is written now", f"backend/modules/{target}/")
    pending = {r["id"] for r in waiting if BEHAVIOUR in r["capabilities"]}
    if pending:
        try:
            broken = tool.check(lib.active_instances(BEHAVIOUR, repo.root), None, repo.root)
        except Exception as exc:
            if not _data(exc):
                raise
            _unreadable(exc, lib.data_path(BEHAVIOUR))
        for v in broken:
            if v.rule in pending and not any(v.rule in f.what for f in out):
                where = v.path if v.line is None else f"{v.path}:{v.line}"
                out.append(finding(id_, "fail", v.what if v.rule in v.what else f"{v.rule}: {v.what}", where, v.fix))
    return out


# --- what has no check, said every time ------------------------------------------------------------------------------


def _entries(repo: Repo) -> dict[str, Any]:
    """docs/rules.md's entries by id; none when it can't be read, which `rules.registry-readable` says."""
    try:
        return {e.id: e for e in repo.rules}
    except RepoFileError:
        return {}


@check("rules.prose-only", AREA, 2)
def prose_only(repo: Repo) -> list[Finding]:
    entries = _entries(repo)
    out = []
    for row in rows(repo):
        if row["state"] == "prose-only":
            entry = entries.get(row["id"])
            reason = (entry.reason if entry else None) or f"{RULES_MD} gives no reason that can be read"
            out.append(
                finding(
                    "rules.prose-only",
                    "info",
                    f"{row['id']} has no check, only words: \u201c{row['text']}\u201d ({reason})",
                    f"{RULES_MD}:{entry.line}" if entry else RULES_MD,
                    "nothing to run: the reviewers read it on every change. If a check becomes possible, the "
                    "add-check skill adds it",
                )
            )
    return out


@check("rules.pending", AREA, 2)
def pending(repo: Repo) -> list[Finding]:
    entries = _entries(repo)
    out = []
    for row in rows(repo):
        if not row["waiting"] or row["state"] == "prose-only":
            continue
        entry = entries.get(row["id"])
        target = ", ".join(row["waiting"])
        waits = f"the record {target}" if BEHAVIOUR not in row["capabilities"] else f"its feature in {target}"
        part = "is not checked yet" if row["state"] == "pending" else "is checked only in part"
        out.append(
            finding(
                "rules.pending",
                "pending",
                f"{row['id']} {part}: \u201c{row['text']}\u201d waits for {waits} to be built",
                f"{RULES_MD}:{entry.line}" if entry else RULES_MD,
                "nothing now. When that code is built, health and `make verify` fail until the agent switches the "
                f"rule on with `make rule-activate RULE={row['id']} TARGET={row['waiting'][0]}`",
            )
        )
    return out


@check("rules.wiring-gap", AREA, 2)
def wiring_gap(repo: Repo) -> list[Finding]:
    """Medium: a behaviour rule tested by its table alone is allowed, and said (R046). At High it is a failure."""
    if strictness(repo) != "medium":
        return []
    out = []
    for b in behaviours(repo).values():
        ways = list(dict.fromkeys(shown(way) for way, _, test, _ in b.cases if test is None))
        if ways:
            out.append(
                finding(
                    "rules.wiring-gap",
                    "info",
                    f"{b.rule} is tested on its own, not through every way in: {', '.join(ways)} could skip it unseen",
                    f"{RULES_MD}:{b.line}",
                    "nothing has to change at Medium risk. To close it, have the agent write the tests that go through "
                    "each way in (the add-check skill says how)",
                )
            )
    return out
