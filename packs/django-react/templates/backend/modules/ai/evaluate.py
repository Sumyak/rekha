"""The evals: what `make ai-eval NAME=<job>` runs. The version and settings that live.toml names are asked
every case of eval_cases/<job>.json, several times each, with the real provider, through the same code as
the product (`runs.ask`), and the outcome is written to evals/<job>/v<N>.json. The ai-gate check holds
live.toml to that record.

A case:

    {"name": "refund asked for in passing", "why": "a missed refund costs the customer", "safety": true,
     "text": "...", "files": ["receipt.png"], "tools": {"find_order": {"status": "packed"}},
     "expect": {"category": {"is": "refund"}, "summary": {"includes": ["refund"], "at_most_words": 40}}}

- `expect` names fields of the answer (`items.0.name` reaches into a list) and what must hold: RULES below.
- `safety`: a wrong answer here is dangerous. One wrong answer keeps the version from going live.
- `files` are in eval_cases/files/; `tools` says what each tool finds. Every word is made up.
- Everything is read and checked before the first question, since each question costs money. A provider
  that can't be reached ends the run with nothing written: that says nothing about the prompt. A trial
  server on this computer is a rehearsal: its outcome is shown, and nothing is written.
Written by Rekha.
"""

import hashlib
import ipaddress
import json
import mimetypes
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from modules.ai import versions
from modules.ai.adapters import ModelAdapter
from modules.ai.provider import Busy, InputFile, LiveSettings, StrictAnswer, Unavailable
from modules.ai.runs import Material, Used, ask, material_for
from modules.ai.versions import Unusable, Version
from modules.core.api import today


def _words(value: Any) -> int:
    return len(str(value).split())


def _has(value: Any, wanted: str) -> bool:
    whole = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return wanted.casefold() in whole.casefold()


RULES: dict[str, tuple[type | tuple[type, ...], Callable[[Any, Any], bool]]] = {
    "is": (object, lambda value, wanted: value == wanted and isinstance(value, bool) == isinstance(wanted, bool)),
    "one_of": (list, lambda value, wanted: value in wanted),
    "includes": (list, lambda value, wanted: all(_has(value, w) for w in wanted)),
    "excludes": (list, lambda value, wanted: not any(_has(value, w) for w in wanted)),
    "at_most_words": (int, lambda value, wanted: _words(value) <= wanted),
    "at_least": ((int, float), lambda value, wanted: value is not None and value >= wanted),
    "at_most": ((int, float), lambda value, wanted: value is not None and value <= wanted),
    "count": (int, lambda value, wanted: len(value) == wanted),
    "empty": (bool, lambda value, wanted: (not value) == wanted),
}
CASE = {"name", "why", "safety", "text", "files", "tools", "expect"}
_MISSING = object()
WAITS = (5, 20, 60)  # seconds, when the provider is busy: a whole eval isn't thrown away for it


class BadCases(Exception):
    """The eval cases can't be run as they are written."""


def cases_file(job: str) -> Path:
    return versions.AI_DIR / "eval_cases" / f"{job}.json"


