"""R-NAV's walk (section 04, R113): from what everyone gets, through the imports of each page and the link helpers
used in them, to every page. What nobody can get to fails, and so does a file that no page uses.

Each case runs twice: on the rougher reading that needs no Node (always), and on the real one, with the frontend's
packages there (`-m sample`)."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, run_checks

FRONTEND = "frontend/src"
LINKS = f"{FRONTEND}/shared/links.ts"
NAV = f"{FRONTEND}/app/nav.ts"
FEATURES = f"{FRONTEND}/features"
ROUTES = f"{FRONTEND}/app/routes"


def new_screen(repo: Path, *args: str) -> None:
    done = subprocess.run(
        [sys.executable, "tools/scaffold/new_screen.py", "--no-build", *args], cwd=repo, text=True, capture_output=True
    )
    assert done.returncode == 0, done.stderr


def link(name: str, *args: str) -> str:
    """A component that links with a helper, as one of a feature's files writes it."""
    return (
        'import { Link } from "@tanstack/react-router";\n\n'
        f'import {{ {name} }} from "../../shared/links";\n\n'
        f"export const To = () => <Link {{...{name}({', '.join(args)})}}>Open it</Link>;\n"
    )


def write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)


def use(repo: Path, feature: str, source: str) -> None:
    view = repo / f"{FEATURES}/{feature}/View.tsx"
    view.write_text(f'import {{ To }} from "{source}";\n\nexport const shown = To;\n' + view.read_text())


def remove(repo: Path, *rels: str) -> None:
    for rel in rels:
        (repo / rel).unlink()


def out_of_the_map(repo: Path, screen: str) -> None:
    text = (repo / NAV).read_text()
    start = text.index(f'  {{\n    id: "{screen}",')
    (repo / NAV).write_text(text[:start] + text[text.index("\n  },\n", start) + 6 :])


@pytest.fixture(params=["rough", pytest.param("real", marks=pytest.mark.sample)])
def shop(request, rendered, tmp_path) -> Path:
    """Orders in the menu; the page of one order under it, linked from a file the list shows; its refund, linked from
    the order's page."""
    name = "full-high"
    if request.param == "real":
        whole = request.getfixturevalue("installed")(name)
    else:
        whole = rendered(name)
    repo = copy_of(whole, tmp_path)
    modules = repo / "frontend/node_modules"
    if request.param == "real" and not modules.exists():
        modules.symlink_to(whole / "frontend/node_modules")
    elif request.param == "rough":
        assert not modules.exists()
    new_screen(repo, "orders", "--roles", "owner,staff")
    new_screen(repo, "order", "--under", "orders", "--roles", "owner,staff")
    at = ("--at", "/orders/:orderId/refunds/:refundId")
    new_screen(repo, "refund", "--under", "order", "--roles", "owner", "--entity", "refund", *at)
    write(repo, f"{FEATURES}/orders/OrderRow.tsx", link("orderLink", "1"))
    use(repo, "orders", "./OrderRow")
    write(repo, f"{FEATURES}/order/Money.tsx", link("refundLink", "1", "2"))
    use(repo, "order", "./Money")
    return repo


def fails(repo: Path, *words: str) -> str:
    done = run_checks(repo, "nav-map")
    assert done.returncode == 1 and "R-NAV broken" in done.stdout, done.stdout + done.stderr
    for w in words:
        assert w in done.stdout, (w, done.stdout)
    assert done.stdout.count("Fix:") == done.stdout.count("broken in"), done.stdout
    return done.stdout


def passes(repo: Path) -> None:
    done = run_checks(repo, "nav-map")
    assert done.returncode == 0, done.stdout + done.stderr


def test_what_is_linked_from_page_to_page_is_clean(shop):
    passes(shop)


def test_a_link_in_a_component_no_page_shows_takes_nobody_there(shop):
    write(shop, f"{FEATURES}/orders/OldRow.tsx", link("orderLink", "1"))
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", "export const To = () => null;\n")
    out = fails(shop, "`order` (`/orders/$orderId`)", "the only link to it is in src/features/orders/OldRow.tsx, which")
    assert "features/orders/OldRow.tsx:1:" in out and "no page uses this file" in out  # the leftover is named too
    # and the page behind it: its link is on a page nobody gets to
    assert "features/order/Money.tsx, on `order`, which nobody can reach either" in out


