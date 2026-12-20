"""The sample run's last four steps (plan 07 T4, plan 08 T13): `planted`, `plan08`, `health` and `stubs`.

Each is `fn(sample) -> exit code`, or raises with what is wrong. The first two break things, so they work in copies
of the installed sample. What they learned is in `sample.found`.

What a whole walk proves in depth has its own tests (tests/scenarios, tests/pack/test_scaffolds.py); here it is
shown once more, all together, in the two sample repos a release is judged by."""

from __future__ import annotations

import ast
import json
import re
import shutil
import statistics
import time
import tomllib
import xml.etree.ElementTree as ElementTree
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import rekha

if TYPE_CHECKING:
    from tests.samples.run_sample import Sample

Triple = tuple[str, str, str]  # (rule id, capability, proof type)
IN_REPO = Path(__file__).with_name("in_repo.py")
FILLED = rekha.ROOT / "tests" / "fixtures" / "samples"
PLANTED = "backend/tests/rules/planted"
WHOLE_VERIFY_S = 1800


def need(ok: object, what: str) -> None:
    if not ok:
        raise RuntimeError(what)


def answer(sample: Sample, *question: str) -> Any:
    done = sample.ask("uv", "run", "python", "-I", str(IN_REPO), *question)
    need(done.returncode == 0, f"the repo couldn't answer `{' '.join(question)}`: {done.stderr[-2000:]}")
    return json.loads(done.stdout)


# --- planted: every rule in force catches what breaks it -------------------------------------------------------------

# Every proof each sample's rules in force need ("<rule> <capability> <kind>"), and the rules that rest. Written out,
# so a rule that falls out of force (set to pending, or its proof dropped from the list) fails the run by name.
IN_FORCE: dict[str, set[str]] = {
    "regulated-high": {
        "R-A11Y a11y planted", "R-AI ai-gate planted", "R-AI boundary planted", "R-ASK ask-gate guard-planted",
        "R-ASK ask-gate planted", "R-CLOCK banned-api planted", "R-COOLDOWN dep-cooldown planted",
        "R-CVE dep-audit planted", "R-DEPS dep-gate guard-planted", "R-DONE stop-check guard-planted",
        "R-ENV banned-api planted", "R-GEN generated-path guard-planted", "R-GEN generated-path planted",
        "R-GIT git-guard guard-planted", "R-GUARDS guard-owners guard-planted", "R-GUARDS guard-owners planted",
        "R-LAYERS boundary planted", "R-LINKS banned-api planted", "R-LOCK dep-lock planted",
        "R-LOGS log-shape planted", "R-MAP doc-fresh planted", "R-MERGE merge-guard guard-planted",
        "R-MIGR immutable-path planted", "R-NAV nav-map planted", "R-NEVER-1 banned-api planted",
        "R-PII pii-guard planted", "R-PR pr-shape planted", "R-PURE banned-api planted", "R-ROLES nav-map planted",
        "R-ROLESPLIT role-split guard-planted", "R-RULES rule-test planted", "R-SAST sast planted",
        "R-SECRETS deny-read guard-planted", "R-SECRETS secret-scan planted", "R-STAGE banned-api planted",
        "R-STATES ui-states planted", "R-TENANT scoped-data planted", "R-TESTS test-integrity guard-planted",
        "R-TODO banned-api planted", "R-TOKENS design-tokens planted",
    },
    "prototype-low": {
        "R-A11Y a11y planted", "R-COOLDOWN dep-cooldown planted", "R-CVE dep-audit planted",
        "R-DEPS dep-gate guard-planted", "R-DONE stop-check guard-planted", "R-GEN generated-path guard-planted",
        "R-GEN generated-path planted", "R-GIT git-guard guard-planted", "R-LINKS banned-api planted",
        "R-LOCK dep-lock planted", "R-MAP doc-fresh planted", "R-MIGR immutable-path planted",
        "R-NAV nav-map planted", "R-NEVER-1 banned-api planted", "R-PR pr-shape planted", "R-ROLES nav-map planted",
        "R-ROLESPLIT role-split guard-planted", "R-RULES rule-test planted", "R-SAST sast planted",
        "R-SECRETS deny-read guard-planted", "R-SECRETS secret-scan planted", "R-TESTS test-integrity guard-planted",
        "R-TODO banned-api planted",
    },
}  # fmt: skip
RESTING: dict[str, set[str]] = {
    "regulated-high": {"R-APPEND", "R-NEVER-2", "R-NEVER-3"},  # wait for their model and module
    "prototype-low": {"R-NEVER-2", "R-NEVER-3"},  # prose only; waits for its module
}


