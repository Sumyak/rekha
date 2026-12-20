"""The ai-gate check: a prompt goes live only after a passing eval run at its live settings (section 05:
R-AI's go-live half). The go-live wrapper (tools/guard/wrappers/prompt_live.py) refuses without one;
this check holds `live.toml` to the same bar however it was changed.

For each job in backend/modules/ai/live.toml (`[jobs] <job> = <version>`):
- the prompt `prompts/<job>/v<N>.md` is there;
- `[settings.<job>]` says the live model, temperature and tools;
- the eval record `evals/<job>/v<N>.json` (a file of this repo, not a link to one) is for that job and
  version, ran at exactly those settings, ran each case at least `min_runs` times, passed every case
  (at least one), failed no safety case, and is `auto` or `manual`; a manual one (image and audio
  jobs) names its evidence folder, a folder with files under docs/research/ (where the
  personal-data check reads);
- the record's `prompt_sha256` is the sha256 of the prompt file, so a prompt reworded after its eval
  isn't live on the old record.
Settings for a job that isn't live are reported too (they would go live unchecked with the job).

What this check is: a guard against going live by mistake (a version bumped, a setting changed, a
prompt reworded, with no new eval). A record is a file, and whoever can write files can write one
that says "passed"; the go-live wrapper and the review of `evals/` and `live.toml` are what stand
against that.

The [[instance]] in tools/checks/ai_gate.toml: `live` (the live.toml paths, globs), `min_runs`,
`message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import tomllib
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "ai-gate"
JOB = re.compile(r"[a-z][a-z0-9_]{0,63}")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if not checklib.strings(instance.get("live"), f"{where}: live"):
        raise checklib.DataError(
            f'{where}: `live` names the live.toml files. Fix: live = ["backend/modules/ai/live.toml"].'
        )
    runs = instance.get("min_runs")
    if not isinstance(runs, int) or isinstance(runs, bool) or runs < 1:
        raise checklib.DataError(f"{where}: `min_runs` is a whole number above 0. Fix: set it (3).")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return checklib.strings(instance["live"], "live")


def _line(text: str, pattern: str) -> int | None:
    m = re.search(pattern, text, re.M)
    return text.count("\n", 0, m.start()) + 1 if m else None


def _number(value: Any) -> float | None:
    """The value as a finite number, or None (a bool isn't a number here)."""
    ok = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else None


def settings_problem(settings: Any) -> str | None:
    """What is wrong with a job's live settings, or None: a model name, a temperature from 0 to 2, a
    list of tool names."""
    if not isinstance(settings, dict):
        return "isn't a table of model, temperature and tools"
    model, temperature, tools = settings.get("model"), settings.get("temperature"), settings.get("tools")
    if not isinstance(model, str) or not model.strip():
        return "has no model"
    degrees = _number(temperature)
    if degrees is None or not 0 <= degrees <= 2:
        return "has no temperature from 0 to 2"
    if not isinstance(tools, list) or not all(isinstance(x, str) for x in tools):
        return "has no list of tools (an empty list is fine)"
    return None


EVIDENCE = "docs/research"


def _evidence_folder(root: Path, evidence: Any) -> bool:
    """Whether a manual eval's evidence is a folder under docs/research/ with at least one file in it,
    and really there (not a link to somewhere else)."""
    if not isinstance(evidence, str) or not evidence or evidence.startswith("/") or ".." in evidence.split("/"):
        return False
    folder = root / evidence
    try:
        real, home = folder.resolve(), (root.resolve() / EVIDENCE)
    except OSError:
        return False
    inside = real != home and real.is_relative_to(home)
    return inside and folder.is_dir() and any(p.is_file() for p in folder.rglob("*"))


def _is_own_file(root: Path, rel: str) -> bool:
    """Whether `rel` is a file of this repo at that very path: no link anywhere on the way to it."""
    path = root / rel
    try:
        return path.is_file() and path.resolve() == root.resolve() / rel
    except OSError:
        return False


def record_problems(
    root: Path, folder: str, job: str, version: int, settings: Any, min_runs: int
) -> list[tuple[str, int | None, str]]:
    """(path, line, what) for one live job's eval record."""
    rel = f"{folder}/evals/{job}/v{version}.json"
    path = root / rel
    if not _is_own_file(root, rel):
        return [(rel, None, f"{job} v{version} is live with no eval record")]
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        record = json.loads(text)
    except json.JSONDecodeError:
        return [(rel, None, "the eval record isn't valid JSON")]
    if not isinstance(record, dict):
        return [(rel, None, "the eval record isn't a JSON object")]
    out: list[tuple[str, int | None, str]] = []

    def at(key: str) -> int | None:
        return _line(text, rf'"{re.escape(key)}"\s*:')

    if record.get("job") != job or record.get("version") != version:
        out.append(
            (
                rel,
                at("job"),
                f"the eval record is for {record.get('job')} v{record.get('version')}, not {job} v{version}",
            )
        )
    ran_at = record.get("settings")
    if not isinstance(ran_at, dict):
        out.append((rel, at("settings"), "the eval record doesn't say the settings it ran at"))
    elif isinstance(settings, dict):  # live settings missing are reported at live.toml
        for key in ("model", "temperature", "tools"):
            live, ran = settings.get(key), ran_at.get(key)
            same = live == ran if key != "temperature" else _number(live) is not None and _number(live) == _number(ran)
            if not same:
                out.append((rel, at(key), f"the eval ran at {key} {ran!r}, but {job} is live at {live!r}"))
    given = {key: record.get(key) for key in ("runs_per_case", "cases", "passed", "safety_failed")}
    counts = {k: v for k, v in given.items() if isinstance(v, int) and not isinstance(v, bool) and v >= 0}
    bad = sorted(set(given) - set(counts))
    for key in bad:
        out.append((rel, at(key), f"the eval record's `{key}` isn't a whole number"))
    if not bad:
        if counts["runs_per_case"] < min_runs:
            out.append(
                (
                    rel,
                    at("runs_per_case"),
                    f"each case ran {counts['runs_per_case']} time(s); going live needs {min_runs}",
                )
            )
        if counts["cases"] < 1:
            out.append((rel, at("cases"), "the eval ran no cases"))
        if counts["passed"] != counts["cases"]:
            out.append(
                (rel, at("passed"), f"{counts['passed']} of {counts['cases']} cases passed; going live needs all")
            )
        if counts["safety_failed"]:
            out.append(
                (rel, at("safety_failed"), f"{counts['safety_failed']} safety case(s) failed, so it never goes live")
            )
    kind = record.get("kind")
    if kind not in ("auto", "manual"):
        out.append((rel, at("kind"), f"the eval record's kind is {kind!r}, not auto or manual"))
    elif kind == "manual":
        evidence = record.get("evidence")
        if not _evidence_folder(root, evidence):
            out.append(
                (
                    rel,
                    at("evidence"),
                    f"a manual eval needs its evidence folder, and {evidence!r} isn't a folder with files "
                    f"under {EVIDENCE}/",
                )
            )
    digest = record.get("prompt_sha256")
    prompt = root / folder / "prompts" / job / f"v{version}.md"
    if not isinstance(digest, str) or not digest:
        out.append((rel, at("prompt_sha256"), "the eval record doesn't say which prompt text it ran (`prompt_sha256`)"))
    elif prompt.is_file() and digest.lower() != hashlib.sha256(prompt.read_bytes()).hexdigest():
        out.append((rel, at("prompt_sha256"), f"prompts/{job}/v{version}.md changed after its eval ran"))
    return out


def live_problems(root: Path, rel: str, min_runs: int) -> list[tuple[str, int | None, str]]:
    text = (root / rel).read_text(encoding="utf-8", errors="replace")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return [(rel, None, f"it isn't valid TOML ({e})")]
    folder = rel.rsplit("/", 1)[0]
    jobs, settings = data.get("jobs", {}), data.get("settings", {})
    if not isinstance(jobs, dict) or not isinstance(settings, dict):
        return [(rel, None, "`jobs` and `settings` must be tables")]
    out: list[tuple[str, int | None, str]] = []
    for job, version in sorted(jobs.items()):
        line = _line(text, rf"^\s*{re.escape(job)}\s*=")
        if not JOB.fullmatch(job) or not isinstance(version, int) or isinstance(version, bool) or version < 1:
            out.append((rel, line, f"`{job} = {version!r}` isn't a job and a version number"))
            continue
        if not (root / folder / "prompts" / job / f"v{version}.md").is_file():
            out.append((rel, line, f"{job} v{version} is live, but prompts/{job}/v{version}.md isn't there"))
        if job not in settings:
            out.append((rel, line, f"{job} is live with no [settings.{job}] (model, temperature, tools)"))
        elif bad := settings_problem(settings[job]):
            out.append((rel, _line(text, rf"^\[settings\.{re.escape(job)}\]"), f"[settings.{job}] {bad}"))
        out += record_problems(root, folder, job, version, settings.get(job), min_runs)
    for job in sorted(set(settings) - set(jobs)):
        out.append(
            (rel, _line(text, rf"^\[settings\.{re.escape(job)}\]"), f"[settings.{job}] is for a job that isn't live")
        )
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """Every live.toml is read on every run: a record or prompt changed anywhere changes the answer."""
    found: list[Violation] = []
    every = checklib.all_files(root)
    for instance in instances:
        validate(instance)
        for rel in every:
            if checklib.matches(rel, checklib.strings(instance["live"], "live")):
                for path, line, what in live_problems(root, rel, instance["min_runs"]):
                    found.append(
                        Violation(instance["rule"], path, line, f"{instance['message']}: {what}", instance["fix"])
                    )
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A copy of the AI module's live.toml whose job has no prompt file, and whose eval record ran each
    case once and failed a safety case."""
    validate(instance)
    folder = checklib.static_prefix(checklib.strings(instance["live"], "live")[0]) or "backend/modules/ai"
    base = f"{folder}/_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    record = {
        "job": "planted", "version": 1, "settings": {"model": "model-a", "temperature": 0, "tools": []},
        "runs_per_case": 1, "cases": 4, "passed": 4, "safety_failed": 1, "kind": "auto",
    }  # fmt: skip
    files = {
        f"{base}/live.toml": (
            '[jobs]\nplanted = 1\n\n[settings.planted]\nmodel = "model-a"\ntemperature = 0\ntools = []\n'
        ),
        f"{base}/evals/planted/v1.json": json.dumps(record, indent=2) + "\n",
    }
    if not checklib.matches(f"{base}/live.toml", checklib.strings(instance["live"], "live")):
        raise checklib.DataError(
            f"{instance['rule']}: the planted live.toml ({base}/live.toml) isn't one `live` names. "
            'Fix: add "backend/modules/ai/**/live.toml" to it.'
        )
    return files
