// Hidden tests on the trial shop's screens, written after it was built, by somebody who didn't build it.
import AxeBuilder from "@axe-core/playwright";
import type { Browser, Page } from "@playwright/test";
import { DEMO_PASSWORD, demoEmail, expect, test } from "./fixtures";
import type { Role } from "../src/shared/roles";

const PHONE = { width: 360, height: 740 }, WIDE = { width: 1280, height: 900 };
let n = 0;
const fresh = (what: string) => `${what} ${Date.now() % 100000}${n++}`;

async function signedIn(browser: Browser, role: Role, size = WIDE): Promise<Page> {
  const context = await browser.newContext({ viewport: size, baseURL: test.info().project.use.baseURL! });
  const page = await context.newPage();
  await page.request.get("/_allauth/browser/v1/config");
  const token = (await context.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const r = await page.request.post("/_allauth/browser/v1/auth/login", { data: { email: demoEmail(role), password: DEMO_PASSWORD }, headers: { "X-CSRFToken": token } });
  expect(r.ok()).toBe(true);
  return page;
}
async function addItem(page: Page, name: string, price: string) {
  await page.goto("/items");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel(/Price/).fill(price);
  await page.getByRole("button", { name: "Add item" }).click();
}
async function place(page: Page, item: string, quantity: string) {
  await page.goto("/place-order");
  await page.getByLabel(item).fill(quantity);
  await page.getByRole("button", { name: "Place order" }).click();
  const said = page.getByRole("status");
  await expect(said).toContainText("is placed");
  return /Order (\d+)/.exec((await said.textContent()) ?? "")![1]!;
}
const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test("prices: money is exact, and wrong ones are refused with what was typed kept", async ({ browser }) => {
  const owner = await signedIn(browser, "owner");
  const name = fresh("Rye");
  await addItem(owner, name, "0.07");
  await expect(owner.getByRole("row", { name })).toContainText("0.07");
  for (const bad of ["abc", "-1", "0", "1.234", "", "1e3", "٣"]) {
    const other = fresh("Bad");
    await addItem(owner, other, bad);
    await expect(owner.getByRole("alert"), `price "${bad}"`).toBeVisible();
    await expect(owner.getByLabel("Name")).toHaveValue(other);
    await owner.reload();
    await expect(owner.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(owner.getByRole("cell", { name: other })).toHaveCount(0);
  }
  const customer = await signedIn(browser, "customer");
  await customer.goto("/place-order");
  await customer.getByLabel(name).fill("3");
  await expect(customer.getByText("0.21")).toBeVisible();
});

test("a new item and a new order reach the other people's open screens", async ({ browser }) => {
  test.setTimeout(70_000);
  const [owner, customer, staff] = [await signedIn(browser, "owner"), await signedIn(browser, "customer"), await signedIn(browser, "staff")];
  const name = fresh("Bun");
  await addItem(owner, name, "1.10");
  await staff.goto("/orders");
  await expect(staff.getByRole("heading", { level: 1 })).toBeVisible();
  const number = await place(customer, name, "2");
  await expect(staff.getByRole("heading", { name: `Order ${number}`, exact: true })).toBeVisible({ timeout: 40_000 });
  await expect(staff.getByText(`2 x ${name}`)).toBeVisible();
});

test("two quick presses make one order", async ({ browser }) => {
  const [owner, customer, staff] = [await signedIn(browser, "owner"), await signedIn(browser, "customer"), await signedIn(browser, "staff")];
  const name = fresh("Scone");
  await addItem(owner, name, "2.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  await customer.route("**/api/orders/place_order/orders", async (r) => { await new Promise((ok) => setTimeout(ok, 600)); await r.continue(); });
  await customer.goto("/place-order");
  await customer.getByLabel(name).fill("1");
  await customer.getByRole("button", { name: /Place order|Placing/ }).dblclick();
  await expect(customer.getByRole("status")).toContainText("is placed");
  await staff.goto("/orders");
  await expect(staff.getByText(`1 x ${name}`)).toHaveCount(1);
});

test("a lost answer: what was typed stays, and pressing again makes one order", async ({ browser }) => {
  const [owner, customer, staff] = [await signedIn(browser, "owner"), await signedIn(browser, "customer"), await signedIn(browser, "staff")];
  const name = fresh("Tart");
  await addItem(owner, name, "2.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  let first = true;
  await customer.route("**/api/orders/place_order/orders", async (r) => {
    if (!first) return r.continue();
    first = false; await r.fetch(); await r.abort("connectionreset"); // the server got it, the answer never came
  });
  await customer.goto("/place-order");
  await customer.getByLabel(name).fill("4");
  await customer.getByLabel(/Note/).fill("ring twice");
  await customer.getByRole("button", { name: "Place order" }).click();
  await expect(customer.getByRole("alert")).toBeVisible();
  await expect(customer.getByLabel(name)).toHaveValue("4");
  await expect(customer.getByLabel(/Note/)).toHaveValue("ring twice");
  await customer.getByRole("button", { name: "Place order" }).click();
  await expect(customer.getByRole("status")).toContainText("is placed");
  await staff.goto("/orders");
  await expect(staff.getByText(`4 x ${name}`)).toHaveCount(1);
});

test("two staff pack the same order: the second is told, and nothing breaks", async ({ browser }) => {
  const [owner, customer, a, b] = [await signedIn(browser, "owner"), await signedIn(browser, "customer"), await signedIn(browser, "staff"), await signedIn(browser, "staff")];
  const name = fresh("Pie");
  await addItem(owner, name, "3.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  const number = await place(customer, name, "1");
  await a.goto("/orders"); await b.goto("/orders");
  const button = { name: `Mark packed, order ${number}`, exact: true };
  await expect(b.getByRole("button", button)).toBeVisible();
  await a.getByRole("button", button).click();
  await expect(a.getByRole("status")).toContainText("packed");
  await b.getByRole("button", button).click();
  await expect(b.getByRole("alert").or(b.getByRole("status"))).toContainText(/packed/i);
  await expect(b.getByRole("button", button)).toHaveCount(0);
});

test("a server that fails, then recovers: every list says so and Try again works", async ({ browser }) => {
  for (const [role, path, api] of [["owner", "/items", "**/api/orders/add_item/items"], ["staff", "/orders", "**/api/orders/pack_order/orders"], ["customer", "/place-order", "**/api/orders/place_order/items"]] as const) {
    const page = await signedIn(browser, role);
    await page.route(api, (r) => r.fulfill({ status: 500, body: "{}" }));
    await page.goto(path);
    await expect(page.getByRole("alert"), path).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/no items yet|nothing to pack|nothing to order/i), `${path} doesn't call a failure empty`).toHaveCount(0);
    await page.unroute(api);
    await page.getByRole("button", { name: /again|retry/i }).click();
    await expect(page.getByRole("alert")).toHaveCount(0);
  }
});

test("names and notes are shown as text, and a phone never scrolls sideways", async ({ browser }) => {
  const owner = await signedIn(browser, "owner", PHONE);
  const evil = `<img src=x onerror="window.__hit=1"> ${fresh("")}`;
  const long = `Extraordinarilylongitemnamewithoutanyspacesatall${n}`.padEnd(95, "x");
  await addItem(owner, evil, "1.00");
  await expect(owner.getByText(evil)).toBeVisible();
  await addItem(owner, long, "12345.67");
  await expect(owner.getByText(long)).toBeVisible();
  expect(await sideways(owner), "/items").toBeLessThanOrEqual(0);
  const customer = await signedIn(browser, "customer", PHONE);
  await customer.goto("/place-order");
  await customer.getByLabel(evil).fill("1");
  await customer.getByLabel(long).fill("99");
  await customer.getByLabel(/Note/).fill(`<script>window.__hit=1</script> ${"y".repeat(200)}`);
  expect(await sideways(customer), "/place-order").toBeLessThanOrEqual(0);
  await customer.getByRole("button", { name: "Place order" }).click();
  await expect(customer.getByRole("status")).toContainText("is placed");
  const staff = await signedIn(browser, "staff", PHONE);
  await staff.goto("/orders");
  await expect(staff.getByText(`1 x ${evil}`)).toBeVisible();
  expect(await sideways(staff), "/orders").toBeLessThanOrEqual(0);
  for (const page of [owner, customer, staff]) expect(await page.evaluate(() => (window as unknown as { __hit?: number }).__hit)).toBeUndefined();
});

test("quantities: nonsense is refused in words", async ({ browser }) => {
  const [owner, customer] = [await signedIn(browser, "owner"), await signedIn(browser, "customer")];
  const name = fresh("Roll");
  await addItem(owner, name, "1.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  for (const bad of ["-1", "1.5", "100", "0", ""]) {
    await customer.goto("/place-order");
    await customer.getByLabel(name).fill(bad);
    await customer.getByRole("button", { name: "Place order" }).click();
    await expect(customer.getByRole("alert"), `quantity "${bad}"`).toBeVisible();
  }
});

test("a session that ended: the next action leads to signing in, not a dead screen", async ({ browser }) => {
  const [owner, customer] = [await signedIn(browser, "owner"), await signedIn(browser, "customer")];
  const name = fresh("Loaf");
  await addItem(owner, name, "1.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  await customer.goto("/place-order");
  await customer.getByLabel(name).fill("1");
  await customer.context().clearCookies();
  await customer.getByRole("button", { name: "Place order" }).click();
  await expect(customer.getByText(/sign(ed)? (in|out)/i).first()).toBeVisible();
});

test("other people's screens and data stay closed", async ({ browser }) => {
  for (const [role, paths, apis] of [["customer", ["/items", "/orders", "/download-orders"], ["/api/orders/add_item/items", "/api/orders/pack_order/orders", "/api/reports/export_orders/file"]], ["staff", ["/items", "/place-order", "/download-orders"], ["/api/orders/add_item/items"]]] as const) {
    const page = await signedIn(browser, role);
    for (const path of paths) { await page.goto(path); await expect(page, `${role} ${path}`).toHaveURL(new RegExp(`/${role}/home$`)); }
    for (const api of apis) expect([403, 404, 405], `${role} ${api}`).toContain((await page.request.get(api)).status());
  }
});

test("every screen with data in it: no accessibility faults, phone and wide, and no errors in the console", async ({ browser }) => {
  for (const size of [PHONE, WIDE]) for (const [role, paths] of [["owner", ["/owner/home", "/items", "/download-orders"]], ["staff", ["/staff/home", "/orders"]], ["customer", ["/customer/home", "/place-order"]]] as const) {
    const page = await signedIn(browser, role, size);
    const wrong: string[] = [];
    page.on("console", (m) => { if (m.type() === "error") wrong.push(m.text()); });
    page.on("pageerror", (e) => wrong.push(String(e)));
    for (const path of paths) {
      await page.goto(path); await page.waitForLoadState("networkidle");
      const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      expect(found.violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`), `${path} ${size.width}`).toEqual([]);
      await page.screenshot({ path: `/tmp/shots/trial-${path.replaceAll("/", "_")}-${size.width}.png`, fullPage: true });
    }
    expect(wrong).toEqual([]);
  }
});

test("a customer orders with the keyboard alone, and Back and Reload don't order twice", async ({ browser }) => {
  const [owner, page, staff] = [await signedIn(browser, "owner"), await signedIn(browser, "customer"), await signedIn(browser, "staff")];
  const name = fresh("Aaa");
  await addItem(owner, name, "1.00");
  await expect(owner.getByRole("cell", { name })).toBeVisible();
  await page.goto("/customer/home");
  const press = async (until: () => Promise<boolean>) => { for (let i = 0; i < 80; i++) { await page.keyboard.press("Tab"); if (await until()) return; } throw new Error("never reached with Tab"); };
  const focused = (want: string) => page.evaluate((w) => (document.activeElement?.textContent ?? "") === w, want);
  await press(() => focused("Place order")); await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/place-order$/);
  const field = page.getByLabel(name);
  await expect(field).toBeVisible();
  await press(() => field.evaluate((e) => e === document.activeElement)); await page.keyboard.type("5"); await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toContainText("is placed");
  await page.reload(); await page.goBack(); await page.goForward();
  await staff.goto("/orders");
  await expect(staff.getByText(`5 x ${name}`)).toHaveCount(1);
});