def test_a_link_on_the_page_itself_takes_nobody_there(shop):
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", "export const To = () => null;\n")
    write(shop, f"{FEATURES}/order/Next.tsx", link("orderLink", "2"))
    use(shop, "refund", "../order/Money")
    view = shop / f"{FEATURES}/order/View.tsx"
    view.write_text(view.read_text().replace('"./Money"', '"./Next"'))
    fails(shop, "features/order/Next.tsx, on the page itself, so nobody can reach it")


def test_two_pages_that_link_only_to_each_other_are_both_out_of_reach(shop):
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", "export const To = () => null;\n")
    write(shop, f"{FEATURES}/refund/Back.tsx", link("orderLink", "1"))
    use(shop, "refund", "./Back")
    fails(shop, "refund/Back.tsx, on `refund`, which", "order/Money.tsx, on `order`, which nobody can reach either")


def test_a_helper_nothing_uses_that_calls_another_takes_nobody_there(shop):
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", "export const To = () => null;\n")
    text = (shop / LINKS).read_text()
    wrapper = "export const openOrderLink = (id: number) => orderLink(id);\n"
    (shop / LINKS).write_text(text + wrapper)
    fails(shop, "only `openOrderLink` in links.ts leads to it, which nothing uses", "nothing uses `openOrderLink`")
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", link("openOrderLink", "1"))
    passes(shop)  # used, it opens the page the other one goes to


def test_a_page_removed_without_its_feature_folder_is_named(shop):
    """The last link to the receipt stayed behind in the folder of the page that was taken out."""
    at = ("--at", "/receipts/:receiptId")
    new_screen(shop, "receipt", "--under", "orders", "--roles", "owner", *at)
    write(shop, f"{FEATURES}/refund/Receipt.tsx", link("receiptLink", "1"))
    use(shop, "refund", "./Receipt")
    passes(shop)
    out_of_the_map(shop, "refund")
    remove(shop, f"{ROUTES}/orders.$orderId.refunds.$refundId.tsx", f"{FEATURES}/order/Money.tsx")
    view = shop / f"{FEATURES}/order/View.tsx"
    view.write_text(view.read_text().replace('import { To } from "./Money";\n\nexport const shown = To;\n', ""))
    text = (shop / LINKS).read_text()
    a, b = text.index("export function refundLink"), text.index("export function receiptLink")
    (shop / LINKS).write_text((text[:a] + text[b:]).replace('"refund", ', "").replace(', "refund"', ""))
    fails(
        shop,
        "the only link to it is in src/features/refund/Receipt.tsx, which no page shows",
        "no page uses anything in src/features/refund/, so the folder is left over",
        "delete the folder with its tests",
    )


def test_a_shared_file_nothing_uses_is_left_over(shop):
    write(shop, f"{FRONTEND}/shared/money.ts", "export const pounds = (n: number) => String(n);\n")
    write(shop, f"{FRONTEND}/shared/money.test.ts", 'import { pounds } from "./money";\n\npounds(1);\n')
    fails(shop, "frontend/src/shared/money.ts:1:", "no page uses this file", "What only tests need goes in src/test/")
    use(shop, "orders", "../../shared/money")
    passes(shop)


@pytest.mark.parametrize(
    "how",
    [
        'export const shown = import.meta.glob("./cards/*.tsx");\n',
        'import { lazy } from "react";\n\nexport const Shown = lazy(() => import("./cards/Card"));\n',
        'import type { Card } from "./cards/Card";\n\nexport type Shown = typeof Card;\n',
        'export * from "./cards/Card";\n',
    ],
    ids=["glob", "lazy", "type", "passed-on"],
)
def test_a_file_reached_in_another_way_is_no_leftover(shop, how, request):
    if "glob" in how and "rough" in request.node.name:
        pytest.skip("the rougher reading doesn't know import.meta.glob")
    write(shop, f"{FEATURES}/orders/cards/Card.tsx", "export const Card = () => null;\n")
    write(shop, f"{FEATURES}/orders/cards.ts", how)
    use(shop, "orders", "./cards")
    passes(shop)


def test_a_link_in_what_is_taken_only_for_its_types_takes_nobody_there(shop, request):
    if "rough" in request.node.name:
        pytest.skip("only the real reading knows a type from a value")
    view = shop / f"{FEATURES}/orders/View.tsx"
    view.write_text(view.read_text().replace("import { To }", "import type { To }").replace("shown = To", "shown = 1"))
    fails(shop, "features/orders/OrderRow.tsx, which no page shows")


