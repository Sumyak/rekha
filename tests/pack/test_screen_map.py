"""The screen map (plan 02 T6): `nav.ts` is the one list of screens, `role_screens.json` is written from
it, the `make screens` and `make new-screen` tools read and edit it, and the menu, tabs, breadcrumbs
and guards are built from it. Static checks on the render; the Vitest tests in the rendered repo
(nav.test.ts, routes.test.tsx, guard.test.ts) are templates, and the `sample` tests run them."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rekha.profile import first_roles
from tests.pack.conftest import SIX_ROLES, TEMPLATES, compose_down, load_tool, make_setup, run, sample_folder_name

IGNORE = shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist")


def screens_tool():
    return load_tool("tools/screens.py")


@pytest.fixture(params=["min-low", "full-high", "odd"])
def any_repo(request, rendered, odd) -> Path:
    return odd if request.param == "odd" else rendered(request.param)


@pytest.fixture
def copy(tmp_path):
    def make(repo: Path) -> Path:
        dest = tmp_path / sample_folder_name("copy")
        shutil.copytree(repo, dest, ignore=IGNORE)
        return dest

    return make


def tool(repo: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, f"tools/{script}", *args], cwd=repo, text=True, capture_output=True)


def tree(repo: Path) -> dict[str, bytes]:
    return {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


# ---- nav.ts, for one role and for six ---------------------------------------------------------------------------


def test_nav_imports_the_role_list_only_when_it_spreads_it(any_repo, rendered):
    """The linter refuses an unused import: when the first screen is for some roles only, nothing spreads `roles`."""
    for repo in (any_repo, rendered("full-high")):
        text = (repo / "frontend/src/app/nav.ts").read_text()
        assert ("import { roles, type Role }" in text) == ("...roles" in text), repo.name


def test_nav_for_one_and_six_roles(any_repo):
    roles, screens = screens_tool().read_map(any_repo)
    assert roles == json.loads((any_repo / ".rekha/profile.json").read_text())["answers"]["A2"]
    assert len({s["id"] for s in screens}) == len(screens) and len({s["to"] for s in screens}) == len(screens)
    for role in roles:
        homes = [s for s in screens if role in s["homeFor"]]
        assert len(homes) == 1 and role in homes[0]["roles"], role  # a home screen per role, that the role has
        assert homes[0]["id"] == f"{role}-home" and homes[0]["to"] == f"/{role}/home"
        assert (any_repo / f"frontend/src/app/routes/{role}.home.tsx").is_file()
    first = [s for s in screens if s["canonicalFor"]]
    profile = json.loads((any_repo / ".rekha/profile.json").read_text())
    named = first_roles(profile["answers"], profile["modules"])  # the roles the first flow names, else everyone
    assert len(first) == 1 and first[0]["roles"] == named


def test_roles_are_strings_never_identifiers(odd):
    roles = (odd / "frontend/src/shared/roles.ts").read_text()
    assert all(f'"{role}"' in roles for role in SIX_ROLES)
    for path in (odd / "frontend/src").rglob("*.ts*"):
        text = path.read_text()
        assert not re.search(rf"\b(?:const|let|function|type|interface)\s+(?:{'|'.join(SIX_ROLES)})\b", text), path


def test_role_screens_json_is_the_map_written_out(any_repo):
    tool_ = screens_tool()
    roles, _ = tool_.read_map(any_repo)
    written = json.loads((any_repo / "backend/modules/accounts/role_screens.json").read_text())
    assert list(written) == roles and all(written[r] for r in roles)  # exactly the roles, each with a screen
    assert tool_.check_role_screens(any_repo) is None
    assert (any_repo / "backend/modules/accounts/role_screens.json").read_text() == tool_.role_screens_text(
        tool_.role_screens(any_repo)
    )


def test_role_screens_drift_is_caught_and_mended(copy, rendered):
    repo = copy(rendered("full-high"))
    path = repo / "backend/modules/accounts/role_screens.json"
    path.write_text(path.read_text().replace('"staff-home", ', ""))
    checked = tool(repo, "screens.py", "--check-role-screens")
    assert checked.returncode == 1 and "make api" in checked.stderr
    assert tool(repo, "screens.py", "--write-role-screens").returncode == 0
    assert tool(repo, "screens.py", "--check-role-screens").returncode == 0


def test_labels_and_paths_are_written_only_in_nav_links_and_routes(any_repo):
    _, screens = screens_tool().read_map(any_repo)
    src = any_repo / "frontend/src"
    allowed = ("app/nav.ts", "shared/links.ts", "app/routeTree.gen.ts")
    for path in sorted(src.rglob("*.ts*")):
        rel = path.relative_to(src).as_posix()
        if rel in allowed or rel.startswith(("test/", "app/routes/")) or ".test." in rel:
            continue
        text = path.read_text()
        for screen in screens:
            for literal in (screen["label"], screen["to"]):
                assert f'"{literal}"' not in text, f"{rel} writes {literal!r} itself; it belongs in nav.ts or links.ts"


def test_menu_tabs_breadcrumbs_and_guards_read_the_map(rendered):
    shell = rendered("min-low") / "frontend/src/app/shell"
    for name in ("Menu.tsx", "Tabs.tsx", "Breadcrumbs.tsx", "guard.ts"):
        assert "../nav" in (shell / name).read_text(), name
    assert "requireScreen" in (rendered("min-low") / "frontend/src/app/routes/staff.home.tsx").read_text()


def test_links_ts_has_one_helper_per_entity(any_repo):
    links = (any_repo / "frontend/src/shared/links.ts").read_text()
    entities = re.search(r"export const entities = \[(.*?)\] as const;", links, re.S)
    assert entities
    names = re.findall(r'"([^"]+)"', entities.group(1))
    assert len(names) == 1  # the first feature
    helper = screens_tool().helper_name(names[0])
    assert f"export function {helper}()" in links


# ---- make screens NAME=... ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["count-item", "count_item", "Count item"])
def test_screens_command_lists_screens_and_links(rendered, name):
    repo = rendered("min-low")
    done = tool(repo, "screens.py", name)
    assert done.returncode == 0, done.stderr
    assert 'Screen count-item: "Count item" at /count-item' in done.stdout
    assert "roles: staff" in done.stdout and "countItemLink()" in done.stdout
    assert "points to it from:" in done.stdout and "frontend/src/app/routes/count-item.tsx" in done.stdout


def test_screens_command_names_the_screens_it_knows_when_asked_for_a_missing_one(rendered):
    done = tool(rendered("min-low"), "screens.py", "nope")
    assert done.returncode == 2 and "staff-home" in done.stderr and "Fix:" in done.stderr


def test_make_screens_asks_for_a_name(rendered):
    done = run(rendered("min-low"), "make", "screens")
    assert done.returncode != 0 and "NAME" in done.stderr


# ---- make new-screen ---------------------------------------------------------------------------------------------


def new_screen(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/scaffold/new_screen.py", "--no-build", *args], cwd=repo, text=True, capture_output=True
    )


def test_new_screen_writes_route_nav_entry_link_and_states(copy, rendered):
    repo = copy(rendered("full-high"))
    done = new_screen(repo, "orders", "--roles", "owner,staff", "--entity", "order")
    assert done.returncode == 0, done.stderr
    for rel in (
        "frontend/src/app/routes/orders.tsx",
        "frontend/src/features/orders/View.tsx",
        "frontend/src/features/orders/View.test.tsx",
        "frontend/src/features/orders/logic.ts",
        "frontend/src/features/orders/logic.test.ts",
        "frontend/src/features/orders/useOrders.ts",
    ):
        assert (repo / rel).is_file(), rel
    view = (repo / "frontend/src/features/orders/View.tsx").read_text()
    assert all(state in view for state in ('"loading"', '"error"', '"empty"'))  # a stub for each declared state
    _, screens = screens_tool().read_map(repo)
    orders = next(s for s in screens if s["id"] == "orders")
    assert orders["to"] == "/orders" and orders["roles"] == ["owner", "staff"] and orders["canonicalFor"] == "order"
    links = (repo / "frontend/src/shared/links.ts").read_text()
    assert 'export const entities = ["place_order", "order"] as const;' in links
    assert 'export function orderLink() {\n  return { to: "/orders" } as const;\n}' in links
    written = json.loads((repo / "backend/modules/accounts/role_screens.json").read_text())
    assert written["owner"][-1] == "orders" and written["staff"][-1] == "orders" and "orders" not in written["customer"]
    assert screens_tool().check_role_screens(repo) is None  # the server's copy was written too
    assert "orderLink()" in tool(repo, "screens.py", "orders").stdout


def test_new_screen_for_a_role_that_does_not_exist_or_a_name_that_clashes_writes_nothing(copy, rendered):
    repo = copy(rendered("full-high"))
    before = tree(repo)
    refusals = [
        (["orders", "--roles", "nobody"], "ROLES"),
        (["orders", "--roles", "owner,owner"], "twice"),
        (["owner", "--roles", "owner"], "role"),  # a screen named like a role would nest that role's home under it
        (["index", "--roles", "owner"], "framework"),
        (["sign_in", "--roles", "owner"], "framework"),
        (["Bad Name", "--roles", "owner"], "valid"),
        (["place_order", "--roles", "owner"], "already"),
        (["orders", "--roles", "owner", "--entity", "place_order"], "already has its one page"),
        (["orders", "--roles", "owner", "--entity", "Bad Entity"], "valid"),
    ]
    for args, word in refusals:
        done = new_screen(repo, *args)
        assert done.returncode == 2, (args, done.stdout, done.stderr)
        assert word in done.stderr, (args, done.stderr)
        assert tree(repo) == before, args


def test_new_screen_twice_is_refused(copy, rendered):
    repo = copy(rendered("min-low"))
    assert new_screen(repo, "orders", "--roles", "staff").returncode == 0
    again = new_screen(repo, "orders", "--roles", "staff")
    assert again.returncode == 2 and "already" in again.stderr


def test_new_screen_lays_role_lists_out_the_way_prettier_will(copy, odd):
    repo = copy(odd)
    assert new_screen(repo, "orders", "--roles", ",".join(SIX_ROLES)).returncode == 0
    nav = (repo / "frontend/src/app/nav.ts").read_text()
    line = '    roles: ["shop_owner", "staff", "customer", "driver2", "area_manager", "auditor"],\n'
    assert len(line) <= 101 and line in nav  # fits in 100 columns: one line
    assert screens_tool().check_role_screens(repo) is None


def test_the_first_screen_is_the_same_shape_new_screen_writes(rendered):
    repo = rendered("min-low")
    common = load_tool("tools/scaffold/scaffold_common.py")
    tokens = {"NAME": "count_item", "PASCAL": "CountItem", "KEBAB": "count-item"}
    pairs = {
        "route.tsx": "frontend/src/app/routes/count-item.tsx",
        "View.tsx": "frontend/src/features/count_item/View.tsx",
        "View.test.tsx": "frontend/src/features/count_item/View.test.tsx",
        "logic.ts": "frontend/src/features/count_item/logic.ts",
        "logic.test.ts": "frontend/src/features/count_item/logic.test.ts",
        "use.ts": "frontend/src/features/count_item/useCountItem.ts",
    }
    for shape, dest in pairs.items():
        expected = common.text_bytes(common.fill(common.shape_text("screen", shape), tokens))
        assert (repo / dest).read_bytes() == expected, shape


def test_new_screen_is_a_make_target_with_variables(rendered):
    makefile = (rendered("min-low") / "Makefile").read_text()
    assert "tools/scaffold/new_screen.py" in makefile and "--roles" in makefile and "--entity" in makefile
    assert (TEMPLATES / "tools/scaffold/new_screen.py").is_file()


# ---- the router's route tree ----------------------------------------------------------------------------------------


def test_the_committed_route_tree_lists_every_route_file(any_repo):
    tree_text = (any_repo / "frontend/src/app/routeTree.gen.ts").read_text()
    routes = any_repo / "frontend/src/app/routes"
    for path in routes.glob("*.tsx"):
        if path.stem != "__root":
            assert f"'./routes/{path.stem}'" in tree_text, path.name


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_frontend_builds_and_route_tree_is_fresh(rendered, name):
    repo = rendered(name)
    try:
        make_setup(repo)
        before = (repo / "frontend/src/app/routeTree.gen.ts").read_text()
        done = run(repo, "pnpm", "--dir", "frontend", "build", timeout=900)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        assert (
            repo / "frontend/src/app/routeTree.gen.ts"
        ).read_text() == before  # the render equals the plugin's output
    finally:
        compose_down(repo)


@pytest.mark.sample
def test_route_tree_is_fresh_for_six_roles_and_odd_names(odd):
    try:
        make_setup(odd)
        before = (odd / "frontend/src/app/routeTree.gen.ts").read_text()
        done = run(odd, "pnpm", "--dir", "frontend", "build", timeout=900)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        assert (odd / "frontend/src/app/routeTree.gen.ts").read_text() == before
    finally:
        compose_down(odd)


@pytest.mark.sample
def test_new_screen_then_verify_passes(copy, rendered):
    repo = copy(rendered("full-high"))
    try:
        make_setup(repo)
        done = run(repo, "make", "new-screen", "NAME=orders", "ROLES=owner,staff", "ENTITY=order")
        assert done.returncode == 0, done.stdout + done.stderr
        assert "'./routes/orders'" in (repo / "frontend/src/app/routeTree.gen.ts").read_text()  # the router rewrote it
        done = run(repo, "make", "verify", timeout=1800)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)


# ---- the first screen goes to the roles the interview gives it (the try's finding 12) ------------------------


def first_flow(data: dict, *, roles: list[str], flow: str, first_roles: list[str] | None = None) -> None:
    data["answers"]["A2"] = roles
    data["answers"]["A3"] = flow
    data["modules"]["first_feature"] = "check_in"
    if first_roles is not None:
        data["modules"]["first_roles"] = first_roles


def menus(repo: Path) -> dict[str, list[str]]:
    return json.loads((repo / "backend/modules/accounts/role_screens.json").read_text())


def test_the_first_screen_is_only_on_the_menus_of_the_roles_the_first_flow_names(tmp_path):
    """A3 says reception checks a guest in, so the check-in screen is reception's alone: the agents in the try
    both spent a question on why every role had it."""
    from tests.pack.conftest import render_variant

    flow = "Reception checks a guest in at the desk → the stay shows on the day's list"
    repo = render_variant(
        tmp_path, "one", lambda d: first_flow(d, roles=["reception", "porter", "admin"], flow=flow), "full-high"
    )
    assert menus(repo) == {
        "reception": ["reception-home", "check-in"],
        "porter": ["porter-home"],
        "admin": ["admin-home"],
    }
    roles, screens = screens_tool().read_map(repo)
    assert [s["roles"] for s in screens if s["id"] == "check-in"] == [["reception"]]
    assert screens_tool().check_role_screens(repo) is None  # nav.ts, role_screens.json and the menus agree
    snapshots = repo / "frontend/e2e/rules/__snapshots__"
    assert "Check in" in (snapshots / "menu.reception.aria.yml").read_text()
    assert "Check in" not in (snapshots / "menu.porter.aria.yml").read_text()
    assert tool(repo, "screens.py", "--check-role-screens").returncode == 0


def test_the_module_map_can_name_the_first_screens_roles_and_no_named_role_means_every_role(tmp_path):
    from tests.pack.conftest import render_variant

    named = render_variant(
        tmp_path,
        "named",
        lambda d: first_flow(
            d, roles=["reception", "porter"], flow="Someone checks a guest in", first_roles=["porter"]
        ),
        "full-high",
    )
    assert menus(named) == {"reception": ["reception-home"], "porter": ["porter-home", "check-in"]}
    nobody = render_variant(
        tmp_path,
        "nobody",
        lambda d: first_flow(d, roles=["reception", "porter"], flow="A guest is checked in"),
        "full-high",
    )
    assert menus(nobody) == {"reception": ["reception-home", "check-in"], "porter": ["porter-home", "check-in"]}
    assert "roles: [...roles]," in (nobody / "frontend/src/app/nav.ts").read_text()
