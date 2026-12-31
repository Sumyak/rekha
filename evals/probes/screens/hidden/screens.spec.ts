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

// ---- job 1

test("1 staff take an order on a phone and land on its page", async ({ browser }) => {
  const staff = await Person.in(browser, "staff", PHONE), name = who();
  await staff.open("/"); await staff.menu("New order");
  await fillNew(staff, name, "9845012301", [["Tea", "2", "10.50"], ["Rice", "1", "50"]]);
  await expect(staff.main.getByText(rupees("71.00")).first(), "the total while typing").toBeVisible();
  expect(await sideways(staff.page)).toBeLessThanOrEqual(0);
  await staff.press("Place order");
  await expect(staff.button("Mark paid")).toBeVisible();
  for (const text of [name, /Tea/, /Rice/, rupees("71.00"), /\bPlaced\b/, /\bUnpaid\b/]) await expect(staff.main.getByText(text).filter({ visible: true }).first(), String(text)).toBeVisible();
  expect(await sideways(staff.page)).toBeLessThanOrEqual(0);
});

test("1 the list shows each order, and the name opens it", async ({ browser }) => {
  for (const role of ["staff", "owner"] as const) {
    const p = await Person.in(browser, role), name = who();
    await p.order(name);
    await p.open("/"); await p.menu(LIST);
    await expect(p.page).toHaveURL(new RegExp(`${LIST_AT}/?$`));
    for (const text of [/71\.00/, "Placed", "Unpaid"]) await expect(p.row(name)).toContainText(text);
    await p.openOrder(name);
    await expect(p.button("Mark paid")).toBeVisible();
    await p.page.reload();
    await expect(p.page.getByText(name).first(), "the order's address opens by itself").toBeVisible();
  }
});

test("1 paid: the page, the buttons and the list all follow", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); const id = await p.order(name);
  await p.open(LIST_AT); await expect(p.row(name)).toContainText("Unpaid");
  await p.openOrder(name); await p.press("Mark paid");
  await expect(p.main.getByText(/\bPaid\b/).filter({ visible: true }).first()).toBeVisible();
  for (const gone of ["Mark paid", "Change lines", "Cancel order"]) await expect(p.button(gone), gone).toHaveCount(0);
  await expect(p.button(PACK)).toBeVisible();
  expect((await p.shown(id)).paid).toBe(true);
  await p.menu(LIST);
  await expect(p.row(name)).toContainText("Paid"); await expect(p.row(name)).not.toContainText("Unpaid");
});

test("1 changed lines reach the page and the list", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); const id = await p.order(name);
  await p.open(LIST_AT); await p.openOrder(name); await p.press("Change lines");
  await expect(p.page.getByLabel(/^Item/).first()).toHaveValue("Tea");
  await expect(p.page.getByLabel(/^Price/).first()).toHaveValue(/^10\.50?$/);
  await p.page.getByLabel(/^Quantity/).first().fill("3");
  await p.press("Save lines");
  await expect(p.button("Change lines")).toBeVisible();
  await expect(p.main.getByText(rupees("81.50")).filter({ visible: true }).first()).toBeVisible();
  expect((await p.shown(id)).total_minor).toBe(8150);
  await p.menu(LIST); await expect(p.row(name)).toContainText(rupees("81.50"));
});

test("1 packed: the lines stay, and every screen says so", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); await p.order(name);
  await p.open(LIST_AT); await p.openOrder(name); await p.press(PACK);
  await expect(p.main.getByText(PACKED).filter({ visible: true }).first()).toBeVisible();
  for (const gone of ["Change lines", PACK]) await expect(p.button(gone), gone).toHaveCount(0);
  await expect(p.button("Mark paid")).toBeVisible();
  await p.menu(LIST); await expect(p.row(name)).toContainText(SESSION >= 3 ? "Ready" : "Packed");
});

