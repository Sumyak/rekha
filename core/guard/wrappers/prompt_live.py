#!/usr/bin/env python3
"""Set an AI job's prompt version live (R-AI):

    python3 tools/guard/wrappers/prompt_live.py <job> <version> --decision NNNN

It refuses without the owner's grant, without the prompt file backend/modules/ai/prompts/<job>/v<N>.md,
or without a passing eval record backend/modules/ai/evals/<job>/v<N>.json (overview's format):

    {job, version, settings: {model, temperature, tools}, runs_per_case (>= 3), cases, passed,
     safety_failed, kind: "auto" | "manual", evidence, prompt_sha256}

Passing means every case passed (`passed` = `cases`, at least one), no safety case failed, at least 3
runs per case, `prompt_sha256` is the SHA-256 of the prompt file as it is now (so a prompt changed
after its eval can't go live on the old record), and for a manual eval (image and audio jobs) an
evidence folder under docs/research/ that holds the evidence files. Then it writes
backend/modules/ai/live.toml: `[jobs] <job> = <version>`, plus `[settings.<job>]` with the settings
the record was run at, so the live settings are the evaluated ones (the ai-gate test compares them).
Every use is logged (section 07).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

import tomllib  # noqa: E402 - tomllib is 3.11's own, so after the check above

from guard.wrappers._common import (  # noqa: E402
    FIX_RENDER,
    Parser,
    Use,
    refuse,
    require_decision,
    script_names,
    write_atomic,
)

AI = "backend/modules/ai"
LIVE = f"{AI}/live.toml"
JOB = re.compile(r"[a-z][a-z0-9_]{0,63}")
VERSION = re.compile(r"[1-9][0-9]{0,5}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}")
TOOL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}")
EVIDENCE = re.compile(r"docs/research/[A-Za-z0-9._-][A-Za-z0-9._/-]{0,186}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MIN_RUNS = 3
# The hook blocks hand changes to live.toml (R-GEN), restoring it included, so a person restores it.
FIX_LIVE = f"tell the owner: only this wrapper writes {LIVE}, so they restore it from git (git checkout -- {LIVE})"
FIX_EVAL = "run the job's evals at its live settings (make the record with the eval runner), then run this again"

PARSER = Parser("prompt_live.py", "Set an AI job's prompt version live after a passing eval record.")
PARSER.add_argument("job", help="the AI job, like summarise_order")
PARSER.add_argument("version", help="the prompt version to set live, like 2")
PARSER.add_argument("--decision", required=True, help="the owner's grant for this go-live")


def _count(record: dict[str, Any], key: str, at_least: int) -> int:
    value = record.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < at_least:
        refuse(f"the eval record's `{key}` must be a whole number, {at_least} or more", FIX_EVAL)
    return value


def check_record(root: Path, job: str, version: int, rel: str, prompt: Path) -> dict[str, Any]:
    """The record's settings, after checking it passed on this prompt. Refuses otherwise."""
    path = root / rel
    if path.is_symlink() or not path.is_file():
        refuse(f"there's no eval record {rel}, so {job} v{version} can't go live", FIX_EVAL)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        refuse(f"the eval record {rel} can't be read ({type(e).__name__})", FIX_EVAL)
    if not isinstance(record, dict):
        refuse(f"the eval record {rel} isn't a JSON object", FIX_EVAL)
    if record.get("job") != job or record.get("version") != version:
        refuse(f"the eval record {rel} is for {record.get('job')!s} v{record.get('version')!s}", FIX_EVAL)

    settings = record.get("settings")
    if not isinstance(settings, dict):
        refuse(f"the eval record {rel} doesn't say its settings (model, temperature, tools)", FIX_EVAL)
    model, temperature, tools = settings.get("model"), settings.get("temperature"), settings.get("tools")
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        refuse(f"the eval record {rel} has no usable `settings.model`", FIX_EVAL)
    if (
        not isinstance(temperature, int | float)
        or isinstance(temperature, bool)
        or not math.isfinite(temperature)
        or not 0 <= temperature <= 2
    ):
        refuse(f"the eval record {rel} has no usable `settings.temperature` (a number from 0 to 2)", FIX_EVAL)
    if not isinstance(tools, list) or not all(isinstance(t, str) and TOOL.fullmatch(t) for t in tools):
        refuse(f"the eval record {rel} has no usable `settings.tools` (a list of tool names)", FIX_EVAL)

    want = record.get("prompt_sha256")
    if not isinstance(want, str) or not SHA256.fullmatch(want):
        refuse(f"the eval record {rel} doesn't say which prompt it ran on (`prompt_sha256`)", FIX_EVAL)
    if hashlib.sha256(prompt.read_bytes()).hexdigest() != want:
        refuse(
            f"the eval record {rel} ran on a different prompt: v{version}.md changed after its eval",
            "run the evals again on the prompt as it is now, then run this again",
        )

    runs = _count(record, "runs_per_case", 1)
    if runs < MIN_RUNS:
        refuse(f"the eval ran each case {runs} time(s); going live needs at least {MIN_RUNS}", FIX_EVAL)
    cases = _count(record, "cases", 1)
    passed = _count(record, "passed", 0)
    safety_failed = _count(record, "safety_failed", 0)
    if safety_failed:
        refuse(f"{safety_failed} safety case(s) failed, so {job} v{version} never goes live", FIX_EVAL)
    if passed != cases:
        refuse(f"{passed} of {cases} cases passed; going live needs all of them", FIX_EVAL)
    kind = record.get("kind")
    if kind not in ("auto", "manual"):
        refuse(f"the eval record's `kind` must be auto or manual, not {kind!s}", FIX_EVAL)
    if kind == "manual":
        evidence = record.get("evidence")
        fix = "put the evidence (inputs, outputs, who checked) in a folder under docs/research/, then run this again"
        ok = isinstance(evidence, str) and EVIDENCE.fullmatch(evidence.rstrip("/")) and ".." not in evidence.split("/")
        folder = root / evidence if ok and isinstance(evidence, str) else None
        if folder is None or folder.is_symlink() or not folder.is_dir():
            refuse(f"a manual eval needs its evidence folder under docs/research/, and {evidence!s} isn't one", fix)
        if not any(f.is_file() and not f.is_symlink() for f in folder.rglob("*")):
            refuse(f"the evidence folder {evidence} is empty", fix)
    return {"model": model, "temperature": temperature, "tools": list(tools)}


