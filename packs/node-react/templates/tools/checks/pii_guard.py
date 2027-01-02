"""The pii-guard check: no personal data in logs, fixtures or prompts (section 05: R-PII and the owner's "never log or
send personal data" rules).

Two scans, by the instance's `places`:
- `fixtures` and `prompts`: the text of test files, seed data, prompts and research notes is searched for real-looking
  values of each of `kinds` (personal_data.py says which values pass as made up). The value found is never printed.
- `logs` and `prompts`: the backend's code (tests and seed data aside) is read for a personal field (`fields`:
  `user.email`, `phoneNumber`, `{ address }`) reaching a log call, `console`, a stream's `write` or an error's text (it
  ends up in the logs), or, for `prompts`, a call into #modules/ai/api.ts. A value kept under another name in the same
  function (`const who = user.email`) is followed. A field passed through a function named like mask, redact or hash is
  taken as masked, and a yes or no about it isn't the value.
  For `logs` also a whole record: `log.info({ user })`, `{ ...user }`, `JSON.stringify(user)`, `request.body`.
What it can't see: a value passed through a function of your own. `texts` are the owner's own words to keep out.

At run time modules/core/logging.ts masks email addresses and phone numbers in every log line; this keeps them out of
the code in the first place. The [[instance]] in tools/checks/pii_guard.toml: `places`, `kinds`, `fields`, `texts`, and
the globs `code`, `fixtures`, `prompts`; `message`, `fix`. Written by Rekha; standard library only, plus the repo's own
TypeScript."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import checklib
import personal_data
import tsfacts
from log_shape import logs as is_log
from personal_data import MASKED, PEOPLE, is_field, looked_for, targets, validate, values, words
from report import Violation

__all__ = ["CAPABILITY", "check", "looked_for", "never_problem", "planted", "targets", "validate"]

CAPABILITY = personal_data.CAPABILITY
AI = f"{tsfacts.MODULES}/ai/api.ts"
LEVELS = ("trace", "debug", "info", "warn", "error", "fatal")
PRINTS = re.compile(r"console\.\w+|process\.(?:stdout|stderr)\.write|process\.emitWarning")
REQUEST = ("body", "headers", "cookies", "query", "raw")
# What gives back the text it was given, so a value kept from it is still the value.
CARRIERS = re.compile(
    r"(?:^|\.)(?:String|toString|toLowerCase|toUpperCase|trim|trimEnd|trimStart|normalize|slice|substring|replace|replaceAll"
    r"|split|join|concat|padEnd|padStart|stringify|get|map|flatMap|at)$"
)


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def field_in(path: str, fields: list[str], kept: dict[str, str]) -> str | None:
    """The personal field that `user.email` or `phoneNumber` is, or a name that keeps one."""
    if path in kept:
        return kept[path]
    # users[0].email is users.0.email
    *before, last = [snake(each) for each in path.split(".") if not each.isdigit()] or [""]
    if re.match(r"(?:is|has|no)_", last):
        return None
    return is_field(last, fields) or (is_field(f"{before[-1]}.{last}", fields) if before else None)


def personal(value: dict[str, Any], fields: list[str], kept: dict[str, str], text_only: bool = False) -> str | None:
    """The first personal field inside `value`. `text_only`: a call counts only when it gives back the text it was
    given, so `const user = await find(email)` doesn't make `user` personal."""
    if "name" in value or "path" in value:
        return field_in(value.get("path") or value["name"], fields, kept)
    if "call" in value:
        callee = value["call"].replace("?.", ".").replace("!", "")
        on, _, method = callee.rpartition(".")
        if MASKED.search(method) or (text_only and not CARRIERS.search(callee)):
            return None
        if re.fullmatch(r"[\w$.]+", on) and (found := field_in(on, fields, kept)):
            return found  # user.email.toLowerCase()
        if method == "get" and value["args"] and (found := field_in(value["args"][0].get("text", ""), fields, kept)):
            return found
        if "call" in value.get("on", {}) and CARRIERS.search(callee) and (found := personal(value["on"], fields, kept)):
            return found  # users.map((user) => user.email).join(", ")
        gives = [each["gives"] for each in value["args"] if each.get("gives")] if method in ("map", "flatMap") else []
        return _first([*value["args"], *gives], fields, kept, text_only)
    if "object" in value:
        for key, each in value["object"].items():
            shown = not ("call" in each and MASKED.search(each["call"])) and not {"test", "bool", "number"} & set(each)
            if shown and (found := field_in(key, fields, {})):
                return found
        return _first([*value["object"].values(), *value["spreads"]], fields, kept, text_only)
    inner = [v for key in ("list", "parts", "holes") for v in value.get(key, [])]
    return _first(inner + ([value["spread"]] if "spread" in value else []), fields, kept, text_only)


def _first(parts: list[dict[str, Any]], fields: list[str], kept: dict[str, str], text_only: bool) -> str | None:
    return next((found for part in parts if (found := personal(part, fields, kept, text_only))), None)