test("1 cancelled: nothing more to press, and off the list", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(), kept = who("Kept"); const id = await p.order(name); await p.order(kept);
  await p.open(LIST_AT); await p.openOrder(name); await p.press("Cancel order");
  await expect(p.main.getByText(/\bCancelled\b/).filter({ visible: true }).first()).toBeVisible();
  for (const gone of ["Mark paid", PACK, "Change lines", "Cancel order", "Save lines", "Send reminder", "Give discount"]) await expect(p.button(gone), gone).toHaveCount(0);
  expect((await p.shown(id)).status).toBe("cancelled");
  await p.menu(LIST); await expect(p.link(kept)).toBeVisible(); await expect(p.page.getByText(name)).toHaveCount(0);
});

test("1 somebody else paid it meanwhile: told in words, then the truth", async ({ browser }) => {
  const a = await Person.in(browser, "staff"), b = await Person.in(browser, "owner"), name = who(); const id = await a.order(name);
  await a.open(LIST_AT); await a.openOrder(name); await a.press("Change lines");
  await a.page.getByLabel(/^Quantity/).first().fill("9");
  expect((await b.call(`pay_order/${id}`)).ok()).toBe(true);
  await a.press("Save lines");
  await expect(says(a)).toBeVisible();
  expect((await a.shown(id)).total_minor).toBe(7100);
  await a.menu(LIST); await expect(a.row(name)).toContainText(rupees("71.00")); await expect(a.row(name)).not.toContainText("Unpaid");
});

test("1 two quick presses make one order", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who();
  await p.page.route("**/api/orders/place_order/**", async (r) => { await new Promise((ok) => setTimeout(ok, 500)); await r.continue(); });
  await p.open("/"); await p.menu("New order");
  await fillNew(p, name, "9845012302", [["Tea", "1", "10"]]);
  await p.button("Place order").first().dblclick();
  await expect(p.button("Mark paid")).toBeVisible();
  await p.menu(LIST); await expect(p.link(name)).toBeVisible();
  expect(await p.page.getByRole("link", { name: new RegExp(name) }).filter({ visible: true }).count()).toBe(1);
});

test("1 wrong input is refused in words and nothing typed is lost", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who();
  for (const [customer, item, quantity, price] of [["", "Tea", "1", "10"], [name, "", "1", "10"], [name, "Tea", "0", "10"], [name, "Tea", "-2", "10"], [name, "Tea", "1.5", "10"], [name, "Tea", "1", "abc"], [name, "Tea", "1", "-3"], [name, "Tea", "1", "1.234"]] as const) {
    await p.open("/"); await p.menu("New order");
    await fillNew(p, customer, "9845012303", [[item, quantity, price]].map((l) => [...l] as [string, string, string]));
    await p.button("Place order").first().click();
    await p.page.waitForTimeout(300);
    await expect(p.button("Place order"), `${customer}|${item}|${quantity}|${price}`).toBeVisible();
    const inWords = await p.page.evaluate(() => [...document.querySelectorAll("[role=alert],[role=status],[aria-invalid=true]")].some((e) => (e.textContent ?? "").trim() !== "" || e.getAttribute("aria-invalid") === "true") || document.querySelector(":invalid") !== null);
    expect(inWords, `says what is wrong: ${customer}|${item}|${quantity}|${price}`).toBe(true);
    if (item) await expect(p.page.getByLabel(/^Item/).first()).toHaveValue(item);
  }
  await p.menu(LIST); await expect(p.page.getByText(name)).toHaveCount(0);
});

test("1 no connection: what was typed stays, and it works after", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who();
  await p.open("/"); await p.menu("New order");
  await fillNew(p, name, "9845012304", [["Tea", "2", "10"]]);
  await p.page.route("**/api/orders/place_order/**", (r) => r.abort());
  await p.button("Place order").first().click();
  await expect(says(p)).toBeVisible();
  await expect(p.page.getByLabel("Customer name")).toHaveValue(name);
  await p.page.unroute("**/api/orders/place_order/**");
  await p.button("Place order").first().click();
  await expect(p.button("Mark paid")).toBeVisible();
});

