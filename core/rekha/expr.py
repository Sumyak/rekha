"""Small expressions in Rekha's data files (`when`, `for_each`, `params_expr`).

They use the same sandboxed Jinja compiler as the templates, with undefined names as errors.
They read only the namespace they're given: never files, the clock or the network.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import Any

from jinja2 import TemplateSyntaxError, Undefined, UndefinedError
from jinja2.exceptions import SecurityError

from rekha.templating import make_env


class ExprError(Exception):
    pass


@functools.cache
def _compile(source: str) -> Callable[..., Any]:
    try:
        return make_env().compile_expression(source, undefined_to_none=False)
    except TemplateSyntaxError as e:
        raise ExprError(f"`{source}` isn't a valid expression: {e.message}") from None


def evaluate(source: str, namespace: Mapping[str, Any]) -> Any:
    """The value of `source` in `namespace`; any undefined name or attribute is an ExprError."""
    if not isinstance(source, str):
        raise ExprError(f"An expression must be text, not {source!r}.")
    fn = _compile(source)
    try:
        value = fn(**namespace)
        if isinstance(value, Undefined):
            bool(value)  # a StrictUndefined raises here, naming what's missing
            raise ExprError(f"`{source}` is undefined.")
    except (UndefinedError, SecurityError) as e:
        raise ExprError(f"`{source}`: {e.message}") from None
    except TypeError as e:
        raise ExprError(f"`{source}`: {e}") from None
    return value


def truth(source: str, namespace: Mapping[str, Any]) -> bool:
    try:
        return bool(evaluate(source, namespace))
    except UndefinedError as e:
        raise ExprError(f"`{source}`: {e.message}") from None