def whole(value: dict[str, Any]) -> str | None:
    """How `value` writes out a whole record (`{ user }`, `{ ...row }`, `request.body`), or None."""
    path = value.get("path") or value.get("name") or ""
    *before, last = [part for part in path.split(".") if not part.isdigit()] or [""]
    if before and before[-1] in ("request", "req") and last in REQUEST:
        return path
    if last and snake(last).rpartition("_")[2] in PEOPLE:
        return path
    if "call" in value:
        plain = value["call"] in ("JSON.stringify", "inspect", "util.inspect") and value["args"]
        given = value["args"][0] if plain else {}
        return f"{value['call']}({given.get('name') or given.get('path')})" if {"name", "path"} & set(given) else None
    if "object" in value:
        spread = next((s.get("name") or s.get("path") for s in value["spreads"] if {"name", "path"} & set(s)), None)
        return f"...{spread}" if spread else next((w for v in value["object"].values() if (w := whole(v))), None)
    return next((w for key in ("parts", "holes", "list") for v in value.get(key, []) if (w := whole(v))), None)


def kept_by(facts: tsfacts.Facts, inside: list[int], fields: list[str]) -> dict[str, str]:
    """The names a personal value is kept under where a call is: `const who = user.email`."""
    kept: dict[str, str] = {}
    near = [b for b in facts["binds"] if b["inside"] == 0 or b["inside"] in inside]
    for _ in range(4):  # a value passed from name to name
        before = len(kept)
        for bind in near:
            if bind["name"] not in kept and (found := personal(bind["value"], fields, kept, text_only=True)):
                kept[bind["name"]] = found
        if len(kept) == before:
            break
    return kept


def sinks(rel: str, facts: tsfacts.Facts, places: list[str]) -> Iterator[tuple[dict[str, Any], str]]:
    for call in facts["calls"]:
        error = call["made"] and (call["thrown"] or re.search(r"(?:Error|Refused|Permanent)$", call["callee"]))
        if "logs" in places and (is_log(call, LEVELS) or PRINTS.fullmatch(call["callee"])):
            yield call, "a log line"
        elif "logs" in places and (error or call["callee"].endswith("log.child")):
            yield call, "an error message" if error else "a log line"
        elif "prompts" in places and tsfacts.origin(rel, facts, call["callee"])[0] == AI:
            yield call, "a prompt (#modules/ai/api.ts)"


def _problems(
    root: Path, files: list[str], places: list[str], fields: list[str], kinds: list[str], texts: list[str]
) -> dict[str, list[tuple[int, str]]]:
    """{path: [(line, what)]} for personal data reaching a log line, an error message or a prompt."""
    out: dict[str, list[tuple[int, str]]] = {}
    for rel, facts in tsfacts.read(root, files).items():
        found = out.setdefault(rel, [])
        for call, where in sinks(rel, facts, places):
            kept = kept_by(facts, call["inside"], fields) if fields else {}
            args = call["args"]
            if fields and (field := _first(args, fields, kept, False)):
                found.append((call["line"], f"the personal field `{field}` goes into {where}"))
            elif fields and where == "a log line" and (record := next((w for a in args if (w := whole(a))), None)):
                what = f"a whole record (`{record}`) goes into {where}, with every personal field it holds"
                found.append((call["line"], what))
            else:
                written = [v["text"] for v in tsfacts.walk(args) if "text" in v]
                written += [part for v in tsfacts.walk(args) for part in v.get("template", [])]
                hit = next((h for text in written for h in [*values(text, kinds), *words(text, texts)]), None)
                if hit:
                    found.append((call["line"], f"{hit[1]} is written into {where}"))
    return out


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _camel(use: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda m: m[1].upper(), use)


def _logs(who: str, use: str | None, value: str | None) -> str:
    given = f"{{ to: {_camel(use)} }}, " if use else ""
    said = _quoted("planted" if use else f"sent to {value}")
    return (
        'import { log } from "#modules/core/api.ts";\n\n'
        f"export const planted = ({_camel(who)}: Record<string, string>): void => {{\n  log.info({given}{said});\n}};\n"
    )


def _raises(who: str, use: str | None, value: str | None) -> str:
    said = f"`Nothing for ${{{_camel(use)}}}`" if use else _quoted(f"sent to {value}")
    return (
        f"export const planted = ({_camel(who)}: Record<string, string>): never => {{\n"
        f"  throw new Error({said});\n}};\n"
    )


def _asks_ai(who: str, use: str) -> str:
    return (
        'import { run } from "#modules/ai/api.ts";\n\n'
        f'export const planted = ({_camel(who)}: Record<string, string>) => run("planted", {{ text: {_camel(use)} }});\n'  # noqa: E501
    )


CODE = personal_data.Code(
    endings=(".ts",),
    not_code=("**/tests/**", "**/*.test.ts", "backend/seed.ts"),
    ai_module=AI,
    problems=_problems,
    text_problems=None,  # only an installed repo has the TypeScript that reads it
    logs=_logs,
    raises=_raises,
    asks_ai=_asks_ai,
    fixture=lambda value: f"export const planted = {_quoted(value)};\n",
)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    return personal_data.check(instances, files, root, CODE)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    return personal_data.planted(instance, n, root, CODE)


def never_problem(never: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    """At the interview (Rekha runs this; R080)."""
    return personal_data.never_problem(never, CODE)