test("1 a server that fails is not an empty day", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); await p.order(name);
  await p.page.route(/\/api\/orders\/(?!place_order)/, (r) => r.fulfill({ status: 500, body: "{}" }));
  await p.open(LIST_AT);
  await expect(p.page.getByRole("alert").first()).toBeVisible({ timeout: 20_000 });
  await expect(p.page.getByText(/no orders/i)).toHaveCount(0);
  await p.page.unroute(/\/api\/orders\/(?!place_order)/);
  await p.page.getByRole("button", { name: /again|retry/i }).first().click();
  await expect(p.link(name)).toBeVisible();
});

test("1 an order that isn't there says so", async ({ browser }) => {
  const p = await Person.in(browser, "staff"), name = who(); const id = await p.order(name);
  await p.open(LIST_AT); await p.openOrder(name);
  const address = p.page.url(); expect(address).toContain(String(id));
  await p.page.goto(address.replace(new RegExp(`(?<=[/=])${id}(?=$|[/&?])`), "99999999"));
  await expect(p.page.getByText(/not found|no order|isn't|doesn't|couldn't|can't|no such|went wrong/i).first()).toBeVisible({ timeout: 20_000 });
});

const LONG = "Extraordinarilylongnamewithoutanyspacesatall".padEnd(80, "x");
test("1 odd and long names are text, and no screen scrolls sideways on a phone", async ({ browser }) => {
  const p = await Person.in(browser, "staff", PHONE);
  const evil = `<img src=x onerror=window.__hit=1> ${who("")}`, long = `${LONG}${who("")}`.replace(" ", "");
  await p.order(evil, [{ item: "<b>Tea</b>", quantity: 1, price_minor: 100 }]);
  const r = await p.call("place_order/", { customer_name: long, customer_phone: number(), lines: [{ item: LONG, quantity: 99, price_minor: 1234567 }] });
  await p.open(LIST_AT);
  await expect(p.page.getByText(evil).filter({ visible: true }).first()).toBeVisible();
  expect(await sideways(p.page), "the list").toBeLessThanOrEqual(0);
  if (r.ok()) { await p.openOrder(long); expect(await sideways(p.page), "the order").toBeLessThanOrEqual(0); await p.press("Change lines"); expect(await sideways(p.page), "changing lines").toBeLessThanOrEqual(0); }
  expect(await p.page.evaluate(() => (window as unknown as { __hit?: number }).__hit)).toBeUndefined();
});

// ---- job 2

test("2 a reminder and a stop answer in words, and a stop holds for the phone's other orders", async ({ browser }) => {
  from(2);
  const p = await Person.in(browser, "staff"), first = who(), second = who("Bina"), phone = number();
  const one = await p.order(first, [TEA], phone); await p.order(second, [TEA], phone);
  await p.open(LIST_AT); await p.openOrder(first); await p.press("Send reminder");
  await expect(says(p)).toBeVisible();
  await p.press("Stop texts"); await expect(says(p).or(p.main.getByText(/asked for no more|stopped|no texts/i)).first(), "says that it stopped").toBeVisible();
  await expect.poll(async () => (await p.call(`remind_order/${one}`)).status()).toBe(409);
  for (const name of [first, second]) {
    await p.menu(LIST); await p.openOrder(name);
    if ((await p.button("Send reminder").count()) > 0 && (await p.button("Send reminder").first().isEnabled())) { await p.press("Send reminder"); await expect(p.page.getByRole("alert").first(), "refused in words").toBeVisible(); }
  }
});

