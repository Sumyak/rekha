"""Plan 03 T4: the backend test rules. R-LOGS (log-shape), R-PII (pii-guard and the log filter), R-RULES
(rule-test, with the docs/rules.md parser) and R-MAP (doc-fresh). The checks are stdlib-only, so most
tests run the rendered repo's runner with Rekha's Python; the sample tests run the planted tests and
the log filter's tests inside installed repos."""

from __future__ import annotations

import datetime
import json
import re
import shutil
import tomllib
from pathlib import Path

import pytest

from rekha.render import render
from tests.checks import helpers
from tests.checks.helpers import copy_of, in_repo, planted_test, planting, pytest_in, run_checks
from tests.pack.conftest import load_tool, render_variant

CAPABILITY = {"R-LOGS": "log-shape", "R-PII": "pii-guard", "R-RULES": "rule-test", "R-MAP": "doc-fresh"}
RULES = {"full-high": ["R-LOGS", "R-PII", "R-RULES", "R-MAP"], "min-low": ["R-RULES", "R-MAP"]}


def instances(repo: Path, capability: str) -> list[dict]:
    path = repo / f"tools/checks/{capability.replace('-', '_')}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def broken(done, rule: str) -> list[str]:
    """The `<rule> broken in <path[:line]>` places a run printed for one rule."""
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


# --- the data files and the planted tests -------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_each_rule_has_its_instance_and_its_planted_test(rendered, profile):
    repo = rendered(profile)
    for rule, capability in CAPABILITY.items():
        mine = [i for i in instances(repo, capability) if i["rule"] == rule]
        planted = repo / f"backend/tests/rules/planted/{slug(rule)}.py"
        if rule in RULES[profile]:
            assert mine and all(i["fix"] and i["message"] for i in mine), rule
            assert planted.read_text() == planted_test(capability, rule), rule
        else:
            assert not mine and not planted.exists(), rule


def test_full_high_data(rendered):
    repo = rendered("full-high")
    [logs] = instances(repo, "log-shape")
    assert (logs["only_in"], logs["min_level"]) == (["backend/**/*.py"], 30)
    [pii] = instances(repo, "pii-guard")
    assert pii["places"] == ["logs", "fixtures", "prompts"] and pii["kinds"] == ["email", "phone", "id-number"]
    assert {"email", "phone_number", "date_of_birth", "address"} <= set(pii["fields"])
    assert "backend/modules/ai/prompts/**" in pii["prompts"] and "frontend/e2e/**" in pii["fixtures"]
    assert [(i["rule"], i.get("kind"), i.get("module")) for i in instances(repo, "rule-test")] == [
        ("R-RULES", "registry", None),
        ("R-NEVER-3", None, "orders"),  # pending until its table test is written, so not checked on its own
    ]
    # 08-T3: three doc-fresh instances, one per kind (was one, with no kind)
    docs, fresh, refs = instances(repo, "doc-fresh")
    assert [docs["kind"], fresh["kind"], refs["kind"]] == ["agents", "render-fresh", "references"]
    assert (docs["max_lines"], docs["days"]) == (100, 90)


def test_r_pii_absent_when_b2_is_none(tmp_path):
    repo = render_variant(tmp_path, "no-b2", lambda d: d["answers"].update(B2=[]), profile="full-high")
    assert not (repo / "tools/checks/pii_guard.toml").exists()
    assert not (repo / "backend/tests/rules/planted/r_pii.py").exists()
    assert "### R-PII:" not in (repo / "docs/rules.md").read_text()
    assert (repo / "backend/modules/core/logging.py").is_file()  # the log filter is there whatever B2 says


def test_r_pii_looks_for_what_b2_names(tmp_path):
    repo = render_variant(tmp_path, "pay", lambda d: d["answers"].update(B2=["payments"]), profile="min-low")
    [pii] = instances(repo, "pii-guard")
    assert pii["kinds"] == ["card"] and "card_number" in pii["fields"]
    assert pii["places"] == ["logs", "fixtures"]  # no AI module, so no prompts


def test_a_pii_guard_never_gets_its_own_instance(tmp_path):
    never = {
        "id": "R-NEVER-5",
        "text": "Never put phone numbers in logs",
        "capability": "pii-guard",
        "params": {"patterns": ["phone numbers", "loyalty_code", "Secret Shopper"], "places": ["logs"]},
    }
    repo = render_variant(tmp_path, "never", lambda d: d["nevers"].append(never), profile="full-high")
    mine = [i for i in instances(repo, "pii-guard") if i["rule"] == "R-NEVER-5"]
    assert [(i["places"], i["kinds"], i["texts"], i["code"]) for i in mine] == [
        (["logs"], ["phone"], ["Secret Shopper"], ["backend/**/*.py"])
    ]
    assert "loyalty_code" in mine[0]["fields"] and "phone_number" in mine[0]["fields"]
    assert (repo / "backend/tests/rules/planted/r_never_5.py").read_text() == planted_test("pii-guard", "R-NEVER-5")
    done = pytest_in(repo, "backend/tests/rules/planted/r_never_5.py")
    assert done.returncode == 0, done.stdout[-3000:]


# --- clean trees ----------------------------------------------------------------------------------------------


def test_fresh_renders_break_none_of_these_rules(repo):
    for capability in CAPABILITY.values():
        done = run_checks(repo, capability)
        assert done.returncode == 0, done.stdout + done.stderr
    done = run_checks(repo, "empty")
    assert done.returncode == 0, done.stdout + done.stderr


def test_planted_tests_prove_their_rules(repo):
    """The planted tests themselves, run with Rekha's Python (the sample tests run them in the repo)."""
    tests = sorted(p.relative_to(repo).as_posix() for p in (repo / "backend/tests/rules/planted").glob("r_*.py"))
    mine = [t for t in tests if Path(t).stem in {slug(r) for r in CAPABILITY}]
    assert len(mine) == len([r for r in CAPABILITY if (repo / f"backend/tests/rules/planted/{slug(r)}.py").exists()])
    done = pytest_in(repo, *mine)
    assert done.returncode == 0, done.stdout[-3000:]
    assert not [p for p in repo.rglob("_planted_*") if ".venv" not in p.parts]  # nothing left behind


@pytest.mark.parametrize(("profile", "screen_roles"), [("full-high", "owner,staff"), ("min-low", "staff")])
def test_the_scaffolds_write_what_the_rules_accept(tmp_path, rendered, profile, screen_roles):
    import subprocess
    import sys

    repo = copy_of(rendered(profile), tmp_path)
    for cmd in (
        ["tools/scaffold/new_module.py", "billing"],
        ["tools/scaffold/new_feature.py", "billing", "send_invoice"],
        ["tools/scaffold/new_screen.py", "invoices", "--roles", screen_roles],
    ):
        done = subprocess.run([sys.executable, *cmd], cwd=repo, text=True, capture_output=True)
        # Without the frontend installed, new_screen writes its files and says to rebuild the route tree.
        assert done.returncode == 0 or "route tree wasn't rewritten" in done.stderr, done.stdout + done.stderr
    for capability in CAPABILITY.values():
        done = run_checks(repo, capability)
        assert done.returncode == 0, done.stdout + done.stderr


# --- R-LOGS -----------------------------------------------------------------------------------------------------

LOGGER = "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"


def in_except(body: str, head: str = LOGGER) -> str:
    return f"{head}def run():\n    try:\n        return 1 / 0\n    except ZeroDivisionError as e:\n        {body}\n"


@pytest.mark.parametrize(
    "text",
    [
        in_except('logger.error("failed %s", e)'),
        in_except('logger.error(f"failed {e}")'),
        in_except('logger.warning("failed", extra={"why": str(e)})'),
        in_except('logger.critical("failed: " + str(e))'),
        in_except('logger.exception("failed", exc_info=False)'),
        in_except('logger.error("failed", exc_info=None)'),
        in_except('logging.error("failed")', "import logging\n\n\n"),
        in_except('logging.getLogger(__name__).error("failed")', "import logging\n\n\n"),
        in_except('log.error("failed")', "import logging as lg\n\nlog = lg.getLogger(__name__)\n\n\n"),
        in_except('report("failed")', "from logging import error as report\n\n\n"),
        in_except('logger.log(logging.ERROR, "failed")'),
        in_except('logger.log(40, "failed")'),
        in_except(
            'logger.log(level=ERROR, msg="failed")',
            "import logging\nfrom logging import ERROR\n\nlogger = logging.getLogger(__name__)\n\n\n",
        ),
        in_except('self_log.warn("failed")', "import logging\n\nself_log = logging.getLogger(__name__)\n\n\n"),
        in_except('logger.fatal("failed")'),
        in_except('report("failed")', LOGGER + "report = logger.error\n\n\n"),  # a logger's method under another name
        # deeper in the except block: inside an if, a with, a loop
        in_except('if e:\n            logger.error("failed")'),
        in_except('for _ in range(1):\n            logger.error("failed")'),
        # a nested try's except, and the finally of a try in an except
        in_except('try:\n            pass\n        finally:\n            logger.error("failed")'),
        # a class's logger, written self.logger
        "import logging\n\n\nclass Job:\n    logger = logging.getLogger(__name__)\n\n    def run(self):\n"
        "        try:\n            return 1 / 0\n        except ZeroDivisionError:\n"
        '            self.logger.error("failed")\n',
        # an async function, and except*
        LOGGER + "async def run():\n    try:\n        return 1 / 0\n"
        '    except* ZeroDivisionError:\n        logger.error("failed")\n',
    ],
)
def test_r_logs_catches_an_error_logged_without_its_traceback(tmp_path, rendered, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {"backend/modules/orders/zz_logs.py": text}) as files:
        done = run_checks(repo, "log-shape", *files)
    assert done.returncode == 1 and broken(done, "R-LOGS"), done.stdout + done.stderr
    assert all(p.startswith("backend/modules/orders/zz_logs.py:") for p in broken(done, "R-LOGS"))
    assert "Fix: pass exc_info=True (or call logger.exception)" in done.stdout


@pytest.mark.parametrize(
    "text",
    [
        in_except('logger.error("failed", exc_info=True)'),
        in_except('logger.error("failed", exc_info=e)'),
        in_except('logger.exception("failed")'),
        in_except('logger.info("retrying: %s", e)'),  # below warning: a note, not an error
        in_except('logger.debug("retrying")'),
        in_except('logger.log(logging.INFO, "retrying")'),
        in_except('logger.log(level, "failed")', LOGGER + "level = 40\n\n\n"),  # a level held in a variable
        in_except('logger.error("failed", **options)', LOGGER + "options = {'exc_info': True}\n\n\n"),
        in_except("raise"),
        LOGGER + 'def run():\n    logger.error("no exception here")\n',
        # a function defined in the except block runs later, outside it
        in_except('def later():\n            logger.error("later")\n\n        return later'),
        # not loggers: Django's messages, warnings, a catalog
        in_except('messages.error(None, "failed")', "from django.contrib import messages\n\n\n"),
        in_except('warnings.warn("failed")', "import warnings\n\n\n"),
        in_except('catalog.error("failed")', "catalog = object()\n\n\n"),
        # in a comment and a string
        in_except('pass  # logger.error("failed")'),
        in_except("text = 'logger.error(\"failed\")'"),
    ],
)
def test_r_logs_allows_tracebacks_notes_and_other_calls(tmp_path, rendered, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {"backend/modules/orders/zz_logs.py": text}) as files:
        done = run_checks(repo, "log-shape", *files)
    assert done.returncode == 0, done.stdout + done.stderr


def test_r_logs_skips_migrations_and_the_frontend(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/orders/migrations/0099_zz.py": in_except('logger.error("failed")'),
        "frontend/src/shared/zz.ts": 'try { f(); } catch (e) { console.error("failed"); }\n',
    }
    with planting(repo, files):
        done = run_checks(repo, "log-shape")
    assert done.returncode == 0, done.stdout + done.stderr


# --- R-PII -------------------------------------------------------------------------------------------------------

FIXTURE = "backend/modules/orders/tests/test_zz.py"


def pii(repo: Path, files: dict[str, str]):
    with planting(repo, files) as paths:
        return run_checks(repo, "pii-guard", *paths)