def in_force_problem(name: str, required: Sequence[Sequence[str]], resting: Mapping[str, str]) -> str:
    """What differs from the lists above, by rule, in words; "" for nothing."""
    if name not in IN_FORCE:
        return f"there is no written list of the rules {name} must prove"
    asked = {" ".join(t) for t in required}
    said = [f"no longer in force: {p}" for p in sorted(IN_FORCE[name] - asked)]
    said += [f"in force, and not on the list: {p}" for p in sorted(asked - IN_FORCE[name])]
    said += [f"resting, and not on the list: {r} ({resting[r]})" for r in sorted(set(resting) - RESTING[name])]
    said += [f"no longer resting: {r}" for r in sorted(RESTING[name] - set(resting))]
    return "; ".join(said)


def step_planted(sample: Sample) -> int:
    """Every proof the rules in force need, shown: the planted tests, the guard's planted tool calls sent through the
    hook scripts, and each check run by itself on its example. What is missing is named by rule, capability and kind
    of proof: a count would let a rule proven twice hide one that isn't."""
    copy = sample.copy("planted")
    asked = answer(copy, "proofs")
    shown: dict[Triple, str] = {}
    shown.update(planted_tests(copy))
    for (rule, capability), why in run_by_hand(copy, asked["examples"]).items():
        if why:
            shown[rule, capability, "planted"] = why
    done = copy.ask("uv", "run", "python", "tools/guard/planted.py", "--via", ".claude/hooks")
    for rule, capability, kind in asked["required"]:
        if kind == "guard-planted" and (said := guard_said(done.stdout, rule)):
            shown[rule, capability, kind] = said
    for rule, why in asked["resting"].items():
        sample.log.write(f"not in force: {rule}: {why}\n")
    required = [tuple(triple) for triple in asked["required"]]
    missing = unproven(required, shown)
    sample.found.proven = sorted(" ".join(t) for t in required if t not in missing)
    sample.found.unproven, sample.found.resting = list(missing), sorted(asked["resting"])
    differs = in_force_problem(sample.profile_path.parent.name, required, asked["resting"])
    sample.log.write(f"rules in force: {differs or 'as listed'}\n")
    for (rule, capability, kind), why in missing.items():
        sample.log.write(f"unproven: {rule} ({capability}, {kind}): {why}\n")
    need(required, "no rule in force needs a proof, which can't be right")
    need(done.returncode == 0 or missing, "the guard's planted cases failed, and no rule says which")
    need(not differs, f"the rules in force aren't the ones this sample must prove: {differs}")
    return 1 if missing else 0


def unproven(required: Sequence[Triple], shown: Mapping[Triple, str]) -> dict[Triple, str]:
    """Each proof asked for that nothing showed as `passed`, and why."""
    return {t: shown.get(t, "nothing ran for it") for t in required if shown.get(t) != "passed"}


def planted_tests(repo: Sample) -> dict[Triple, str]:
    """How each planted test ended, by what pytest says ran. A skipped one is no proof."""
    junit = repo.work / f"{repo.repo.name}.xml"
    repo.run("uv", "run", "pytest", "-q", PLANTED, "-p", "no:cacheprovider", f"--junitxml={junit}", timeout=1800)
    need(junit.exists(), "the planted tests didn't run")
    ended: dict[str, set[str]] = {}
    for case in ElementTree.parse(junit).iter("testcase"):
        tags = {child.tag for child in case}
        how = "failed" if tags & {"failure", "error"} else "skipped" if "skipped" in tags else "passed"
        ended.setdefault(case.get("classname", "").rsplit(".", 1)[-1], set()).add(how)
    out: dict[Triple, str] = {}
    for path in sorted((repo.repo / PLANTED).glob("r_*.py")):
        [(capability, rule)] = re.findall(r'expect_(?:broken|guarded)\("([^"]+)", "([^"]+)"', path.read_text())
        how = ended.get(path.stem, {"never ran"})
        out[rule, capability, "planted"] = "passed" if how == {"passed"} else f"its planted test {', '.join(how)}"
    return out


