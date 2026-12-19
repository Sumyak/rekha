"""R080: an owner's never is on only when its check catches what the owner means by its pattern."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from tests.checks.helpers import in_repo, planting, run_checks
from tests.checks.never_cases import ALLOWED, BACKEND, FRONTEND, Case
from tests.pack.conftest import load_tool, render_variant


def never(pattern: str, allowed: list[str], text: str = "Never call it outside payments", n: int = 2) -> dict:
    params = {"pattern": pattern, "allowed": allowed}
    return {"id": f"R-NEVER-{n}", "text": text, "capability": "banned-api", "params": params}


def caught(done, rule: str) -> set[str]:
    prefix = f"{rule} broken in "
    found = [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]
    return {place.rsplit(":", 1)[0] for place in found}


@pytest.fixture(scope="module")
def all_cases(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    """One repo with every case as a never of its own."""
    ids = {case.name: f"R-NEVER-{n}" for n, case in enumerate(BACKEND, 2)}

    def edit(data):
        data["modules"]["layers"].append(["payments"])
        data["nevers"] += [never(case.pattern, [ALLOWED], n=n) for n, case in enumerate(BACKEND, 2)]

    return render_variant(tmp_path_factory.mktemp("cases"), "cases", edit), ids


@pytest.mark.parametrize("case", BACKEND, ids=lambda c: c.name)
def test_what_the_owner_means_is_caught_and_the_allowed_place_is_left_alone(all_cases, case: Case):
    repo, ids = all_cases
    tag = ids[case.name].lower().replace("-", "_")
    refused = {f"backend/modules/stock/{tag}_bad_{n}.py": text for n, text in enumerate(case.refused)}
    fine = {f"backend/modules/stock/{tag}_fine_{n}.py": text for n, text in enumerate(case.fine)}
    allowed = {f"backend/modules/payments/{tag}_ok_{n}.py": text for n, text in enumerate(case.refused)}
    files = refused | fine | allowed
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", ids[case.name], *files)
    got = caught(done, ids[case.name])
    assert got == set(refused), (
        {"missed": [files[f] for f in set(refused) - got], "wrongly caught": [files[f] for f in got - set(refused)]},
        done.stderr,
    )


# --- the proof itself ------------------------------------------------------------------------------------------


def test_a_planted_example_never_comes_from_the_checks_own_reading(all_cases):
    """What let the hole through: one misreading made both the check and its proof. The examples' file doesn't use
    the check's, and read as a Python name only, as it was, an address fails its own proof."""
    examples = load_tool("tools/checks/never_examples.py")
    assert "never_patterns" not in re.findall(
        r"^\s*(?:from|import) (\w+)", Path(str(examples.__file__)).read_text(), re.M
    )
    runner = load_tool("tools/checks/banned_api.py")
    repo, _ = all_cases
    row = {"rule": "R-NEVER-2", "side": "backend", "pattern": "graph.example.com", "allowed": [ALLOWED]}
    row |= {"message": "m", "fix": "f"}
    for kind, seen in (({"kind": "name"}, False), ({}, True)):
        files = runner.planted(row | kind, 1, repo)
        assert "httpx.post(" in next(iter(files.values()))  # a real call to it
        with planting(repo, files):
            found = {v.path for v in runner.check([row | kind], list(files), repo)}
        assert (found == set(files)) is seen, (kind, found)


def test_each_thing_an_address_is_used_for_is_planted():
    runner = load_tool("tools/checks/banned_api.py")
    row = {"rule": "R-NEVER-2", "pattern": "https://api.example.com/v1", "allowed": [], "message": "m", "fix": "f"}
    back, front = (runner.planted(row | {"side": side}, 1).values() for side in ("backend", "frontend"))
    assert any("httpx.post(" in t for t in back) and any('f"https://api.example.com/v1/{' in t for t in back)
    assert any("fetch(" in t for t in front) and any("fetch(`https://api.example.com/v1/${" in t for t in front)


def test_the_message_is_in_the_owners_words_and_names_the_allowed_place(all_cases):
    repo, ids = all_cases
    path = "backend/modules/stock/zz_call.py"
    with planting(repo, {path: 'import httpx\n\nhttpx.post("https://graph.example.com/v20.0/1/messages")\n'}):
        done = run_checks(repo, "banned-api", "--rule", ids["a host"], path)
    assert done.returncode == 1
    assert done.stdout.startswith(
        f"{ids['a host']} broken in {path}:3: `graph.example.com` used outside {ALLOWED}.\n"
        "Fix: the owner's rule: Never call it outside payments. "
        f"Move this into {ALLOWED}, or ask the owner to change the rule."
    ), done.stdout


