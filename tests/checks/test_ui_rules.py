# ruff: noqa: E501
"""Plan 03 T6: the UI rules. R-NAV, R-ROLES, R-A11Y (level L), R-TOKENS and R-STATES (level M).

Static tests render fixture profiles and run the pure-Python parts of the checks (the screen map, the
roles, the API's auth). The sample tests run the whole of them in installed repos, where Node and the
frontend's packages exist: the clean trees, the planted tests, the bypass sweep and the scaffolds."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, in_repo, planted_test, planting, pytest_in, run_checks
from tests.pack.conftest import compose_down, make_setup, render_variant

CAPABILITY = {
    "R-NAV": "nav-map",
    "R-ROLES": "nav-map",
    "R-A11Y": "a11y",
    "R-TOKENS": "design-tokens",
    "R-STATES": "ui-states",
}
NAV = "frontend/src/app/nav.ts"


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


def instances(repo: Path, capability: str) -> list[dict]:
    path = repo / f"tools/checks/{capability.replace('-', '_')}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def broken(done, rule: str) -> list[str]:
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def nav_with(repo: Path, edit) -> subprocess.CompletedProcess[str]:
    """Run the nav-map check on a copy of nav.ts changed by `edit(text) -> text`, then put it back."""
    path = repo / NAV
    keep = path.read_text()
    try:
        path.write_text(edit(keep))
        return run_checks(repo, "nav-map")
    finally:
        path.write_text(keep)


# --- the data files and the planted tests --------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["full-high", "min-low"])  # the design rules don't wait for a bigger app
def test_each_rule_has_its_instance_and_its_planted_test(rendered, profile):
    repo = rendered(profile)
    for rule, capability in CAPABILITY.items():
        mine = [i for i in instances(repo, capability) if i["rule"] == rule]
        planted = repo / f"backend/tests/rules/planted/{slug(rule)}.py"
        assert mine and all(i["fix"] and i["message"] for i in mine), rule
        assert planted.read_text() == planted_test(capability, rule), rule


AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]  # WCAG 2.0 and 2.1 A and AA, and 2.2 AA
BASIC_TAGS = ["wcag2a", "wcag21a"]


def axe_tags(repo, rel):
    """The tags of each `withTags([...])` in a spec."""
    text = (repo / rel).read_text()
    return [re.findall(r'"([\w-]+)"', group) for group in re.findall(r"withTags\(\s*\[([^\]]*)\]", text)]


def test_a11y_tags_follow_f3(tmp_path, rendered):
    [aa] = instances(rendered("full-high"), "a11y")
    assert (aa["level"], aa["tags"]) == ("aa", AA_TAGS)
    repo = render_variant(tmp_path, "basic", lambda d: d["answers"].update(F3="basic"), profile="full-high")
    [basic] = instances(repo, "a11y")
    assert (basic["level"], basic["tags"]) == ("basic", BASIC_TAGS)
    assert axe_tags(repo, "frontend/e2e/rules/a11y.spec.ts") == [BASIC_TAGS]


@pytest.mark.parametrize("profile", ["min-low", "full-high", "mid-medium"])
def test_every_axe_run_uses_the_wcag_21_and_22_tags_too(rendered, profile):
    """WCAG 2.1 and 2.2 AA are the target-size, reflow and text-spacing rules; 2.2's target-size one is why the
    house rule of 44px touch targets is also checked in the browser."""
    repo = rendered(profile)
    assert axe_tags(repo, "frontend/e2e/rules/a11y.spec.ts") == [AA_TAGS]
    assert sign_in_tags(repo) == AA_TAGS
    firsts = sorted((repo / "frontend/e2e").glob("first-flow.*.spec.ts"))
    assert firsts, "no first-flow spec rendered"
    for spec in firsts:
        assert axe_tags(repo, spec.relative_to(repo).as_posix()) == [AA_TAGS], spec


def sign_in_tags(repo):
    """The sign-in spec's one tag list, used by both of its axe runs."""
    sign_in = (repo / "frontend/e2e/sign-in.spec.ts").read_text()
    declared = re.search(r"const AXE_TAGS = \[([^\]]*)\]", sign_in)
    assert declared and sign_in.count("withTags(AXE_TAGS)") == 2 and sign_in.count("withTags(") == 2
    return re.findall(r'"([\w-]+)"', declared.group(1))


def test_the_first_flow_and_sign_in_axe_tags_follow_the_level(tmp_path):
    """At F3 = basic the owner chose WCAG A: the seeded specs don't hold the pages to AA either."""
    repo = render_variant(tmp_path, "basic2", lambda d: d["answers"].update(F3="basic"), profile="full-high")
    specs = sorted((repo / "frontend/e2e").glob("first-flow.*.spec.ts"))
    assert specs
    for spec in specs:
        assert axe_tags(repo, spec.relative_to(repo).as_posix()) == [BASIC_TAGS], spec
    assert sign_in_tags(repo) == BASIC_TAGS


A11Y_SPEC = "frontend/e2e/rules/a11y.spec.ts"
SECOND_RUN = 'test("planted", async ({ page }) => {\n  const r = await new AxeBuilder({ page })%s.analyze();\n  expect(r.violations).toEqual([]);\n});\n'


@pytest.mark.parametrize(
    ("name", "run"),
    [
        ("a second run with fewer tags", '.withTags(["wcag2a"])'),
        ("tags from a variable", ".withTags(TAGS)"),
        (
            "rules switched off",
            '.withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).disableRules(["color-contrast"])',
        ),
    ],
)
def test_every_axe_run_in_the_a11y_spec_runs_the_levels_tags(rendered, tmp_path, name, run):
    """The check read only the first withTags call, so a second axe run could quietly check less."""
    repo = copy_of(rendered("full-high"), tmp_path)
    spec = repo / A11Y_SPEC
    assert run_checks(repo, "a11y", A11Y_SPEC).returncode == 0
    spec.write_text(spec.read_text() + "\n" + SECOND_RUN % run)
    done = run_checks(repo, "a11y", A11Y_SPEC)
    assert done.returncode == 1 and f"R-A11Y broken in {A11Y_SPEC}:" in done.stdout, name + done.stdout + done.stderr
    assert "Fix:" in done.stdout