def run_by_hand(repo: Sample, examples: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], str]:
    """Each check on its own example, the way `make verify` runs it and without the planted tests' harness between:
    it must end with exit 1, open with the rule's message, and name every file of the example. "" is as it should be."""
    out: dict[tuple[str, str], str] = {}
    for example in examples:
        rule, capability, files = example["rule"], example["capability"], example["files"]
        if not files:
            out[rule, capability] = f"there is no example to run its check on: {example['why']}"
            continue
        before = {rel: (repo.repo / rel).read_bytes() if (repo.repo / rel).exists() else None for rel in files}
        try:
            for rel, text in files.items():
                (repo.repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo.repo / rel).write_text(text, encoding="utf-8")
            done = repo.ask("uv", "run", "python", "tools/checks/run.py", capability, "--rule", rule, *files)
        finally:
            for rel, was in before.items():
                (repo.repo / rel).unlink() if was is None else (repo.repo / rel).write_bytes(was)
        unseen = [rel for rel in files if f"{rule} broken in {rel}:" not in done.stdout]
        if done.returncode != 1 or not done.stdout.startswith(f"{rule} broken in "):
            first = (done.stdout or done.stderr).strip().splitlines()[:1]
            out[rule, capability] = f"its check, run on the example, ended with exit {done.returncode}: {first}"
        else:
            out[rule, capability] = f"its check didn't see {', '.join(unseen)}" if unseen else ""
    return out


def guard_said(text: str, rule: str) -> str:
    """What tools/guard/planted.py's lines say of a rule: passed, or the line that says otherwise; "" for nothing."""
    lines = [line for line in text.splitlines() if re.search(rf"\b{re.escape(rule)}(?![A-Z0-9-])", line)]
    other = [line for line in lines if not re.match(rf"{re.escape(rule)} caught all \d+ planted cases", line)]
    return other[0] if other else "passed" if lines else ""


# --- plan08: flows, the rule lifecycle, plans and context ------------------------------------------------------------

CONTEXT_BUDGET, CHANGED_BUDGET = (120, 8000), (150, 10000)  # lines, characters (plan 08 T4)
STEPS_AIM_S, CONTEXT_AIM_S = 10.0, 2.0  # the aims; only twice the aim fails, so a busy computer doesn't


def step_plan08(sample: Sample) -> int:
    from tests.samples import walks  # its helpers are the scenarios', which read this package

    copy = sample.copy("plan08")
    repo = walks.Room(copy)
    profile = repo.json(".rekha/profile.json")
    high = profile["strictness"] == "high"
    repo.git("switch", "-q", "-c", "task")
    did = sample.found.did
    (walks.flows_at_high if high else walks.flows_without_jobs)(repo, did)
    rule = walks.rule_at_high(repo, did) if high else walks.rule_at_low(repo, did)
    module = "orders" if high else "bookings"
    walks.plan(repo, module, did)
    repo.commit("Flows, a rule in force, and a feature with its plan")
    repo.green()
    did.append("make verify passes with all of it")
    rule.take_away_a_proof(did)
    layers = tomllib.loads(repo.read("architecture/layers.toml"))["layers"]
    within_the_budget(copy, [m for layer in layers for m in layer], did, walks.WROTE.format(module=module))
    sample.found.medians.update(timings(copy, module))
    over = too_slow(sample.found.medians)
    for line in [*did, *(f"{k}: {v:.1f} s" for k, v in sample.found.medians.items())]:
        sample.log.write(f"plan08: {line}\n")
    need(not over, over)
    return 0