def test_an_address_is_looked_for_in_both_halves_and_a_package_where_it_is_allowed(all_cases):
    repo, ids = all_cases
    rows = tomllib.loads((repo / "tools/checks/banned_api.toml").read_text())["instance"]
    of = {name: [r for r in rows if r["rule"] == rule] for name, rule in ids.items()}
    assert [r["side"] for r in of["a host"]] == ["backend", "frontend"]
    assert of["a host"][1].get("allowed", []) == []  # nowhere in the frontend
    assert f"Move this into {ALLOWED}" in of["a host"][1]["fix"]  # and the fix says where it belongs
    assert [r["side"] for r in of["a package"]] == ["backend"]


def test_the_meaning_of_a_pattern_is_not_in_the_profile_or_the_fingerprint(all_cases):
    """R071: the repo's first decision and its data carry each never's fingerprint. Reading its pattern another way
    changes neither: this is the fingerprint Rekha gave before R080."""
    repo, ids = all_cases
    rows = tomllib.loads((repo / "tools/checks/banned_api.toml").read_text())["instance"]
    before = "cb15d257abea7c0310113d4e25b5764af55f3ee49c653c2e776687c0df43aede"
    assert ids["a host"] == "R-NEVER-2"
    assert {r["profile"] for r in rows if r["rule"] == "R-NEVER-2"} == {before}
    assert "kind" not in next(r for r in rows if r["rule"] == "R-NEVER-2")


# --- the other kinds ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "code"),
    [
        ("patient names", 'log.info("x %s", patient.name)'),
        ("patient names", 'log.info("x %s", row.patient_name)'),
        ("Patient Names", 'log.info("x %s", patient.full_name)'),
        ("addresses", 'log.info("x %s", user.address)'),
        ("patient phone numbers", 'log.info("x %s", patient.phone)'),
        ("date of birth", 'log.info("x %s", patient.dob)'),
        ("diagnosis", 'log.info("x %s", patient.diagnosis)'),
        ("allergies", 'log.info("x %s", patient.allergy)'),
    ],
)
def test_personal_data_named_in_words_is_found_in_code(pattern, code):
    runner = load_tool("tools/checks/pii_guard.py")
    key = "fields" if re.fullmatch("[a-z_]+", pattern) else "texts"
    kinds, fields, texts = runner.looked_for({"rule": "R-NEVER-2", key: [pattern]})
    text = f"import logging\n\nlog = logging.getLogger(__name__)\n\n\ndef f(patient, user, row):\n    {code}\n"
    assert runner.code_problems(text, ["logs"], fields, kinds, texts), (kinds, fields)


def test_personal_data_never_plants_everything_it_names(tmp_path):
    def edit(data):
        params = {"patterns": ["email", "diagnosis", "buyer names"], "places": ["logs", "fixtures"]}
        row = {"id": "R-NEVER-2", "text": "Never log it", "capability": "pii-guard", "params": params}
        data["nevers"].append(row)

    repo = render_variant(tmp_path, "pii", edit)
    runner = load_tool("tools/checks/pii_guard.py")
    rows = tomllib.loads((repo / "tools/checks/pii_guard.toml").read_text())["instance"]
    [row] = [r for r in rows if r["rule"] == "R-NEVER-2"]
    files = runner.planted(row, 1, repo)
    for wanted in ("user.email)", "user.diagnosis)", "user.buyer_names)", "user.buyer_name)", "buyer.name)"):
        assert any(wanted in text for text in files.values()), wanted
    with planting(repo, files):
        assert {v.path for v in runner.check([row], list(files), repo)} == set(files)


def test_r_pii_reads_its_fields_as_before():
    runner = load_tool("tools/checks/pii_guard.py")
    assert runner.looked_for({"rule": "R-PII", "fields": ["address"], "kinds": ["email"]}) == (
        ["email"],
        ["address"],
        [],
    )


def test_a_scoped_data_never_plants_each_of_its_models():
    runner = load_tool("tools/checks/scoped_data.py")
    files = runner.planted({"rule": "R-NEVER-2", "models": ["orders.Order", "stock.Shelf"]}, 1)
    assert [p.split("/")[2] for p in files] == ["orders", "stock"]
    assert "class Order(" in [*files.values()][0] and "class Shelf(" in [*files.values()][1]


