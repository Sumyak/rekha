"""The log filter masks email addresses and phone numbers wherever a log line carries them (R-PII)."""

import logging
import sys

import pytest

from modules.core.logging import RedactingFilter, mask

EMAIL = "shop.buyer@example.test"
PHONE = "+1 415 555 0134"  # the 555 range: made up, like every value in tests


def record(msg: str, *args: object, **extra: object) -> logging.LogRecord:
    made = logging.LogRecord("modules.orders", logging.ERROR, __file__, 1, msg, args or None, None)
    for key, value in extra.items():
        setattr(made, key, value)
    return made


def shown(made: logging.LogRecord, form: str = "%(message)s") -> str:
    """The line a handler with the filter writes."""
    assert RedactingFilter().filter(made) is True  # it masks; it never drops a line
    return logging.Formatter(form).format(made)


@pytest.mark.parametrize(
    ("msg", "args"),
    [
        (f"sent to {EMAIL} and {PHONE}", ()),
        ("sent to %s and %s", (EMAIL, PHONE)),
        ("sent to %(email)s and %(phone)s", ({"email": EMAIL, "phone": PHONE},)),
    ],
)
def test_redacting_filter_masks_email_and_phone_in_message_and_args(msg, args):
    line = shown(record(msg, *args))
    assert line == "sent to [email] and [phone]"


def test_extra_values_and_the_traceback_are_masked_too():
    try:
        raise ValueError(f"no account for {EMAIL}")
    except ValueError:
        made = record("lookup failed", buyer=PHONE)
        made.exc_info = sys.exc_info()
    line = shown(made, "%(message)s %(buyer)s")
    assert EMAIL not in line and PHONE not in line
    assert "[phone]" in line and "no account for [email]" in line


def test_values_inside_an_extra_dict_or_list_are_masked():
    made = record("lookup failed", buyer={"email": EMAIL, "phones": [PHONE, 7]}, tried=(EMAIL,))
    line = shown(made, "%(message)s %(buyer)s %(tried)s")
    assert EMAIL not in line and PHONE not in line
    assert line == "lookup failed {'email': '[email]', 'phones': ['[phone]', 7]} ('[email]',)"


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        # as a web address carries it
        ("GET /api/orders?email=shop.buyer%40example.test HTTP/1.1", "GET /api/orders?email=[email] HTTP/1.1"),
        ("GET /api/orders?email=shop.buyer%2540example.test", "GET /api/orders?email=[email]"),
        ("to Shop Buyer <shop.buyer@example.test>", "to Shop Buyer <[email]>"),
        ("to mailto:shop.buyer@example.test.", "to mailto:[email]."),
        # letters beyond a to z
        ("to b\u00fcyer@example.test", "to [email]"),
        ("to shop.buyer@b\u00fccher.example", "to [email]"),
    ],
)
def test_an_email_address_is_masked_however_it_is_written(text, masked):
    assert mask(text) == masked


@pytest.mark.parametrize("text", ["on 2026-12-14 at 10:30:00", "order 1234567", "from 192.168.100.200", "v1.22.333"])
def test_dates_times_ids_and_addresses_are_left_alone(text):
    assert mask(text) == text


@pytest.mark.parametrize("text", [f"Hello\\n{PHONE}", "call\\t98765 43210", "\\r\\n9876543210\\n"])
def test_a_phone_number_after_a_line_break_that_json_wrote_is_masked(text):
    assert "[phone]" in mask(text) and "43210" not in mask(text) and "0134" not in mask(text)


def test_every_log_handler_masks():
    """Django has configured logging from settings.LOGGING: each handler that writes has the filter."""
    loggers = [logging.getLogger(), *(logging.getLogger(name) for name in list(logging.root.manager.loggerDict))]
    unmasked = sorted(
        f"{lg.name or 'root'}: {type(h).__name__}"
        for lg in loggers
        for h in lg.handlers
        if not isinstance(h, logging.NullHandler)
        and not type(h).__module__.startswith("_pytest")
        and not any(isinstance(f, RedactingFilter) for f in h.filters)
    )
    assert not unmasked, f"these handlers write unmasked lines: {unmasked}. Fix: add the redact filter in LOGGING."
