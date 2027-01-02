"""Personal data out of the logs: every log handler masks email addresses and phone numbers (R-PII).

config/settings/base.py puts `RedactingFilter` on each handler in LOGGING, so a line is masked
however it was written: in the message, its arguments, the traceback, or `extra=` values (text,
and the text inside a dict or list). Log an id (the row's pk) rather than a person's details; this
filter is the net under that, not the plan: it can't know a name or a street address when it sees one.

    mask("write to someone@example.test")  ->  "write to [email]"
"""

import logging
import re

# The @ may be written as a web address carries it (%40, or %2540 when encoded twice), and the letters
# may be any alphabet's.
EMAIL = re.compile(r"(?<![\w.%+-])(?:(?!%(?:25)?40)[\w.%+-])+(?:@|%(?:25)?40)(?:[\w-]+\.)+[^\W\d_]{2,}", re.IGNORECASE)
# +44 20 7946 0958, (415) 867-5309, 98765 43210, 9876543210. Dates (2026-12-14), times and IP
# addresses don't match: too few digits, or more groups than a phone number has.
PHONE = re.compile(
    r"(?:(?<![\w.+-])|(?<=\\[nrt]))(?<!\d[ .-])"  # also after a line break that JSON wrote as \n
    r"(?:\+\d[\d ().-]{6,20}\d|(?:\(\d{2,5}\)\s?|\d{2,5}[ .-])\d{2,5}(?:[ .-]\d{2,5})?|\d{9,12})"
    r"(?![\w])(?![ .-]\d)"
)
# A record's own attributes; anything else on it came from `extra=`.
STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


def mask(text: str) -> str:
    """`text` with each email address and phone number replaced by [email] or [phone]."""
    return PHONE.sub(_phone, EMAIL.sub("[email]", text))


def _phone(found: re.Match[str]) -> str:
    return "[phone]" if 9 <= sum(c.isdigit() for c in found.group(0)) <= 15 else found.group(0)


class RedactingFilter(logging.Filter):
    """Masks the whole line before any handler writes it. Never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # arguments that don't fit the message: keep both, masked
            message = f"{record.msg} {record.args!r}"
        record.msg, record.args = mask(message), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = mask(record.exc_text)
        if record.stack_info:
            record.stack_info = mask(record.stack_info)
        for key, value in list(vars(record).items()):
            if key not in STANDARD:
                setattr(record, key, _masked(value))
        return True


def _masked(value: object, depth: int = 0) -> object:
    """An `extra=` value with its text masked, and the text inside a dict, list, tuple or set."""
    if isinstance(value, str):
        return mask(value)
    if depth > 5:
        return value
    if isinstance(value, dict):
        return {_masked(k, depth + 1): _masked(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset) and type(value) in (list, tuple, set, frozenset):
        return type(value)(_masked(v, depth + 1) for v in value)
    return value