@pytest.mark.parametrize(
    "text",
    [
        "export const To = () => <p>Call orderLink(1) for the order</p>;\n",
        'import { orderLink } from "../../shared/links";\n\nexport const To = () => null;\n',
        'import { orderLink } from "../../shared/links";\n\nexport type To = ReturnType<typeof orderLink>;\n'
        "export const To = () => null;\n",
        "export const To = ({ orderLink }: { orderLink: string }) => orderLink;\n",
    ],
    ids=["written-in-a-text", "imported-and-not-used", "only-its-type", "another-thing-with-its-name"],
)
def test_naming_a_helper_is_no_link(shop, text, request):
    if "rough" in request.node.name and "imported" not in request.node.name:
        pytest.skip("the rougher reading takes any word for a use")
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", text)
    fails(shop, "`order` (`/orders/$orderId`) is in no menu, and no page links to it")


@pytest.mark.parametrize(
    "text",
    [
        'import * as links from "../../shared/links";\n\nexport const To = () => links.orderLink(1);\n',
        'import { orderLink as open } from "../../shared/links";\n\nexport const To = () => open(1);\n',
        'import { orderLink } from "./paths";\n\nexport const To = () => orderLink(1);\n',
        'import { orderLink } from "../../shared/links";\n\nexport const To = { go: orderLink };\n',
    ],
    ids=["all-of-it", "renamed", "passed-on", "handed-over"],
)
def test_a_helper_used_in_another_way_opens_its_page(shop, text):
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", text)
    if "./paths" in text:
        write(shop, f"{FEATURES}/orders/paths.ts", 'export { orderLink } from "../../shared/links";\n')
    passes(shop)


@pytest.mark.parametrize(
    "body",
    [
        'function orderLink(orderId: number, edit = false) {\n  return {\n    to: edit ? "/orders/$orderId" : '
        '"/orders/$orderId",\n    params: { orderId: String(orderId) },\n  } as const;\n}\n',
        'function orderLink(orderId: number) {\n  const to = "/orders/$orderId";\n'
        "  return { to, params: { orderId: String(orderId) } } as const;\n}\n",
        "const orderLink = (orderId: number) => at(orderId);\n\nfunction at(orderId: number) {\n"
        '  return { to: "/orders/$orderId", params: { orderId: String(orderId) } } as const;\n}\n',
    ],
    ids=["ternary", "named-first", "through-another"],
)
def test_a_helper_is_known_however_it_is_written(shop, body):
    text = (shop / LINKS).read_text()
    a = text.index("export function orderLink")
    (shop / LINKS).write_text(text[:a] + "export " + body + "\n" + text[text.index("export function refundLink") :])
    passes(shop)


def test_a_page_opened_from_outside_says_where(shop):
    write(shop, f"{FEATURES}/orders/OrderRow.tsx", "export const To = () => null;\n")
    text = (shop / NAV).read_text()
    (shop / NAV).write_text(
        text.replace('    under: "orders",\n', '    under: "orders",\n    openedFrom: "the order email",\n', 1)
    )
    passes(shop)  # and the refund behind it: it is linked from the order
    shown = subprocess.run([sys.executable, "tools/screens.py", "order"], cwd=shop, text=True, capture_output=True)
    assert "opened from outside the app's pages: the order email" in shown.stdout


def test_an_ordinary_address_under_a_screen_is_out_of_the_menu_and_needs_a_link(shop):
    new_screen(shop, "new-order", "--under", "orders", "--roles", "owner,staff", "--at", "/orders/new")
    assert "/orders/new" not in (shop / "frontend/e2e/rules/__snapshots__/menu.owner.aria.yml").read_text()
    fails(shop, "`new-order` (`/orders/new`) is in no menu, and no page links to it", "<Link {...newOrderLink()}>")
    write(shop, f"{FEATURES}/orders/New.tsx", link("newOrderLink"))
    view = shop / f"{FEATURES}/orders/View.tsx"
    view.write_text('import "./New";\n' + view.read_text())
    passes(shop)