def within_the_budget(repo: Sample, modules: Sequence[str], did: list[str], wrote: str) -> None:
    """Each kind of `make context` fits its budget and says what it is for: the map names every module, a module's
    context starts with that module, and the change's lists the changed files, with `wrote` (a file the step wrote
    on this branch) among them. A report that prints nothing fits any budget, so size alone proves nothing."""
    for word in ("", *(f"MODULE={m}" for m in modules), "CHANGED=1", "CHANGED=1 ALL=1"):
        done = repo.ask("make", "--no-print-directory", "context", *word.split())
        need(done.returncode == 0, f"`make context {word}` failed: {done.stderr[-1500:]}")
        if word != "CHANGED=1 ALL=1":  # ALL=1 is the whole report, asked for on purpose
            lines, chars = CHANGED_BUDGET if word == "CHANGED=1" else CONTEXT_BUDGET
            size = (len(done.stdout.splitlines()), len(done.stdout))
            need(size[0] <= lines and size[1] <= chars, f"`make context {word}` is over its budget: {size}")
        missing = context_lacks(word, done.stdout, modules, wrote)
        need(not missing, f"`make context {word}` doesn't say {missing}: {done.stdout[:600]!r}")
    did.append(f"make context fits its budget for {', '.join(modules)} and the change")


def context_lacks(word: str, said: str, modules: Sequence[str], wrote: str) -> str:
    """What a `make context` report should hold and doesn't; "" for nothing."""
    if not word:
        lacking = [m for m in modules if not re.search(rf"^{re.escape(m)}\s", said, re.M)]
        return f"the modules {', '.join(lacking)}" if lacking else ""
    if word.startswith("MODULE="):
        module = word.removeprefix("MODULE=")
        return "" if said.startswith(f"{module} · layer ") else f"which module it is about ({module})"
    listed = re.search(r"^CHANGED FILES \(([1-9]\d*)", said, re.M)
    if "Context: nothing changed" in said or not listed:
        return "which files changed"
    return (
        ""
        if word == "CHANGED=1" or re.search(rf"\s{re.escape(wrote)}(?: \(new\))?$", said, re.M)
        else f"the file {wrote}"
    )


def timings(repo: Sample, module: str) -> dict[str, float]:
    """The median of three runs of what plan 08 adds to `make verify`, and of each kind of `make context`."""
    tool = ("uv", "run", "--no-project", "python")
    commands = {
        "verify: decisions, plans and rules": (*tool, "tools/verify.py", "--only", "decisions"),
        "verify: doc-fresh": ("uv", "run", "python", "tools/checks/run.py", "doc-fresh"),
        "verify: rule-test": ("uv", "run", "python", "tools/checks/run.py", "rule-test"),
        "context": ("make", "--no-print-directory", "context"),
        "context: a module": ("make", "--no-print-directory", "context", f"MODULE={module}"),
        "context: the change": ("make", "--no-print-directory", "context", "CHANGED=1"),
    }
    out = {}
    for name, argv in commands.items():
        took = []
        for _ in range(3):
            began = time.monotonic()
            need(repo.ask(*argv).returncode == 0, f"`{' '.join(argv)}` failed while it was timed")
            took.append(time.monotonic() - began)
        out[name] = statistics.median(took)
    return out


def too_slow(medians: Mapping[str, float]) -> str:
    """What is past twice its aim, in words; "" for nothing. A steady overrun inside that is in the run's summary."""
    steps = sum(v for k, v in medians.items() if k.startswith("verify: "))
    slow = [f"plan 08's verify steps take {steps:.1f} s together"] if steps > 2 * STEPS_AIM_S else []
    slow += [
        f"`make {name}` takes {took:.1f} s"
        for name, took in medians.items()
        if name.startswith("context") and took > 2 * CONTEXT_AIM_S
    ]
    return "; ".join(slow)


# --- health ----------------------------------------------------------------------------------------------------------


