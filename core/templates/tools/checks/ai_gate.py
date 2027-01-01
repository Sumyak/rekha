"""The ai-gate check: a prompt goes live only after a passing eval run at its live settings (section 05:
R-AI's go-live half).

For each job in the AI module's live.toml (`[jobs] <job> = <version>`):
- the prompt `prompts/<job>/v<N>.md` and the answer shape `answers/<job>_v<N>.py` (or `.ts`) are there;
- `[settings.<job>]` says the live model and `max_tokens`, and whatever else it runs at;
- `[prices.<model>]` says what each live model costs, and `[limits]` how much a day may cost and how long
  an answer is kept;
- the eval record `evals/<job>/v<N>.json` (a file of this repo, not a link to one; `make ai-eval` writes it)
  is for that job and version, ran at exactly those settings, ran each case at least `min_runs` times,
  passed every case (at least one), failed no safety case, and is `auto` or `manual`; a manual one (image
  and audio jobs) names its evidence folder, a folder with files under docs/research/ (where the
  personal-data check reads);
- the record's `prompt_sha256`, `answer_sha256` and (not for a manual one) `cases_sha256` are those of the
  files (the cases with the pictures and other files they name), so a prompt reworded, a shape changed or a
  case added after the eval isn't live on the old record; and the shape's file takes nothing from the
  product's other modules, where a change wouldn't show here;
- the record names the `host` that answered, and that isn't this computer: a trial server proves nothing;
- a `backup` model has a record of its own, `evals/<job>/v<N>.backup.json`, at the same settings.
Settings for a job that isn't live are reported too (they would go live unchecked with the job).

What this check is: a stop on going live by mistake (a version bumped, a setting changed, a
prompt reworded, with no new eval). A record is a file, and whoever can write files can write one
that says "passed"; the review of `evals/` and `live.toml` is what stands
against that.

The [[instance]] in tools/checks/ai_gate.toml: `live` (the live.toml paths, globs), `min_runs`,
`message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import hashlib
import ipaddress
import json
import math
import re
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import checklib
import stack
from report import Violation

CAPABILITY = "ai-gate"
JOB = re.compile(r"[a-z][a-z0-9_]{0,63}")
SIDE = stack.SIDES.get(stack.side_of(stack.MODULES) or "", {})
ANSWERS = "ts" if SIDE.get("language") == "typescript" else "py"  # what the answers files are written in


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
    """What is wrong with a job's live settings, or None: a model name and max_tokens; a temperature from
    0 to 2 only where it is given, since many models refuse one."""
    if not isinstance(settings, dict):
        return "isn't a table of model, max_tokens and the rest"
    model, most = settings.get("model"), settings.get("max_tokens")
    if not isinstance(model, str) or not model.strip():
        return "has no model"
    if not isinstance(most, int) or isinstance(most, bool) or most < 1:
        return "has no max_tokens, a whole number above 0"
    degrees = _number(settings.get("temperature", 0))
    if degrees is None or not 0 <= degrees <= 2:
        return "has a temperature that isn't from 0 to 2"
    if "backup" in settings and (not isinstance(settings["backup"], str) or settings["backup"] in ("", model)):
        return "has a backup that isn't another model's name"
    return None


def limit_problems(data: dict[str, Any], jobs: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """What is wrong with `[limits]` and the live models' `[prices]`: without them nothing stops the bill."""
    limits, prices, out = data.get("limits"), data.get("prices", {}), []
    limits = limits if isinstance(limits, dict) else {}
    if (_number(limits.get("usd_per_day")) or 0) <= 0:
        out.append("[limits] has no usd_per_day above 0")
    if (_number(limits.get("keep_answers_days")) or 0) < 1:
        out.append("[limits] has no keep_answers_days of at least 1")
    live = [settings.get(job) for job in jobs]
    models = {m for s in live if isinstance(s, dict) for m in (s.get("model"), s.get("backup")) if m}
    for model in sorted(str(m) for m in models):
        price = prices.get(model) if isinstance(prices, dict) else None
        given = [_number(price.get(k)) for k in ("input", "output")] if isinstance(price, dict) else [None]
        if any(p is None or p < 0 for p in given):
            out.append(f'[prices."{model}"] has no input and output price')
    return out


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


def on_this_computer(given: str) -> bool:
    """Whether a record's `host` is this computer (the same test as in the AI module's evaluate file)."""
    bare = given.strip().split("//")[-1]
    try:
        name = bare if bare.count(":") > 1 and "[" not in bare else (urlsplit(f"//{bare}").hostname or "")
        address = ipaddress.ip_address(name)
        return address.is_loopback or address.is_unspecified
    except ValueError:  # a name, not a number
        name = (urlsplit(f"//{bare}").hostname or "").rstrip(".") if "[" not in bare else ""
        return name in ("", "localhost", "host.docker.internal") or name.endswith(".localhost")