def test_a_link_in_the_frame_around_a_page_counts(shop):
    """The refund is linked from the frame `orders.$orderId.tsx`, not from the order's own page."""
    page = shop / f"{ROUTES}/orders.$orderId.index.tsx"
    assert page.is_file()
    view = shop / f"{FEATURES}/order/View.tsx"
    view.write_text(view.read_text().replace('import { To } from "./Money";\n\nexport const shown = To;\n', ""))
    write(
        shop,
        f"{ROUTES}/orders.$orderId.tsx",
        'import { createFileRoute } from "@tanstack/react-router";\n\n'
        'import { OrderFrame } from "../../features/order/OrderFrame";\n\n'
        'export const Route = createFileRoute("/orders/$orderId")({\n'
        '  beforeLoad: ({ context, location }) => requireScreen(context.queryClient, "order", location.href),\n'
        "  component: OrderFrame,\n});\n",
    )
    frame = 'import { Outlet } from "@tanstack/react-router";\n\nimport { To } from "./Money";\n\n'
    write(
        shop,
        f"{FEATURES}/order/OrderFrame.tsx",
        frame + "export const OrderFrame = () => (\n  <>\n    <To />\n    <Outlet />\n  </>\n);\n",
    )
    passes(shop)


@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ('export const To = { key: "order", label: "Order" };\n', False),
        ("export const To = () => <h1>Order</h1>;\n", True),
        ('export const To = () => <a href="#top">Order</a>;\n', True),
        ('export const To = () => <a href="#top">Order again</a>;\n', False),
        ('export const To = { label: "Orders" };\n', True),  # a menu's screen: a hand-made menu item, as before
    ],
)
def test_a_page_of_one_thing_may_be_called_what_it_holds(shop, text, refused, request):
    if "rough" in request.node.name:
        pytest.skip("labels are read with Node")
    write(shop, f"{FEATURES}/orders/Words.tsx", text)
    view = shop / f"{FEATURES}/orders/View.tsx"
    view.write_text('import "./Words";\n' + view.read_text())
    if refused:
        fails(shop, "pass it in from the route file", "screenById(")
    else:
        passes(shop)


def test_the_walk_stays_quick_on_a_hundred_screens(shop):
    """100 screens, 500 files: each file is read once, so the whole check takes seconds."""
    nav, links = (shop / NAV).read_text(), (shop / LINKS).read_text()
    entries = []
    for n in range(100):
        name = f"part{n}"
        entries.append(
            f'  {{\n    id: "{name}",\n    label: "Part {n}",\n    to: "/orders/{name}",\n    under: "orders",\n'
            '    roles: ["owner"],\n    states: ["empty"],\n  },\n'
        )
        links += f'\nexport function {name}Link() {{\n  return {{ to: "/orders/{name}" }} as const;\n}}\n'
        for i in range(4):
            write(shop, f"{FEATURES}/{name}/file{i}.ts", f'import "./file{i + 1}";\n')
        after = f"part{n + 1}Link"
        uses = f'import {{ {after} }} from "../../shared/links";\n\nexport const next = {after}();\n'
        write(shop, f"{FEATURES}/{name}/file4.ts", uses if n < 99 else "export const next = null;\n")
        write(
            shop,
            f"{ROUTES}/orders.{name}.index.tsx",
            'import { createFileRoute } from "@tanstack/react-router";\n\n'
            f'import "../../features/{name}/file0";\nimport {{ requireScreen }} from "../shell/guard";\n\n'
            f'export const Route = createFileRoute("/orders/{name}/")({{\n  beforeLoad: ({{ context, location }}) =>\n'
            f'    requireScreen(context.queryClient, "{name}", location.href),\n  component: () => null,\n}});\n',
        )
    (shop / NAV).write_text(nav.replace("  // screens:end", "".join(entries) + "  // screens:end"))
    (shop / LINKS).write_text(links)
    out = fails(shop, "`part0` (`/orders/part0`) is in no menu, and no page links to it")
    assert out.count("which nobody can reach either") == 99
    write(shop, f"{FEATURES}/orders/First.tsx", link("part0Link"))
    view = shop / f"{FEATURES}/orders/View.tsx"
    view.write_text('import "./First";\n' + view.read_text())
    began = time.monotonic()
    done = run_checks(shop, "nav-map", "--rule", "R-NAV")
    assert done.returncode == 0, done.stdout[:3000] + done.stderr
    assert time.monotonic() - began < 15