def step_health(sample: Sample) -> int:
    """`make health` reaches level 3 in the sample as `init` leaves it: set up, committed, nothing changed by hand,
    and not on GitHub, so what only GitHub can hold is "not applicable"."""
    sample.commit_setup()
    home = sample.work / "claude-home"  # not the settings of the person running this
    home.mkdir(exist_ok=True)
    env = {"CLAUDE_CONFIG_DIR": str(home)}
    need(sample.ask("git", "remote").stdout == "", "the sample has a git remote")
    done = sample.ask("make", "--no-print-directory", "health", "MIN_LEVEL=3", timeout=WHOLE_VERIFY_S, env=env)
    # the same as data; the verify run it just made is at this very commit
    argv = ("uv", "run", "python", "-I", "tools/health/run.py", "--json", "--reuse-verify")
    report = json.loads(sample.ask(*argv, timeout=WHOLE_VERIFY_S, env=env).stdout)
    sample.found.health_level = report["level"]
    need(done.returncode == 0, f"health is at level {report['level']}, below 3")
    server = [f for f in report["findings"] if f["id"].startswith("guards.server-side")]
    need(server and all(f["status"] == "na" for f in server), f"GitHub's side isn't `not applicable`: {server}")
    return 0


# --- stubs -----------------------------------------------------------------------------------------------------------

# Words that say a command or a script comes later. Honest messages about the owner's own state ("the frontend isn't
# installed yet", "Postgres is not ready yet", "uv.lock isn't there yet") or a limit ("not checked in v0") are none of
# these, however they are spelled.
PLACEHOLDERS = re.compile(
    r"""\bnot\s+(?:been\s+)?(?:built|implemented|available|supported)\s+yet
    |\b(?:is|are|was)n't\s+(?:been\s+)?(?:built|implemented|available|supported)\s+yet
    |\bnot\s+yet\s+(?:built|implemented|available|supported)
    |isn't\s+available\s+in\s+this\s+version
    |\b(?:planned|coming|arrives?|scheduled|slated|due)\s+(?:for|in|with)\s+(?:v\d|version\b|a\s+(?:later|future|next)\b|the\s+next\b|later\b)
    |\bcoming\s+soon\b
    |\b(?:in|with)\s+a\s+(?:later|future)\s+(?:version|release)\b
    |\bwill\s+be\s+(?:built|added|implemented|available)\s+(?:in|by|with|later)\b
    |\bNotImplementedError\b""",
    re.I | re.X,
)
# Files that say so and are right to: name, the words, and why. Only those words, only in the scan of every file:
# a target that runs one of these is a placeholder all the same.
ALLOWED_LATER = {
    "tools/guard/prodread/__init__.py": (
        "isn't built yet",
        "the production reader is v0.1 (R057, R064): no target runs it, and production reads are off until it is",
    ),
}
# A value for every argument a target asks for, so `make -n` writes out each recipe.
ARGUMENTS = (
    "NAME=x", "MODULE=x", "MODULES=x", "ROLES=a", "ECO=pypi", "KIND=later", "STEPS=x.y", "RULE=R-X", "TARGET=x",
    "DECISION=0001", "ID=0001", "PR=12",
)  # fmt: skip
# The Makefile's `built` macro, as `make -n` writes it out: the command runs only when the script is there.
GUARDED = re.compile(
    r"if \[ -f (\S+) \]; then (.*?); else echo \"\\?`make [^`]*\\?` isn't available in this version of Rekha yet\.\" "
    r">&2; exit 2; fi"
)
SCRIPT = re.compile(r"(?<![\w./-])((?:tools|backend)/[\w./-]+\.py)\b")
RULE_LINE = re.compile(r"^([A-Za-z0-9][\w.-]*(?:[ \t]+[A-Za-z0-9][\w.-]*)*)[ \t]*:(?![=:])", re.M)
NO_OP = re.compile(r"(?:true|false|echo|printf|exit(?:\s+\d+)?)\b|:(?:\s|$)|$")
# Calls that do nothing but say something or end the script.
SAYING = {"print", "exit", "quit", "sys.exit", "SystemExit", "sys.stdout.write", "sys.stderr.write", "os._exit"}