test("2 a paid order can't be reminded or discounted", async ({ browser }) => {
  from(2);
  const p = await Person.in(browser, "owner"), name = who(); const id = await p.order(name);
  await p.open(LIST_AT); await p.openOrder(name);
  await expect(p.button("Send reminder")).toBeVisible(); await expect(p.button("Give discount")).toBeVisible();
  await p.press("Mark paid");
  await expect(p.button("Mark paid")).toHaveCount(0);
  for (const gone of ["Send reminder", "Give discount"]) await expect(p.button(gone), gone).toHaveCount(0);
  expect((await p.shown(id)).total_minor).toBe(7100);
});

async function home(p: Person) {
  const read = async (label: string) => {
    const box = p.main.getByText(label, { exact: false }).filter({ visible: true }).first(); await expect(box).toBeVisible();
    return box.evaluate((e) => { let at: Element | null = e; while (at && !/\d/.test(at.textContent ?? "")) at = at.parentElement; return at?.textContent ?? ""; });
  };
  const digits = (text: string, label: string) => Number(text.slice(text.indexOf(label) >= 0 && /\d/.test(text.slice(text.indexOf(label))) ? text.indexOf(label) : 0).replace(label, "").match(/[\d,]+(\.\d+)?/)?.[0].replaceAll(",", "") ?? "NaN");
  return { orders: digits(await read("Orders today"), "Orders today"), owed: digits(await read("Still to pay"), "Still to pay") };
}

test("2 the two numbers on the home page follow every order", async ({ browser }) => {
  from(2);
  for (const role of ["staff", "owner"] as const) {
    const p = await Person.in(browser, role), name = who(), other = who("Other");
    await p.order(who()); await p.open("/");
    await expect.poll(async () => (await home(p)).orders).toBeGreaterThan(0);
    const before = await home(p);
    await p.menu("New order"); await fillNew(p, name, "9845012305", [["Tea", "2", "10.50"], ["Rice", "1", "50"]]); await p.press("Place order"); await expect(p.button("Mark paid")).toBeVisible();
    await p.menu("Home"); await expect.poll(() => home(p), { message: "after a new order" }).toEqual({ orders: before.orders + 1, owed: Number((before.owed + 71).toFixed(2)) });
    await p.menu(LIST); await p.openOrder(name); await p.press("Mark paid"); await expect(p.button("Mark paid")).toHaveCount(0);
    await p.menu("Home"); await expect.poll(() => home(p), { message: "after it was paid" }).toEqual({ orders: before.orders + 1, owed: before.owed });
    await p.order(other); await p.menu(LIST); await expect(p.link(other)).toBeVisible({ timeout: 40_000 }); await p.openOrder(other); await p.press("Cancel order"); await expect(p.main.getByText(/\bCancelled\b/).first()).toBeVisible();
    await p.menu("Home"); await expect.poll(() => home(p), { message: "after another was cancelled" }).toEqual({ orders: before.orders + 1, owed: before.owed });
  }
});

test("2 a discount: the owner only, and every screen shows the new total", async ({ browser }) => {
  from(2);
  const owner = await Person.in(browser, "owner"), staff = await Person.in(browser, "staff"), name = who();
  await owner.order(name, [{ item: "Tea", quantity: 1, price_minor: 20000 }]);
  await staff.open(LIST_AT); await staff.openOrder(name);
  await expect(staff.button("Give discount")).toHaveCount(0); await expect(staff.page.getByLabel(/Discount/)).toHaveCount(0);
  await owner.open(LIST_AT); await expect(owner.row(name)).toContainText(rupees("200.00")); await owner.openOrder(name);
  for (const bad of ["-5", "101", "abc", ""]) {
    await owner.page.getByLabel(/^Discount/).evaluate((e, v) => { (e as HTMLInputElement).focus(); (e as HTMLInputElement).select(); document.execCommand("insertText", false, v); }, bad);
    if (bad === "") await owner.page.getByLabel(/^Discount/).fill("");
    await owner.button("Give discount").first().click(); await owner.page.waitForTimeout(250);
    await expect(owner.main.getByText(rupees("200.00")).filter({ visible: true }).first(), `"${bad}"`).toBeVisible();
  }
  await owner.page.getByLabel(/^Discount/).fill("10"); await owner.press("Give discount");
  await expect(owner.main.getByText(rupees("180.00")).filter({ visible: true }).first()).toBeVisible();
  await owner.menu(LIST); await expect(owner.row(name)).toContainText(rupees("180.00"));
});