def cases_digest(folder: Path, job: str) -> str:
    """The checksum of a job's cases with the files they name, as `make ai-eval` writes it."""
    raw = (folder / f"{job}.json").read_bytes()
    digest = hashlib.sha256(raw)
    try:
        names = {str(name) for case in json.loads(raw)["cases"] for name in case.get("files", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        names = set()  # not cases any more, so not the ones that ran either
    for name in sorted(names):
        file = folder / "files" / name
        digest.update(name.encode() + (file.read_bytes() if file.is_file() else b""))
    return digest.hexdigest()


def borrowed(path: Path) -> list[str]:
    """What an answers file takes from the product's other code, past the AI module's provider file."""
    if path.suffix == ".ts":
        text = re.sub(
            r"/\*.*?\*/|^\s*//[^\n]*", "", path.read_text(encoding="utf-8", errors="replace"), flags=re.S | re.M
        )
        taken = re.findall(r"""(?:\bfrom|\bimport|\bimport\s*\(|\brequire\s*\()\s*["'`]([.#][^"'`]*)["'`]""", text)
        return sorted({name for name in taken if name != "#modules/ai/provider.ts"})
    try:
        tree = ast.parse(path.read_bytes())
    except (SyntaxError, ValueError):
        return []  # the type check says so
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append("." * node.level + (node.module or ""))
    ours = ("modules", "config", ".")
    return sorted({n for n in names if n != "modules.ai.provider" and (n.split(".")[0] in ours or n.startswith("."))})


def record_problems(
    root: Path, folder: str, job: str, version: int, settings: Any, min_runs: int, backup: bool = False
) -> list[tuple[str, int | None, str]]:
    """(path, line, what) for one live job's eval record, or for its backup model's."""
    rel = f"{folder}/evals/{job}/v{version}{'.backup' if backup else ''}.json"
    path = root / rel
    if not _is_own_file(root, rel):
        return [(rel, None, f"{job} v{version} is live with no eval record{' for its backup' if backup else ''}")]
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
        wanted = {k: v for k, v in settings.items() if k != "backup"}
        if backup:
            wanted["model"] = settings["backup"]
        for key in [*wanted, *sorted(set(ran_at) - set(wanted))]:
            live, ran = wanted.get(key), ran_at.get(key)
            if live != ran or isinstance(live, bool) != isinstance(ran, bool):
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
    if kind == "auto" and not str(record.get("host") or "").strip():
        out.append((rel, at("host"), "the eval record doesn't say which provider's `host` answered"))
    elif kind == "auto" and on_this_computer(str(record["host"])):
        out.append((rel, at("host"), f"{record['host']} is a trial server on this computer, not the live model"))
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
    held = {
        "prompt_sha256": (f"prompts/{job}/v{version}.md", "prompt text"),
        "answer_sha256": (f"answers/{job}_v{version}.{ANSWERS}", "answer shape"),
    }
    if kind != "manual":
        held["cases_sha256"] = (f"eval_cases/{job}.json", "cases")
    for key, (name, what) in held.items():
        digest, file = record.get(key), root / folder / name
        if not isinstance(digest, str) or not digest:
            out.append((rel, at(key), f"the eval record doesn't say which {what} it ran (`{key}`)"))
            continue
        if not file.is_file():
            if key == "cases_sha256":  # a missing prompt or shape is reported at live.toml
                out.append((rel, at(key), f"{name} isn't there"))
            continue
        now = cases_digest(file.parent, job) if key == "cases_sha256" else hashlib.sha256(file.read_bytes()).hexdigest()
        if digest.lower() != now:
            what = f"{name}{' or a file it names' if key == 'cases_sha256' else ''}"
            out.append((rel, at(key), f"{what} changed after its eval ran"))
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
        if not (root / folder / "answers" / f"{job}_v{version}.{ANSWERS}").is_file():
            out.append((rel, line, f"{job} v{version} is live, but answers/{job}_v{version}.{ANSWERS} isn't there"))
        elif names := borrowed(root / folder / "answers" / f"{job}_v{version}.{ANSWERS}"):
            what = f"answers/{job}_v{version}.{ANSWERS} takes {', '.join(names)} from other files, which its eval doesn't cover"  # noqa: E501
            out.append((rel, line, f"{what}: write it out in the file itself"))
        if job not in settings:
            out.append((rel, line, f"{job} is live with no [settings.{job}] (model, max_tokens)"))
        elif bad := settings_problem(settings[job]):
            out.append((rel, _line(text, rf"^\[settings\.{re.escape(job)}\]"), f"[settings.{job}] {bad}"))
        out += record_problems(root, folder, job, version, settings.get(job), min_runs)
        if isinstance(settings.get(job), dict) and settings[job].get("backup"):
            out += record_problems(root, folder, job, version, settings[job], min_runs, backup=True)
    if jobs:
        out += [(rel, None, what) for what in limit_problems(data, jobs, settings)]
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
    folder = checklib.static_prefix(checklib.strings(instance["live"], "live")[0]) or f"{stack.MODULES}/ai"
    base = f"{folder}/_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    record = {
        "job": "planted", "version": 1, "settings": {"model": "model-a", "max_tokens": 500},
        "runs_per_case": 1, "cases": 4, "passed": 4, "safety_failed": 1, "kind": "auto",
    }  # fmt: skip
    files = {
        f"{base}/live.toml": ('[jobs]\nplanted = 1\n\n[settings.planted]\nmodel = "model-a"\nmax_tokens = 500\n'),
        f"{base}/evals/planted/v1.json": json.dumps(record, indent=2) + "\n",
    }
    if not checklib.matches(f"{base}/live.toml", checklib.strings(instance["live"], "live")):
        raise checklib.DataError(
            f"{instance['rule']}: the planted live.toml ({base}/live.toml) isn't one `live` names. "
            'Fix: add "backend/modules/ai/**/live.toml" to it.'
        )
    return files
