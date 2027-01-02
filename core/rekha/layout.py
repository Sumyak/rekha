"""A stack's layout: where its code, modules and rule tests are, so that the tools in core/ name no stack's folders.

A pack says it in pack.toml's `[layout]` (a part adds its own in part.toml), and the render writes it into the repo
as `tools/stack.toml`, which every tool of core reads through `tools/stack.py`."""

from __future__ import annotations

import re
from typing import Any

from rekha.manifest import check_rel_path

LANGUAGES = {
    "python": ("py",),
    "typescript": ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"),
}
TEXTS = {"modules": "modules", "rule_tests": "tests/rules"}  # folders, and where they are if the pack doesn't say
LISTS = (
    "output",  # folders a build or a test run writes, which no check reads
    "generated",  # files something else writes, which no rule check reads
    "installed",  # folders of installed packages: a copy of the repo links to them
    "guards",  # the pack's own files that keep a rule: a hand edit of one is named
    "proxied",  # the addresses the front end's server hands to the API's
    "migrations",  # globs of the files that change the database, which never change once they are on main
    "tables",  # globs of the files that say which tables there are
    "shared",  # folders and files every module uses: a change in one is everyone's
)
# The stack's own commands, each an argv list run from the repo's top folder; one that isn't there isn't run.
RUN = (
    "migrate",  # bring this worktree's database up to date
    "seed",  # put the demo data in
    "schema",  # print the API's schema (OpenAPI, JSON)
    "serve",  # the API's server on $APP_WEB_PORT, as the browser tests start it, from the first side's folder
    "browser_database",  # empty the browser tests' own database, from the same folder
    "later",  # list the later actions that are stuck, as JSON
    # Inside the live image (Dockerfile), from its /app:
    "release",  # make the database ready for the version that is about to start; two at once wait in line
    "worker",  # run the background jobs
    "add_person",  # make a login, or give one a new password; takes --email, --role and --organisation
)
SAID = (
    "env",  # the one file that reads the environment
    "sign_in",  # the address of the sign-in endpoints, which parts/react/README.md describes
)
TABLES = ("browser_env",)  # variables the browser tests' servers always get, whatever the shell says
SIDE_KEYS = {"folder", "language", "code", "plant", "settings", "whole", "loaded"}
NAME = re.compile(r"[a-z][a-z0-9-]*")


class LayoutError(Exception):
    pass


def _texts(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise LayoutError(f'{where} must be a list of text. Fix: write it like {where} = ["a", "b"].')
    return list(value)


def read_layout(*tables: Any) -> dict[str, Any]:
    """One layout from a pack's table and then its parts': lists are joined, and the first one that says a text or a
    side is the one that counts."""
    out: dict[str, Any] = {"sides": {}, "run": {}} | {key: {} for key in TABLES} | {key: [] for key in LISTS}
    for table in tables:
        if not isinstance(table, dict):
            raise LayoutError("must be a table. Fix: write [layout].")
        if extra := sorted(set(table) - {*TEXTS, *LISTS, *SAID, *TABLES, "sides", "run"}):
            raise LayoutError(f"has unknown key {', '.join(extra)}. Fix: remove it, or add it to rekha/layout.py.")
        for key in TEXTS:
            if key in table:
                out.setdefault(key, _folder(table[key], key))
        for key in LISTS:
            out[key] += [v for v in _texts(table.get(key, []), key) if v not in out[key]]
        for key in TABLES:
            out[key] = {k: str(v) for k, v in table.get(key, {}).items()} | out[key]
        for key in SAID:
            if key in table:
                out.setdefault(key, str(table[key]))
        for name, argv in table.get("run", {}).items():
            if name not in RUN:
                raise LayoutError(f"run.{name} isn't one of {', '.join(RUN)}. Fix: use one of them.")
            out["run"].setdefault(name, _texts(argv, f"run.{name}"))
        sides = table.get("sides", {})
        if not isinstance(sides, dict):
            raise LayoutError("sides must be tables. Fix: write [layout.sides.<name>].")
        for name, side in sides.items():
            out["sides"].setdefault(name, _side(name, side))
    texts = {key: out.get(key, default) for key, default in TEXTS.items()} | {key: out.get(key, "") for key in SAID}
    return texts | {key: out[key] for key in (*LISTS, *TABLES, "run", "sides")}


def _pattern(value: Any, where: str) -> str:
    try:
        re.compile(value)
    except (TypeError, re.error) as e:
        raise LayoutError(f"{where} must be a pattern ({e}). Fix: correct it.") from None
    return str(value)


def _folder(value: Any, where: str) -> str:
    try:
        return check_rel_path(value)
    except (TypeError, ValueError) as e:
        raise LayoutError(f"{where} must be a folder of the repo ({e}). Fix: correct it.") from None


def _side(name: str, side: Any) -> dict[str, Any]:
    where = f"sides.{name}"
    if not NAME.fullmatch(name) or not isinstance(side, dict) or not {"folder", "language"} <= set(side) <= SIDE_KEYS:
        raise LayoutError(
            f"{where} needs folder and language, and takes {', '.join(sorted(SIDE_KEYS))}. Fix: correct it."
        )
    if side["language"] not in LANGUAGES:
        raise LayoutError(f"{where}.language isn't one of {', '.join(LANGUAGES)}. Fix: use one of them.")
    folder = _folder(side["folder"], f"{where}.folder")
    endings = LANGUAGES[side["language"]]
    code = _texts(side.get("code", [f"{folder}/**/*.{e}" for e in endings]), f"{where}.code")
    return {
        "folder": folder,
        "language": side["language"],
        "code": code,
        "plant": side.get("plant", code[0]),  # where a planted example goes
        "settings": _texts(side.get("settings", []), f"{where}.settings"),  # where settings are read
        # For `make cleanup`, patterns of files: one the app gets at by itself, all of it or by loading it.
        "whole": _pattern(side.get("whole", ""), f"{where}.whole"),
        "loaded": _pattern(side.get("loaded", ""), f"{where}.loaded"),
    }