def test_a_never_about_a_folder_is_proved_on_a_file_inside_it(tmp_path):
    """The guard reads `docs/contracts` as that one path: planting only that would prove nothing about the files an
    owner means, so an existing repo with such a never is told by its own planted test."""
    (tmp_path / "docs/contracts").mkdir(parents=True)
    for name in ("immutable_path", "generated_path"):
        runner = load_tool(f"tools/checks/{name}.py")
        for glob, want in (("docs/contracts", "docs/contracts/"), ("docs/contracts/**", "docs/contracts/")):
            [path] = runner.planted({"rule": "R-NEVER-2", "globs": [glob]}, 1, tmp_path)
            assert path.startswith(want)
        [path] = runner.planted({"rule": "R-NEVER-2", "globs": ["docs/price.txt"]}, 1, tmp_path)
        assert path == "docs/price.txt"


# --- in an installed repo: the frontend's half, and every planted test -----------------------------------------


@pytest.fixture(scope="module")
def frontend_cases(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    from tests.pack.conftest import run as run_in
    from tests.pack.conftest import sample_folder_name

    ids = {case.name: f"R-NEVER-{n}" for n, case in enumerate(FRONTEND, 2)}
    back = {f"back {case.name}": f"R-NEVER-{n}" for n, case in enumerate(BACKEND, 2 + len(FRONTEND))}

    def edit(data):
        data["modules"]["layers"].append(["payments"])
        place = ["frontend/src/features/count_item/**"]
        data["nevers"] += [never(case.pattern, place, n=n) for n, case in enumerate(FRONTEND, 2)]
        data["nevers"] += [never(c.pattern, [ALLOWED], n=n) for n, c in enumerate(BACKEND, 2 + len(FRONTEND))]

    repo = render_variant(tmp_path_factory.mktemp("cases"), sample_folder_name("never-cases"), edit)
    done = run_in(repo, "python3", "tools/setup.py", "--no-db", timeout=1800)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return repo, ids | back


@pytest.mark.sample
@pytest.mark.parametrize("case", FRONTEND, ids=lambda c: c.name)
def test_the_frontend_catches_what_the_owner_means(frontend_cases, case: Case):
    repo, ids = frontend_cases
    rule = ids[case.name]
    refused = {f"frontend/src/shared/zz_bad_{n}.tsx": text for n, text in enumerate(case.refused)}
    fine = {f"frontend/src/shared/zz_fine_{n}.tsx": text for n, text in enumerate(case.fine)}
    allowed = {f"frontend/src/features/count_item/zz_ok_{n}.tsx": text for n, text in enumerate(case.refused)}
    files = refused | fine | allowed
    with planting(repo, files):
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "banned-api", "--rule", rule, *files)
    got = caught(done, rule)
    assert got == set(refused), (
        {"missed": [files[f] for f in set(refused) - got], "wrongly caught": [files[f] for f in got - set(refused)]},
        done.stdout[-1500:] + done.stderr[-1500:],
    )