def _toml(value: Any) -> str:
    if isinstance(value, str):
        return json.dumps(value)  # checked to plain characters above, so this is a valid TOML string
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    return "[" + ", ".join(_toml(v) for v in value) + "]"


def write_live(root: Path, job: str, version: int, settings: dict[str, Any]) -> None:
    path = root / LIVE
    if path.is_symlink() or not path.is_file():
        refuse(f"{LIVE} is missing", FIX_RENDER)
    text = path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        refuse(f"{LIVE} isn't valid TOML ({e})", FIX_LIVE)
    jobs, saved = data.get("jobs", {}), data.get("settings", {})
    unknown = sorted(set(data) - {"jobs", "settings"})
    good_jobs = isinstance(jobs, dict) and all(JOB.fullmatch(k) and type(v) is int for k, v in jobs.items())
    good_saved = isinstance(saved, dict) and all(JOB.fullmatch(k) and isinstance(v, dict) for k, v in saved.items())
    if unknown or not good_jobs or not good_saved:
        refuse(f"{LIVE} holds entries this wrapper doesn't know", FIX_LIVE)
    jobs = {**jobs, job: version}
    saved = {**saved, job: settings}

    header = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        header.append(line)
    out = [*header, "[jobs]", *(f"{name} = {jobs[name]}" for name in sorted(jobs))]
    for name in sorted(saved):
        out += ["", f"[settings.{name}]", *(f"{key} = {_toml(saved[name][key])}" for key in sorted(saved[name]))]
    write_atomic(path, "\n".join(out) + "\n")


def main(argv: Sequence[str] | None = None, *, root: Path | None = None) -> int:
    with Use("prompt_live", argv, root) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        if not JOB.fullmatch(args.job):
            refuse(f"`{args.job}` isn't an AI job name", "use the job's name: lower-case letters, digits and _")
        if not VERSION.fullmatch(args.version):
            refuse(f"`{args.version}` isn't a prompt version", "pass the version number only, like 2")
        version = int(args.version)
        require_decision(use.root, args.decision, script_names("prompt_live"))
        prompt = use.root / AI / "prompts" / args.job / f"v{version}.md"
        if prompt.is_symlink() or not prompt.is_file():
            refuse(f"there's no prompt {AI}/prompts/{args.job}/v{version}.md", "write the prompt version first")
        settings = check_record(use.root, args.job, version, f"{AI}/evals/{args.job}/v{version}.json", prompt)
        write_live(use.root, args.job, version, settings)
        use.result = "live"
        print(f"{args.job} v{version} is live (model {settings['model']}), under decision {args.decision}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