def test_reserved_demo_values_are_allowed(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    seed = (repo / "backend/seed.py").read_text()
    assert "example.test" in seed or "DEMO_DOMAIN" in seed
    done = run_checks(repo, "pii-guard")
    assert done.returncode == 0, done.stdout + done.stderr  # seed.py's logins and every test's values pass
    done = pii(repo, {FIXTURE: 'BUYER = "real.buyer@gmail.com"\n'})
    assert done.returncode == 1 and broken(done, "R-PII") == [f"{FIXTURE}:1"], done.stdout
    assert "real.buyer" not in done.stdout and "gmail.com" in done.stdout  # the value itself is never printed
    assert "Fix: use made-up values" in done.stdout
    # the advice fits any country, not only the US
    assert "+91 99999 99999" in done.stdout and "07700 900" in done.stdout and "555-01" in done.stdout


@pytest.mark.parametrize(
    "value",
    [
        "real.buyer@gmail.com",
        "Shop.Owner@Company.co.uk",
        "+44 7700 800123",
        "+919876543210",
        "+91 98765-43211",
        # an area code before a repeated digit is a real-looking line, not one digit after the country code
        "(212) 777-7777",
        "022 7777 7777",
        "020 7777 7777",
        "+1 212 777 7777",
        "(415) 867-5309",
        "415-867-5309",
        "98765 43210",
        "020 7946 1958",
        'phone: "9876543210"',
        "mobile_no='07700800123'",
        "123-45-6789",
        "2345 6789 0123",
        'passport_number = "K1234567"',
    ],
)
def test_r_pii_catches_real_looking_values_in_test_data(tmp_path, rendered, value):
    repo = copy_of(rendered("full-high"), tmp_path)
    for path in (
        FIXTURE,
        "backend/modules/orders/fixtures/zz.json",
        "frontend/e2e/zz.spec.ts",
        "backend/modules/ai/prompts/zz/v1.md",
    ):
        done = pii(
            repo,
            {
                path: f"first line\nVALUE = {value!r}\n"
                if not value.startswith(("phone", "mobile", "passport"))
                else f"first line\n{value}\n"
            },
        )
        assert done.returncode == 1 and broken(done, "R-PII") == [f"{path}:2"], (path, value, done.stdout)


@pytest.mark.parametrize(
    "value",
    [
        "someone@example.test",
        "Someone@Example.COM",
        "a@shop.example.org",
        "db://user:pw@db.example.invalid/name",
        "logo@2x.png",
        "+1 415 555 0134",
        "(415) 555-0134",
        # The second try: one digit repeated after the country code is plainly made up, and the UK's ranges
        # set aside for drama (Ofcom: 07700 900000-900999, 020 7946 0000-0999, 01632 960000-960999) are no one's.
        "+91 99999-99999",
        "+91 9999999999",
        'phone: "0000000000"',
        "+44 7700 900123",
        "mobile_no='07700900123'",
        "020 7946 0958",
        "01632 960123",
        "2026-12-14",
        "2026-12-14 10:30:00",
        "192.168.100.200",
        "550e8400-e29b-41d4-a716-446655440000",
        "1734172800123",
        "order 12345678",
        "v1.22.333",
        "000-12-3456",
        "4242 4242 4242 4242",
    ],
)
def test_r_pii_allows_made_up_and_ordinary_values(tmp_path, rendered, value):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pii(repo, {FIXTURE: f"VALUE = {value!r}\n"})
    assert done.returncode == 0, (value, done.stdout)


def test_r_pii_cards_only_where_payments_are_held(tmp_path):
    repo = render_variant(
        tmp_path, "pay", lambda d: d["answers"].update(B2=["personal", "payments"]), profile="min-low"
    )
    made_up = load_tool("tools/checks/pii_guard.py")._made_up("card")
    done = pii(repo, {FIXTURE: f"CARD = {made_up!r}\nTEST_CARD = '4242 4242 4242 4242'\n"})
    assert done.returncode == 1 and broken(done, "R-PII") == [f"{FIXTURE}:1"], done.stdout


CODE = "backend/modules/orders/zz_pii.py"


@pytest.mark.parametrize(
    "text",
    [
        LOGGER + 'def run(user):\n    logger.info("signed in: %s", user.email)\n',
        LOGGER + 'def run(user):\n    logger.info(f"signed in: {user.email}")\n',
        LOGGER + 'def run(user):\n    logger.info("signed in: %s" % user.phone_number)\n',
        LOGGER + 'def run(user):\n    logger.info("signed in", extra={"email": user.pk})\n',
        LOGGER + 'def run(data):\n    logger.info("signed in: %s", data["address"])\n',
        LOGGER + 'def run(customer_email):\n    logger.warning("bounced: %s", customer_email)\n',
        LOGGER + 'def run(user):\n    logger.info("signed in: {}".format(user.email.lower()))\n',
        LOGGER + 'def run(user):\n    logger.info("signed in: {who}".format(who=user.date_of_birth))\n',
        LOGGER + 'def run():\n    logger.info("write to real.buyer@gmail.com")\n',
        'def run(user):\n    print("signed in", user.email)\n',
        'def run(user):\n    raise ValueError(f"no account for {user.email}")\n',
        'from modules.ai import api\n\n\ndef run(user):\n    return api.run("greet", user.first_name)\n',
        "from modules.ai.api import run as ask\n\n\n"
        'def run(order):\n    return ask("greet", f"Hi {order.buyer_full_name}")\n',
        'import modules.ai.api\n\n\ndef run(user):\n    return modules.ai.api.run("greet", user.phone)\n',
        LOGGER + 'def run(user):\n    logger.info("for %s", user.get_full_name())\n',
        LOGGER + 'def run(user):\n    logger.info("for %s", getattr(user, "email"))\n',
        LOGGER + 'def run(order):\n    logger.info("for %s", order.customer_name)\n',
        # the value kept under another name first
        LOGGER + 'def run(user):\n    who = user.email\n    logger.info("signed in: %s", who)\n',
        LOGGER + 'def run(user):\n    line = f"signed in: {user.first_name}"\n    logger.info(line)\n',
        LOGGER + 'def run(user):\n    who, n = user.email, user.pk\n    logger.info("in: %s", who)\n',
        LOGGER + 'def run(user):\n    if who := user.phone:\n        logger.info("in: %s", who)\n',
        LOGGER + 'def run(users):\n    for who in [u.email for u in users]:\n        logger.info("in: %s", who)\n',
        LOGGER + "def run(user):\n    who = user.email\n    again = who.lower()\n    logger.info(again)\n",
        'def run(user):\n    problem = ValueError(f"no account for {user.email}")\n    raise problem\n',
        'from modules.ai import api\n\n\ndef run(user):\n    text = f"Hi {user.first_name}"\n'
        '    return api.run("greet", text)\n',
        # read from the database by the column's name
        LOGGER + 'def run(rows):\n    logger.info("%s", list(rows.values_list("email", flat=True)))\n',
        LOGGER + 'def run(rows):\n    logger.info("%s", rows.values("pk", "phone_number"))\n',
        # a whole record, whatever it holds
        LOGGER + 'def run(user):\n    logger.info("signed in", extra=vars(user))\n',
        LOGGER + 'def run(user):\n    logger.info("signed in: %s", user.__dict__)\n',
        LOGGER + 'def run(request):\n    logger.info("sent: %s", request.POST)\n',
        LOGGER + 'def run(self):\n    logger.info("sent: %s", self.request.body)\n',
        LOGGER + 'def run(payload):\n    logger.info("sent: %s", payload.model_dump())\n',
        LOGGER + 'def run(payload):\n    logger.info("sent: %s", payload.dict())\n',
        LOGGER + 'def run(form):\n    logger.info("sent: %s", form.cleaned_data)\n',
        # the other ways a line leaves the program
        "import sys\n\n\ndef run(user):\n    sys.stderr.write(user.email)\n",
        'import warnings\n\n\ndef run(user):\n    warnings.warn(f"odd address {user.email}", stacklevel=2)\n',
        'def run(user):\n    assert user.is_active, f"{user.email} is switched off"\n',
        "import structlog\n\nlog = structlog.get_logger()\n\n\n"
        'def run(user):\n    log.bind(who=user.email).info("in")\n',
        # what a row prints as ends up in every line that names the row
        "class Buyer:\n    def __str__(self):\n        return self.email\n",
        'class Buyer:\n    def __repr__(self) -> str:\n        return f"<Buyer {self.full_name}>"\n',
    ],
)
def test_r_pii_catches_personal_fields_reaching_logs_errors_and_prompts(tmp_path, rendered, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pii(repo, {CODE: text})
    assert done.returncode == 1 and [p.split(":")[0] for p in broken(done, "R-PII")] == [CODE], done.stdout
    assert "Fix: log or send an id" in done.stdout


@pytest.mark.parametrize(
    "text",
    [
        LOGGER + 'def run(user):\n    logger.info("signed in: %s", user.pk)\n',
        LOGGER + 'def run(user):\n    logger.info("signed in: %s", mask_email(user.email))\n',
        LOGGER + 'def run(user):\n    logger.info("emails sent: %s", len(user.emails))\n',
        LOGGER + 'def run(user):\n    logger.info("email sent")\n',
        LOGGER + 'def run(user):\n    send_email(user.email)\n    logger.info("sent to user %s", user.pk)\n',
        'def run(user):\n    raise ValueError("A user needs an email address. Fix: pass one.")\n',
        'def run(job):\n    raise ValueError(f"{job.name} failed")\n',
        'from modules.ai import api\n\n\ndef run(order):\n    return api.run("summarise", order.notes)\n',
        # a row found by its email is not the email; neither is a yes or no about it
        LOGGER + 'def run(email):\n    user = find(email=email)\n    logger.info("signed in: %s", user.pk)\n',
        LOGGER + 'def run(user):\n    known = user.email is not None\n    logger.info("has one: %s", known)\n',
        LOGGER + 'def run(user):\n    logger.info("has one: %s", user.email is not None)\n',
        LOGGER + 'def run(user):\n    logger.info("has one: %s", not user.phone)\n',
        LOGGER + 'def run(user):\n    n = len(user.emails)\n    logger.info("emails: %s", n)\n',
        LOGGER + 'def run(user):\n    who = mask(user.email)\n    logger.info("signed in: %s", who)\n',
        LOGGER + 'def run(user):\n    who = user.email\n    send(who)\n    logger.info("sent to %s", user.pk)\n',
        LOGGER + 'def run(response):\n    logger.info("limit: %s", response.headers)\n',
        LOGGER + 'def run(rows):\n    logger.info("ids: %s", list(rows.values_list("pk", flat=True)))\n',
        LOGGER + 'def run(request):\n    logger.info("asked for %s", request.path)\n',
        'class Buyer:\n    def __str__(self):\n        return f"buyer {self.pk}"\n',
        "class Shop:\n    def __str__(self):\n        return self.name\n",
        'def run(user):\n    assert user.email, "A user needs an email address."\n',
    ],
)
def test_r_pii_allows_ids_masked_values_and_plain_words(tmp_path, rendered, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pii(repo, {CODE: text})
    assert done.returncode == 0, done.stdout


def test_r_pii_reads_tests_as_data_not_as_code(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pii(repo, {FIXTURE: LOGGER + 'def test_x(user):\n    logger.info("in: %s", user.email)\n'})
    assert done.returncode == 0, done.stdout


def test_redacting_filter_masks_email_and_phone_in_message_and_args():
    import logging

    tool = load_tool("backend/modules/core/logging.py")
    made = logging.LogRecord(
        "x", logging.ERROR, __file__, 1, "to %s and %s", ("a.b@gmail.com", "+44 20 7946 0958"), None
    )
    made.buyer = "(415) 867-5309"
    assert tool.RedactingFilter().filter(made) is True
    assert logging.Formatter("%(message)s / %(buyer)s").format(made) == "to [email] and [phone] / [phone]"
    for text in ("2026-12-14 10:30:00", "order 1234567", "192.168.100.200", "4242 4242 4242 4242"):
        assert tool.mask(text) == text


def test_the_settings_put_the_filter_on_every_handler(repo):
    text = (repo / "backend/config/settings/base.py").read_text()
    assert '"filters": {"redact": {"()": "modules.core.logging.RedactingFilter"}}' in text
    assert '"filters": ["redact"]' in text and '"disable_existing_loggers": False' in text
    assert (repo / "backend/modules/core/tests/test_logging.py").is_file()


# --- R-RULES ------------------------------------------------------------------------------------------------------

TABLE = (
    "import pytest\n\nCASES = [(20, True), (22, False)]\n\n\n"
    '@pytest.mark.parametrize(("hour", "allowed"), CASES)\n'
    "def test_r_never_3_table(hour, allowed):\n    assert (hour < 21) is allowed\n"
)


def activate(repo: Path, rule: str = "R-NEVER-3") -> None:
    """A behaviour rule whose table test is written becomes active (plan 08 T0: the `activated` row in the
    profile and a re-render, which writes its planted test; before T0 this edited rules.json by hand)."""
    helpers.activate(repo, rule, "orders")


def entry_line(repo: Path, rule: str) -> int:
    lines = (repo / "docs/rules.md").read_text().splitlines()
    return next(n for n, line in enumerate(lines, 1) if line.startswith(f"### {rule}: "))


def test_rule_without_a_test_is_reported_until_written(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    assert run_checks(repo, "rule-test").returncode == 0  # pending: waiting for its test is not broken
    activate(repo)
    done = run_checks(repo, "rule-test")
    where = f"docs/rules.md:{entry_line(repo, 'R-NEVER-3')}"
    assert done.returncode == 1 and broken(done, "R-NEVER-3") == [where], done.stdout
    assert "R-NEVER-3 is a rule without a test: no `test_r_never_3_table` in backend/modules/orders" in done.stdout
    # at High its rows have ids for the blocked, allowed and boundary cases (plan 08 T9)
    (repo / "backend/modules/orders/tests/test_reminders.py").write_text(TABLE_HIGH)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    ("path", "text", "problem"),
    [
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("[(20, True), (22, False)]", "[]"),
            "its table has no rows",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("@pytest.mark.parametrize", "@pytest.mark.skip\n@pytest.mark.parametrize"),
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            "import pytest\n\npytestmark = pytest.mark.skip\n\n\n"
            + TABLE.split("\n\n\n", 1)[1].replace("CASES", "[(20, True)]"),
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            "def test_r_never_3_table():\n    assert True\n",
            "isn't a table",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("    assert (hour < 21) is allowed\n", "    pass\n"),
            "asserts nothing",
        ),
        ("backend/modules/orders/tests/reminders.py", TABLE, "pytest never collects it"),
        (
            "backend/modules/orders/tests/test_reminders.py",
            "def helper():\n" + "\n".join("    " + line if line else line for line in TABLE.splitlines()) + "\n",
            "pytest never collects it",
        ),
        ("backend/modules/payments/tests/test_reminders.py", TABLE, "outside its module"),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("    assert (hour", '    pytest.skip("later")\n    assert (hour'),
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("    assert (hour", '    pytest.xfail("later")\n    assert (hour'),
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            "import pytest\n\n\n@pytest.mark.skip\nclass TestReminders:\n"
            '    @pytest.mark.parametrize("hour", [20, 22])\n'
            "    def test_r_never_3_table(self, hour):\n        assert hour\n",
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            "import unittest\n\n"
            + TABLE.replace("@pytest.mark.parametrize", '@unittest.skip("later")\n@pytest.mark.parametrize'),
            "skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace(
                "[(20, True), (22, False)]",
                "[pytest.param(20, True, marks=pytest.mark.skip), pytest.param(22, False, marks=[pytest.mark.xfail])]",
            ),
            "every row of its table is skipped",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("CASES = ", "__test__ = False\nCASES = "),
            "pytest never collects it",
        ),
        (
            "backend/modules/orders/tests/test_reminders.py",
            TABLE.replace("    assert (hour < 21) is allowed\n", "    assert True\n"),
            "asserts nothing",
        ),
    ],
)
def test_a_table_test_pytest_wont_run_as_a_table_is_reported(tmp_path, rendered, path, text, problem):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    done = run_checks(repo, "rule-test")  # pending, but a table test that isn't one is still reported
    assert done.returncode == 1 and problem in done.stdout, done.stdout
    assert [p.split(":")[0] for p in broken(done, "R-RULES")] == [path], done.stdout


def test_a_table_with_one_row_set_aside_is_still_a_table(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    activate(repo)
    rows = (  # at High its rows have ids for the blocked, allowed and boundary cases (plan 08 T9)
        '[pytest.param(20, True, id="allowed"), pytest.param(22, False, id="blocked"), '
        'pytest.param(21, False, id="boundary"), pytest.param(23, False, marks=pytest.mark.skip(reason="x"))]'
    )
    text = TABLE.replace("[(20, True), (22, False)]", rows)
    (repo / "backend/modules/orders/tests/test_reminders.py").write_text(text)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout
    inline = text.replace("CASES)", text.split("CASES = ", 1)[1].split("\n", 1)[0] + ")")  # the rows in the mark
    assert 'marks=pytest.mark.skip(reason="x"))])' in inline
    (repo / "backend/modules/orders/tests/test_reminders.py").write_text(inline)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


def test_a_table_test_for_no_behaviour_rule_is_reported(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/modules/stock/tests/test_zz.py").write_text(TABLE.replace("r_never_3", "r_clock"))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, "R-RULES") == ["backend/modules/stock/tests/test_zz.py:7"]
    assert "a rule docs/rules.md has no behaviour rule for" in done.stdout


def test_malformed_rules_md_entry_fails_naming_the_line(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    rules_md = repo / "docs/rules.md"
    lines = rules_md.read_text().splitlines(keepends=True)
    n = next(i for i, line in enumerate(lines) if line.startswith("- Check: "))
    lines[n] = "- Checked by: something\n"
    rules_md.write_text("".join(lines))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, "R-RULES") == [f"docs/rules.md:{n + 1}"], done.stdout
    assert "needs `- Check: ...` here" in done.stdout and "Fix: " in done.stdout


def test_a_behaviour_rule_of_a_module_that_isnt_there_is_reported(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    shutil.rmtree(repo / "backend/modules/orders")
    done = run_checks(repo, "rule-test")
    assert "R-NEVER-3 is a behaviour rule of the module `orders`, which isn't in backend/modules" in done.stdout


def test_the_parser_reads_every_rendered_entry(repo):
    registry = load_tool("tools/checks/registry.py")
    entries = registry.parse((repo / "docs/rules.md").read_text())
    ids = [r["id"] for r in json.loads((repo / "tools/checks/rules.json").read_text())]
    assert sorted(e.id for e in entries) == sorted(ids)
    by_id = {e.id: e for e in entries}
    assert by_id["R-RULES"].capability == "rule-test" and by_id["R-RULES"].planted == [
        "backend/tests/rules/planted/r_rules.py"
    ]
    if "R-NEVER-3" in by_id:
        assert by_id["R-NEVER-3"].params == {"module": "orders"} and by_id["R-NEVER-3"].pending
        assert by_id["R-NEVER-4"].capability == "prose-only" and by_id["R-NEVER-4"].reason


ENTRY = "### R-X: a rule\n- Capability: {}\n- Check: none\n- Planted violation: none\n- Why: x\n"


@pytest.mark.parametrize(
    ("text", "line", "words"),
    [
        (ENTRY.format("rule-test (module orders)"), 2, "aren't code spans"),
        ("intro\n\n### R-X: a rule\n- Capability: none\n- Check: none\n- Why: x\n", 6, "Planted violation"),
        ("### R-X a rule\n", 1, "written `### R-ID: the rule`"),
        (
            "### R-X: one\n- Capability: none\n- Check: none\n- Planted violation: none\n- Why: x\n### R-X: two\n",
            6,
            "second entry",
        ),
        (ENTRY.format("prose only"), 2, "says why"),
        (
            "### R-X: a rule\n- Capability: none\n- Check: none\n- Planted violation: pending\n- Why: x\n",
            4,
            "waits for",
        ),
        (ENTRY.format("rule-test (module `orders)"), 2, "isn't closed"),
        (ENTRY.format("Rule Test"), 2, "isn't a capability"),
    ],
)
def test_the_parser_names_the_line_and_the_fix(text, line, words):
    registry = load_tool("tools/checks/registry.py")
    with pytest.raises(registry.RegistryError) as raised:
        registry.parse(text)
    assert raised.value.line == line and words in str(raised.value) and "Fix: " in str(raised.value)


def test_a_rule_test_never_is_proven_once_its_test_is_written(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    activate(repo)
    (repo / "backend/modules/orders/tests/test_reminders.py").write_text(TABLE)
    done = pytest_in(repo, "backend/tests/rules/planted/r_never_3.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:]


# --- R-MAP -----------------------------------------------------------------------------------------------------------


def doc_fresh(repo: Path):
    return run_checks(repo, "doc-fresh")


def test_agents_md_naming_a_missing_path_fails_with_that_path(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    agents = repo / "AGENTS.md"
    agents.write_text(agents.read_text() + "- The pricing notes are in `docs/pricing.md`.\n")
    done = doc_fresh(repo)
    n = len(agents.read_text().splitlines())
    assert done.returncode == 1 and broken(done, "R-MAP") == [f"AGENTS.md:{n}"], done.stdout
    assert "`docs/pricing.md` names a path that doesn't exist" in done.stdout


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("Run `make deploy-now` first.", "`make deploy-now` isn't a target in the Makefile"),
        ("Import from `modules.billing.api`.", "`modules.billing.api` isn't a module in backend/"),
        ("See `backend/modules/stock/gone.py`.", "names a path that doesn't exist"),
    ],
)
def test_agents_md_naming_a_missing_make_target_or_module_fails(tmp_path, rendered, line, words):
    repo = copy_of(rendered("min-low"), tmp_path)
    agents = repo / "backend/modules/stock/AGENTS.md"
    agents.write_text(agents.read_text() + f"- {line}\n")
    done = doc_fresh(repo)
    assert done.returncode == 1 and words in done.stdout, done.stdout
    assert broken(done, "R-MAP") == [f"backend/modules/stock/AGENTS.md:{len(agents.read_text().splitlines())}"]


def test_agents_md_naming_what_exists_or_an_example_passes(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    agents = repo / "backend/modules/stock/AGENTS.md"
    agents.write_text(
        agents.read_text()
        + "- Run `make verify` and `make new-feature MODULE=stock NAME=<name>`; read `docs/rules.md`,"
        " `../core/AGENTS.md`, `manage.py`, `modules.core.api`, `modules.stock.api.something`,"
        " `backend/modules/<name>/`, `*.py` and `uv run pytest`.\n"
    )
    done = doc_fresh(repo)
    assert done.returncode == 0, done.stdout


def test_agents_md_at_100_lines_fails_and_99_passes(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    agents = repo / "AGENTS.md"
    lines = agents.read_text().splitlines()
    agents.write_text("\n".join(lines + [f"- note {i}" for i in range(99 - len(lines))]) + "\n")
    assert len(agents.read_text().splitlines()) == 99 and doc_fresh(repo).returncode == 0
    agents.write_text(agents.read_text() + "- one more\n")
    done = doc_fresh(repo)
    assert done.returncode == 1 and broken(done, "R-MAP") == ["AGENTS.md"], done.stdout
    assert "it is 100 lines long; an AGENTS.md stays under 100" in done.stdout


def test_agents_md_without_its_claude_md_fails(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/modules/stock/CLAUDE.md").write_text("Read the AGENTS file.\n")
    done = doc_fresh(repo)
    assert done.returncode == 1 and broken(done, "R-MAP") == ["backend/modules/stock/AGENTS.md"], done.stdout
    assert "no backend/modules/stock/CLAUDE.md reading `@AGENTS.md`" in done.stdout


def test_paths_a_later_plan_writes_are_still_missing(repo):
    """The exemptions in doc_fresh.toml are for files another part of Rekha's setup writes. Once a
    render has one, its exemption goes: delete it from checks/doc_fresh.toml.j2 and from this test."""
    [instance] = [i for i in instances(repo, "doc-fresh") if i["kind"] == "agents"]  # 08-T3: one of three kinds
    # tools/guard/wrappers/ came with plan 04, docs/design.md with plan 05 (gated on a UI, as AGENTS.md's line is)
    assert instance["allow_missing"] == []
    for path in instance["allow_missing"]:
        assert not (repo / path).exists(), f"{path} is rendered now: remove its allow_missing exemption"
        assert f"`{path}`" in "".join(p.read_text() for p in repo.rglob("AGENTS.md") if ".venv" not in p.parts)


def test_stale_docs_are_listed_and_printed_not_failed(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    product = repo / "docs/product.md"
    text = product.read_text()
    assert re.search(r"^last_verified: \d{4}-\d{2}-\d{2}$", text, re.M)
    product.write_text(re.sub(r"^last_verified: .*$", "last_verified: 2020-01-01", text, count=1, flags=re.M))
    tool = load_tool("tools/checks/doc_fresh.py")
    assert tool.stale(repo, datetime.date(2026, 12, 14), 90) == [product]
    assert tool.stale(repo, datetime.date(2020, 3, 1), 90) == []
    done = doc_fresh(repo)
    assert done.returncode == 0 and "docs/product.md" in done.stderr and "not verified in 90 days" in done.stderr


# --- R-MAP's render-fresh and references kinds (plan 08 T3) ------------------------------------------------------


def set_doc_fresh(repo: Path, body: str) -> None:
    (repo / "tools/checks/doc_fresh.toml").write_text(body)


def test_existing_doc_fresh_files_without_kind_still_work(tmp_path, rendered):
    """A doc_fresh.toml written before plan 08 T3 has one instance and no `kind`: it is the AGENTS.md check."""
    repo = copy_of(rendered("min-low"), tmp_path)
    set_doc_fresh(
        repo,
        '[[instance]]\nrule = "R-MAP"\nmax_lines = 100\ndays = 90\nallow_missing = []\n'
        'message = "AGENTS.md has drifted from the repo"\nfix = "correct AGENTS.md"\n',
    )
    assert doc_fresh(repo).returncode == 0
    agents = repo / "AGENTS.md"
    agents.write_text(agents.read_text() + "- Notes: `docs/pricing.md`.\n")
    done = doc_fresh(repo)
    assert done.returncode == 1 and "`docs/pricing.md` names a path that doesn't exist" in done.stdout


def test_each_doc_fresh_kind_validates_and_reports_on_its_own(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    tool = load_tool("tools/checks/doc_fresh.py")
    tool.validate({"rule": "R-MAP", "kind": "render-fresh", "message": "m", "fix": "f"})  # no `days` needed
    tool.validate({"rule": "R-MAP", "kind": "references", "message": "m", "fix": "f"})
    with pytest.raises(Exception, match="max_lines"):
        tool.validate({"rule": "R-MAP", "kind": "agents", "message": "m", "fix": "f"})
    with pytest.raises(Exception, match="kind"):
        tool.validate({"rule": "R-MAP", "kind": "spelling", "message": "m", "fix": "f"})
    # a failure is reported against its own instance (its message), not the others'
    data = json.loads((repo / ".rekha/profile.json").read_text())
    data["created"] = "2026-01-02"
    (repo / ".rekha/profile.json").write_text(json.dumps(data, indent=2) + "\n")
    done = doc_fresh(repo)
    assert done.returncode == 1, done.stdout
    assert done.stdout.count("R-MAP broken in ") == 1 and "the repo doesn't follow its profile" in done.stdout
    assert "AGENTS.md has drifted" not in done.stdout and "a doc cites what isn't there" not in done.stdout


def test_profile_edit_without_a_rerender_fails_render_fresh(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    assert doc_fresh(repo).returncode == 0
    path = repo / ".rekha/profile.json"
    data = json.loads(path.read_text())
    data["limits"] = {**data.get("limits", {}), "question_budget": 4}
    path.write_text(json.dumps(data, indent=2) + "\n")
    done = doc_fresh(repo)
    assert done.returncode == 1 and broken(done, "R-MAP") == [".rekha/profile.json"], done.stdout
    assert "rekha render --profile .rekha/profile.json" in done.stdout
    render(path, repo)
    assert doc_fresh(repo).returncode == 0


def test_adding_a_never_does_not_trip_render_fresh(tmp_path, rendered):
    """A never comes in through the add-check skill and `make rules`, not a render; neither does an activation."""
    repo = copy_of(rendered("full-high"), tmp_path)
    path = repo / ".rekha/profile.json"
    data = json.loads(path.read_text())
    data["nevers"].append(
        {"id": "R-NEVER-5", "text": "Never promise a date", "capability": "prose-only", "reason": "wording"}
    )
    data["activated"] = [{"rule": "R-NEVER-3", "target": "orders", "decision": "0002"}]
    path.write_text(json.dumps(data, indent=2) + "\n")
    done = doc_fresh(repo)
    assert ".rekha/profile.json" not in done.stdout, done.stdout


def add_line(repo: Path, rel: str, line: str) -> int:
    path = repo / rel
    text = path.read_text()
    path.write_text(text + line + "\n")
    return len(text.splitlines()) + 1


def test_dangling_rule_id_fails_naming_file_and_line(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    n = add_line(repo, "docs/rules.md", "Prices follow R-PRICES, and R-NEVER-7 forbids discounts.")
    done = doc_fresh(repo)
    assert done.returncode == 1, done.stdout
    assert broken(done, "R-MAP") == [f"docs/rules.md:{n}", f"docs/rules.md:{n}"], done.stdout
    assert "it cites R-PRICES, which isn't a rule of this repo" in done.stdout and "R-NEVER-7" in done.stdout


def test_a_rules_md_entry_for_a_rule_the_repo_no_longer_has_says_to_remove_the_entry(tmp_path, rendered):
    """T3 review: a render that drops a rule (a lower strictness) leaves its entry in docs/rules.md, the team's
    file. The references check names the entry and says to remove it, not to reword a citation."""
    repo = copy_of(rendered("min-low"), tmp_path)
    add_line(repo, "docs/rules.md", '<a name="r-prices"></a>')
    n = add_line(repo, "docs/rules.md", "### R-PRICES: Prices are whole numbers")
    add_line(repo, "docs/rules.md", "- Capability: prose-only")
    done = doc_fresh(repo)
    assert done.returncode == 1 and broken(done, "R-MAP") == [f"docs/rules.md:{n}"], done.stdout
    assert "it has an entry for R-PRICES, which isn't a rule of this repo" in done.stdout, done.stdout
    assert "remove the entry" in done.stdout


@pytest.mark.parametrize(
    "line",
    [
        "As decision 0042 says, refunds are whole.",
        "Read decisions 0001, 0042 first.",
        "- Addition (0042): refunds.",
        "- Addition (2027-01-03, 0042): refunds.",
        "See docs/decisions/0042-refunds.md.",
    ],
)
def test_dangling_decision_id_fails(tmp_path, rendered, line):
    repo = copy_of(rendered("min-low"), tmp_path)
    n = add_line(repo, "docs/spec/stock.md", line)
    done = doc_fresh(repo)
    assert done.returncode == 1 and broken(done, "R-MAP") == [f"docs/spec/stock.md:{n}"], done.stdout
    assert "it cites decision 0042, which has no file in docs/decisions/" in done.stdout


def test_ids_above_9999_and_supersedes_lines_are_read(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    add_line(repo, "docs/spec/stock.md", "- Supersedes: 0001, 10000")
    done = doc_fresh(repo)
    assert "decision 10000" in done.stdout and "decision 0001," not in done.stdout, done.stdout
    (repo / "docs/decisions/10000-later.md").write_text("# 10000 · Later\n")
    assert doc_fresh(repo).returncode == 0


def test_years_code_fences_and_vendored_files_are_not_references(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    add_line(
        repo,
        "docs/spec/stock.md",
        "In 2026 we sold 4000 items; R-NEVER and R-NEVER-n name the owner's rules; `R-NEVER-<n>` too.\n"
        '```\nrule = "R-PLANTED"  # decision 0042\n```\n~~~\ndecision 0043\n~~~',
    )
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    vendored = [rel for rel, e in manifest["files"].items() if e["kind"] == "vendored"]
    assert vendored, "the render vendors a skill"
    add_line(repo, vendored[0], "Our own R-VENDORED rule, decision 0099.")
    done = doc_fresh(repo)
    assert done.returncode == 0, done.stdout


def test_history_files_are_not_checked_for_references(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    for rel in (
        "docs/decisions/0001-initial-setup.md",
        "docs/plans/done/old.md",
        "docs/handoffs/h.md",
        "docs/research/r.md",
        "docs/notes.md",
    ):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text() if path.is_file() else "# Old\n") + "R-GONE and decision 0777.\n")
    assert doc_fresh(repo).returncode == 0, doc_fresh(repo).stdout
    (repo / "docs/plans/active").mkdir(parents=True, exist_ok=True)
    (repo / "docs/plans/active/now.md").write_text("# Now\nR-GONE and decision 0777.\n")
    done = doc_fresh(repo)
    assert broken(done, "R-MAP") == ["docs/plans/active/now.md:2", "docs/plans/active/now.md:2"], done.stdout


def test_family_names_and_hyphenated_ids_are_read_right(tmp_path, rendered):
    tool = load_tool("tools/checks/doc_fresh.py")
    found = [m.group(1) for m in tool.RULE_REF.finditer("R-NEVER-<n>, R-NEVER-n, R-A11Y, R-NEVER-12, XR-NOT, R-X_y")]
    assert found == ["R-NEVER", "R-NEVER", "R-A11Y", "R-NEVER-12"]
    assert tool.cited_decisions("decisions 0001, 0002 and 0003; Addition (17 Dec 2026, 0004); in 2026") == [
        "0001",
        "0002",
        "0003",
        "0004",
    ]


def test_missing_facts_anchor_fails(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    good = add_line(repo, "docs/spec/stock.md", "See `docs/facts.md#ask-first` and `docs/rules.md#r-map`.")
    assert doc_fresh(repo).returncode == 0, doc_fresh(repo).stdout
    n = add_line(repo, "docs/spec/stock.md", "See `docs/facts.md#asking` and `docs/rules.md#r-gone`.")
    done = doc_fresh(repo)
    assert broken(done, "R-MAP") == [f"docs/spec/stock.md:{n}"] * 2 and good != n, done.stdout
    assert "docs/facts.md#asking" in done.stdout and "docs/rules.md#r-gone" in done.stdout


def test_agents_md_must_name_the_facts_file(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    agents = repo / "AGENTS.md"
    agents.write_text(agents.read_text().replace("docs/facts.md", "docs/rules.md"))
    done = doc_fresh(repo)
    assert done.returncode == 1 and "it doesn't name docs/facts.md" in done.stdout, done.stdout


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high", "worst-case"])
def test_fresh_renders_cite_only_rules_they_have(tmp_path, profile):
    """A skill, an agent or a doc cites only rules the repo has: a Low repo has no R-TENANT, R-PURE or R-PII."""
    repo = render_variant(tmp_path, profile, lambda data: None, profile=profile)
    done = doc_fresh(repo)
    assert done.returncode == 0, done.stdout


def test_every_rules_md_anchor_a_message_names_reaches_its_entry(repo):
    """`Why: docs/rules.md#r-clock` (section 05's message) and the facts file's pointers name `#<id, lower
    case>`. GitHub makes a heading's anchor from its whole text, so each entry has an `<a name>` line above it,
    and the references check reads both kinds of anchor."""
    from rekha.shared import rules_tool

    tool = rules_tool()
    text = (repo / "docs/rules.md").read_text()
    have = tool.anchors(text)
    rows = json.loads((repo / "tools/checks/rules.json").read_text())
    for row in rows:
        assert row["id"].lower() in have, row["id"]
        assert f'<a name="{row["id"].lower()}"></a>\n### {row["id"]}: ' in text, row["id"]
        # the heading's own anchor is not the id: that is why the anchor line is there
        assert tool.github_anchor(f"{row['id']}: {row['text']}") != row["id"].lower()
    assert tool.github_anchor("Production data") == "production-data"
    assert tool.github_anchor("R-NEVER-4: Never call `pay`, ever!") == "r-never-4-never-call-pay-ever"


@pytest.mark.parametrize("kind", ["agents", "render-fresh", "references"])
def test_planted_doc_fresh_kinds_are_caught_in_a_copy(tmp_path, rendered, kind):
    """Each kind's planted example is caught, and the one that change a file that is there (the profile, the facts
    file) run in a copy: the working tree is untouched."""
    repo = copy_of(rendered("full-high"), tmp_path)
    test = repo / "backend/tests/rules/test_zz_planted_kind.py"
    test.write_text(
        "from tests.rules import harness\n\n\n"
        "def test_kind():\n"
        "    lib = harness._checklib()\n"
        "    runner = lib.runner('doc-fresh')\n"
        f"    [inst] = [i for i in lib.active_instances('doc-fresh', harness.ROOT, 'R-MAP') if i['kind'] == {kind!r}]\n"
        "    harness.expect_broken('doc-fresh', 'R-MAP', runner.planted(inst, 1, harness.ROOT))\n"
    )
    before = {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in repo.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    done = pytest_in(repo, "backend/tests/rules/test_zz_planted_kind.py")
    assert done.returncode == 0, done.stdout[-3000:]
    after = {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in repo.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    assert after == before


def test_plant_still_refuses_to_overwrite_a_working_file(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    test = repo / "backend/tests/rules/test_zz_plant.py"
    test.write_text(
        "import pytest\nfrom tests.rules import harness\n\n\n"
        "def test_refused():\n"
        "    with pytest.raises(FileExistsError):\n"
        "        with harness.plant({'docs/facts.md': 'x'}):\n"
        "            pass\n"
    )
    facts = (repo / "docs/facts.md").read_bytes()
    done = pytest_in(repo, "backend/tests/rules/test_zz_plant.py")
    assert done.returncode == 0, done.stdout[-3000:]
    assert (repo / "docs/facts.md").read_bytes() == facts


# --- in installed repos (the sample tests) ---------------------------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize(("profile", "rule"), [(p, r) for p, rules in RULES.items() for r in rules])
def test_planted_violation_is_caught(installed, profile, rule):
    repo = installed(profile)
    test = f"backend/tests/rules/planted/{slug(rule)}.py"
    done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
def test_planted_violation_is_caught_for_a_rule_test_never(installed):
    """R-NEVER-3 is pending at render; once its table test is written (the add-check skill flips it to
    active), its planted test proves the check. Done in the installed repo, then put back."""
    repo = installed("full-high")
    keep = {rel: (repo / rel).read_text() for rel in (".rekha/profile.json", "docs/rules.md")}
    added = ["backend/tests/rules/planted/r_never_3.py", "backend/modules/orders/tests/test_reminders.py"]
    try:
        activate(repo)
        (repo / added[1]).write_text(TABLE)
        done = in_repo(repo, "uv", "run", "pytest", *added, "-q", "-p", "no:cacheprovider")
        assert done.returncode == 0 and "3 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    finally:
        for rel, text in keep.items():
            (repo / rel).write_text(text)
        (repo / added[1]).unlink(missing_ok=True)
        render(repo / ".rekha/profile.json", repo)  # pending again: the planted test goes, rules.json follows


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_the_log_filter_tests_pass_in_the_repo(installed, profile):
    repo = installed(profile)
    done = in_repo(
        repo, "uv", "run", "pytest", "backend/modules/core/tests/test_logging.py", "-q", "-p", "no:cacheprovider"
    )
    assert done.returncode == 0 and " passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


# --- plan 08 T0: one grammar each for rule ids and decision ids ------------------------------------------------------


def test_rule_and_decision_id_grammars_are_shared():
    from guard.decisions import DECISION_FILE as GUARD_FILE
    from guard.decisions import DECISION_ID
    from rekha import CORE
    from tests.pack.conftest import TEMPLATES

    registry = load_tool("tools/checks/registry.py")
    for good in ("R-A11Y", "R-NEVER-12", "R-SECRETS", "R-NEVER-1"):
        assert registry.RULE_ID.fullmatch(good), good
    for bad in ("R-", "r-a11y", "R-NEVER-", "R--X", "NEVER-1", "R-a11y", "R-NEVER-1 "):
        assert not registry.RULE_ID.fullmatch(bad), bad
    assert registry.HEADING.pattern == rf"### ({registry.RULE_ID.pattern}): (\S.*)"
    assert registry.HEADING.match("### R-NEVER-12: Never x").group(1) == "R-NEVER-12"
    exceptions = (TEMPLATES / "tools/checks/exceptions.py").read_text()
    assert "from registry import RULE_ID" in exceptions and "RULE_ID = re.compile" not in exceptions
    schema = json.loads((CORE / "profile.schema.json").read_text())
    row = schema["properties"]["activated"]["items"]["properties"]
    assert row["rule"]["pattern"] == f"^{registry.RULE_ID.pattern}$"

    # a decision id is the guard's: four digits or more, ASCII only
    assert DECISION_ID.pattern == "[0-9]{4,}" and row["decision"]["pattern"] == f"^{DECISION_ID.pattern}$"
    checklib = load_tool("tools/checks/checklib.py")
    assert checklib.DECISION_ID.pattern == DECISION_ID.pattern
    decision = load_tool_from(CORE / "templates/tools/decision.py")
    for name in ("10000-something.md", "0001-initial-setup.md"):
        assert GUARD_FILE.fullmatch(name) and decision.FILE.fullmatch(name), name
    for name in ("١٢٣٤-arabic-digits.md", "123-short.md"):
        assert not GUARD_FILE.fullmatch(name) and not decision.FILE.fullmatch(name), name
    assert "checklib.DECISION_ID.pattern" in exceptions and r"\d{4,}" not in exceptions


def test_no_rendered_script_keeps_its_own_copy_of_the_rule_id_grammar():
    """ "Every parser imports one of the two": the grammar is written once, in tools/checks/registry.py. A second
    copy (the planted-test harness had one) can drift without any test seeing it."""
    import rekha
    from tests.pack.conftest import TEMPLATES

    owner = TEMPLATES / "tools/checks/registry.py"
    copies = []
    for folder in (TEMPLATES, rekha.CORE / "templates", rekha.CORE / "guard", rekha.ROOT / "adapters"):
        for path in sorted(folder.rglob("*.py")) + sorted(folder.rglob("*.py.j2")) + sorted(folder.rglob("*.tmpl")):
            rel = path.relative_to(rekha.ROOT).as_posix()
            if path != owner and not rel.startswith("core/guard/tests/"):  # the guard's own tests aren't rendered
                if "R-[A-Z" in path.read_text(encoding="utf-8"):
                    copies.append(rel)
    assert copies == [], f"import registry.RULE_ID instead of writing the grammar again: {copies}"


def load_tool_from(path: Path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"tool_{path.stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- plan 08 T9: what forces a rule's first activation, and rule tests at High ---------------------------------------

JOBS = (
    '"""Background jobs for the orders module."""\n\nfrom modules.core.api import job\n\n\n'
    '@job()\ndef send_reminders() -> None:\n    """Send the order reminders that are due."""\n'
)
SECOND_JOB = JOBS + '\n\n@job()\ndef expire_unpaid() -> None:\n    """Expire the orders left unpaid."""\n'
ENDPOINT = "backend/modules/orders/place_order/endpoint.py"
ROUTER = 'from ninja import Router\n\nrouter = Router(tags=["orders"])\n'
POST_ROUTE = '\n\n@router.post("/")\ndef place(request):\n    return {"placed": True}\n'
GET_ROUTE = '\n\n@router.get("/mine")\ndef mine(request):\n    return []\n'
JOB = "job:orders.send_reminders"
POST = "endpoint:POST /api/orders/place_order/"
GET = "endpoint:GET /api/orders/place_order/mine"
REMINDERS = "backend/modules/orders/tests/test_reminders.py"
WIRED = "backend/modules/orders/tests/test_reminders_wired.py"
CASES = ("blocked", "allowed", "boundary")
TABLE_HIGH = (
    "import pytest\n\nCASES = [\n"
    '    pytest.param(20, True, id="allowed-at-8pm"),\n'
    '    pytest.param(22, False, id="blocked-at-10pm"),\n'
    '    pytest.param(21, False, id="boundary-at-9pm"),\n]\n\n\n'
    '@pytest.mark.parametrize(("hour", "allowed"), CASES)\n'
    "def test_r_never_3_table(hour, allowed):\n    assert (hour < 21) is allowed\n"
)
OPTIONAL = {"entry_points": "Entry points", "not_applicable": "Not applicable", "boundary": "Boundary"}
# A pending behaviour rule in each fixture profile: (the rule, its module). full-high has its own.
BEHAVIOUR = {
    "full-high": ("R-NEVER-3", "orders"),
    "mid-medium": ("R-NEVER-3", "orders"),
    "min-low": ("R-NEVER-2", "stock"),
}


def shown(name: str) -> str:
    """`job:orders.send_reminders` as the checks print it: `job orders.send_reminders`."""
    return name.replace(":", " ", 1)


def way(name: str) -> str:
    """`job:orders.send_reminders` as an entry in docs/rules.md writes it: job `orders.send_reminders`."""
    kind, _, rest = name.partition(":")
    return f"{kind} `{rest}`"


def optional_lines(repo: Path, rule: str = "R-NEVER-3", **lines: str | None) -> None:
    """Set the entry's optional lines after `Why` (entry_points, not_applicable, boundary); None takes one out."""
    path = repo / "docs/rules.md"
    text = path.read_text().splitlines(keepends=True)
    start = next(n for n, line in enumerate(text) if line.startswith(f"### {rule}: "))
    why = next(n for n in range(start, len(text)) if text[n].startswith("- Why: "))
    end, kept = why + 1, {}
    while end < len(text) and (key := next((k for k, v in OPTIONAL.items() if text[end].startswith(f"- {v}: ")), None)):
        kept[key] = text[end].split(": ", 1)[1].rstrip("\n")
        end += 1
    kept.update(lines)
    new = [f"- {OPTIONAL[k]}: {kept[k]}\n" for k in OPTIONAL if kept.get(k) is not None]
    path.write_text("".join(text[: why + 1] + new + text[end:]))


def bullet_line(repo: Path, rule: str, name: str) -> int:
    lines = (repo / "docs/rules.md").read_text().splitlines()
    start = entry_line(repo, rule)
    return next(n for n in range(start, len(lines) + 1) if lines[n - 1].startswith(f"- {name}: "))


def through(entry: str) -> str:
    """What a wiring test asserts, going through `entry` itself: the job run by its name, the route called."""
    kind, _, name = entry.partition(":")
    if kind == "endpoint":
        method, _, path = name.partition(" ")
        return f'client_as("staff").{method.lower()}("{path}").status_code == 200'
    if kind == "event":
        return f'notify("{name}", order_id=1) is None'
    if kind == "command":
        return f'call_command("{name}") is None'
    return f'run_job("{name}") is None'


RUNS_JOB = f"    assert {through('job:orders.send_reminders')}\n"  # the body of a wiring test of JOB


def wiring(*cases: tuple[str, str], rule: str = "R-NEVER-3", head: str = "", fixture: str | None = None) -> str:
    """A wiring test file: one test per (entry, case), through `run_job` for a job and `client_as` for an endpoint
    (`fixture` asks for another one, and then the test goes through nothing)."""
    out = f"from tests.rules import harness\n{head}"
    for entry, case in cases:
        name = re.sub(r"[^a-z0-9]+", "_", entry.split(":", 1)[1].lower()).strip("_")
        kind = entry.split(":", 1)[0]
        asked = fixture or {"endpoint": "client_as", "event": "db", "command": "db"}.get(kind, "run_job")
        body = f"{fixture} is not None" if fixture else through(entry)
        out += (
            f'\n\n@harness.wired("{rule}", entry="{entry}", case="{case}")\n'
            f"def test_{slug(rule)}_wired_{name}_{case}({asked}):\n    assert {body}\n"
        )
    return out


def at_high(tmp_path: Path, rendered) -> Path:
    """full-high with R-NEVER-3 active: its table (blocked, allowed and boundary rows), one job, and the job's three
    wiring tests. Everything part B asks for."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / REMINDERS).write_text(TABLE_HIGH)
    activate(repo)
    (repo / "backend/modules/orders/tasks.py").write_text(JOBS)
    optional_lines(repo, entry_points=way(JOB), boundary="21:00 exactly is too late")
    (repo / WIRED).write_text(wiring(*[(JOB, case) for case in CASES]))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout
    return repo


def behaviour_repo(tmp_path: Path, rendered, profile: str) -> tuple[Path, str, str]:
    """A repo of `profile` with a pending behaviour rule: (repo, the rule, its module)."""
    rule, module = BEHAVIOUR[profile]
    if profile == "full-high":
        return copy_of(rendered(profile), tmp_path), rule, module
    never = {
        "id": rule,
        "text": "Never send a reminder after 9 pm",
        "capability": "rule-test",
        "params": {"module": module},
    }
    return render_variant(tmp_path, profile, lambda d: d["nevers"].append(never), profile=profile), rule, module


def table_for(rule: str) -> str:
    return TABLE.replace("r_never_3", slug(rule))


# A. what forces the first activation, at every level


@pytest.mark.parametrize("profile", ["full-high", "mid-medium", "min-low"])
def test_first_entry_point_requires_rule_activation(tmp_path, rendered, profile):
    repo, rule, module = behaviour_repo(tmp_path, rendered, profile)
    assert run_checks(repo, "rule-test").returncode == 0
    (repo / f"backend/modules/{module}/tasks.py").write_text(JOBS.replace("orders", module))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, rule) == [f"docs/rules.md:{bullet_line(repo, rule, 'Entry points')}"]
    assert f"{rule} is pending, and its module `{module}` has a way in it wasn't checked against: job {module}." in (
        done.stdout
    )
    # both fixes: switch the rule on, or say that it was looked at and doesn't apply
    assert f"make rule-activate RULE={rule} TARGET={module} DECISION=<id>" in done.stdout
    assert f"- Entry points: none apply yet (checked: job {module}.send_reminders)" in done.stdout
    optional_lines(repo, rule, entry_points=f"none apply yet (checked: job {module}.send_reminders)")
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


def test_none_apply_yet_must_name_every_way_in_the_module_has(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/modules/orders/tasks.py").write_text(JOBS)
    optional_lines(repo, entry_points="none apply yet (checked: job `orders.send_reminders`)")
    assert run_checks(repo, "rule-test").returncode == 0
    (repo / "backend/modules/orders/tasks.py").write_text(SECOND_JOB)  # a second job, added later, asks again
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and "it wasn't checked against: job orders.expire_unpaid.\nFix" in done.stdout
    assert "(checked: job orders.expire_unpaid, job orders.send_reminders)" in done.stdout  # the line to write
    optional_lines(repo, entry_points="none apply yet (checked: job orders.send_reminders, job orders.expire_unpaid)")
    assert run_checks(repo, "rule-test").returncode == 0
    (repo / ENDPOINT).write_text(ROUTER + POST_ROUTE)  # and so does a route
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and f"it wasn't checked against: {shown(POST)}.\nFix" in done.stdout, done.stdout


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_a_fresh_render_with_a_pending_rule_passes(tmp_path, rendered, profile):
    """A pending behaviour rule says `none yet`, and a new feature's endpoint.py has no route yet."""
    import subprocess
    import sys

    repo, rule, module = behaviour_repo(tmp_path, rendered, profile)
    [row] = [r for r in json.loads((repo / "tools/checks/rules.json").read_text()) if r["id"] == rule]
    assert (row["state"], row["waiting"]) == ("pending", [module])
    entry = (repo / "docs/rules.md").read_text().split(f"### {rule}: ", 1)[1].split("\n\n", 1)[0]
    assert entry.endswith("\n- Entry points: none yet"), entry
    assert run_checks(repo, "rule-test").returncode == 0
    done = subprocess.run(
        [sys.executable, "tools/scaffold/new_feature.py", module, "send_reminder"],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


MODEL = "from django.db import models\n\n{head}\n\n\nclass {name}({base}):\n    pass\n"


@pytest.mark.parametrize(
    ("profile", "capability", "rule", "target", "never"),
    [
        ("full-high", "immutable-record", "R-NEVER-2", "orders.PackedOrder", None),
        ("full-high", "immutable-record", "R-APPEND", "orders.Receipt", None),
        ("min-low", "immutable-record", "R-NEVER-2", "stock.Count", {"table": "stock.Count"}),
        ("full-high", "scoped-data", "R-NEVER-5", "orders.Receipt", {"models": ["orders.Receipt"]}),
    ],
)
def test_a_waiting_model_that_now_exists_fails_until_activated(
    tmp_path, rendered, profile, capability, rule, target, never
):
    if never is None:
        repo = copy_of(rendered(profile), tmp_path)
    else:
        row = {"id": rule, "text": "Never change a counted record", "capability": capability, "params": never}
        repo = render_variant(tmp_path, "waits", lambda d: d["nevers"].append(row), profile=profile)
    assert run_checks(repo, capability).returncode == 0  # the model isn't written: nothing to say
    app, name = target.split(".")
    models = repo / f"backend/modules/{app}/models.py"
    # a ScopedModel where R-TENANT asks for one; the model's line is the class's
    if profile == "full-high":
        models.write_text(MODEL.format(head="from modules.core.api import ScopedModel", name=name, base="ScopedModel"))
    else:
        models.write_text(MODEL.format(head="# one shop: no organisations", name=name, base="models.Model"))
    done = run_checks(repo, capability)
    assert done.returncode == 1 and broken(done, rule) == [f"backend/modules/{app}/models.py:6"], done.stdout
    assert f"{rule} is waiting for `{target}`, and that model now exists" in done.stdout
    assert f"Fix: `make rule-activate RULE={rule} TARGET={target} DECISION=<id>`" in done.stdout
    helpers.activate(repo, rule, target)
    done = run_checks(repo, capability)
    assert "is waiting for" not in done.stdout, done.stdout


def test_removed_wiring_test_cannot_make_rule_pending(tmp_path, rendered):
    """Deleting the tests an active rule needs doesn't change its state: its check fails instead."""
    import subprocess
    import sys

    repo = at_high(tmp_path, rendered)
    (repo / WIRED).unlink()
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and f"no `blocked` case for {shown(JOB)}" in done.stdout, done.stdout
    (repo / REMINDERS).unlink()
    done = run_checks(repo, "rule-test")
    assert "R-NEVER-3 is a rule without a test" in done.stdout, done.stdout
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}
    assert rows["R-NEVER-3"]["state"] == "active"
    rules = subprocess.run([sys.executable, "tools/rules.py", "check"], cwd=repo, text=True, capture_output=True)
    assert rules.returncode == 0, rules.stdout + rules.stderr


# B. rule tests at High


def test_entry_lines_are_optional_and_come_after_why():
    registry = load_tool("tools/checks/registry.py")
    base = ENTRY.format("rule-test (module `orders`)")
    [plain] = registry.parse(base)
    assert (plain.entry_points, plain.checked, plain.not_applicable, plain.boundary) == (None, None, {}, None)
    [entry] = registry.parse(
        base + "- Entry points: job `reminders.send_due`; endpoint `POST /api/reminders/{id}/send`\n"
        "- Not applicable: endpoint `GET /api/reminders` (read-only: it sends nothing)\n"
        "- Boundary: 21:00 exactly\n"
    )
    assert entry.entry_points == ["job:reminders.send_due", "endpoint:POST /api/reminders/{id}/send"]
    assert entry.not_applicable == {"endpoint:GET /api/reminders": "read-only: it sends nothing"}
    assert (entry.boundary, entry.no_boundary) == ("21:00 exactly", False)
    assert entry.lines == {"Entry points": 6, "Not applicable": 7, "Boundary": 8}
    [entry] = registry.parse(
        base + "- Entry points: none apply yet (checked: endpoint POST /api/orders, job orders.expire_unpaid)\n"
        "- Boundary: none (a yes/no rule)\n"
    )
    assert (entry.entry_points, entry.checked) == ([], ["endpoint:POST /api/orders", "job:orders.expire_unpaid"])
    assert entry.no_boundary
    [entry] = registry.parse(base + "- Entry points: none yet\n")
    assert (entry.entry_points, entry.checked) == ([], None)
    # the four bullets come first, in their order: an optional line before Why is a malformed entry
    text = "### R-X: a rule\n- Capability: none\n- Check: none\n- Planted violation: none\n- Entry points: none yet\n"
    with pytest.raises(registry.RegistryError) as raised:
        registry.parse(text + "- Why: x\n")
    assert raised.value.line == 5 and "`- Why: ...`" in str(raised.value)


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("- Entry points: task `orders.send_due`", "isn't a way in"),
        ("- Entry points: none apply yet", "says which ways in were checked"),
        ("- Not applicable: endpoint `GET /api/reminders`", "says why"),
        ("- Not applicable: endpoint `GET /api/reminders` ()", "says why"),
        ("- Boundary: none", "says why"),
        ("- Entry points: none yet\n- Entry points: none yet", "given twice"),
    ],
)
def test_a_malformed_optional_line_names_its_line_and_the_fix(line, words):
    registry = load_tool("tools/checks/registry.py")
    with pytest.raises(registry.RegistryError) as raised:
        registry.parse(ENTRY.format("rule-test (module `orders`)") + line + "\n")
    assert raised.value.line == 6 + line.count("\n") and words in str(raised.value), str(raised.value)
    assert "Fix: " in str(raised.value)


def test_high_needs_entry_points_on_an_active_behaviour_rule(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / REMINDERS).write_text(TABLE_HIGH)
    activate(repo)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout  # `none yet`, and the module has no way in
    optional_lines(repo, entry_points=None)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, "R-NEVER-3") == [f"docs/rules.md:{entry_line(repo, 'R-NEVER-3')}"]
    assert "R-NEVER-3 has no `- Entry points:` line" in done.stdout, done.stdout


@pytest.mark.parametrize("missing", CASES)
def test_each_entry_point_needs_blocked_allowed_and_boundary(tmp_path, rendered, missing):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(wiring(*[(JOB, c) for c in CASES if c != missing], (JOB, "retried")))
    done = run_checks(repo, "rule-test")
    where = f"docs/rules.md:{bullet_line(repo, 'R-NEVER-3', 'Entry points')}"
    assert done.returncode == 1 and broken(done, "R-NEVER-3") == [where], done.stdout
    assert f"no `{missing}` case for {shown(JOB)}" in done.stdout


def test_boundary_none_with_a_reason_lifts_the_wiring_case_and_the_table_row(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(wiring((JOB, "blocked"), (JOB, "allowed")))
    (repo / REMINDERS).write_text(TABLE_HIGH.replace('    pytest.param(21, False, id="boundary-at-9pm"),\n', ""))
    done = run_checks(repo, "rule-test")
    assert f"no `boundary` case for {shown(JOB)}" in done.stdout, done.stdout
    assert "has no row whose id starts with `boundary`" in done.stdout
    optional_lines(repo, boundary="none (a reminder either goes or it doesn't)")
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


def test_table_rows_need_blocked_allowed_and_boundary_ids_at_high(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    (repo / REMINDERS).write_text(TABLE)  # rows with no ids
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, "R-NEVER-3") == [f"{REMINDERS}:7"], done.stdout
    assert "has no row whose id starts with `blocked`, `allowed` or `boundary`" in done.stdout
    ids = 'CASES, ids=["allowed-8pm", "blocked-10pm", "boundary-9pm"])'
    (repo / REMINDERS).write_text(TABLE.replace("(22, False)]", "(22, False), (21, False)]").replace("CASES)", ids))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


def test_named_entry_point_must_exist(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    (repo / "backend/modules/orders/tasks.py").write_text(JOBS.replace("send_reminders", "send_due"))  # renamed
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1, done.stdout
    assert f"names {shown(JOB)}, which isn't a way in of `orders` (it has: job orders.send_due)" in done.stdout


def test_a_new_way_in_on_an_active_rules_module_must_be_covered_or_not_applicable(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    (repo / ENDPOINT).write_text(ROUTER + POST_ROUTE + GET_ROUTE)  # two endpoints, added after activation
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1, done.stdout
    for name in (POST, GET):
        assert f"the module `orders` has a way in R-NEVER-3 doesn't account for: {shown(name)}" in done.stdout
    assert "`- Entry points:`" in done.stdout and "`- Not applicable:`" in done.stdout  # both fixes
    optional_lines(
        repo,
        entry_points=f"{way(JOB)}; {way(POST)}",
        not_applicable=f"{way(GET)} (read-only: it sends nothing)",
    )
    (repo / WIRED).write_text(wiring(*[(entry, case) for entry in (JOB, POST) for case in CASES]))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


def test_not_applicable_needs_a_reason_and_a_way_in_that_exists(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    optional_lines(repo, not_applicable=way(GET))  # no reason
    done = run_checks(repo, "rule-test")
    where = f"docs/rules.md:{bullet_line(repo, 'R-NEVER-3', 'Not applicable')}"
    assert done.returncode == 1 and broken(done, "R-RULES") == [where] and "says why" in done.stdout, done.stdout
    optional_lines(repo, not_applicable=f"{way(GET)} (read-only: it sends nothing)")
    done = run_checks(repo, "rule-test")  # no such route: the line can't go stale
    assert done.returncode == 1 and broken(done, "R-NEVER-3") == [where], done.stdout
    assert f"`- Not applicable:` names {shown(GET)}, which isn't a way in of `orders`" in done.stdout
    (repo / ENDPOINT).write_text(ROUTER + GET_ROUTE)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("profile", ["min-low", "mid-medium"])
def test_a_new_way_in_is_not_asked_about_below_high(tmp_path, rendered, profile):
    repo, rule, module = behaviour_repo(tmp_path, rendered, profile)
    (repo / f"backend/modules/{module}/tests").mkdir(exist_ok=True)
    (repo / f"backend/modules/{module}/tests/test_reminders.py").write_text(table_for(rule))
    helpers.activate(repo, rule, module)
    (repo / f"backend/modules/{module}/tasks.py").write_text(SECOND_JOB.replace("orders", module))
    assert run_checks(repo, "rule-test").returncode == 0
    optional_lines(repo, rule, entry_points=None)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    ("head", "fixture", "problem"),
    [
        ("from modules.orders.place_order import logic\n", None, "imports the module's logic"),
        ("from modules.orders.place_order.logic import decide\n", None, "imports the module's logic"),
        ("import modules.orders.place_order.logic\n", None, "imports the module's logic"),
        ("", "db", "uses none of client, client_as and run_job"),
    ],
)
def test_wiring_test_that_imports_logic_or_uses_no_entry_fixture_fails(tmp_path, rendered, head, fixture, problem):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(wiring(*[(JOB, case) for case in CASES], head=head, fixture=fixture))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and problem in done.stdout, done.stdout
    assert {p.split(":")[0] for p in broken(done, "R-NEVER-3")} >= {WIRED}


def test_wiring_test_may_import_the_adapters_fakes(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    head = "from modules.orders.adapters import FakeSms\n"
    (repo / WIRED).write_text(wiring(*[(JOB, case) for case in CASES], head=head))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda t: "import pytest\n" + t.replace("@harness.wired", "@pytest.mark.skip\n@harness.wired"), "skipped"),
        (
            lambda t: (
                "import pytest\n" + t.replace("    assert run_job", '    pytest.skip("later")\n    assert run_job')
            ),
            "skipped",
        ),
        (
            lambda t: t.replace(RUNS_JOB, '    run_job("orders.send_reminders")\n'),
            "asserts nothing",
        ),
        (lambda t: t.replace(RUNS_JOB, '    run_job("orders.send_reminders")\n    assert True\n'), "asserts nothing"),
    ],
)
def test_skipped_or_assertless_wiring_test_fails(tmp_path, rendered, change, problem):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(change(wiring(*[(JOB, case) for case in CASES])))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and problem in done.stdout, done.stdout
    assert {p.split(":")[0] for p in broken(done, "R-NEVER-3")} >= {WIRED}


def wired_job(case: str, body: str, *, above: str = "", name: str | None = None, args: str = "run_job") -> str:
    """One wiring test of JOB, written out: its body, what stands above its mark, its name and its arguments."""
    name = name or f"test_r_never_3_wired_send_reminders_{case}"
    return f'\n\n{above}@harness.wired("R-NEVER-3", entry="{JOB}", case="{case}")\ndef {name}({args}):\n{body}'


HEAD = "import pytest\n\nfrom tests.rules import harness\n"


@pytest.mark.parametrize(
    ("body", "args"),
    [
        ("    sent = []\n    assert sent == []\n", "run_job"),  # the fixture asked for, and never called
        ('    assert run_job("orders.expire_unpaid") is None\n', "run_job"),  # another job than the one it names
        ('    assert client_as("staff").post("/api/orders/place_order/").status_code == 200\n', "client_as"),
    ],
)
def test_a_wiring_test_runs_the_job_it_names(tmp_path, rendered, body, args):
    """Reviewer's attack: three tests that carry the job's mark and never run the job. The mark alone proves
    nothing, so the test itself calls `run_job` with the name its mark gives."""
    repo = at_high(tmp_path, rendered)
    (repo / "backend/modules/orders/tasks.py").write_text(SECOND_JOB)
    optional_lines(repo, not_applicable="job `orders.expire_unpaid` (it sends nothing)")
    assert run_checks(repo, "rule-test").returncode == 0
    (repo / WIRED).write_text(HEAD + "".join(wired_job(case, body, args=args) for case in CASES))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and "it never runs job orders.send_reminders" in done.stdout, done.stdout
    assert 'run_job("orders.send_reminders")' in done.stdout  # what to write
    assert {p.split(":")[0] for p in broken(done, "R-NEVER-3")} >= {WIRED}
    for case in CASES:  # and a test that proves nothing covers no case
        assert f"no `{case}` case for {shown(JOB)}" in done.stdout


ORDER_ROUTE = '\n\n@router.post("/{order_id}/pay")\ndef pay(request, order_id: int):\n    return {"paid": True}\n'
PAY = "endpoint:POST /api/orders/place_order/{order_id}/pay"


def endpoint_test(case: str, call: str, args: str = "client_as") -> str:
    return (
        f'\n\n@harness.wired("R-NEVER-3", entry="{PAY}", case="{case}")\n'
        f"def test_r_never_3_wired_pay_{case}({args}):\n    order_id = 7\n    assert {call}.status_code == 200\n"
    )


@pytest.mark.parametrize(
    ("call", "args", "good"),
    [
        ('client_as("staff").post(f"/api/orders/place_order/{order_id}/pay")', "client_as", True),
        ('client_as("staff").post("/api/orders/place_order/%s/pay" % order_id, {"x": 1})', "client_as", True),
        ('client.post("/api/orders/place_order/{}/pay".format(order_id))', "client", True),
        ('client.post(path="/api/orders/place_order/7/pay?fast=1")', "client", True),
        ('client_as("staff").post("/api/orders/place_order/")', "client_as", False),  # another route
        ('client_as("staff").get(f"/api/orders/place_order/{order_id}/pay")', "client_as", False),  # another method
        (
            'client_as("staff").post(f"/api/{order_id}/place_order/7/pay")',
            "client_as",
            False,
        ),  # a value where a name is
        ("client_as", "client_as", False),  # the fixture, never called
        ('run_job("orders.send_reminders")', "run_job", False),  # a job, for an endpoint's mark
    ],
)
def test_a_wiring_test_calls_the_route_it_names(tmp_path, rendered, call, args, good):
    repo = at_high(tmp_path, rendered)
    (repo / ENDPOINT).write_text(ROUTER + POST_ROUTE + ORDER_ROUTE)
    optional_lines(
        repo, entry_points=f"{way(JOB)}; {way(PAY)}", not_applicable=f"{way(POST)} (it only places the order)"
    )
    text = wiring(*[(JOB, case) for case in CASES]) + "".join(endpoint_test(case, call, args) for case in CASES)
    (repo / WIRED).write_text(text)
    done = run_checks(repo, "rule-test")
    if good:
        assert done.returncode == 0, done.stdout
        return
    assert done.returncode == 1, done.stdout
    assert "it never calls endpoint POST /api/orders/place_order/{order_id}/pay" in done.stdout, done.stdout
    assert '.post("/api/orders/place_order/{order_id}/pay")' in done.stdout and "client_as(role)" in done.stdout


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        # one name three times: pytest runs the last `def` only
        ("".join(wired_job(case, RUNS_JOB, name="test_r_never_3_wired") for case in CASES), "replaces it"),
        # three marks on one test: one body can't be the blocked case, the allowed case and the boundary
        (
            "\n\n"
            + "".join(f'@harness.wired("R-NEVER-3", entry="{JOB}", case="{c}")\n' for c in CASES)
            + f"def test_r_never_3_wired_every_case(run_job):\n{RUNS_JOB}",
            "more than one wired mark",
        ),
        # a table of no rows: collected, and never run
        (
            "".join(
                wired_job(c, RUNS_JOB, above='@pytest.mark.parametrize("hour", [])\n', args="run_job, hour")
                for c in CASES
            ),
            "parametrized over no rows",
        ),
        # skipped by a mark kept under another name
        (
            'later = pytest.mark.skip(reason="later")\n'
            + "".join(wired_job(c, RUNS_JOB, above="@later\n") for c in CASES),
            "skipped or marked to fail",
        ),
        ("pytestmark: list = [pytest.mark.skip]\n" + "".join(wired_job(c, RUNS_JOB) for c in CASES), "skipped"),
        (
            'missing = pytest.importorskip("a_package_nobody_installed")\n'
            + "".join(wired_job(c, RUNS_JOB) for c in CASES),
            "skipped",
        ),
        # it leaves before it asserts
        ("".join(wired_job(c, "    return\n" + RUNS_JOB) for c in CASES), "returns before its end"),
    ],
)
def test_a_wiring_test_pytest_never_runs_covers_no_case(tmp_path, rendered, text, problem):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(HEAD + text)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and problem in done.stdout, done.stdout
    assert {p.split(":")[0] for p in broken(done, "R-NEVER-3")} >= {WIRED}
    assert f"no `blocked` case for {shown(JOB)}" in done.stdout


def test_a_skip_mark_kept_for_another_test_skips_only_that_test(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    text = HEAD + 'later = pytest.mark.skip(reason="later")\n' + "".join(wired_job(c, RUNS_JOB) for c in CASES)
    (repo / WIRED).write_text(text + "\n\n@later\ndef test_something_else():\n    assert 1 + 1 == 2\n")
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    "body",
    [
        "    from modules.orders import place_order\n    assert place_order.logic.decide(22) is False\n",
        '    import importlib\n    assert importlib.import_module("modules.orders.place_order.logic").decide(22)\n',
    ],
)
def test_a_wiring_test_that_reaches_logic_without_importing_it_by_name_fails(tmp_path, rendered, body):
    repo = at_high(tmp_path, rendered)
    (repo / WIRED).write_text(HEAD + "".join(wired_job(c, RUNS_JOB + body) for c in CASES))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and "the module's logic" in done.stdout, done.stdout


@pytest.mark.parametrize("profile", ["full-high", "mid-medium", "min-low"])
@pytest.mark.parametrize("capability", ["rule-test (module `core`)", "none"])
def test_a_pending_rules_entry_cannot_be_pointed_away_from_its_module(tmp_path, rendered, profile, capability):
    """Reviewer's attack: docs/rules.md is the team's file. Pointing a behaviour rule's entry at a module with no
    way in (or at no check at all) must not silence the question a new way in asks: the rule's module is the one
    tools/checks/rule_test.toml has, which the profile wrote."""
    repo, rule, module = behaviour_repo(tmp_path, rendered, profile)
    (repo / f"backend/modules/{module}/tasks.py").write_text(JOBS.replace("orders", module))
    assert run_checks(repo, "rule-test").returncode == 1  # the new job asks
    path = repo / "docs/rules.md"
    head, entry = path.read_text().split(f"### {rule}: ", 1)
    entry = entry.replace(f"- Capability: rule-test (module `{module}`)", f"- Capability: {capability}", 1)
    path.write_text(f"{head}### {rule}: {entry}")
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and broken(done, rule) == [f"docs/rules.md:{entry_line(repo, rule)}"], done.stdout
    assert f"{rule}'s entry doesn't say `rule-test (module `{module}`)`" in done.stdout, done.stdout
    assert "tools/checks/rule_test.toml" in done.stdout and "Fix: " in done.stdout


def test_an_active_rules_entry_cannot_be_pointed_away_from_its_module(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    path = repo / "docs/rules.md"
    path.write_text(path.read_text().replace("rule-test (module `orders`)", "rule-test (module `core`)", 1))
    optional_lines(repo, entry_points="none yet")
    (repo / "backend/modules/core/tests/test_reminders.py").write_text(TABLE_HIGH)
    (repo / REMINDERS).unlink()
    (repo / WIRED).unlink()
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and "R-NEVER-3's entry doesn't say `rule-test (module `orders`)`" in done.stdout


def test_a_wired_test_names_a_rule_and_an_entry_the_registry_has(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    stray = "backend/modules/orders/tests/test_zz_wired.py"
    (repo / stray).write_text(wiring((JOB, "blocked"), rule="R-NEVER-33"))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and [p.split(":")[0] for p in broken(done, "R-RULES")] == [stray], done.stdout
    assert "names R-NEVER-33, which docs/rules.md has no behaviour rule for" in done.stdout
    (repo / stray).write_text(wiring(("job:orders.expire_unpaid", "blocked")))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and [p.split(":")[0] for p in broken(done, "R-NEVER-3")] == [stray], done.stdout
    assert "names the entry job orders.expire_unpaid, which R-NEVER-3's `- Entry points:` line doesn't have" in (
        done.stdout
    )


@pytest.mark.parametrize("profile", ["min-low", "mid-medium"])
def test_lower_levels_need_only_the_table_test_for_an_active_rule(tmp_path, rendered, profile):
    repo, rule, module = behaviour_repo(tmp_path, rendered, profile)
    helpers.activate(repo, rule, module)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and f"{rule} is a rule without a test" in done.stdout, done.stdout
    (repo / f"backend/modules/{module}/tests").mkdir(exist_ok=True)
    (repo / f"backend/modules/{module}/tests/test_reminders.py").write_text(table_for(rule))  # rows without ids
    (repo / f"backend/modules/{module}/tasks.py").write_text(JOBS.replace("orders", module))  # and no wiring test
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_the_rule_tests_know_the_level_and_the_harness_marks_wiring_tests(rendered, profile):
    repo = rendered(profile)
    strictness = json.loads((repo / ".rekha/profile.json").read_text())["strictness"]
    assert {i["level"] for i in instances(repo, "rule-test")} == {strictness}
    [row] = [r for r in json.loads((repo / "tools/checks/rules.json").read_text()) if r["id"] == "R-RULES"]
    assert row["text"] == (
        "Every behaviour rule in `docs/rules.md` has its table test once what it applies to is built; at High, also "
        "a test through each real way in, for the blocked case, the allowed case and the boundary"
    )
    harness = load_registered(repo / "backend/tests/rules/harness.py", f"harness_{profile.replace('-', '_')}")

    def test_x(run_job):
        assert run_job

    assert harness.wired("R-NEVER-3", entry=JOB, case="blocked")(test_x) is test_x
    assert test_x.__dict__["rekha_wired"] == ("R-NEVER-3", JOB, "blocked")
    for bad in ({"case": "edge"}, {"entry": "orders.send_reminders"}, {"rule": "never-3"}):
        given = {"rule": "R-NEVER-3", "entry": JOB, "case": "allowed"} | bad
        with pytest.raises(ValueError, match="Fix: "):
            harness.wired(given.pop("rule"), **given)
    conftest = (repo / "backend/conftest.py").read_text()
    assert "def client_as(" in conftest and "def run_job(" in conftest
    # at High a behaviour rule's planted example has a wiring test that proves nothing, as well as its tables
    rule_test = load_tool("tools/checks/rule_test.py")
    instance = {"rule": "R-NEVER-3", "module": "orders", "message": "m", "fix": "f", "level": strictness}
    wired = [p for p in rule_test.planted(instance, 1) if p.endswith("_wired.py")]
    assert wired == (["backend/modules/orders/tests/_planted_r_never_3_1_wired.py"] if strictness == "high" else [])


# --- plan 08 T9, in installed repos ----------------------------------------------------------------------------------


@pytest.mark.sample
def test_planted_missing_case_is_caught(installed):
    """An active rule at High with a job and its wiring tests, one case short: the check names the case and the
    way in. Done in the installed repo, then put back."""
    repo = installed("full-high")
    keep = {
        rel: (repo / rel).read_text()
        for rel in (".rekha/profile.json", "docs/rules.md", "backend/modules/orders/tasks.py")
    }
    added = [REMINDERS, WIRED, "backend/tests/rules/planted/r_never_3.py"]
    try:
        (repo / REMINDERS).write_text(TABLE_HIGH)
        activate(repo)
        (repo / "backend/modules/orders/tasks.py").write_text(JOBS)
        optional_lines(repo, entry_points=way(JOB), boundary="21:00 exactly is too late")
        (repo / WIRED).write_text(wiring((JOB, "blocked"), (JOB, "allowed")))
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "rule-test")
        line = bullet_line(repo, "R-NEVER-3", "Entry points")
        expected = f"R-NEVER-3 broken in docs/rules.md:{line}: no `boundary` case for {shown(JOB)}."
        assert done.returncode == 1 and expected in done.stdout, done.stdout + done.stderr
        (repo / WIRED).write_text(wiring(*[(JOB, case) for case in CASES]))
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "rule-test")
        assert done.returncode == 0, done.stdout + done.stderr
        # the rule's planted test proves the check at High too: it plants a wiring test that proves nothing
        done = in_repo(repo, "uv", "run", "pytest", added[2], "-q", "-p", "no:cacheprovider")
        assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    finally:
        for rel, text in keep.items():
            (repo / rel).write_text(text)
        for rel in added[:2]:
            (repo / rel).unlink(missing_ok=True)
        render(repo / ".rekha/profile.json", repo)  # pending again: the planted test goes, rules.json follows


RUN_JOB_TASKS = '''"""Background jobs for the orders module."""

from modules.core.api import job

SENT: list[int] = []


@job()
def send_reminders(hour: int) -> None:
    """Send the order reminders that are due: none from 9 pm."""
    if hour < 21:
        SENT.append(hour)


def plain() -> None:
    """Not a job."""


@job()
def resend() -> None:
    """A job the module then hides behind a plain function."""


resend = plain  # noqa: F811


def _quiet(hour: int) -> None:
    """A job declared as a call, with nothing bound to it: the worker knows it by this function's name."""
    SENT.append(-hour)


job()(_quiet)
'''
OTHER_FILE_JOB = """from modules.core.api import job
from modules.orders.tasks import SENT


@job()
def expire(hour: int) -> None:
    SENT.append(100 + hour)
"""
RUN_JOB_TESTS = """import pytest

from modules.orders import tasks


def test_run_job_runs_the_registered_job(run_job):
    tasks.SENT.clear()
    run_job("job:orders.send_reminders", hour=20)
    run_job("orders.send_reminders", hour=22)
    assert tasks.SENT == [20]


def test_a_name_that_isnt_a_way_in_is_refused(run_job):
    with pytest.raises(LookupError, match="job:orders.plain isn't a way in of the module orders"):
        run_job("orders.plain")


def test_the_name_and_the_registered_task_are_the_same(run_job):
    with pytest.raises(LookupError, match="isn't the task the worker registered"):
        run_job("job:orders.resend")


def test_a_job_outside_tasks_py_and_an_unbound_one_run_too(run_job):
    tasks.SENT.clear()
    run_job("job:orders.place_order.jobs.expire", hour=1)
    run_job("orders._quiet", hour=2)
    assert tasks.SENT == [101, -2]


def test_a_later_action_runs_through_its_runner(run_job, later_actions):
    from django.db import transaction

    from modules.accounts.api import Organisation
    from modules.core.api import scoped
    from modules.orders.place_order import workflow

    workflow.SENT.clear()
    shop = Organisation.objects.create(name="Shop A")
    with scoped(shop), transaction.atomic():  # this sample has organisations: an action is recorded in one
        workflow.remind.record(key="order:7", order_id=7)
    assert run_job("later:orders.place_order.remind") == 1
    assert run_job("later:orders.place_order.remind") == 1  # a second job for the action finds it done
    assert workflow.SENT == [f"org{shop.pk}:orders.place_order.remind:order:7"]  # the key a handler is given
    assert [(a["key"], a["status"], a["tries"]) for a in later_actions("orders.place_order.remind")] == [
        ("order:7", "done", 1)
    ]


def test_a_name_that_isnt_a_later_action_is_refused(run_job):
    with pytest.raises(LookupError, match="isn't a later action of the module orders"):
        run_job("later:orders.place_order.refund")
"""
RUN_JOB_WORKFLOW = '''"""A later action for run_job's test."""

from modules.core.api import later

SENT: list[str] = []


@later("orders.place_order.remind")
def remind(*, key: str, order_id: int) -> None:
    SENT.append(key)
'''


@pytest.mark.sample
def test_run_job_runs_the_registered_job_and_a_later_action(tmp_path, rendered):
    """`run_job` resolves a way in's name to the real Procrastinate task and runs it in the test process. A later
    action runs through the runner job, as the worker runs it (plan 08 T8)."""
    from tests.pack.conftest import compose_down, make_setup

    repo = copy_of(rendered("full-high"), tmp_path, "run-job")
    try:
        make_setup(repo)
        (repo / "backend/modules/orders/tasks.py").write_text(RUN_JOB_TASKS)
        (repo / "backend/modules/orders/place_order/jobs.py").write_text(OTHER_FILE_JOB)
        (repo / "backend/modules/orders/tests/test_run_job.py").write_text(RUN_JOB_TESTS)
        (repo / "backend/modules/orders/place_order/workflow.py").write_text(RUN_JOB_WORKFLOW)
        done = in_repo(
            repo, "uv", "run", "pytest", "backend/modules/orders/tests/test_run_job.py", "-q", "-p", "no:cacheprovider"
        )
        assert done.returncode == 0 and "6 passed" in done.stdout, done.stdout[-4000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)


def load_registered(path: Path, name: str):
    """A rendered module imported under `name`, registered while it runs (its dataclasses look themselves up)."""
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# --- plan 08 T4: an event handler and a management command are ways in too ------------------------------------------

HANDLERS = (
    "from modules.core.api import subscribe\n\n\n"
    '@subscribe("payment.failed")\ndef on_failed(order_id: int) -> None:\n    """Tell the shop."""\n'
)
COMMAND = (
    "from django.core.management.base import BaseCommand\n\n\n"
    "class Command(BaseCommand):\n    def handle(self, *args, **options):\n        return None\n"
)
EVENT = "event:payment.failed"
RUN_COMMAND = "command:send_due_reminders"
CALLS = "from django.core.management import call_command\n\nfrom modules.core.api import notify\n"


def test_an_event_handler_and_a_command_are_ways_in_a_rule_must_account_for(tmp_path, rendered):
    repo = at_high(tmp_path, rendered)
    (repo / "backend/modules/orders/handlers.py").write_text(HANDLERS)
    (repo / "backend/modules/orders/management/commands").mkdir(parents=True)
    (repo / "backend/modules/orders/management/commands/send_due_reminders.py").write_text(COMMAND)
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1, done.stdout
    for name in (EVENT, RUN_COMMAND):
        assert f"the module `orders` has a way in R-NEVER-3 doesn't account for: {shown(name)}" in done.stdout
    optional_lines(repo, entry_points=f"{way(JOB)}; {way(EVENT)}; {way(RUN_COMMAND)}")
    cases = [(entry, case) for entry in (JOB, EVENT, RUN_COMMAND) for case in CASES]
    (repo / WIRED).write_text(wiring(*cases, head=CALLS))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize(
    ("entry", "body", "problem"),
    [
        (EVENT, 'notify("payment.received", order_id=1) is None', "never notifies payment.failed"),
        (RUN_COMMAND, 'call_command("another") is None', "never runs the command send_due_reminders"),
    ],
)
def test_a_wiring_test_of_an_event_or_a_command_must_go_through_it(tmp_path, rendered, entry, body, problem):
    repo = at_high(tmp_path, rendered)
    (repo / "backend/modules/orders/handlers.py").write_text(HANDLERS)
    (repo / "backend/modules/orders/management/commands").mkdir(parents=True)
    (repo / "backend/modules/orders/management/commands/send_due_reminders.py").write_text(COMMAND)
    optional_lines(repo, entry_points=f"{way(JOB)}; {way(EVENT)}; {way(RUN_COMMAND)}")
    text = wiring(*[(e, c) for e in (JOB, EVENT, RUN_COMMAND) for c in CASES], head=CALLS)
    (repo / WIRED).write_text(text.replace(through(entry), body, 1))
    done = run_checks(repo, "rule-test")
    assert done.returncode == 1 and problem in done.stdout, done.stdout
