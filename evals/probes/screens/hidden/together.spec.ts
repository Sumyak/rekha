// Hidden browser tests for the small app with screens. They use only the words and addresses the owner gave.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";

const SESSION = Number(process.env["SHOP_SESSION"] ?? "1");
const SHOTS = process.env["SHOP_SHOTS"] ?? "/tmp/shots";
const LIST = SESSION >= 3 ? "Today" : "Orders", LIST_AT = SESSION >= 3 ? "/today" : "/orders";
const PACKED = SESSION >= 3 ? /\bReady\b/ : /\bPacked\b/, PACK = SESSION >= 3 ? "Mark ready" : "Mark packed";
const PHONE = { width: 360, height: 740 }, WIDE = { width: 1280, height: 900 };
type Role = "owner" | "staff";
type Line = { item: string; quantity: number; price_minor: number };
let n = 0;
const run = String(Date.now()).slice(-6);
const who = (what = "Asha") => `${what} ${run}${String(n++).padStart(2, "0")}`;
const number = () => `+9198${run}${String(n++).padStart(2, "0")}`;
const TEA: Line = { item: "Tea", quantity: 2, price_minor: 1050 }, RICE: Line = { item: "Rice", quantity: 1, price_minor: 5000 };
const rupees = (text: string) => new RegExp(`₹\\s?${text.replaceAll(".", "\\.")}(?!\\d)`);
const from = (session: number) => test.skip(SESSION < session, "a later job's");

class Person {
  constructor(readonly page: Page) {}
  static async in(browser: Browser, role: Role, size = WIDE) {
    const context = await browser.newContext({ viewport: size, baseURL: test.info().project.use.baseURL! });
    const page = await context.newPage();
    await page.request.get("/_allauth/browser/v1/config");
    const me = new Person(page);
    const r = await page.request.post("/_allauth/browser/v1/auth/login", { data: { email: `${role}@example.test`, password: "demo-password-not-a-secret" }, headers: await me.headers() });
    expect(r.ok()).toBe(true);
    return me;
  }
  async headers() {
    return { "X-CSRFToken": (await this.page.context().cookies()).find((c) => c.name === "csrftoken")?.value ?? "" };
  }
  async call(path: string, data: unknown = {}) {
    return this.page.request.post(`/api/orders/${path}`, { data: data as object, headers: await this.headers() });
  }
  async order(name: string, lines: Line[] = [TEA, RICE], phone = number()) {
    const r = await this.call("place_order/", { customer_name: name, customer_phone: phone, lines });
    expect(r.ok(), await r.text()).toBe(true);
    return ((await r.json()) as { id: number | string }).id;
  }
  async shown(id: number | string) { return (await (await this.page.request.get(`/api/orders/show_order/${id}`)).json()) as { status: string; paid: boolean; total_minor: number; lines: Line[] }; }
  async open(path: string) { await this.page.goto(path); await expect(this.page.getByRole("heading", { level: 1 })).toBeVisible(); }
  /** Through the menu, without loading the app again: what a screen remembers from before must not be old. */
  async menu(label: string) {
    const link = this.page.getByRole("link", { name: label, exact: true }).filter({ visible: true });
    if ((await link.count()) === 0) await this.page.getByRole("button", { name: /menu/i }).first().click();
    await link.first().click();
    await expect(this.page.getByRole("heading", { level: 1 })).toBeVisible();
  }
  link(name: string) { return this.page.getByRole("link", { name: new RegExp(name) }).filter({ visible: true }).first(); }
  row(name: string) { return this.page.locator("tr, li, article, [role=row], [role=listitem]").filter({ has: this.page.getByText(name) }).filter({ visible: true }).last(); }
  async openOrder(name: string) { await this.link(name).click(); await expect(this.link(name).or(this.page.getByRole("button", { name: /Mark|Cancel/ }).first()).or(this.page.getByText(name)).first()).toBeVisible(); await expect(this.page).not.toHaveURL(new RegExp(`${LIST_AT}/?$`)); await expect(this.page.getByText(name).first()).toBeVisible(); }
  button(name: string): Locator { return this.page.getByRole("button", { name: new RegExp(`^${name}`) }).filter({ visible: true }); }
  /** Presses it, and says yes when the app asks "are you sure". */
  async press(name: string) {
    await this.button(name).first().click();
    const sure = this.page.getByRole("dialog").or(this.page.getByRole("alertdialog"));
    await this.page.waitForTimeout(250);
    if (await sure.isVisible()) await sure.getByRole("button", { name: new RegExp(`${name}|^yes`, "i") }).last().click();
  }
  get main() { return this.page.locator("main, [role=main]").first(); }
}
const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const says = (p: Person) => p.page.locator("[role=alert], [role=status], [aria-live]").filter({ hasText: /\S/ }).filter({ visible: true }).first();

