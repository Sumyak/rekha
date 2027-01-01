"""R080, the adversarial review: the ways an ordinary agent reaches a service from the wrong module, and the ordinary
code a never must leave alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.checks.helpers import planting, run_checks
from tests.checks.test_never_patterns import caught, never
from tests.pack.conftest import load_tool, render_variant

MESSAGING = "backend/modules/messaging"
HOST = "https://graph.example.com"
TEXT = "Every message only through the messaging module"


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    def edit(data):
        data["modules"]["layers"].append(["messaging"])
        allowed = [f"{MESSAGING}/**"]
        data["nevers"] += [
            never("graph.example.com", allowed, TEXT, 2),
            never("graph.example.com", [*allowed, "backend/config/**"], TEXT, 3),
            never("https://graph.example.com/{version}/{phone_id}/messages", allowed, TEXT, 4),
            never("https://graph.example.com/v20.0/PHONE_ID/messages", allowed, TEXT, 5),
            never("https://graph.example.com/v20.0/:id/messages", allowed, TEXT, 6),
        ]

    return render_variant(tmp_path_factory.mktemp("ways"), "ways", edit)


def found(repo: Path, rule: str, files: dict[str, str]) -> set[str]:
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", rule, *files)
    assert done.returncode in (0, 1) and not done.stderr, done.stderr
    return caught(done, rule)


GATEWAY = f'import httpx\n\nGRAPH_URL = "{HOST}/v20.0"\nNAME = "Graph"\n\n\nclass Gateway:\n    BASE = GRAPH_URL\n'
USE = "\n\n\ndef send(n):\n    httpx.post(f'{URL}/{n}/messages')\n"


@pytest.mark.parametrize(
    "code",
    [
        "import httpx\nfrom modules.messaging.gateway import GRAPH_URL as URL\n" + USE,
        "import httpx\nfrom modules.messaging.links import GRAPH_URL as URL\n" + USE,  # handed on by another file
        "import httpx\nfrom modules.messaging import gateway\n\nURL = gateway.GRAPH_URL\n" + USE,
        "import httpx\nimport modules.messaging.gateway\n\nURL = modules.messaging.gateway.GRAPH_URL\n" + USE,
        "import httpx\nfrom ..messaging.gateway import GRAPH_URL as URL\n" + USE,
        "import httpx\nfrom modules.messaging.gateway import Gateway\n\nURL = Gateway.BASE\n" + USE,
        "import httpx\nfrom modules.messaging.links import CHOSEN as URL\n" + USE,
        "import httpx\nfrom modules.messaging.links import WITH_DEFAULT as URL\n" + USE,
        "from modules.messaging.links import client\n\n\ndef send(n):\n    client.post(f'/{n}/messages')\n",
    ],
)
def test_the_address_borrowed_from_the_allowed_module_is_caught(repo, code):
    kept = {
        f"{MESSAGING}/gateway.py": GATEWAY,
        f"{MESSAGING}/links.py": (
            "import os\n\nimport httpx\n\nfrom .gateway import GRAPH_URL\n\n"
            'CHOSEN = "https://sandbox.example.org" if os.name == "nt" else GRAPH_URL\n'
            f'WITH_DEFAULT = os.environ.get("X_URL", "{HOST}")\n'
            "client = httpx.Client(base_url=GRAPH_URL)\n"
        ),
    }
    assert found(repo, "R-NEVER-2", kept | {"backend/modules/stock/zz_use.py": code}) == {
        "backend/modules/stock/zz_use.py"
    }


def test_what_else_the_allowed_module_offers_is_left_alone(repo):
    """Other modules are meant to use it: a name, a function, or an object of its own that holds the address."""
    files = {
        f"{MESSAGING}/gateway.py": GATEWAY
        + '\n\ngateway = Gateway()\n\n\ndef send(n):\n    return f"{GRAPH_URL}/{n}"\n',
        "backend/modules/stock/zz_use.py": (
            "from modules.messaging import gateway as module\n"
            "from modules.messaging.gateway import NAME, Gateway, gateway, send\n\n"
            "send(1)\nmodule.send(NAME)\ngateway.go()\nGateway()\n"
        ),
    }
    assert found(repo, "R-NEVER-2", files) == set()


def test_an_address_kept_in_allowed_settings_is_caught_where_it_is_used(repo):
    use = 'import httpx\nfrom django.conf import settings\n\nhttpx.post(f"{settings.GRAPH_URL}/1/messages")\n'
    files = {"backend/config/settings/zz_more.py": f'GRAPH_URL = "{HOST}"\n', "backend/modules/stock/zz_use.py": use}
    assert found(repo, "R-NEVER-3", files) == {"backend/modules/stock/zz_use.py"}


@pytest.mark.parametrize("rule", ["R-NEVER-4", "R-NEVER-5", "R-NEVER-6"])
def test_a_blank_in_the_owners_address_stands_for_whatever_fills_it(repo, rule):
    """Copied from the service's docs, `{version}/{phone_id}` is never what code holds: a call with both filled in
    passed, and its planted example, with the same blank, was caught."""
    files = {
        "backend/modules/stock/zz_plain.py": f'import httpx\n\nhttpx.post("{HOST}/v21.0/123456/messages")\n',
        "backend/modules/stock/zz_joined.py": (
            f'import httpx\n\n\ndef f(n):\n    httpx.post("{HOST}/v21.0/" + n + "/messages")\n'
        ),
        "backend/modules/stock/zz_fine.py": f'URL = "{HOST}/v21.0/123456/media"\n',
    }
    assert found(repo, rule, files) == {"backend/modules/stock/zz_plain.py", "backend/modules/stock/zz_joined.py"}


def test_the_planted_example_fills_the_blanks_in():
    examples = load_tool("tools/checks/never_examples.py")
    for pattern in ("{version}/{id}/messages", "v20.0/PHONE_ID/messages", "v20.0/:id/messages", "v20.0/*/messages"):
        for side in (examples.python, examples.typescript):
            call = side(f"https://graph.example.com/{pattern}")["call"]
            assert not any(blank in call for blank in ("{version}", "{id}", "PHONE_ID", ":id", "*")), call
            assert "/messages" in call


# --- personal data: a name that isn't a person's -------------------------------------------------------------------

LOG = "import logging\n\nlog = logging.getLogger(__name__)\n\n\n"


@pytest.mark.parametrize("line", ["file_name", "task.name", "module_name", "row.event_name", "path.name", "class_name"])
def test_the_name_of_a_thing_is_not_a_persons(line):
    runner = load_tool("tools/checks/pii_guard.py")
    text = f'{LOG}def f(row, task, path):\n    log.info("x %s", {line})\n'
    for word in ({"fields": ["names"]}, {"fields": ["name"]}, {"texts": ["People's names"]}):
        kinds, fields, texts = runner.looked_for({"rule": "R-NEVER-2", **word})
        assert runner.code_problems(text, ["logs"], fields, kinds, texts) == [], word


@pytest.mark.parametrize("line", ["user.name", "patient_name", "member.name", "row.full_name", "current_user.name"])
def test_and_a_persons_still_is(line):
    runner = load_tool("tools/checks/pii_guard.py")
    text = f'{LOG}def f(row, user):\n    log.info("x %s", {line})\n'
    kinds, fields, texts = runner.looked_for({"rule": "R-NEVER-2", "fields": ["names"]})
    assert runner.code_problems(text, ["logs"], fields, kinds, texts)


@pytest.mark.parametrize(
    "word",
    ["names", "patient names", "addresses", "phone numbers", "email", "date of birth", "diagnosis", "card number"],
)
def test_a_personal_data_never_breaks_nothing_in_the_repo_rekha_writes(rendered, word):
    """`names` refused 24 lines of a fresh repo, whose settings and background actions have names too."""
    runner = load_tool("tools/checks/pii_guard.py")
    repo = rendered("full-high")
    [pii] = [i for i in runner.checklib.load_instances("pii-guard", repo) if i["rule"] == "R-PII"]
    key = "texts" if " " in word else "fields"
    row = {**pii, "rule": "R-NEVER-1", "kinds": [], "fields": [], key: [word]}
    assert [f"{v.path}:{v.line} {v.what}" for v in runner.check([row], None, repo)] == []


def test_a_prompt_may_say_what_to_leave_out(tmp_path):
    """`patient names` says which details, it isn't one: a prompt that tells the model to leave them out, or a test
    named after them, breaks nothing. Words that are the secret itself are still looked for as they are."""

    def edit(data):
        params = {"patterns": ["patient names", "Secret Shopper"], "places": ["logs", "fixtures", "prompts"]}
        data["nevers"].append({"id": "R-NEVER-5", "text": "Never", "capability": "pii-guard", "params": params})

    repo = render_variant(tmp_path, "prompt", edit, profile="full-high")
    files = {
        "backend/modules/ai/prompts/zz/v1.md": "Never write patient names.\n",
        "backend/modules/ai/prompts/zz/v2.md": "Say hello to the Secret Shopper.\n",
        "backend/modules/ai/zz_call.py": (
            "from modules.ai import api\n\n\ndef f(patient):\n    return api.run('x', patient.name)\n"
        ),
    }
    with planting(repo, files):
        done = run_checks(repo, "pii-guard", "--rule", "R-NEVER-5", *files)
    assert {
        line.split(" broken in ")[1].split(":")[0] for line in done.stdout.splitlines() if " broken in " in line
    } == {
        "backend/modules/ai/prompts/zz/v2.md",
        "backend/modules/ai/zz_call.py",
    }, done.stdout