def test_the_fix_text_for_a_missing_tag_names_the_current_tags(rendered):
    text = (rendered("full-high") / "tools/checks/a11y.py").read_text()
    assert 'tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]' in text


def test_one_menu_snapshot_per_role(rendered):
    repo = rendered("full-high")
    roles = sorted(json.loads((repo / "backend/modules/accounts/role_screens.json").read_text()))
    shots = sorted(p.name for p in (repo / "frontend/e2e/rules/__snapshots__").glob("menu.*.aria.yml"))
    assert shots == [f"menu.{r}.aria.yml" for r in roles] and len(roles) >= 2


def test_make_api_may_rewrite_the_menu_snapshots_without_blocking_a_re_render(tmp_path):
    """Each role's menu snapshot is written from nav.ts by `make api` (every `make new-screen` changes it), like
    role_screens.json: the team's file after init, so a later render neither refuses nor resets it."""
    from rekha.render import render
    from tests.pack.conftest import write_profile

    out = tmp_path / "repo"
    profile = write_profile(out / ".rekha" / "profile.json", "full-high")
    render(profile, out)
    shot = out / "frontend/e2e/rules/__snapshots__/menu.owner.aria.yml"
    grown = shot.read_text() + '    - listitem:\n        - link "Reports":\n            - /url: /reports\n'
    shot.write_text(grown)
    render(profile, out)
    assert shot.read_text() == grown
    manifest = json.loads((out / ".rekha/manifest.json").read_text())["files"]
    assert manifest["frontend/e2e/rules/__snapshots__/menu.owner.aria.yml"]["kind"] == "seeded"


# --- R-NAV and R-ROLES, in a rendered tree (pure Python) -------------------------------------------------------