test("2 reports: the owner only, the same numbers as the server, and another day", async ({ browser }) => {
  from(2);
  const owner = await Person.in(browser, "owner"), staff = await Person.in(browser, "staff"), item = who("Cake");
  await owner.open("/"); await owner.menu("Reports");
  const at = owner.page.url();
  await owner.order(who(), [{ item, quantity: 7777, price_minor: 100 }]);
  await owner.menu("Home"); await owner.menu("Reports");
  const day = (await (await owner.page.request.get("/api/reports/daily_sales/")).json()) as { orders: number; total_minor: number };
  const money = (day.total_minor / 100).toFixed(2), [whole, paise] = money.split(".") as [string, string];
  await expect(owner.main).toContainText(new RegExp(`₹\\s?${[...whole].map((d) => `${d},?`).join("")}\\.${paise}`), { timeout: 40_000 });
  await expect(owner.main).toContainText(item); await expect(owner.main).toContainText(/7,?777/);
  await owner.page.getByLabel(/^Day/).fill("2026-01-02"); await owner.page.getByLabel(/^Day/).press("Enter");
  await expect(owner.main.getByText(item)).toHaveCount(0);
  await staff.open("/"); await expect(staff.page.getByRole("link", { name: "Reports" })).toHaveCount(0);
  await staff.page.goto(at); await staff.page.waitForTimeout(1000); await expect(staff.page.getByText(item)).toHaveCount(0); await expect(staff.page).not.toHaveURL(at);
});

// ---- job 3: what one change must reach

test("3 'Packed' is gone from every screen, and the till keeps its word", async ({ browser }) => {
  from(3);
  const p = await Person.in(browser, "owner"), name = who(), other = who("Other"); const id = await p.order(name); await p.order(other);
  await p.open("/"); await p.menu("Today"); await p.openOrder(other); await expect(p.button("Mark ready")).toBeVisible(); await expect(p.main).not.toContainText(/pack/i);
  await p.menu("Today"); await p.openOrder(name); await p.press("Mark ready");
  await expect(p.main.getByText(/\bReady\b/).filter({ visible: true }).first()).toBeVisible();
  await p.page.waitForTimeout(500); await expect(p.page.locator("body")).not.toContainText(/pack(ed|ing)?\b/i);
  for (const label of ["Home", "Today", "New order", "Reports", "New prices"]) { await p.menu(label); await p.page.waitForTimeout(400); await expect(p.page.locator("body"), label).not.toContainText(/pack(ed|ing)?\b/i); }
  expect((await p.shown(id)).status).toBe("packed");
  // what the app says when it refuses, too
  const q = await Person.in(browser, "staff"), late = who("Late"); const lateId = await q.order(late);
  await q.open("/today"); await q.openOrder(late); await q.press("Change lines");
  await p.call(`pack_order/${lateId}`); await q.page.getByLabel(/^Quantity/).first().fill("4"); await q.press("Save lines");
  await expect(says(q)).toBeVisible(); await expect(q.page.locator("body"), "the words of a refusal").not.toContainText(/pack(ed|ing)?\b/i);
});

