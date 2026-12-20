"""Every rule is recorded the same way everywhere, so a check added by hand (the add-check skill) is
what a later render would write (SQ11).

The rule list is tools/checks/rules.json: it holds every rule, Rekha's defaults too, while
.rekha/profile.json holds only the owner's "nevers", so the profile is checked against the list:
- every rule has its entry in docs/rules.md, and every entry is a rule;
- the profile's nevers are the list's R-NEVER rules, with the same capability;
- every capability of a rule is named in tools/checks/checklib.py's CHECKED (a runner here and a planted
  test for each rule) or ELSEWHERE (plan 04's hook rules and plan 05's roles); a CHECKED capability whose
  runner is gone fails here, it is never skipped;
- for each CHECKED capability, every active rule has an [[instance]] in that capability's data file (a
  hook capability reads its rules from tools/guard/ instead) and a planted test, and every instance and
  planted test belongs to an active rule of that capability;
- every planted test has the three-line shape (`expect_guarded` for the hook capabilities, `expect_broken`
  for the others);
- a pending or prose-only rule says why in docs/rules.md;
- each never's entry in docs/rules.md names the kind of check the profile gives it;
- the guard's hook and settings (tools/guard/), which every render writes, are there;
- the checks, their data files, the planted tests and the guards for organisation scoping and
  add-only records (R032) are as .rekha/manifest.json records them, so an instance taken out of a
  data file (or a check or guard made weaker) shows, unless a decision recorded it;
- each entry in docs/rules.md has its anchor line, so `docs/rules.md#<id>` reaches it, and shows the rule's text
  as rules.json has it; the `## Never` block of docs/facts.md is the top five of rules.json (plan 08 T3);
- every never's fingerprint is the same in the profile, in rules.json and on its instances, and the keys of its
  check data that follow from its parameters (the pattern, the paths, the module, …) are the profile's
  (tools/rules.py `instance_problems`, plan 08 T3).
Written by Rekha.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CHECKS = ROOT / "tools" / "checks"
PLANTED = Path(__file__).resolve().parent / "planted"
RULES_MD = ROOT / "docs" / "rules.md"
PROFILE = ROOT / ".rekha" / "profile.json"
MANIFEST = ROOT / ".rekha" / "manifest.json"
# Rekha's files that decide what is checked: the runners and their data, and the tests that prove them;
# the code that enforces organisation scoping and add-only records (R032); and the later-action record,
# which runs each later action once and recovers it after a killed worker (R044).
RECORDED = (
    "tools/checks/",
    "backend/tests/rules/",
    "backend/modules/core/scoping.py",
    "backend/modules/core/append_only.py",
    "backend/modules/core/apps.py",
    "backend/modules/core/later.py",
    "backend/modules/core/models.py",
    "backend/modules/core/tasks.py",
    "backend/modules/core/migrations/",
    "backend/modules/core/management/",
    "backend/modules/core/tests/test_later.py",
)
ENTRY = re.compile(r"^### (\S+): ", re.M)

if str(CHECKS) not in sys.path:
    sys.path.insert(0, str(CHECKS))
lib: Any = importlib.import_module("checklib")
FACTS = ROOT / "docs" / "facts.md"


def rules_tool() -> Any:
    """tools/rules.py: the fingerprint, the facts file's Never block and the compare of each never's check data."""
    spec = importlib.util.spec_from_file_location("repo_rules", ROOT / "tools" / "rules.py")
    assert spec is not None and spec.loader is not None, "tools/rules.py is missing. Fix: restore it from git."
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rules() -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in lib.load_rules(ROOT)}


def checked(rule: dict[str, Any]) -> list[str]:
    """The rule's capabilities that this repo checks with a runner and must plant: the explicit list in
    checklib (CHECKED), never "whatever has a runner", which let a missing runner go unchecked."""
    return [c for c in rule["capabilities"] if c in lib.CHECKED]


def planted_helper(capability: str) -> str:
    """The harness call a capability's planted test makes: files for a check, tool calls for a hook rule."""
    return "expect_guarded" if capability in lib.GUARDED_BY_HOOK else "expect_broken"