def test_the_nav_map_checks_are_clean_on_a_fresh_render(repo):
    done = run_checks(repo, "nav-map")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("name", "edit", "words"),
    [
        (
            "a screen with no route",
            lambda t: t.replace(
                "// screens:end",
                '{ id: "ghost", label: "Ghost", to: "/ghost", roles: ["staff"], states: ["empty"] },\n  // screens:end',
            ),
            "ghost",
        ),
        ("a duplicate id", lambda t: t.replace('id: "staff-home"', 'id: "owner-home"'), "owner-home"),
        ("a screen nobody may open", lambda t: t.replace('roles: ["staff"],', "roles: [],", 1), "no role"),
    ],
)
def test_r_nav_catches_a_map_that_drifted(rendered, tmp_path, name, edit, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = nav_with(repo, edit)
    assert done.returncode == 1 and (broken(done, "R-NAV") or broken(done, "R-ROLES")), name + done.stdout + done.stderr
    assert words in done.stdout and "Fix:" in done.stdout


LAZY_ONLY = (
    'import { createLazyFileRoute } from "@tanstack/react-router";\n\n'
    'export const Route = createLazyFileRoute("/reports")({ component: () => <h1>Reports</h1> });\n'
)


def test_a_lazy_route_with_no_screen_and_no_guard_is_caught(rendered, tmp_path):
    """The router makes `/reports` from `reports.lazy.tsx` alone (a virtual route), with no beforeLoad."""
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {"frontend/src/app/routes/reports.lazy.tsx": LAZY_ONLY}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert broken(done, "R-NAV") == ["frontend/src/app/routes/reports.lazy.tsx:3"], done.stdout
    assert broken(done, "R-ROLES") == ["frontend/src/app/routes/reports.lazy.tsx:3"], done.stdout
    assert "`/reports`" in done.stdout and "reports.tsx" in done.stdout and "Fix:" in done.stdout


def test_a_lazy_half_next_to_its_route_is_not_a_second_route(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    lazy = LAZY_ONLY.replace("/reports", "/place-order").replace("<h1>Reports</h1>", "null")
    with planting(repo, {"frontend/src/app/routes/place-order.lazy.tsx": lazy}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    "code",
    [
        'const to = "/place-order" as const;\nexport default to;\n',
        "export const at = (id: string) => `/place-order/${id}`;\n",
        'export const here = () => window.location.pathname === "/place-order";\n',
        "export const go = '/place-order?tab=open';\n",
    ],
)
def test_r_nav_catches_a_screen_path_typed_outside_the_map(rendered, tmp_path, code):
    """No path is written anywhere but nav.ts and links.ts (section 04, the screen map)."""
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {"frontend/src/features/place_order/where.ts": code}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 1 and broken(done, "R-NAV"), done.stdout + done.stderr
    assert "/place-order" in done.stdout and "placeOrderLink" in done.stdout and "Fix:" in done.stdout


@pytest.mark.parametrize(
    "code",
    [
        'export const api = "/api/place-order";\n',  # an API path, not a page
        'export const other = "/place-orders";\n',  # another word that starts the same
        "// the page lives at /place-order\nexport const x = 1;\n",  # a comment
    ],
)
def test_strings_that_only_look_like_a_screen_path_are_fine(rendered, tmp_path, code):
    repo = copy_of(rendered("full-high"), tmp_path)
    use(repo, "place_order", "./where")
    with planting(repo, {"frontend/src/features/place_order/where.ts": code}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 0, done.stdout + done.stderr


# --- the page of one thing: `/orders/$orderId`, under `/orders` ---


ORDER_LINK = (
    'import { orderLink } from "../../shared/links";\n\nexport const toOrder = (id: number) => orderLink(id);\n'
)
LINKS_TS = "frontend/src/shared/links.ts"


def use(repo: Path, feature: str, source: str) -> None:
    """The feature's View imports `source`, so the page shows it (nothing else is needed for the checks)."""
    view = repo / f"frontend/src/features/{feature}/View.tsx"
    view.write_text(f'import "{source}";\n' + view.read_text())


@pytest.fixture
def orders(rendered, tmp_path) -> Path:
    """`full-high` with a list of orders, and the page of one order that the list links to."""
    repo = copy_of(rendered("full-high"), tmp_path)
    for args in (["orders", "--roles", "owner,staff"], ["order", "--under", "orders", "--roles", "owner,staff"]):
        done = subprocess.run(
            [sys.executable, "tools/scaffold/new_screen.py", "--no-build", *args],
            cwd=repo,
            text=True,
            capture_output=True,
        )
        assert done.returncode == 0, done.stderr
    (repo / "frontend/src/features/orders/where.ts").write_text(ORDER_LINK)
    use(repo, "orders", "./where")
    return repo


def test_a_page_of_one_thing_that_is_linked_to_is_clean(orders):
    done = run_checks(orders, "nav-map")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_page_of_one_thing_nothing_links_to_is_caught(orders):
    """The owner's "it left dangling pages": no menu shows it, so without a link nobody can open it."""
    link = orders / "frontend/src/features/orders/where.ts"
    link.rename(link.with_name("where.test.ts"))  # a test that uses the helper takes nobody there
    view = orders / "frontend/src/features/orders/View.tsx"
    view.write_text(view.read_text().replace('import "./where";\n', ""))
    done = run_checks(orders, "nav-map")
    assert done.returncode == 1 and "nobody can reach it" in done.stdout, done.stdout + done.stderr
    assert "<Link {...orderLink(orderId)}>" in done.stdout and "(`orders`)" in done.stdout
    text = (orders / LINKS_TS).read_text()
    (orders / LINKS_TS).write_text(text[: text.index("export function orderLink")] + "// links:end\n")
    done = run_checks(orders, "nav-map")
    assert "add the helper `orderLink`" in done.stdout, done.stdout


@pytest.mark.parametrize(
    ("old", "new", "words"),
    [
        ('    under: "orders",\n', "", "has no `under`"),
        ('under: "orders"', 'under: "nothing"', "names `nothing`, which isn't a screen"),
        ('under: "orders"', 'under: "order"', "is under itself"),
        (
            '    to: "/orders",\n',
            '    to: "/orders",\n    under: "order",\n',
            "but `/orders` doesn't say which one",
        ),
        (
            '    to: "/orders",\n',
            '    to: "/orders",\n    openedFrom: "the order email",\n',
            "has `openedFrom`, but it is in the menu",
        ),
        ('under: "orders"', 'under: "orders",\n    openedFrom: " "', "has `openedFrom`, but it is empty"),
        ('under: "orders"', 'under: "customer-home"', "nobody who opens one can open the other"),
        ('under: "orders"', 'under: "orders",\n    homeFor: ["owner"]', "nobody can land on it"),
        (
            '    to: "/orders",\n',
            '    to: "/orders",\n    tabs: [{ id: "one", label: "One", to: "/orders/$orderId" }],\n',
            "a page of one thing is a screen of its own, not a tab",
        ),
    ],
)
def test_the_map_says_where_the_page_of_one_thing_is_reached_from(orders, old, new, words):
    nav = orders / NAV
    text = nav.read_text()
    assert text.count(old) == 1
    nav.write_text(text.replace(old, new))
    done = run_checks(orders, "nav-map")
    assert done.returncode == 1 and words in done.stdout and "Fix:" in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("screen", "old", "words"),
    [
        ("orders", '["/sales", "/orders/late"]', None),
        ("order", '["/sales/$orderId", "/sales/$orderId/more"]', None),
        ("orders", '["/owner/home"]', "is a page now"),
        ("order", '["/orders/$id"]', "is a page now (`/orders/$orderId`)"),
        ("orders", '["/sign-in"]', "is a page now"),
        ("orders", '["/sales", "/sales"]', "is in `movedFrom` of `orders` already"),
        ("orders", '["/sales/$orderId"]', "hasn't the same `$` parts as `/orders`"),
        ("order", '["/sales"]', "hasn't the same `$` parts as `/orders/$orderId`"),
        ("order", '["/sales/$saleId"]', "hasn't the same `$` parts"),
        ("orders", '["sales"]', "isn't an address"),
        ("orders", '["/sales?late=1"]', "isn't an address"),
        ("orders", '["/caf%C3%A9"]', "isn't an address"),
        ("order", '["/$orderId"]', "fits `/sign-in` too"),
    ],
)
def test_an_old_address_leads_to_one_screen_that_can_open_it(orders, screen, old, words):
    nav = orders / NAV
    text = nav.read_text()
    assert text.count(f'    id: "{screen}",\n') == 1
    nav.write_text(text.replace(f'    id: "{screen}",\n', f'    id: "{screen}",\n    movedFrom: {old},\n'))
    done = run_checks(orders, "nav-map")
    if words is None:
        assert done.returncode == 0, done.stdout + done.stderr
        said = subprocess.run(
            [sys.executable, "tools/screens.py", screen], cwd=orders, text=True, capture_output=True
        ).stdout
        assert "old addresses that lead here: /sales" in said, said
    else:
        assert done.returncode == 1 and words in done.stdout and "Fix:" in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("helper", "words"),
    [
        (
            'export function oldOrdersLink() {\n  return { to: "/old-orders" } as const;\n}\n',
            "no screen or tab in nav.ts",
        ),
        ('export const allOrdersLink = () => ({ to: "/orders" }) as const;\n', "nothing uses `allOrdersLink`"),
        (
            "export function lastOrderLink(orderId: number) {\n  const id = String(orderId);\n"
            '  return { to: "/orders/$orderId", params: { orderId: id } } as const;\n}\n',
            "nothing uses `lastOrderLink`",
        ),
    ],
)
def test_a_link_helper_that_is_left_over_is_caught(orders, helper, words):
    links = orders / LINKS_TS
    links.write_text(links.read_text() + "\n" + helper)
    done = run_checks(orders, "nav-map")
    assert done.returncode == 1 and broken(done, "R-NAV"), done.stdout + done.stderr
    assert words in done.stdout and "Fix: remove" in done.stdout, done.stdout


def test_a_deleted_screen_leaves_nothing_behind_unseen(orders):
    """Take the orders out of the map alone: the route files, the link and the page under it are all named."""
    nav = orders / NAV
    text = nav.read_text()
    start, end = text.index('  {\n    id: "orders"'), text.index('  {\n    id: "order",')
    nav.write_text(text[:start] + text[end:])
    done = run_checks(orders, "nav-map")
    assert done.returncode == 1 and "routes/orders.index.tsx" in done.stdout, done.stdout
    assert "names `orders`, which isn't a screen" in done.stdout and "delete the file" in done.stdout


PAGE = (
    'import { createFileRoute } from "@tanstack/react-router";\n\n'
    'export const Route = createFileRoute("@PATH@")({ component: () => null });\n'
)


@pytest.mark.parametrize(
    ("file", "path"),
    [
        ("_page.reports.$reportId.tsx", "/_page/reports/$reportId"),
        ("(shop).reports.tsx", "/(shop)/reports"),
        ("orders_.reports.tsx", "/orders_/reports"),
    ],
)
def test_a_page_under_a_layout_with_no_address_is_a_page_like_any_other(orders, file, path):
    """`_page.` in front of a route file's name kept a whole page out of the map, its roles and its states."""
    with planting(orders, {f"frontend/src/app/routes/{file}": PAGE.replace("@PATH@", path)}) as files:
        done = run_checks(orders, "nav-map", *files)
        assert broken(done, "R-NAV") and broken(done, "R-ROLES"), done.stdout + done.stderr
    layout = {"frontend/src/app/routes/_page.tsx": PAGE.replace("@PATH@", "/_page")}
    with planting(orders, layout) as files:  # the layout itself has no address, so it is no page
        assert run_checks(orders, "nav-map", *files).returncode == 0


def test_a_list_that_hides_the_page_under_it_is_caught(orders):
    """The owner's "the routing was not correct": `orders.tsx` is the frame around `orders.$orderId.tsx`."""
    routes = orders / "frontend/src/app/routes"
    text = (routes / "orders.index.tsx").read_text().replace('"/orders/"', '"/orders"')
    (routes / "orders.index.tsx").unlink()
    (routes / "orders.tsx").write_text(text)
    done = run_checks(orders, "nav-map")
    assert done.returncode == 1 and "their addresses show this page instead" in done.stdout, done.stdout + done.stderr
    assert "rename it to orders.index.tsx" in done.stdout
    (routes / "orders.tsx").write_text(text.replace("return <OrdersView", "return <Outlet /> && <OrdersView"))
    assert run_checks(orders, "nav-map").returncode == 0


def test_a_failing_facts_run_says_the_fix(rendered, monkeypatch):
    """Every message ends with a Fix: line, also when Node itself fails on the frontend."""
    from tests.pack.conftest import load_tool

    uilib = load_tool("tools/checks/uilib.py")
    failed = subprocess.CompletedProcess([], 1, stdout="", stderr="SyntaxError: something odd")
    monkeypatch.setattr(uilib.subprocess, "run", lambda *a, **k: failed)
    monkeypatch.setattr(uilib.shutil, "which", lambda name: "/usr/bin/node")
    with pytest.raises(uilib.checklib.DataError, match=r"something odd.*Fix: "):
        uilib.facts(rendered("full-high"), ["frontend/src/main.tsx"])


def test_server_and_menu_disagreeing_fails_r_roles(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    path = repo / "backend/modules/accounts/role_screens.json"
    data = json.loads(path.read_text())
    role = sorted(data)[0]
    data[role] = data[role][:-1]
    path.write_text(json.dumps(data, indent=2) + "\n")
    done = run_checks(repo, "nav-map")
    assert done.returncode == 1 and "R-ROLES broken in" in done.stdout, done.stdout + done.stderr
    assert "disagree" in done.stdout and "Fix:" in done.stdout


def test_an_edited_menu_snapshot_fails_r_roles(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    shot = next((repo / "frontend/e2e/rules/__snapshots__").glob("menu.*.aria.yml"))
    shot.write_text(shot.read_text().replace("Home", "Homepage", 1))
    done = run_checks(repo, "nav-map")
    assert done.returncode == 1 and broken(done, "R-ROLES"), done.stdout + done.stderr


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("from ninja import NinjaAPI\napi = NinjaAPI(auth=None)\n", "NinjaAPI"),
        ("from ninja import Router\nr = Router(auth=None)\n", "auth"),
        ("from ninja import Router as R\nr = R(auth=None)\n", "auth"),
        (
            "from ninja import Router\nr = Router()\n@r.get('/x', auth=lambda request: True)\ndef x(request):\n    return 1\n",
            "auth",
        ),
        (
            "from ninja import Router\nr = Router()\n@r.get('/x', auth=require_screen('nope'))\ndef x(request):\n    return 1\n",
            "nope",
        ),
        ("from ninja import Router\nr = Router()\n@r.get('/x', auth=None)\ndef x(request):\n    return 1\n", "auth"),
        ("from django.urls import path\nurlpatterns = [path('open/', lambda r: None)]\n", "path"),
    ],
)
def test_r_roles_catches_an_api_opened_up(rendered, tmp_path, text, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    file = "backend/modules/orders/urls.py" if "urlpatterns" in text else "backend/modules/orders/zz_open.py"
    with planting(repo, {file: text}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 1 and broken(done, "R-ROLES"), (text, done.stdout + done.stderr)
    assert "Fix:" in done.stdout


OPEN_ROUTE = """from ninja import Router

r = Router()


@r.post("/events", auth=None, operation_id="take_event")
def take(request):
    return 1
"""
DECISION = """# 00{n} · Take the provider's notifications
- Date: 2027-02-03
- Modules: orders
{more}- The owner's words: {words}
- What changed: {changed}
"""


@pytest.mark.parametrize(
    ("words", "changed", "newer", "passes"),
    [
        ('"take their notifications"', "open to anyone: `take_event`; its signature is checked", False, True),
        ('"take their notifications"', "docs/spec/orders.md; `take_event` is new", False, False),
        ('"take their notifications"', "open to anyone: `take_events`", False, False),
        ("", "open to anyone: `take_event`", False, False),
        ('"no, close it"', "closed again: no longer open to anyone: `take_event`", False, False),
        (
            '"take their notifications"',
            "docs/spec/orders.md Addition (0098); open to anyone: `take_event`",
            False,
            True,
        ),
        ('"take their notifications"', "open to anyone: `take_event`", True, False),  # a newer decision replaced it
    ],
)
def test_an_address_is_open_only_with_the_owners_decision(rendered, tmp_path, words, changed, newer, passes):
    repo = copy_of(rendered("full-high"), tmp_path)
    decisions = repo / "docs/decisions"
    (decisions / "0098-take-events.md").write_text(DECISION.format(n=98, more="", words=words, changed=changed))
    if newer:
        text = DECISION.format(n=99, more="- Supersedes: 0098\n", words='"stop that"', changed="closed again")
        (decisions / "0099-no-events.md").write_text(text)
    file = "backend/modules/orders/zz_open.py"
    with planting(repo, {file: OPEN_ROUTE}) as files:
        done = run_checks(repo, "nav-map", *files)
        assert (done.returncode == 0) == passes, done.stdout + done.stderr
        if not passes:
            assert (
                broken(done, "R-ROLES")
                and "make decision" in done.stdout
                and "open to anyone: `take_event`" in done.stdout
            )
        # the decision alone changed: the route is looked at again
        again = run_checks(repo, "nav-map", "docs/decisions/0098-take-events.md")
        assert again.returncode == done.returncode, again.stdout + again.stderr


ACROSS_ROUTE = """from ninja import Router

from modules.accounts.api import Role, require_role

r = Router()


@r.get("/totals", auth=require_role(*Role, across=True), operation_id="get_totals")
def totals(request):
    return 1
"""
KEPT_ASIDE = ACROSS_ROUTE.replace("auth=require_role(*Role, across=True)", "auth=own").replace(
    "r = Router()", "r = Router()\nown = require_role(*Role, across=True)"
)


def test_an_address_reads_across_organisations_only_with_the_owners_decision(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    yes = repo / "docs/decisions/0098-totals.md"
    for route, changed, passes in (
        (ACROSS_ROUTE, "docs/spec/orders.md", False),
        (ACROSS_ROUTE, "reads across organisations: `get_totals`", True),
        (ACROSS_ROUTE, "reads across organisations: `get_total`", False),
        (KEPT_ASIDE, "reads across organisations: `get_totals`", False),  # it could stand on any route
    ):
        yes.write_text(DECISION.format(n=98, more="", words='"head office sees the totals"', changed=changed))
        with planting(repo, {"backend/modules/orders/zz_open.py": route}) as files:
            done = run_checks(repo, "nav-map", *files)
        assert (done.returncode == 0) == passes, done.stdout + done.stderr
        assert passes or "reads across organisations: `" in done.stdout, done.stdout


# --- in installed repos (the sample tests) ----------------------------------------------------------------------

BYPASS = [
    # (capability, rule, files, the words the message must hold, or None when nothing may be reported)
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className={cn("flex", on && "p-[13px]")}>x</div>;'
        },
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "const c = `bg-[#fff] ${x}`;\nexport default c;"},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const k = { "p-[13px]": true };'},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="[&_p]:mt-[7px]">x</div>;'},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="min-[640px]:flex">x</div>;'},
        "breakpoint",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="[color:red]">x</div>;'},
        "arbitrary CSS property",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(--nope)">x</div>;'},
        "variable",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(--color-ink) text-[var(--color-ink)]">x</div>;'
        },
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className="aria-[current=page]:bg-accent data-[state=open]:p-4">x</div>;'
        },
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <svg><path d="M0" stroke="black" fill="#123456" /></svg>;'
        },
        "raw colour",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'import React from "react";\nexport const A = () => React.createElement("button", null, "x");'
        },
        "createElement",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <input />;"},
        "raw `<input>`",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <table />;"},
        "raw `<table>`",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div dangerouslySetInnerHTML={{ __html: "<button>x</button>" }} />;'
        },
        "dangerouslySetInnerHTML",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.ts": 'export function f(el: HTMLElement) { el.style.color = "red"; }'},
        ".style",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'import styled from "styled-components";\nexport const B = styled.div``;'},
        "second way",
    ),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { background: tomato; }"}, "named colour"),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { @apply p-[13px]; }"}, "arbitrary"),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { margin: 13px; }"}, "raw length"),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": "@theme { --color-x: red; }"},
        "outside theme.css",
    ),
    ("design-tokens", "R-TOKENS", {"frontend/tailwind.config.js": "export default {};"}, "Tailwind config"),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <p className="rounded-2xl font-serif shadow-md">x</p>;'
        },
        "corner radius",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="#add" className="p-4">x</a>;'},
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.jsx": "export const A = () => <div style={{margin: 1}}>x</div>;"},
        "inline",
    ),
    # token classes in @apply are tokens; CSS inside a one-line at-rule and named colours in variables are still read
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": ".a { @apply text-lg rounded-md bg-accent; }"},
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": "@media (min-width: 40rem) { .a { color: #ff0000; } }"},
        "raw colour",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": "@layer components { .a { background: tomato; } }"},
        "named colour",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": ".a { --brand: tomato; }\n.b { color: var(--brand); }"},
        "named colour",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(color:--nope)">x</div>;'},
        "variable",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(color:--color-ink)">x</div>;'},
        None,
    ),
    # R-NAV: a screen's label is written only in nav.ts (a link, a page heading or a hand-made menu item)
    (
        "nav-map",
        "R-NAV",
        {
            "frontend/src/features/zz/a.tsx": 'import { Link } from "@tanstack/react-router";\nimport { placeOrderLink } from "../../shared/links";\nexport const A = () => <Link {...placeOrderLink()}>\n  Place order\n</Link>;'
        },
        "label",
    ),
    (
        "nav-map",
        "R-NAV",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <h1>place order</h1>;"},
        "label",
    ),
    (
        "nav-map",
        "R-NAV",
        {
            "frontend/src/features/zz/a.ts": 'import { placeOrderLink } from "../../shared/links";\nexport const items = [{ label: "Place order", ...placeOrderLink() }];'
        },
        "label",
    ),
    (
        "nav-map",
        "R-NAV",
        {
            "frontend/src/features/zz/a.tsx": 'import { Link } from "@tanstack/react-router";\nimport { placeOrderLink } from "../../shared/links";\nexport const A = () => <Link {...placeOrderLink()} aria-label="Place order"><span aria-hidden="true">+</span></Link>;'
        },
        "label",
    ),
    (
        "nav-map",
        "R-NAV",
        {
            "frontend/src/app/zz.tsx": 'import { Button } from "../shared/ui/Button";\nimport { EmptyState } from "../shared/ui/EmptyState";\nexport const A = () => <EmptyState title="Place order" action={<Button>Place order</Button>} />;'
        },
        None,
    ),
    # a11y
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <button onClick={f}><X /></button>;"},
        "no text or label",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'import { Button } from "../../shared/ui/Button";\nexport const A = () => <Button className="min-h-[30px]">x</Button>;'
        },
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'import { Button } from "../../shared/ui/Button";\nexport const A = () => <Button className="min-h-px">x</Button>;'
        },
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <button className="h-[24px]">x</button>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="#x" className="h-[3rem]">x</a>;'},
        None,
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.css": ".a:focus { outline: none; }"}, "focus outline"),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.css": "@media screen { .a:focus-visible { outline: 0 } }"},
        "focus outline",
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.css": ".a:focus:not(:focus-visible) { outline: none; }"}, None),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <input aria-label=" " />;'},
        "no label",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <a onClick={() => undefined}>Go</a>;"},
        "keyboard",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <button onClick={f}><X aria-hidden="true" /> Save</button>;'
        },
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Link to="/x"><Icon /></Link>;'},
        "no text or label",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="/x"></a>;'},
        "no text or label",
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <input type="text" />;'}, "no label"),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": "export const A = () => <Input />;"}, "no label"),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <Input aria-label="Name" />;'}, None),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <span role="button" onClick={f}>x</span>;'},
        "can't take focus",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <button tabIndex={3}>x</button>;"},
        "tabIndex",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <button aria-hidden="true">x</button>;'},
        "aria-hidden",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="/x" className="h-8 flex">x</a>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <button className="size-6">x</button>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Button className="!min-h-0">x</Button>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Button className="h-8">x</Button>;'},
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a className="focus:outline-none" href="/x">x</a>;'},
        "focus outline",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <a className="focus:outline-none focus-visible:ring-2" href="/x">x</a>;'
        },
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="animate-spin" />;'},
        "motion-safe",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="motion-safe:animate-spin" />;'},
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'const base = "outline-none animate-pulse";\nexport default base;'},
        "focus outline",
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <iframe src="/x" />;'}, "title"),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <video autoPlay src="/x" />;'},
        "autoPlay",
    ),
    # states
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nexport const Route = createFileRoute("/zz")({ component: () => null, loader: () => fetch("/api/x") });'
        },
        "route loader",
    ),
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nimport axios from "axios";\nexport const Route = createFileRoute("/zz")({ component: () => { void axios.get("/x"); return null; } });'
        },
        "axios",
    ),
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nimport { getThings } from "../../shared/api/sdk.gen";\nexport const Route = createFileRoute("/zz")({ component: () => { void getThings(); return null; } });'
        },
        "API client",
    ),
]


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_clean_trees_break_none_of_the_ui_rules(installed, profile):
    repo = installed(profile)
    for capability in sorted(set(CAPABILITY.values())) + ["empty"]:
        done = run_checks(repo, capability)
        assert done.returncode == 0, (capability, done.stdout + done.stderr)


