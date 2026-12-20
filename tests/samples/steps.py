"""The sample run's last four steps (plan 07 T4, plan 08 T13): `planted`, `plan08`, `health` and `stubs`.

Each is `fn(sample) -> exit code`, or raises with what is wrong. The first two break things, so they work in copies
of the installed sample. What they learned is in `sample.found`.

What a whole walk proves in depth has its own tests (tests/scenarios, tests/pack/test_scaffolds.py); here it is
shown once more, all together, in the two sample repos a release is judged by."""

from __future__ import annotations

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
    sample.found.proven, sample.found.unproven = len(required) - len(missing), list(missing)
    for (rule, capability, kind), why in missing.items():
        sample.log.write(f"unproven: {rule} ({capability}, {kind}): {why}\n")
    need(required, "no rule in force needs a proof, which can't be right")
    need(done.returncode == 0 or missing, "the guard's planted cases failed, and no rule says which")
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
    walks.plan(repo, "orders" if high else "bookings", did)
    repo.commit("Flows, a rule in force, and a feature with its plan")
    repo.green()
    did.append("make verify passes with all of it")
    rule.take_away_a_proof(did)
    layers = tomllib.loads(repo.read("architecture/layers.toml"))["layers"]
    within_the_budget(copy, [m for layer in layers for m in layer], did)
    sample.found.medians.update(timings(copy, "orders" if high else "bookings"))
    over = too_slow(sample.found.medians)
    for line in [*did, *(f"{k}: {v:.1f} s" for k, v in sample.found.medians.items())]:
        sample.log.write(f"plan08: {line}\n")
    need(not over, over)
    return 0


def within_the_budget(repo: Sample, modules: Sequence[str], did: list[str]) -> None:
    for word in ("", *(f"MODULE={m}" for m in modules), "CHANGED=1"):
        done = repo.ask("make", "--no-print-directory", "context", *filter(None, [word]))
        need(done.returncode == 0, f"`make context {word}` failed: {done.stderr[-1500:]}")
        lines, chars = CHANGED_BUDGET if word == "CHANGED=1" else CONTEXT_BUDGET
        size = (len(done.stdout.splitlines()), len(done.stdout))
        need(size[0] <= lines and size[1] <= chars, f"`make context {word}` is over its budget: {size}")
    did.append(f"make context fits its budget for {', '.join(modules)} and the change")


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

PLACEHOLDERS = re.compile(r"not (?:built|installed|written|implemented) yet|isn't available in this version", re.I)
# A value for every argument a target asks for, so `make -n` writes out each recipe.
ARGUMENTS = (
    "NAME=x", "MODULE=x", "MODULES=x", "ROLES=a", "ECO=pypi", "KIND=later", "STEPS=x.y", "RULE=R-X", "TARGET=x",
    "DECISION=0001", "ID=0001", "PR=12",
)  # fmt: skip
GUARDED = re.compile(r"if \[ -f (\S+) \]; then .*? else echo .*isn't available in this version")
SCRIPT = re.compile(r"(?<![\w./-])((?:tools|backend)/[\w./-]+\.py)\b")


def step_stubs(sample: Sample) -> int:
    """No command is a placeholder: each target's script is in the repo, and none of them says it comes later."""
    makefile = (sample.repo / "Makefile").read_text(encoding="utf-8")
    targets = " ".join(re.findall(r"^\.PHONY:(.*)$", makefile, re.M)).split()
    need(targets, "the Makefile lists no targets")
    bad: list[str] = []
    for target in targets:
        done = sample.ask("make", "-n", "--no-print-directory", target, *ARGUMENTS)
        if done.returncode != 0:
            bad.append(f"`make {target}` can't be read: {done.stderr.strip()}")
            continue
        scripts = sorted({*GUARDED.findall(done.stdout), *SCRIPT.findall(done.stdout)})
        for rel in scripts:
            if not (sample.repo / rel).is_file():
                bad.append(f"`make {target}` is a placeholder: {rel} isn't in the repo")
        recipe = GUARDED.sub("", done.stdout)  # the guard's own words are about a script that is missing
        texts = {"its recipe": recipe, **{r: read(sample.repo / r) for r in scripts}}
        bad += [f"`make {target}`: {where} says `{m[0]}`" for where, text in texts.items() if (m := said_later(text))]
    need(not bad, "\n".join(bad))
    return 0


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def said_later(text: str) -> re.Match[str] | None:
    return PLACEHOLDERS.search(text)


def lay_over(repo: Path, filled: Path) -> None:
    """The files an agent wrote, over the scaffold's, at the same paths."""
    shutil.copytree(filled, repo, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
