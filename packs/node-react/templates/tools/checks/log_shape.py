"""The log-shape check: an error logged inside a `catch` carries its stack (section 05: R-LOGS).

Inside a `catch` block, or a function given to `.catch(...)` (a function defined there runs later, so it isn't inside),
a log call at warning level or above is given the error as `err`: `log.error({ err: error, orderId }, "The refund
failed")`. A log call is `.warn`, `.error` or `.fatal` of something named `log`, `logger` or ending so (`request.log`).

The [[instance]] in tools/checks/log_shape.toml: `only_in` (globs), `message`, `fix`. Written by Rekha; standard library
only, plus the repo's own TypeScript."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import checklib
import tsfacts
from report import Violation

CAPABILITY = "log-shape"
LEVELS = ("warn", "error", "fatal")
LOGGER = re.compile(r"(?i)(?:^|\.|_)\w*log(?:ger)?$")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if not checklib.strings(instance.get("only_in"), f"{where}: only_in"):
        raise checklib.DataError(f'{where}: `only_in` names the files it checks. Fix: only_in = ["backend/**/*.ts"].')


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return checklib.strings(instance["only_in"], "only_in")


def logs(call: dict[str, Any], levels: tuple[str, ...]) -> bool:
    return call["method"] in levels and LOGGER.search(call["callee"].rpartition(".")[0].rstrip("?")) is not None


def carries(call: dict[str, Any]) -> bool:
    """Whether the first argument holds the error as `err`; fields spread in from elsewhere may hold it."""
    first = call["args"][0] if call["args"] else {}
    return "object" in first and ("err" in first["object"] or bool(first["spreads"]))


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    for instance in instances:
        only = targets(instance)
        for rel, facts in tsfacts.read(root, [f for f in universe if checklib.matches(f, only)]).items():
            for call in facts["calls"]:
                if call.get("caught") is not None and logs(call, LEVELS) and not carries(call):
                    what = f"{instance['message']}: `{call['callee']}(...)` in a catch without `err`"
                    found.append(Violation(instance["rule"], rel, call["line"], what, instance["fix"]))
    return found


LOG = 'import { log } from "#modules/core/api.ts";\n\n'
EXAMPLES = {
    "text": LOG + "export function planted(work: () => void): void {\n  try {\n    work();\n  } catch (error) {\n"
    "    log.error(`planted ${String(error)}`);\n  }\n}\n",
    "fields": LOG + "export function planted(work: () => void): void {\n  try {\n    work();\n  } catch (error) {\n"
    '    log.warn({ why: String(error) }, "planted");\n  }\n}\n',
    "promise": LOG + 'export const planted = (work: Promise<void>) => work.catch(() => log.fatal("planted"));\n',
    "request": "export function planted(request: { log: { error: (said: string) => void } }, work: () => void): void {\n"  # noqa: E501
    '  try {\n    work();\n  } catch {\n    request.log.error("planted");\n  }\n}\n',
}  # fmt: skip


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """Each way of logging an error without its stack, one file each, in core (every repo has it)."""
    only = targets(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    files = {f"{tsfacts.CORE}/{tag}_{name}.ts": text for name, text in EXAMPLES.items()}
    if any(not checklib.matches(path, only) for path in files):
        raise checklib.DataError(
            f"{instance['rule']}: only_in leaves out {tsfacts.CORE}. Fix: let it cover the backend."
        )
    return files