@pytest.mark.sample
def test_every_cases_planted_test_passes_and_the_clean_repo_breaks_none(frontend_cases):
    repo, ids = frontend_cases
    planted = [f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py" for rule in ids.values()]
    done = in_repo(repo, "uv", "run", "pytest", *planted, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and f"{len(ids)} passed" in done.stdout, done.stdout[-6000:]
    clean = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "banned-api")
    assert clean.returncode == 0 and clean.stdout == "No rule broken.\n", clean.stdout + clean.stderr


# --- the first product's rule, end to end ------------------------------------------------------------------------

MESSAGING = "backend/modules/messaging/**"
OUTSIDE = "Never send a message except through the messaging module"


@pytest.fixture(scope="module")
def messaging_repo(tmp_path_factory) -> Path:
    """From the interview's answers to an installed repo: every message only through the messaging module, one never
    for the provider's address and one for its SDK."""
    import json

    from rekha import ROOT
    from rekha.interview import replay
    from rekha.pack import load_pack
    from rekha.render import render
    from tests.pack.conftest import run as run_in
    from tests.pack.conftest import sample_folder_name

    data = json.loads((ROOT / "tests/fixtures/answers/low.json").read_text())
    data["nevers"] = [
        {"text": OUTSIDE, "capability": "banned-api", "params": {"pattern": pattern, "allowed": [MESSAGING]}}
        for pattern in ("graph.example.com", "messagesdk")
    ]
    first = data["modules"]["layers"][0]
    data["modules"]["layers"] = [["messaging"], first, *data["modules"]["layers"][1:]]
    base = tmp_path_factory.mktemp("messaging")
    (base / "answers.json").write_text(json.dumps(data))
    repo = base / sample_folder_name("messaging")
    pack = load_pack(ROOT, "django-react")
    replay(base / "answers.json", repo, pack, created="2026-12-19")
    render(repo / ".rekha/profile.json", repo)
    done = run_in(repo, "python3", "tools/setup.py", "--no-db", timeout=1800)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return repo


@pytest.mark.sample
def test_every_message_goes_through_the_messaging_module(messaging_repo):
    repo = messaging_repo
    other = next(
        p.name
        for p in sorted((repo / "backend/modules").iterdir())
        if p.is_dir() and p.name not in ("core", "accounts", "messaging", "__pycache__")
    )
    call = (
        "import httpx\n\nfrom django.conf import settings\n\n\ndef send(number: str, text: str) -> None:\n"
        '    httpx.post(f"https://graph.example.com/v20.0/{number}/messages", json={"text": text})\n'
    )
    sdk = "from messagesdk import Client\n\n\ndef send(text: str) -> None:\n    Client().messages.create(text)\n"
    kept = (
        'import httpx\n\nHOST = "graph.example.com"\nVERSION = "v20.0"\n\n\n'
        "def post(path: str, body: dict[str, str]) -> None:\n"
        '    httpx.post(f"https://{HOST}/{VERSION}/{path}", json=body)\n'
    )
    by_address = {
        f"backend/modules/{other}/zz_call.py": call,
        f"backend/modules/{other}/zz_helper.py": kept,
        "backend/modules/core/zz_helper.py": kept,
        "backend/config/zz_settings.py": 'MESSAGE_URL = "https://graph.example.com/v20.0"\n',
        "frontend/src/shared/zz_call.ts": (
            "export const send = (n: string) => fetch(`https://graph.example.com/v20.0/${n}/messages`);\n"
        ),
    }
    by_sdk = {
        f"backend/modules/{other}/zz_sdk.py": sdk,
        f"backend/modules/{other}/tests/test_zz_sdk.py": "import messagesdk\n\nassert messagesdk\n",
    }
    allowed = {
        "backend/modules/messaging/zz_gateway.py": call,
        "backend/modules/messaging/zz_sdk.py": sdk,
        "backend/modules/messaging/tests/test_zz_gateway.py": kept + "\n\n" + sdk,
        f"backend/modules/{other}/zz_asks.py": "from modules.messaging import api\n\n__all__ = ['api']\n",
    }
    with planting(repo, by_address | by_sdk | allowed):
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "banned-api")
    assert done.returncode == 1, done.stdout + done.stderr
    assert caught(done, "R-NEVER-1") == set(by_address), done.stdout
    assert caught(done, "R-NEVER-2") == set(by_sdk), done.stdout
    assert f"Fix: the owner's rule: {OUTSIDE}. Move this into {MESSAGING}, or ask the owner" in done.stdout


@pytest.mark.sample
def test_its_planted_tests_pass_and_the_clean_repo_breaks_nothing(messaging_repo):
    planted = [f"backend/tests/rules/planted/r_never_{n}.py" for n in (1, 2)]
    done = in_repo(messaging_repo, "uv", "run", "pytest", *planted, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout[-3000:]
    clean = in_repo(messaging_repo, "uv", "run", "python", "tools/checks/run.py", "banned-api")
    assert clean.returncode == 0 and clean.stdout == "No rule broken.\n", clean.stdout + clean.stderr


@pytest.mark.sample
def test_page_text_that_names_the_service_calls_nothing(messaging_repo):
    files = {
        "frontend/src/shared/zz_words.tsx": "export const A = () => <p>They go out through graph.example.com.</p>;\n",
        "frontend/src/shared/zz_call.tsx": f'export const A = () => <form action="https://graph.example.com/v1">x</form>;\n',
    }
    with planting(messaging_repo, files):
        done = in_repo(messaging_repo, "uv", "run", "python", "tools/checks/run.py", "banned-api", *files)
    assert caught(done, "R-NEVER-1") == {"frontend/src/shared/zz_call.tsx"}, done.stdout + done.stderr