def entries() -> dict[str, list[str]]:
    """docs/rules.md: each rule id and the bullet lines of its entry."""
    lines = RULES_MD.read_text(encoding="utf-8").splitlines()
    found: dict[str, list[str]] = {}
    for i, line in enumerate(lines):
        m = ENTRY.match(line)
        if not m:
            continue
        assert m.group(1) not in found, f"docs/rules.md has two entries for {m.group(1)}. Fix: keep one."
        end = i + 1
        while end < len(lines) and lines[end].startswith("- "):
            end += 1
        found[m.group(1)] = lines[i + 1 : end]
    return found


def bullet(lines: list[str], name: str) -> str | None:
    for line in lines:
        if line.startswith(f"- {name}: "):
            return line.removeprefix(f"- {name}: ")
    return None


def planted_tests() -> dict[str, tuple[str, str]]:
    """Each planted test file and the (capability, rule) it proves, from its three lines."""
    found: dict[str, tuple[str, str]] = {}
    for path in sorted(PLANTED.iterdir()):
        if path.name == "__init__.py" or path.name == "__pycache__":
            continue
        rel = path.relative_to(ROOT).as_posix()
        assert path.name.startswith("r_") and path.suffix == ".py", (
            f"{rel} isn't a planted test, so pytest won't run it. Fix: planted tests are named r_<rule slug>.py."
        )
        found[rel] = three_lines(path, rel)
    return found


