"""The two readings of a web address agree (R080): `tools/rules.py` decides which half of the repo a never's check
looks at, and `tools/checks/never_patterns.py` what it looks for. Both ship to the repo, where neither can lean on
the other's folder."""

from __future__ import annotations

import pytest

from rekha import ROOT
from rekha.nevers import pack_check
from rekha.pack import load_pack
from rekha.shared import rules_tool
from tests.checks.never_cases import BACKEND, FRONTEND

MORE = (
    "graph.example.com. //x.test .example.com mailto:a@example.com a@example.com https://u:p@x.test/a?b#c "
    "modules.ai settings.in os.in chart.js paysdk.Charge.create 1.5 10.0.0.5 localhost localhost:8000 "
    "http://localhost PAY_KEY @pay/client pay-client graph.example.com/v1/* *.gateway.zone `x.example` x"
).split() + ["call https://x.test/a now", "two words", "", '"', "x.com y.com", "“graph.example.com”"]


@pytest.mark.parametrize("pattern", [*(c.pattern for c in BACKEND + FRONTEND), *MORE])
def test_rules_and_the_check_agree_on_what_is_an_address(pattern):
    check = pack_check(load_pack(ROOT, "django-react"), "banned-api")
    assert check is not None
    assert rules_tool().web_address(pattern) == check.never_patterns.read(pattern).sure


def test_the_endings_are_one_list():
    check = pack_check(load_pack(ROOT, "django-react"), "banned-api")
    assert check is not None
    assert rules_tool().WEB_ENDINGS == check.never_patterns.ENDINGS
    assert {"com", "io", "in"} <= rules_tool().WEB_ENDINGS