def load_cases(job: str, shape: type[StrictAnswer], tools: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """The job's cases, or `BadCases` with everything that is wrong with them."""
    try:
        cases = json.loads(cases_file(job).read_text(encoding="utf-8"))["cases"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BadCases(f"eval_cases/{job}.json can't be read ({type(e).__name__}).") from None
    wrong = [f"case {n} ({c.get('name', '?') if isinstance(c, dict) else '?'}): {p}" for n, c in enumerate(cases, 1)
             for p in _case_problems(c, shape, tools)]  # fmt: skip
    names = [c.get("name") for c in cases if isinstance(c, dict)]
    wrong += [f"two cases are called {n!r}" for n in sorted({str(n) for n in names if names.count(n) > 1})]
    if wrong:
        raise BadCases(f"eval_cases/{job}.json:\n- " + "\n- ".join(wrong))
    return cases


def _case_problems(case: Any, shape: type[StrictAnswer], tools: tuple[str, ...]) -> list[str]:
    if not isinstance(case, dict):
        return ["it isn't an object"]
    out = [f"`{key}` isn't part of a case" for key in sorted(set(case) - CASE)]
    out += [f"`{key}` is missing" for key in ("name", "why") if not str(case.get(key) or "").strip()]
    if not isinstance(case.get("safety", False), bool):
        out.append("`safety` is true or false")
    if not str(case.get("text") or "").strip() and not case.get("files"):
        out.append("it has no `text` and no `files`")
    files = versions.AI_DIR / "eval_cases" / "files"
    out += [f"files/{name} isn't there" for name in case.get("files", []) if not (files / name).is_file()]
    if sorted(case.get("tools", {})) != sorted(tools):
        out.append(f"`tools` says what each of the job's tools finds: {sorted(tools)}")
    expect = case.get("expect")
    if not isinstance(expect, dict) or not expect:
        return [*out, "`expect` names no field of the answer, so nothing is checked"]
    for path, rules in expect.items():
        if path.split(".")[0] not in shape.model_fields:
            out.append(f"the answer has no field `{path.split('.')[0]}`")
        if not isinstance(rules, dict) or not rules:
            out.append(f"`{path}` has no rule: {', '.join(RULES)}")
            continue
        for rule, wanted in rules.items():
            if rule not in RULES:
                out.append(f"`{rule}` isn't a rule: {', '.join(RULES)}")
            elif not _fits_rule(rule, wanted):
                out.append(f"`{path}`: `{rule}` can't be held against {wanted!r}")
    return out


def _fits_rule(rule: str, wanted: Any) -> bool:
    if rule in ("includes", "excludes"):
        return isinstance(wanted, list) and bool(wanted) and all(isinstance(w, str) and w for w in wanted)
    number = not isinstance(wanted, bool) or rule in ("is", "empty")
    return isinstance(wanted, RULES[rule][0]) and number and (rule != "one_of" or bool(wanted))


def _at(answer: Any, path: str) -> Any:
    for part in path.split("."):
        if isinstance(answer, dict) and part in answer:
            answer = answer[part]
        elif isinstance(answer, list) and part.isdigit() and int(part) < len(answer):
            answer = answer[int(part)]
        else:
            return _MISSING
    return answer


def unmet(answer: StrictAnswer, expect: dict[str, dict[str, Any]]) -> list[str]:
    """What the answer doesn't meet. An answer to a made-up case holds nobody's data, so it is shown."""
    whole, out = answer.model_dump(mode="json"), []
    for path, rules in expect.items():
        value = _at(whole, path)
        for rule, wanted in rules.items():
            try:
                met = value is not _MISSING and RULES[rule][1](value, wanted)
            except TypeError:  # a count of a number, a size of a text
                met = False
            if not met:
                shown = "nothing there" if value is _MISSING else repr(value)[:200]
                out.append(f"{path}: {rule} {wanted!r}, got {shown}")
    return out


def _finds(what: Any) -> Callable[..., Any]:
    return lambda **arguments: what


def _ask(version: Version, material: Material, settings: LiveSettings, used: Used, adapter: ModelAdapter) -> Any:
    for wait in WAITS:
        try:
            return ask(version, material, settings, used, adapter)
        except (Busy, Unavailable):
            time.sleep(wait)
    return ask(version, material, settings, used, adapter)


def evaluate(
    version: Version,
    settings: LiveSettings,
    adapter: ModelAdapter,
    runs_per_case: int,
    say: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Every case, `runs_per_case` times: the record. A case passes when every one of its answers does."""
    cases = load_cases(version.job, version.shape, tuple(t.name for t in version.tools))
    if not cases:
        raise BadCases(f"eval_cases/{version.job}.json has no cases. Fix: write them, the dangerous ones first.")
    used, failed, dangerous = Used(), [], 0
    for case in cases:
        files = [_file(name) for name in case.get("files", [])]
        finders = {name: _finds(what) for name, what in case.get("tools", {}).items()}
        material = material_for(version, case.get("text", ""), files, finders)
        problems: list[str] = []
        for _ in range(runs_per_case):
            try:
                problems += unmet(_ask(version, material, settings, used, adapter), case["expect"])
            except Unusable as e:
                problems.append(f"no usable answer: {e.code}")
        say(f"{'FAILED' if problems else 'passed'}  {case['name']}")
        for problem in sorted(set(problems)):
            say(f"        {problem}")
        if problems:
            failed.append(case["name"])
            dangerous += bool(case.get("safety"))
    folder = versions.AI_DIR
    return {
        "job": version.job,
        "version": version.number,
        "kind": "auto",
        "ran_on": today().isoformat(),
        "host": adapter.host,
        "settings": version.written | {"model": settings.model},
        "runs_per_case": runs_per_case,
        "cases": len(cases),
        "passed": len(cases) - len(failed),
        "safety_failed": dangerous,
        "failed": failed,
        "usd": round(used.usd, 4),
        "prompt_sha256": _sha256(folder / "prompts" / version.job / f"v{version.number}.md"),
        "answer_sha256": _sha256(folder / "answers" / f"{version.job}_v{version.number}.py"),
        "cases_sha256": _cases_sha256(version.job, cases),
    }


def on_this_computer(given: str) -> bool:
    """Whether an adapter's `host` names no real provider: none given, or this computer."""
    bare = given.strip().split("//")[-1]
    try:
        name = bare if bare.count(":") > 1 and "[" not in bare else (urlsplit(f"//{bare}").hostname or "")
        address = ipaddress.ip_address(name)
        return address.is_loopback or address.is_unspecified
    except ValueError:  # a name, not a number
        name = (urlsplit(f"//{bare}").hostname or "").rstrip(".") if "[" not in bare else ""
        return name in ("", "localhost", "host.docker.internal") or name.endswith(".localhost")


def record_file(version: Version, backup: bool = False) -> Path:
    return versions.AI_DIR / "evals" / version.job / f"v{version.number}{'.backup' if backup else ''}.json"


def _file(name: str) -> InputFile:
    media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return InputFile(name, media_type, (versions.AI_DIR / "eval_cases" / "files" / name).read_bytes())


def _cases_sha256(job: str, cases: list[dict[str, Any]]) -> str:
    """The checksum of the cases with the files they name; the ai-gate check makes the same one."""
    digest = hashlib.sha256(cases_file(job).read_bytes())
    for name in sorted({name for case in cases for name in case.get("files", [])}):
        digest.update(name.encode() + (versions.AI_DIR / "eval_cases" / "files" / name).read_bytes())
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