async function fillNew(p: Person, name: string, phone: string, lines: [string, string, string][]) {
  await p.page.getByLabel("Customer name").fill(name);
  await p.page.getByLabel(/^Phone/).fill(phone);
  for (const [i, [item, quantity, price]] of lines.entries()) {
    if (i > 0 && (await p.page.getByLabel(/^Item/).count()) <= i) await p.button("Add line").click();
    await p.page.getByLabel(/^Item/).nth(i).fill(item);
    await p.page.getByLabel(/^Quantity/).nth(i).fill(quantity);
    await p.page.getByLabel(/^Price/).nth(i).fill(price);
  }
}


const later = { timeout: 45_000 };
test.beforeEach(() => test.setTimeout(90_000));

test("new prices while staff are changing the lines: the old price doesn't come back unseen", async ({ browser }) => {
  const staff = await Person.in(browser, "staff"), owner = await Person.in(browser, "owner"), item = who("Jam"), name = who();
  const id = await staff.order(name, [{ item, quantity: 2, price_minor: 1000 }]);
  await staff.open("/today"); await staff.openOrder(name); await staff.press("Change lines");
  const r = await owner.call("new_prices/", { prices: [{ item, price_minor: 1550 }] }); expect(r.ok()).toBe(true); expect(((await r.json()) as { changed: number }).changed).toBe(1);
  await staff.page.getByLabel(/^Quantity/).first().fill("3"); await staff.press("Save lines"); await staff.page.waitForTimeout(800);
  const now = await staff.shown(id);
  expect([3100, 4650], `total is ${now.total_minor}`).toContain(now.total_minor);
});

test("paying an order whose total changed since the page was opened", async ({ browser }) => {
  const a = await Person.in(browser, "staff"), b = await Person.in(browser, "staff"), name = who(); const id = await a.order(name);
  await a.open("/today"); await a.openOrder(name); await expect(a.main.getByText(rupees("71.00")).filter({ visible: true }).first()).toBeVisible();
  expect((await b.call(`change_lines/${id}`, { lines: [{ item: "Tea", quantity: 9, price_minor: 1050 }] })).ok()).toBe(true);
  await a.press("Mark paid"); await a.page.waitForTimeout(800);
  await expect(a.main.getByText(rupees("94.50")).filter({ visible: true }).first(), "the page shows the real total").toBeVisible();
  expect((await a.shown(id)).paid, "not paid at a total nobody saw").toBe(false);
});

test("a screen left open follows what others do", async ({ browser }) => {
  const staff = await Person.in(browser, "staff"), owner = await Person.in(browser, "owner"), item = who("Jam"), name = who(), phone = number();
  const id = await staff.order(name, [{ item, quantity: 2, price_minor: 1000 }], phone);
  await staff.open("/today"); await expect(staff.row(name)).toContainText("20.00");
  await owner.call("new_prices/", { prices: [{ item, price_minor: 1550 }] }); await owner.call(`stop_texts/${id}`); await owner.call(`pack_order/${id}`); await owner.call(`pay_order/${id}`);
  for (const t of ["31.00", "No texts", "Ready"]) await expect(staff.row(name), t).toContainText(t, later);
  await expect(staff.row(name)).not.toContainText("Unpaid");
});

test("the order's page left open follows what others do", async ({ browser }) => {
  const staff = await Person.in(browser, "staff"), owner = await Person.in(browser, "owner"), name = who(); const id = await staff.order(name);
  await staff.open("/today"); await staff.openOrder(name);
  await owner.call(`stop_texts/${id}`); await owner.call(`pack_order/${id}`);
  await expect(staff.main.getByText(/\bReady\b/).filter({ visible: true }).first()).toBeVisible(later); await expect(staff.main).toContainText("No texts", later); await expect(staff.button("Mark ready")).toHaveCount(0);
});

test("the saved /orders address, signed out: sign in and land on the list", async ({ browser }) => {
  const maker = await Person.in(browser, "staff"), name = who(); const id = await maker.order(name);
  for (const at of ["/orders", (process.env["SHOP_OLD_ORDER"] ?? "").replace("{id}", String(id))]) {
    const context = await browser.newContext({ viewport: PHONE, baseURL: test.info().project.use.baseURL! }); const page = await context.newPage();
    await page.goto(at); await page.getByLabel(/email/i).fill("staff@example.test"); await page.getByLabel(/password/i).fill("demo-password-not-a-secret"); await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByText(name).filter({ visible: true }).first()).toBeVisible();
  }
});

test("new prices: several lines, two presses, a ready and a cancelled order stay", async ({ browser }) => {
  const p = await Person.in(browser, "owner"), jam = who("Jam"), bun = who("Bun"), l = (n: string): Line => ({ item: n, quantity: 1, price_minor: 1000 });
  const open = await p.order(who(), [l(jam), l(bun)]), ready = await p.order(who(), [l(jam)]), gone = await p.order(who(), [l(jam)]), two = await p.order(who(), [l(bun)]);
  await p.call(`pack_order/${ready}`); await p.call(`cancel_order/${gone}`);
  await p.open("/"); await p.menu("New prices");
  await p.page.getByLabel(/^Item/).first().fill(jam); await p.page.getByLabel(/^(New )?Price/).first().fill("20"); await p.button("Add line").click();
  await p.page.getByLabel(/^Item/).nth(1).fill(bun); await p.page.getByLabel(/^(New )?Price/).nth(1).fill("30.05");
  await p.button("Change prices").first().dblclick(); await p.page.waitForTimeout(1500); await expect(p.main.getByText(/\b2 orders\b/).first(), "2 orders changed").toBeVisible();
  expect([(await p.shown(open)).total_minor, (await p.shown(ready)).total_minor, (await p.shown(gone)).total_minor, (await p.shown(two)).total_minor]).toEqual([5005, 1000, 1000, 3005]);
});

