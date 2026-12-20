"""The log-shape check: an error logged inside an `except` block carries its traceback (section 05: R-LOGS).

Inside an `except` block (a function defined there runs later, so it isn't inside), a log call at
warning level or above must pass `exc_info=` (True, the exception, or `sys.exc_info()`), or be
`logger.exception(...)` (which must not turn it off with `exc_info=False`). A log call is any way of
writing one: `logger.error`, `logging.error`, `self.log.warning`, `logging.getLogger(__name__).error`,
`from logging import error`, `logger.log(logging.ERROR, ...)` (a level held in a variable isn't known,
so it isn't held to this).

The [[instance]] in tools/checks/log_shape.toml: `only_in` (globs; backend/**/*.py), `min_level`
(30, warning), `message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "log-shape"


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if not checklib.strings(instance.get("only_in"), f"{where}: only_in"):
        raise checklib.DataError(f'{where}: `only_in` names the files it checks. Fix: only_in = ["backend/**/*.py"].')
    level = instance.get("min_level")
    if not isinstance(level, int) or isinstance(level, bool):
        raise checklib.DataError(f"{where}: `min_level` is a logging level number (30 is warning). Fix: set it.")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return checklib.strings(instance["only_in"], "only_in")


def problems(text: str, min_level: int) -> list[tuple[int, str]]:
    """(line, what) for each log call in an except block that drops the traceback."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out = []
    for call in checklib.log_calls(tree):
        if not call.in_except:
            continue
        if call.method == "exception":
            if not checklib.carries_traceback(call.node) and any(k.arg == "exc_info" for k in call.node.keywords):
                out.append((call.node.lineno, "`exception(..., exc_info=False)` drops the traceback"))
            continue
        if call.level is not None and call.level >= min_level and not checklib.carries_traceback(call.node):
            out.append((call.node.lineno, f"`{call.method}(...)` in an except block without exc_info"))
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    for instance in instances:
        validate(instance)
        only = checklib.strings(instance["only_in"], "only_in")
        for rel in universe:
            if not checklib.matches(rel, only) or not (root / rel).is_file():
                continue
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            if "except" not in text:
                continue
            for line, what in problems(text, instance["min_level"]):
                found.append(Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", instance["fix"]))
    return found


EXAMPLES = {
    # the plain one, with the message built by %
    "percent": (
        "import logging\n\nlogger = logging.getLogger(__name__)\n\n\ndef planted():\n    try:\n        return 1 / 0\n"
        '    except ZeroDivisionError as e:\n        logger.error("planted %s", e)\n'
    ),
    # an f-string, through the logging module itself
    "fstring": (
        "import logging\n\n\ndef planted():\n    try:\n        return 1 / 0\n    except ZeroDivisionError as e:\n"
        '        logging.critical(f"planted {e}", extra={"why": str(e)})\n'
    ),
    # a logger kept on an object, at warning level
    "attribute": (
        "import logging\n\n\nclass Planted:\n    log = logging.getLogger(__name__)\n\n    def run(self):\n"
        "        try:\n            return 1 / 0\n        except ZeroDivisionError:\n"
        '            self.log.warning("planted")\n'
    ),
    # exception() with the traceback switched off
    "exception": (
        "import logging\n\nlogger = logging.getLogger(__name__)\n\n\ndef planted():\n    try:\n        return 1 / 0\n"
        '    except ZeroDivisionError:\n        logger.exception("planted", exc_info=False)\n'
    ),
    # the function imported under another name, and log() at error level
    "imported": (
        "import logging\nfrom logging import error as report\n\nlogger = logging.getLogger(__name__)\n\n\n"
        "def planted():\n    try:\n        return 1 / 0\n    except ZeroDivisionError:\n"
        '        report("planted")\n        logger.log(logging.ERROR, "planted")\n'
    ),
}


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """Each way of logging an error without its traceback, one file each, in core (every repo has it)."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    files = {f"backend/modules/core/{tag}_{name}.py": text for name, text in EXAMPLES.items()}
    only = checklib.strings(instance["only_in"], "only_in")
    outside = [path for path in files if not checklib.matches(path, only)]
    if outside:
        raise checklib.DataError(
            f"{instance['rule']}: the planted examples go in backend/modules/core, which only_in leaves out. "
            "Fix: let only_in cover backend/**/*.py."
        )
    return files