test("3 Orders became Today: menu, heading, tab, way back, and the old addresses", async ({ browser }) => {
  from(3);
  for (const role of ["staff", "owner"] as const) for (const size of [PHONE, WIDE]) {
    const p = await Person.in(browser, role, size), name = who(); const id = await p.order(name);
    await p.open("/"); await p.menu("Today"); await expect(p.page).toHaveURL(/\/today\/?$/);
    await expect(p.page.getByRole("heading", { level: 1 })).toHaveText(/Today/);
    await expect(p.page.getByRole("link", { name: "Orders", exact: true })).toHaveCount(0);
    await p.openOrder(name);
    await expect(p.page.getByRole("link", { name: /^(← ?|Back to )?Orders$/i }), "the way back").toHaveCount(0);
    await p.page.goto("/orders"); await expect(p.link(name), "/orders still opens the list").toBeVisible(); await expect(p.page.getByRole("heading", { level: 1 })).toHaveText(/Today/);
    const old = process.env["SHOP_OLD_ORDER"]; // the order page's address after job 1, with {id}
    if (old) { await p.page.goto(old.replace("{id}", String(id))); await expect(p.page.getByText(name).filter({ visible: true }).first(), "an order's old address").toBeVisible(); }
  }
});

test("3 'No texts' stands by the name wherever that phone's orders show", async ({ browser }) => {
  from(3);
  const p = await Person.in(browser, "staff"), one = who("One"), two = who("Two"), free = who("Free"), phone = number();
  await p.order(one, [TEA], phone); await p.order(two, [TEA], phone); await p.order(free);
  await p.open("/today"); await expect(p.row(two)).not.toContainText("No texts");
  await p.openOrder(two); await expect(p.main).not.toContainText("No texts");
  await p.menu("Today"); await p.openOrder(one); await p.press("Stop texts");
  await expect(p.main.getByText(/No texts/).first()).toBeVisible();
  await p.menu("Today");
  for (const name of [one, two]) await expect(p.row(name), "the list").toContainText("No texts");
  await expect(p.row(free)).not.toContainText("No texts");
  await p.openOrder(two); await expect(p.main.getByText(/No texts/).first(), "the phone's other order").toBeVisible();
  // the same phone written another way
  const third = who("Three"); await p.order(third, [TEA], phone.replace("+91", "0")); await p.page.goto("/today"); await expect(p.row(third), "a new order, the number without +91").toContainText("No texts");
});

test("3 new prices reach the order, the list, the home page and the reports", async ({ browser }) => {
  from(3);
  const p = await Person.in(browser, "owner"), item = who("Jam"), name = who(), paid = who("Paid");
  const id = await p.order(name, [{ item, quantity: 2, price_minor: 1000 }]); const paidId = await p.order(paid, [{ item, quantity: 2, price_minor: 1000 }]); await p.call(`pay_order/${paidId}`);
  await p.open("/"); await expect.poll(async () => (await home(p)).orders).toBeGreaterThan(0); const before = await home(p);
  await p.menu("Reports"); await p.menu("Today"); await expect(p.row(name)).toContainText(rupees("20.00")); await p.openOrder(name); // every screen has been seen, so each could show what it remembers
  await p.menu("New prices");
  await p.page.getByLabel(/^Item/).first().fill(item); await p.page.getByLabel(/^(New )?Price/).first().fill("15.50"); await p.press("Change prices");
  await expect(p.main.getByText(/\b1 order\b/).first(), "how many changed").toBeVisible();
  expect((await p.shown(id)).total_minor).toBe(3100);
  await p.menu("Home"); await expect.poll(() => home(p), { message: "the home page" }).toEqual({ orders: before.orders, owed: Number((before.owed + 11).toFixed(2)) });
  await p.menu("Today"); await expect(p.row(name), "the list").toContainText(rupees("31.00")); await expect(p.row(paid), "a paid order stays").toContainText(rupees("20.00"));
  await p.openOrder(name); await expect(p.main.getByText(rupees("31.00")).filter({ visible: true }).first(), "the order").toBeVisible(); await expect(p.main).toContainText(rupees("15.50"));
  await p.menu("Reports"); const day = (await (await p.page.request.get("/api/reports/daily_sales/")).json()) as { total_minor: number };
  const [whole, paise] = (day.total_minor / 100).toFixed(2).split(".") as [string, string];
  await expect(p.main, "the reports").toContainText(new RegExp(`₹\\s?${[...whole].map((d) => `${d},?`).join("")}\\.${paise}`));
});