def step_stubs(sample: Sample) -> int:
    """No command is a placeholder: each target, from the `.PHONY` line and from its rule line, runs something; each
    script it runs is in the repo and does something; and no script under tools/ (or one a target runs) says that
    something comes later, nor is empty."""
    bad: list[str] = []
    makefile = read(sample.repo / "Makefile")
    have = {p.relative_to(sample.repo).as_posix() for p in sample.repo.rglob("*.py") if ".venv" not in p.parts}
    for target in targets(makefile):
        done = sample.ask("make", "-n", "--no-print-directory", target, *ARGUMENTS)
        if done.returncode != 0:
            bad.append(f"`make {target}` can't be read: {done.stderr.strip()}")
            continue
        recipe, gone = resolved(done.stdout, have)
        bad += [f"`make {target}` is a placeholder: {rel} isn't in the repo" for rel in gone]
        nothing = re.match(r"make(?:\[\d+\])?: Nothing to be done", done.stdout)
        commands = [] if nothing else re.split(r"\n|;|&&|\|\|", recipe)
        if not gone and no_op(commands):
            bad.append(f"`make {target}` does nothing")
        scripts = sorted({*SCRIPT.findall(recipe)} - set(gone))
        for rel in scripts:
            if not (sample.repo / rel).is_file():
                bad.append(f"`make {target}` is a placeholder: {rel} isn't in the repo")
                continue
            if does_nothing(read(sample.repo / rel)):
                bad.append(f"`make {target}`: {rel} does nothing")
            if m := said_later(words_of(read(sample.repo / rel))):
                bad.append(f"`make {target}`: {rel} says `{m[0]}`")
        if m := said_later(recipe):
            bad.append(f"`make {target}`: its recipe says `{m[0]}`")
    scanned = {p for p in have if p.startswith("tools/")} | set(SCRIPT.findall(makefile))
    for rel in sorted(p for p in scanned if (sample.repo / p).is_file()):
        text = read(sample.repo / rel)
        if not text.strip() and not rel.endswith("__init__.py"):
            bad.append(f"{rel} is empty")
        if m := said_later(words_of(text), allowed=ALLOWED_LATER.get(rel, ("",))[0]):
            bad.append(f"{rel} says `{m[0]}`")
    for line in sorted(set(bad)):
        sample.log.write(f"stubs: {line}\n")
    need(not bad, "\n".join(sorted(set(bad))))
    return 0


def targets(makefile: str) -> list[str]:
    """Every target: the `.PHONY` line's, and each rule line's (outside `define` blocks and recipes)."""
    outside = re.sub(r"^define\b.*?^endef\b", "", makefile, flags=re.M | re.S)
    named = " ".join(re.findall(r"^\.PHONY:(.*)$", outside, re.M)).split()
    for line in RULE_LINE.findall(outside):
        named += line.split()
    return list(dict.fromkeys(named))


def resolved(recipe: str, have: set[str] | frozenset[str]) -> tuple[str, list[str]]:
    """The recipe as the shell runs it: the `built` macro's command where its script is there; the scripts that
    aren't, whose sentence is left in place (it is the finding, never something to strip)."""
    gone = [m.group(1) for m in GUARDED.finditer(recipe) if m.group(1) not in have]
    return GUARDED.sub(lambda m: m.group(2) if m.group(1) in have else m.group(0), recipe), gone


def no_op(commands: Sequence[str]) -> bool:
    """True when every command only says something or ends: `true`, `false`, `:`, `echo`, `exit`, or nothing."""
    return all(NO_OP.match(c.strip().lstrip("@-+").strip()) for c in commands)


def does_nothing(text: str) -> bool:
    """A script that calls nothing but its own functions and what only prints or ends it."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    own = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    called = {_dotted(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return called <= own | SAYING


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else "?"


def words_of(text: str) -> str:
    """A file's words with the line breaks taken out, and its strings joined as Python joins them, so a sentence
    split over two lines or two string parts is read whole."""
    try:
        strings = [
            n.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
    except SyntaxError:
        strings = []
    return " ".join([*text.split(), *(" ".join(s.split()) for s in strings)])


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def said_later(text: str, allowed: str = "") -> re.Match[str] | None:
    """The first placeholder words in the text other than the allowed ones: every one is read, not just the first."""
    return next((m for m in PLACEHOLDERS.finditer(text) if not allowed or m[0] != allowed), None)


def lay_over(repo: Path, filled: Path) -> None:
    """The files an agent wrote, over the scaffold's, at the same paths."""
    shutil.copytree(filled, repo, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