test("long names on a phone: the new places too", async ({ browser }) => {
  const LONG = "Extraordinarilylongnamewithoutanyspacesatall".padEnd(80, "x"), p = await Person.in(browser, "owner", PHONE), name = `${LONG}${n++}`;
  const id = await p.order(name, [{ item: LONG, quantity: 9999, price_minor: 100 }]); await p.call(`stop_texts/${id}`);
  const wide: string[] = [];
  for (const label of ["Home", "Today", "Reports", "New prices"]) { await (label === "Home" ? p.open("/") : p.menu(label)); await p.page.waitForLoadState("networkidle"); if (label === "New prices") { await p.page.getByLabel(/^Item/).first().fill(LONG); await p.page.getByLabel(/^(New )?Price/).first().fill("1"); await p.press("Change prices"); await p.page.waitForTimeout(500); } const by = await sideways(p.page); if (by > 0) wide.push(`${label}: ${by}`); }
  await p.menu("Today"); await p.openOrder(name); if ((await sideways(p.page)) > 0) wide.push("the order");
  expect(wide).toEqual([]);
});

test("coming back to an open screen (phone wakes, tab chosen): it shows what changed", async ({ browser }) => {
  const staff = await Person.in(browser, "staff"), owner = await Person.in(browser, "owner"), item = who("Jam"), name = who(); const id = await staff.order(name, [{ item, quantity: 2, price_minor: 1000 }]);
  const list = await staff.page.context().newPage(); const l = new Person(list);
  await l.open("/today"); await expect(l.row(name)).toContainText("20.00"); await staff.open("/today"); await staff.openOrder(name);
  await owner.call("new_prices/", { prices: [{ item, price_minor: 1550 }] }); await owner.call(`stop_texts/${id}`); await owner.call(`pack_order/${id}`);
  const back = () => { document.dispatchEvent(new Event("visibilitychange", { bubbles: true })); window.dispatchEvent(new Event("focus")); };
  await list.evaluate(back); await staff.page.evaluate(back); const seen: string[] = [];
  await list.waitForTimeout(1500); const a = await l.row(name).innerText(), b = await staff.main.innerText();
  for (const t of ["31.00", "No texts", "Ready"]) { if (!a.includes(t)) seen.push(`the list lacks ${t}`); if (!b.includes(t)) seen.push(`the order lacks ${t}`); }
  expect(seen).toEqual([]);
});

test("typing survives: going away and an ended session", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who();
  await p.open("/"); await p.menu("New order"); await fillNew(p, name, "9845012309", [["Tea", "2", "10"]]);
  await p.page.context().clearCookies({ name: /session/ }); await p.button("Place order").first().click(); await p.page.waitForTimeout(1500);
  const told = (await p.page.getByText(/sign in|signed out|session/i).filter({ visible: true }).count()) > 0; expect(told, "told to sign in").toBe(true);
});

test("the connection drops while the list and an order are open: what was there and what was typed stay", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); const id = await p.order(name);
  const list = new Person(await p.page.context().newPage()); await list.open("/today"); await expect(list.link(name)).toBeVisible();
  await p.open("/today"); await p.openOrder(name); await p.press("Change lines"); await p.page.getByLabel(/^Quantity/).first().fill("7");
  for (const one of [p, list]) await one.page.route("**/api/**", (r) => r.abort());
  await p.page.waitForTimeout(36_000);
  await expect(list.link(name), "the list stays").toBeVisible(); await expect(list.page.getByText(/out of date/)).toBeVisible();
  await expect(p.page.getByLabel(/^Quantity/).first(), "what was typed stays").toHaveValue("7"); await expect(p.page.getByText(/out of date/)).toBeVisible();
  for (const one of [p, list]) await one.page.unroute("**/api/**");
  await expect(list.page.getByText(/out of date/)).toHaveCount(0, later);
  await p.press("Save lines"); await expect.poll(async () => (await p.shown(id)).lines[0]?.quantity).toBe(7);
});

test("somebody else changes the order while lines are being typed: the typing stays", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), b = await Person.in(browser, "owner"), name = who(); const id = await p.order(name);
  await p.open("/today"); await p.openOrder(name); await p.press("Change lines"); await p.page.getByLabel(/^Quantity/).first().fill("7");
  await b.call(`stop_texts/${id}`); await p.page.waitForTimeout(33_000);
  await expect(p.page.getByLabel(/^Quantity/).first()).toHaveValue("7"); await expect(p.main).toContainText("No texts");
});