def three_lines(path: Path, rel: str) -> tuple[str, str]:
    """The planted test's capability and rule, after checking it is exactly the three-line shape."""
    shape = (
        f"{rel} isn't the planted test's three lines:\n"
        "    from tests.rules import harness\n"
        "    def test_<slug>_is_caught():\n"
        '        harness.expect_broken("<capability>", "<RULE>", harness.planted_<capability>("<RULE>"))\n'
        "Fix: write it in that shape (copy another planted file and change the rule)."
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert len(tree.body) == 2, shape
    imp, fn = tree.body
    assert isinstance(imp, ast.ImportFrom) and imp.module == "tests.rules" and imp.level == 0, shape
    assert [(a.name, a.asname) for a in imp.names] == [("harness", None)], shape
    assert isinstance(fn, ast.FunctionDef) and not fn.decorator_list and not fn.args.args, shape
    assert len(fn.body) == 1 and isinstance(fn.body[0], ast.Expr), shape
    call = fn.body[0].value
    assert isinstance(call, ast.Call) and not call.keywords and len(call.args) == 3, shape
    assert isinstance(call.func, ast.Attribute) and call.func.attr in ("expect_broken", "expect_guarded"), shape
    assert isinstance(call.func.value, ast.Name) and call.func.value.id == "harness", shape
    capability, rule, example = call.args
    assert isinstance(capability, ast.Constant) and isinstance(capability.value, str), shape
    assert call.func.attr == planted_helper(capability.value), (
        f"{rel}: {capability.value} is planted with harness.{planted_helper(capability.value)}, not "
        f"harness.{call.func.attr}. Fix: use the right one (a hook rule's example is a tool call, a check's is a file)."
    )
    assert isinstance(rule, ast.Constant) and isinstance(rule.value, str), shape
    assert isinstance(example, ast.Call) and not example.keywords and len(example.args) == 1, shape
    assert isinstance(example.func, ast.Attribute) and isinstance(example.func.value, ast.Name), shape
    assert example.func.value.id == "harness", shape
    assert example.func.attr == f"planted_{lib.module_name(capability.value)}", shape
    assert isinstance(example.args[0], ast.Constant) and example.args[0].value == rule.value, shape
    slug = slug_of(rule.value)
    assert fn.name == f"test_{slug}_is_caught", f"{rel}: the test for {rule.value} is named test_{slug}_is_caught."
    return capability.value, rule.value


def slug_of(rule_id: str) -> str:
    """`R-NEVER-5` -> `r_never_5`, as the render names a rule's planted test."""
    return re.sub(r"[^a-z0-9]+", "_", rule_id.lower()).strip("_")


# --- the tests ---------------------------------------------------------------------------------------


def test_every_rule_has_an_entry_in_rules_md_and_the_reverse():
    listed, written = set(rules()), set(entries())
    missing, extra = sorted(listed - written), sorted(written - listed)
    problems = []
    if missing:
        problems.append(
            f"docs/rules.md has no entry for {', '.join(missing)}. "
            "Fix: add `### <ID>: <the rule>` and its four bullets, like the entries around it."
        )
    if extra:
        problems.append(
            f"docs/rules.md has entries for {', '.join(extra)}, which aren't in tools/checks/rules.json. "
            "Fix: add each to rules.json (and a never to .rekha/profile.json), or remove the entry."
        )
    assert not problems, "\n".join(problems)


def test_the_profiles_nevers_are_the_rule_lists_nevers():
    nevers = {n["id"]: n for n in json.loads(PROFILE.read_text(encoding="utf-8")).get("nevers", [])}
    listed = {i: r for i, r in rules().items() if i.startswith("R-NEVER-")}
    only_profile, only_list = sorted(set(nevers) - set(listed)), sorted(set(listed) - set(nevers))
    assert not only_profile, (
        f"{', '.join(only_profile)} is in .rekha/profile.json but not in tools/checks/rules.json. "
        "Fix: add it to rules.json (id, slug, state, capabilities), like the entries there."
    )
    assert not only_list, (
        f"{', '.join(only_list)} is in tools/checks/rules.json but not in .rekha/profile.json, so a later "
        "render would drop it. Fix: add it to the profile's nevers."
    )
    for rid, never in nevers.items():
        rule = listed[rid]
        if never["capability"] == "prose-only":
            assert rule["state"] == "prose-only" and rule["capabilities"] == [], (
                f"{rid} is prose only in the profile. Fix: in rules.json give it state prose-only and no capabilities."
            )
        else:
            assert rule["capabilities"] == [never["capability"]], (
                f"{rid}: the profile says {never['capability']}, rules.json says {rule['capabilities']}. "
                "Fix: make them the same."
            )


def test_every_capability_is_checked_here_or_named_as_someone_elses_and_has_its_runner():
    """The explicit list: a rule can't name a capability nobody checks, and a CHECKED one can't lose its runner."""
    known = set(lib.CHECKED) | set(lib.ELSEWHERE)
    assert not set(lib.CHECKED) & set(lib.ELSEWHERE), "tools/checks/checklib.py lists a capability twice."
    for rid, rule in rules().items():
        for capability in rule["capabilities"]:
            assert capability in known, (
                f"{rid} names the capability {capability}, which tools/checks/checklib.py lists in neither CHECKED "
                f"nor ELSEWHERE, so nothing proves it. Fix: add a runner and a planted test and list it in CHECKED "
                "(the add-check skill says how), or, if plan 04's hook or plan 05's roles enforce it, in ELSEWHERE."
            )
            if rule["state"] == "active" and capability in lib.CHECKED:
                assert lib.has_runner(capability, ROOT), (
                    f"{rid} is checked by {capability}, whose runner tools/checks/{lib.module_name(capability)}.py "
                    "isn't there, so nothing checks it. Fix: restore the runner from git."
                )


def test_every_active_rule_has_an_instance_in_each_checked_capability_and_the_reverse():
    all_rules = rules()
    for rid, rule in all_rules.items():
        if rule["state"] != "active":
            continue
        for capability in checked(rule):
            if capability in lib.GUARDED_BY_HOOK:
                continue  # the hook reads these rules from tools/guard/; the planted test proves them
            have = [i for i in lib.load_instances(capability, ROOT) if i["rule"] == rid]
            assert have, (
                f"{rid} has no [[instance]] in {lib.data_path(capability)}, so nothing checks it. "
                "Fix: add one (the add-check skill says how)."
            )
    for path in sorted(CHECKS.glob("*.toml")):
        capability = path.stem.replace("_", "-")
        for inst in lib.load_instances(capability, ROOT):
            rule = all_rules.get(inst["rule"])
            assert rule is not None, (
                f"{lib.data_path(capability)} has an instance of {inst['rule']}, which isn't in "
                "tools/checks/rules.json. Fix: add the rule (and its docs/rules.md entry), or remove the instance."
            )
            assert capability in rule["capabilities"], (
                f"{lib.data_path(capability)} has an instance of {inst['rule']}, but rules.json doesn't list "
                f"{capability} for it. Fix: make them agree."
            )


def test_every_active_rule_has_its_planted_test_and_the_reverse():
    all_rules = rules()
    proven: dict[tuple[str, str], list[str]] = {}
    for rel, pair in planted_tests().items():
        proven.setdefault(pair, []).append(rel)
    for rid, rule in all_rules.items():
        if rule["state"] != "active":
            continue
        for capability in checked(rule):
            files = proven.get((capability, rid), [])
            assert files, (
                f"{rid} has no planted test for {capability}, so nothing proves its check works. "
                f"Fix: add backend/tests/rules/planted/{rule['slug']}.py (three lines; copy another planted file)."
            )
            assert len(files) == 1, f"{rid} has two planted tests for {capability}: {', '.join(files)}. Fix: keep one."
    for (capability, rid), files in sorted(proven.items()):
        rule = all_rules.get(rid)
        assert rule is not None, f"{files[0]} proves {rid}, which isn't in tools/checks/rules.json. Fix: remove it."
        assert rule["state"] == "active", (
            f"{files[0]} proves {rid}, which is {rule['state']}. Fix: remove the planted test, or make the rule active."
        )
        assert capability in checked(rule), (
            f"{files[0]} proves {rid} with {capability}, which rules.json doesn't list for it or this repo doesn't "
            "check. Fix: correct the planted test or the rule."
        )


def test_each_rules_entry_names_its_planted_tests():
    written = entries()
    for rel, (_, rid) in planted_tests().items():
        line = bullet(written.get(rid, []), "Planted violation") or ""
        assert rel in line, (
            f"docs/rules.md's entry for {rid} doesn't name {rel}. Fix: list it in its `- Planted violation:` line."
        )


def test_pending_and_prose_only_rules_say_why():
    written = entries()
    for rid, rule in rules().items():
        lines = written.get(rid, [])
        if rule["state"] == "prose-only":
            text = bullet(lines, "Capability") or ""
            assert re.fullmatch(r"prose only \(.*\S.*\)", text), (
                f"{rid} is prose only, so its entry must say why. Fix: write `- Capability: prose only (<the reason>)`."
            )
        if rule["state"] == "pending":
            text = bullet(lines, "Planted violation") or ""
            assert re.fullmatch(r"pending \(.*\S.*\)", text), (
                f"{rid} is pending, so its entry must say what it waits for. "
                "Fix: write `- Planted violation: pending (<what isn't written yet>)`."
            )


def test_each_nevers_entry_names_its_kind_of_check():
    """docs/rules.md is the team's file, so a render keeps it: a never whose kind of check changed in the profile
    keeps its old entry until someone replaces it, and the rules page is what people read."""
    written = entries()
    for never in json.loads(PROFILE.read_text(encoding="utf-8")).get("nevers", []):
        if never["capability"] == "prose-only":
            continue  # test_pending_and_prose_only_rules_say_why
        said = (bullet(written.get(never["id"], []), "Capability") or "").split(" (", 1)[0].strip()
        assert said == never["capability"], (
            f"docs/rules.md's entry for {never['id']} says its check is `{said}`; the profile says "
            f"`{never['capability']}`. Fix: correct the entry's `- Capability:`, `- Check:` and `- Planted violation:` "
            "lines, like the entries of that kind around it."
        )


def test_the_guard_is_there():
    """Every render writes the guard (tools/guard/). Without its hook and settings the hook rules' planted
    tests fail too; this says plainly which file went."""
    missing = [
        rel
        for rel in ("tools/guard/hook.py", "tools/guard/config.toml", "tools/guard/stack.toml")
        if not (ROOT / rel).is_file()
    ]
    assert not missing, "\n".join(
        f"{rel} is missing, so the guard's rules (R-GEN, R-MIGR, R-ASK and the owner's nevers) aren't enforced or "
        f"proved. Fix: restore it with `git checkout -- {rel}`."
        for rel in missing
    )


def test_the_checks_and_their_data_are_as_recorded():
    """Removing one of a rule's instances, or weakening a check, leaves every other test here green:
    the rule still has an instance and a planted test. So Rekha's own record of these files is
    checked too. A change the owner decided is recorded with accept_edit, which updates the record."""
    assert MANIFEST.is_file(), ".rekha/manifest.json is missing. Fix: restore it from git."
    files = json.loads(MANIFEST.read_text(encoding="utf-8")).get("files", {})
    recorded = {rel: e for rel, e in files.items() if rel.startswith(RECORDED) and e.get("kind") == "owned"}
    assert recorded, ".rekha/manifest.json records no check files. Fix: restore it from git."
    changed = []
    for rel, entry in sorted(recorded.items()):
        path = ROOT / rel
        if not path.is_file():
            changed.append(f"{rel} is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
            changed.append(f"{rel} was changed")
    assert not changed, (
        "These files of Rekha's aren't as .rekha/manifest.json records them:\n  "
        + "\n  ".join(changed)
        + "\nFix: if the owner decided the change (a decision in docs/decisions/; the add-check skill for a "
        "check), record each file with "
        "`python3 tools/guard/wrappers/accept_edit.py <path> --decision <id>`; "
        "if not, put it back with `git checkout -- <path>`."
    )


# --- plan 08 T3 ------------------------------------------------------------------------------------------------------


def test_each_entry_has_its_anchor_and_the_rules_text():
    """`docs/rules.md#r-never-4` (every check's `Why:` line) reaches the entry only through the anchor line above
    its heading: GitHub makes a heading's own anchor from its whole text. And the entry shows the rule as rules.json
    has it, word for word."""
    tool = rules_tool()
    lines = RULES_MD.read_text(encoding="utf-8").splitlines()
    listed = rules()
    for i, line in enumerate(lines):
        m = ENTRY.match(line)
        if not m or m.group(1) not in listed:
            continue
        rid = m.group(1)
        assert i and lines[i - 1] == tool.anchor_line(rid), (
            f"docs/rules.md: {rid}'s heading has no anchor line above it, so docs/rules.md#{tool.anchor(rid)} "
            f"leads nowhere. Fix: put `{tool.anchor_line(rid)}` on the line above `### {rid}: …`."
        )
        assert line == f"### {rid}: {tool.shown(listed[rid])}", (
            f"docs/rules.md: {rid}'s heading doesn't show the rule as tools/checks/rules.json has it. Fix: write "
            f"`### {rid}: {tool.shown(listed[rid])}`."
        )


def test_the_never_block_of_facts_is_the_top_five_of_the_rule_list():
    assert FACTS.is_file(), "docs/facts.md is missing. Fix: restore it from git."
    text = FACTS.read_text(encoding="utf-8")
    block = text[text.index("\n## Never\n") + 1 :] if "\n## Never\n" in text else ""
    assert block == rules_tool().never_block(lib.load_rules(ROOT)), (
        "docs/facts.md's `## Never` block isn't the top five of tools/checks/rules.json. Fix: run `make rules`."
    )


def test_each_nevers_fingerprint_and_check_data_follow_the_profile():
    tool = rules_tool()
    nevers = json.loads(PROFILE.read_text(encoding="utf-8")).get("nevers", [])
    listed = rules()
    for never in nevers:
        assert listed.get(never["id"], {}).get("fingerprint") == tool.fingerprint(never), (
            f"{never['id']}'s fingerprint in tools/checks/rules.json isn't the profile's. Fix: run `make rules`."
        )
    problems = tool.instance_problems(ROOT, nevers)
    assert not problems, "\n".join(f"{rule}: {what}. Fix: {fix}." for rule, what, fix in problems)