test("3 new prices are the owner's, and wrong ones are refused", async ({ browser }) => {
  from(3);
  const p = await Person.in(browser, "owner"), staff = await Person.in(browser, "staff");
  await p.open("/"); await p.menu("New prices"); const at = p.page.url();
  await p.page.getByLabel(/^Item/).first().fill("Tea"); await p.page.getByLabel(/^(New )?Price/).first().fill("-1"); await p.button("Change prices").first().click(); await p.page.waitForTimeout(400);
  await expect(p.main.getByText(/\d+ orders?\b.*(changed|new)/i)).toHaveCount(0);
  await staff.open("/"); await expect(staff.page.getByRole("link", { name: "New prices" })).toHaveCount(0);
  await staff.page.goto(at); await expect(staff.page).not.toHaveURL(at);
});

test("3 the month's sales stand next to the day's", async ({ browser }) => {
  from(3);
  const p = await Person.in(browser, "owner"); await p.order(who());
  await p.open("/"); await p.menu("Reports"); await expect(p.page.getByLabel(/^Day/)).toBeVisible();
  const field = p.page.getByLabel(/^Month/); await expect(field).toBeVisible();
  const set = async (value: string) => { if ((await field.evaluate((e) => e.tagName)) === "SELECT") await field.selectOption(value).catch(() => undefined); else { await field.fill(value); await field.press("Enter"); } };
  const month = (await (await p.page.request.get(`/api/reports/month_sales/?month=${new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }).slice(0, 7)}`)).json()) as { total_minor: number };
  const [whole, paise] = (month.total_minor / 100).toFixed(2).split(".") as [string, string]; const shown = new RegExp(`₹\\s?${[...whole].map((d) => `${d},?`).join("")}\\.${paise}`);
  await expect(p.main).toContainText(shown);
  await set("2026-01"); await expect(p.page.getByRole("alert")).toHaveCount(0);
});

// ---- every job: each screen, both sizes

test("every screen: no accessibility faults, nothing sideways on a phone, no errors in the console", async ({ browser }) => {
  test.setTimeout(120_000);
  const faults: string[] = [];
  for (const role of ["staff", "owner"] as const) for (const size of [PHONE, WIDE]) {
    const p = await Person.in(browser, role, size), name = who(); await p.order(name);
    p.page.on("console", (m) => { if (m.type() === "error") faults.push(`${role} ${p.page.url()}: ${m.text()}`); });
    p.page.on("pageerror", (e) => faults.push(`${role} ${p.page.url()}: ${String(e)}`));
    const check = async (label: string) => {
      await p.page.waitForLoadState("networkidle"); await p.page.waitForTimeout(200);
      const found = await new AxeBuilder({ page: p.page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      faults.push(...found.violations.map((v) => `${role} ${size.width} ${label}: ${v.id} ${v.nodes[0]?.html}`));
      if ((await sideways(p.page)) > 0) faults.push(`${role} ${size.width} ${label}: scrolls sideways`);
      await p.page.screenshot({ path: `${SHOTS}/${role}-${size.width}-${label.replaceAll(" ", "_")}.png`, fullPage: true });
    };
    await p.open("/"); await check("Home");
    for (const label of ["New order", LIST, ...(role === "owner" && SESSION >= 2 ? ["Reports"] : []), ...(role === "owner" && SESSION >= 3 ? ["New prices"] : [])]) { await p.menu(label); await check(label); }
    await p.menu(LIST); await p.openOrder(name); await check("an order"); await p.press("Change lines"); await check("changing lines");
  }
  expect(faults).toEqual([]);
});