@pytest.mark.sample
@pytest.mark.parametrize(
    ("profile", "rule"),
    [("full-high", r) for r in CAPABILITY] + [("min-low", r) for r in ("R-NAV", "R-ROLES", "R-A11Y")],
)
def test_planted_violation_is_caught(installed, profile, rule):
    repo = installed(profile)
    done = pytest_in(repo, f"backend/tests/rules/planted/{slug(rule)}.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("*planted_r_*") if "node_modules" not in p.parts and ".venv" not in p.parts]


@pytest.mark.sample
@pytest.mark.parametrize(("capability", "rule", "files", "words"), BYPASS)
def test_ui_bypass_sweep(installed, capability, rule, files, words):
    repo = installed("full-high")
    with planting(repo, files) as paths:
        done = run_checks(repo, capability, "--rule", rule, *paths)
    if words is None:
        assert done.returncode == 0, done.stdout + done.stderr
    else:
        assert done.returncode == 1 and f"{rule} broken in" in done.stdout, done.stdout + done.stderr
        assert words in done.stdout and "Fix:" in done.stdout, done.stdout


@pytest.mark.sample
@pytest.mark.parametrize(("profile", "roles"), [("full-high", "owner,staff"), ("min-low", "staff")])
def test_the_scaffolds_write_what_the_ui_rules_accept(installed, tmp_path, profile, roles):
    repo = copy_of(installed(profile), tmp_path)
    (repo / "frontend/node_modules").symlink_to(installed(profile) / "frontend/node_modules")
    for cmd in (
        ["tools/scaffold/new_module.py", "billing"],
        ["tools/scaffold/new_screen.py", "invoices", "--roles", roles],
        ["tools/scaffold/new_feature.py", "billing", "send_invoice"],
    ):
        done = subprocess.run([sys.executable, *cmd], cwd=repo, text=True, capture_output=True)
        assert done.returncode == 0 or "route tree wasn't rewritten" in done.stderr, done.stdout + done.stderr
    for capability in sorted(set(CAPABILITY.values())):
        done = run_checks(repo, capability)
        assert done.returncode == 0, (capability, done.stdout + done.stderr)


LAZY_SCREEN = {
    "frontend/src/app/routes/reports.tsx": (
        'import { createFileRoute } from "@tanstack/react-router";\n\n'
        'import { requireScreen } from "../shell/guard";\n\n'
        'export const Route = createFileRoute("/reports")({\n'
        "  beforeLoad: ({ context, location }) =>\n"
        '    requireScreen(context.queryClient, "reports", location.href),\n'
        "});\n"
    ),
    "frontend/src/app/routes/reports.lazy.tsx": (
        'import { useQuery } from "@tanstack/react-query";\n'
        'import { createLazyFileRoute } from "@tanstack/react-router";\n\n'
        'import { EmptyState } from "../../shared/ui/EmptyState";\n'
        'import { ErrorState } from "../../shared/ui/ErrorState";\n'
        'import { LoadingState } from "../../shared/ui/Skeleton";\n\n'
        'export const Route = createLazyFileRoute("/reports")({ component: Reports });\n\n'
        "function Reports() {\n"
        '  const query = useQuery({ queryKey: ["reports"], queryFn: () => Promise.resolve([] as string[]) });\n'
        "  if (query.isPending) return <LoadingState />;\n"
        "  if (query.isError) return <ErrorState onRetry={() => undefined} />;\n"
        '  return <EmptyState title="Nothing yet" />;\n'
        "}\n"
    ),
}


def assert_warned(done: subprocess.CompletedProcess[str], words: str) -> None:
    """R-STATES is house style: `run.py` prints it with its fix, and the run still passes (R106)."""
    assert done.returncode == 0 and "Worth fixing, and not a failure" in done.stdout, done.stdout + done.stderr
    assert "R-STATES broken" in done.stdout and words in done.stdout and "Fix:" in done.stdout, done.stdout


@pytest.mark.sample
@pytest.mark.parametrize(("states", "words"), [('["loading", "empty", "error"]', None), ('["empty"]', "declare")])
def test_a_screen_whose_component_is_in_its_lazy_half_is_judged_by_it(installed, tmp_path, states, words):
    """`reports.tsx` holds the guard and `reports.lazy.tsx` the page: R-STATES reads both, as the router joins them."""
    repo = copy_of(installed("full-high"), tmp_path)
    (repo / "frontend/node_modules").symlink_to(installed("full-high") / "frontend/node_modules")
    nav = repo / NAV
    entry = f'  {{ id: "reports", label: "Reports", to: "/reports", roles: ["owner"], states: {states} }},\n'
    nav.write_text(nav.read_text().replace("  // screens:end", entry + "  // screens:end"))
    with planting(repo, LAZY_SCREEN) as files:
        done = run_checks(repo, "ui-states", *files)
    if words is None:
        assert done.returncode == 0, done.stdout + done.stderr
    else:
        assert_warned(done, words)


SDK = """import type { Options } from './types.gen';

export const listThings = (o?: Options) => (o?.client ?? client).get<A, B>({ url: '/api/things' });

export const addThing = (o: Options) => (o.client ?? client).post<A, B>({ url: '/api/things', ...o });
"""
SENDS = """import { useMutation, useQueryClient } from "@tanstack/react-query";

@IMPORT@

export function useNewThing() {
  const client = useQueryClient();
  return useMutation({ mutationFn: @SEND@, onSuccess: () => client.invalidateQueries() });
}
"""


@pytest.mark.sample
@pytest.mark.parametrize(
    ("take", "send", "words"),
    [
        ('import { addThing } from "../../shared/api";', "addThing", None),
        (
            'import { addThingMutation, listThingsQueryKey } from "../../shared/api/@tanstack/react-query.gen";',
            "addThingMutation",
            None,
        ),
        (
            'import type { Thing } from "../../shared/api";\nimport { addThing } from "../../shared/api";',
            "addThing",
            None,
        ),
        (
            'import { useQuery } from "@tanstack/react-query";\nimport { addThing, listThings } from "../../shared/api";\n\n'
            "export function useThings() {\n"
            '  return useQuery({ queryKey: ["things"], queryFn: () => listThings() });\n}',
            "addThing",
            None,
        ),
        (
            'import { listThings } from "../../shared/api";',
            "listThings",
            "imports the API client in src/features/place",
        ),
        ('import * as api from "../../shared/api";', "api.addThing", "imports the API client"),
    ],
    ids=[
        "a-function-that-sends",
        "a-generated-mutation",
        "with-its-type",
        "beside-a-query-for-another-page",
        "a-function-that-asks",
        "all-of-it",
    ],
)
def test_a_form_that_only_sends_has_no_states_to_show(installed, tmp_path, take, send, words):
    """A page to add something asks the server for nothing: there is no loading, empty or error to handle."""
    repo = copy_of(installed("full-high"), tmp_path)
    (repo / "frontend/node_modules").symlink_to(installed("full-high") / "frontend/node_modules")
    (repo / "frontend/src/shared/api/sdk.gen.ts").write_text(SDK)
    folder = repo / "frontend/src/features/place_order"
    (folder / "usePlaceOrder.ts").unlink()
    (folder / "useNewThing.ts").write_text(SENDS.replace("@IMPORT@", take).replace("@SEND@", send))
    route = repo / "frontend/src/app/routes/place-order.tsx"
    route.write_text(
        'import { createFileRoute } from "@tanstack/react-router";\n\n'
        'import { useNewThing } from "../../features/place_order/useNewThing";\n\n'
        'export const Route = createFileRoute("/place-order")({ component: Page });\n\n'
        "function Page() {\n  const add = useNewThing();\n"
        "  return <button onClick={() => add.mutate({})}>Add</button>;\n}\n"
    )
    nav = repo / NAV
    head, at, rest = nav.read_text().partition('canonicalFor: "place_order"')
    assert at
    nav.write_text(head + at + rest.replace('states: ["loading", "empty", "error"]', "states: []", 1))
    done = run_checks(repo, "ui-states")
    if words is None:
        assert done.returncode == 0 and "R-STATES" not in done.stdout, done.stdout + done.stderr
    else:
        assert_warned(done, words)


@contextmanager
def edited(repo: Path, edits: dict[str, Callable[[str], str]]) -> Iterator[None]:
    """Change files of a repo for one case (each `edit(text) -> text` must change it), and put them back."""
    keep = {rel: (repo / rel).read_text() for rel in edits}
    try:
        for rel, edit in edits.items():
            changed = edit(keep[rel])
            assert changed != keep[rel], f"the edit of {rel} changed nothing"
            (repo / rel).write_text(changed)
        yield
    finally:
        for rel, text in keep.items():
            (repo / rel).write_text(text)


FAILING_DATA = """import { useQuery } from "@tanstack/react-query";

import { statusOf, type Entry } from "./logic";

export function usePlaceOrder() {
  const query = useQuery({
    queryKey: ["place_order", "entries"],
    queryFn: (): Promise<Entry[]> => fetch("/api/no-such-thing").then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status))))),
  });
  const entries = query.data ?? [];
  return {
    status: statusOf({ loading: query.isPending, failed: query.isError, count: entries.length }),
    entries,
    onRetry: () => void query.refetch(),
  };
}
"""
ROW_LINK = '<ul><li><a href="/teas/7">Mint tea</a>, 12 left</li></ul>'
BROWSER_CASES = [
    # (what, the edits, the spec, its test, words the failure must hold)
    (
        "the menu isn't its committed snapshot",
        {NAV: lambda t: t.replace('label: "Place order"', 'label: "New order"')},
        "e2e/rules/roles.spec.ts",
        "staff: the menu",  # the first flow (A3) names staff and customer, so the owner's menu has no Place order
        "toMatchAriaSnapshot",
    ),
    (
        "a screen in the menu fails to get its data",
        {"frontend/src/features/place_order/usePlaceOrder.ts": lambda t: FAILING_DATA},
        "e2e/rules/roles.spec.ts",
        "staff: place-order opens from the menu",
        'main [role="alert"]',
    ),
    (
        "a role gets into another role's screen",
        {
            "frontend/src/app/routes/owner.home.tsx": lambda t: re.sub(
                r"\n  beforeLoad:.*?(?=\n  component)", "", t, flags=re.S
            )
        },
        "e2e/rules/roles.spec.ts",
        "staff: owner-home, a screen of another role",
        "toHaveURL",
    ),
    (
        "a row's link leads to no page",
        {"frontend/src/app/shell/Home.tsx": lambda t: t.replace("</h1>", "</h1>" + ROW_LINK, 1)},
        "e2e/rules/links.spec.ts",
        "owner: the links on owner-home",
        '"Mint tea" on owner-home leads to /teas/7',
    ),
    (
        "a row's link leads to a page that says nothing of it",
        {
            "frontend/src/app/shell/Home.tsx": lambda t: t.replace(
                "</h1>", "</h1>" + ROW_LINK.replace("/teas/7", "/teas/7/../../place-order"), 1
            )
        },
        "e2e/rules/links.spec.ts",
        "staff: the links on staff-home",
        "the wrong page, or the wrong id?",
    ),
    (
        "an image with no alt",
        {"frontend/src/app/shell/Home.tsx": lambda t: t.replace("</h1>", '<img src="/x.png" /></h1>', 1)},
        "e2e/rules/a11y.spec.ts",
        "owner-home as owner",
        "image-alt",
    ),
]


@pytest.mark.sample
def test_the_browser_specs_fail_on_what_they_guard(rendered):
    """The live halves prove themselves too (plan 03 T6, step 5): each planted case fails its Playwright test,
    for the stated reason, in a real browser against the sample's own servers."""
    repo = rendered("full-high")
    try:
        make_setup(repo)
        for what, edits, spec, title, words in BROWSER_CASES:
            with edited(repo, edits):
                playwright = ("pnpm", "--dir", "frontend", "exec", "playwright", "test", "--no-deps")
                done = in_repo(repo, *playwright, spec, "--grep", title)
            out = done.stdout + done.stderr
            assert done.returncode != 0 and "1 failed" in out, f"{what}: the spec passed\n{out[-3000:]}"
            assert words in out, f"{what}: failed, but not for the stated reason\n{out[-3000:]}"
    finally:
        compose_down(repo)


@pytest.mark.sample
@pytest.mark.parametrize("changed", ["frontend/src/features/place_order/View.tsx", NAV])
def test_a_fast_run_rechecks_the_screens_a_changed_file_reaches(installed, tmp_path, changed):
    """verify-fast passes only the changed files: a View that stops rendering its error state is still caught
    though its route file didn't change (and a changed nav.ts re-checks every screen)."""
    repo = copy_of(installed("full-high"), tmp_path)
    (repo / "frontend/node_modules").symlink_to(installed("full-high") / "frontend/node_modules")
    view = repo / "frontend/src/features/place_order/View.tsx"
    view.write_text(re.sub(r"\n\s*\{status === \"error\" \? <ErrorState[^\n]*\n", "\n", view.read_text()))
    view.write_text(view.read_text().replace('import { ErrorState } from "../../shared/ui/ErrorState";\n', ""))
    assert "ErrorState" not in view.read_text()
    done = run_checks(repo, "ui-states", changed)
    assert_warned(done, "ErrorState")


@pytest.mark.sample
def test_a_spec_with_other_tags_than_the_level_asks_for_is_refused(installed):
    repo = installed("full-high")
    spec = repo / "frontend/e2e/rules/a11y.spec.ts"
    original = spec.read_text()
    try:
        spec.write_text(original.replace(', "wcag22aa"', ""))
        done = run_checks(repo, "a11y")
    finally:
        spec.write_text(original)
    assert done.returncode == 1 and "its axe tags are" in done.stdout and "wcag22aa" in done.stdout, done.stdout
