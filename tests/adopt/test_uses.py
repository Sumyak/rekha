"""uses.py: where a file of any language uses a name."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[2] / "core/adopt/checks/uses.py"
spec = importlib.util.spec_from_file_location("existing_uses", FILE)
assert spec and spec.loader
uses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uses)


@pytest.mark.parametrize(
    ("path", "name", "text", "lines"),
    [
        ("a.ts", "gateway.refund", "gateway.refund(1)", [1]),
        ("a.ts", "gateway.refund", "this.gateway\n  ?.refund(1)", [2]),
        ("a.ts", "gateway.refund", "gateway!.refund<Money>(1)", [1]),
        ("a.ts", "gateway.refund", "mygateway.refund(1); gateway.refunds()", []),
        ("a.ts", "gateway.refund", "// gateway.refund\n/* a\n gateway.refund */\nx('//', gateway.refund)", [4]),
        ("a.ts", "gateway.refund", "`${gateway.refund}` // gateway.refund", [1]),
        ("a.ts", "stripe", "import S from 'stripe';\nimport x from 'stripe-js'", [1]),
        ("a.ts", "@acme/pay", "import S from '@acme/pay'", [1]),
        ("a.tsx", "api.pay.example", "fetch('https://api.pay.example/v1')", [1]),
        ("a.ts", "sendEmail()", "sendEmail;\nsendEmail (x)", [2]),
        ("a.py", "payments.refund", "from payments import refund as back\n\nback()", [1, 3]),
        ("a.py", "payments.refund", "import payments as p\n\np.refund()", [3]),
        ("a.py", "django.core.mail.send_mail", "from django.core import mail\n\nmail.send_mail()", [3]),
        ("a.py", "django.core.mail.send_mail", "from django.core.mail import (\n    get,\n    send_mail,\n)", [3]),
        ("a.py", "hard_delete", '"""hard_delete"""\n\n\ndef f(x):\n    x.hard_delete()  # hard_delete', [5]),
        ("a.py", "hard_delete", "def f(:\n    hard_delete", [2]),
        ("a.py", "PAY_KEY", "import os\nos.environ['PAY_KEY']", [2]),
        ("a.py", "payments.refund", "from payments import charge\n\ncharge.refund()", []),
        ("a.rb", "Pay::Refund", "Pay::Refund.create # no", [1]),
        ("a.go", "pay.Refund", "pay.Refund(ctx) // pay.Refund", [1]),
        ("a.ts", "gateway.refund", "import {\n  x,\n  refund as r,\n} from '../payments/gateway';\nr(1)", [3]),
        ("a.vue", "gateway.refund", "<script>\nimport * as gw from '@/gateway'\ngw.refund(1)", [3]),
        ("a.js", "gateway.refund", "const { refund } = require('./gateway')", [1]),
        ("a.js", "gateway.refund", "const { refund } = gateway;\nconst { b } = other;", [1]),
        ("a.ts", "gateway.refund", "import { refund } from './other';\nimport { pay } from './gateway'", []),
        ("a.go", "gateway.Refund", 'import gw "app/gateway"\n\nvar a = gw.Refund(1)', [3]),
        ("a.rb", "gateway.refund", "gateway&.refund", [1]),
        ("a.ts", "gateway.refund", "url.replace(/\\/*$/, '');\ngateway.refund(1)", [2]),
        ("a.tsx", "gateway.refund", "<p>any image/* or https://x.example</p>;\ngateway.refund(1)", [2]),
        ("a.yml", "api.pay.example", "# api.pay.example\nurl: https://api.pay.example/v1", [2]),
        ("Dockerfile", "PAY_KEY", "ENV PAY_KEY=x", [1]),
        ("a.sql", "audit_log", "-- audit_log\nDELETE FROM audit_log;", [2]),
    ],
)
def test_uses(path: str, name: str, text: str, lines: list[int]) -> None:
    assert uses.uses(path, text, name) == lines


def test_which_files_are_read_for_a_name() -> None:
    assert uses.reads("a.ts", "refund") and uses.reads("config/a.yml", "PAY_KEY") and uses.reads("bin/pay", "a.b")
    assert not uses.reads("locales/en.json", "refund") and not uses.reads("README.md", "PAY_KEY")
    assert not uses.reads("package-lock.json", "pay-sdk")
