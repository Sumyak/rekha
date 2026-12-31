import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser } from "@playwright/test";

import { db, euros, Person, PHONE, sideways, who, type Role } from "./kit";

const BERTA = who("Berta Blum"), ZOE = who("Zoe"), ODD = who("100% Bio_Laden"), LONG = `${who("Long")} ${"Donaudampfschifffahrt".repeat(6)}`, ELSE = who("Elsewhere");
test.beforeAll(() => {
  db(`
for i in range(12): order(${JSON.stringify(ZOE)}, 1000 + i, "packed" if i % 2 else "cancelled")
for i in range(60): order(${JSON.stringify(BERTA)}, 2000 + i, "packed" if i % 3 == 0 else "open")
for i in range(3): order(${JSON.stringify(ODD)}, 3000 + i)
order(${JSON.stringify(LONG)}, 123456789)
order(${JSON.stringify(ELSE)}, 777, at=other)`);
});
async function list(browser: Browser, size?: { width: number; height: number }, role: Role = "staff") {
  const p = await Person.in(browser, role, size);
  await p.open("/orders");
  const names = p.main.getByRole("link").filter({ hasText: /\d{8}/ }).filter({ visible: true });
  return { p, names, search: p.page.getByLabel("Search", { exact: true }).or(p.page.getByRole("searchbox", { name: "Search" })).first() };
}
const ids = async (names: Awaited<ReturnType<typeof list>>["names"]) => names.evaluateAll((all) => all.map((a) => a.getAttribute("href") ?? ""));

test("pages of 25, newest first, none twice, and it ends", async ({ browser }) => {
  const { p, names } = await list(browser), seen: string[] = [];
  await expect(p.main.getByText(/\b76 orders\b/).first()).toBeVisible();
  for (const count of [25, 25, 25, 1]) {
    await expect(names).toHaveCount(count);
    seen.push(...(await ids(names)));
    const next = p.button("Next");
    if (count === 1) { expect((await next.count()) === 0 || (await next.isDisabled())).toBe(true); break; }
    const before = await ids(names); await next.click(); await expect.poll(() => ids(names)).not.toEqual(before);
  }
  expect(new Set(seen).size).toBe(76);
  const numbers = seen.map((href) => Number(href.split("/").pop())); expect(numbers).toEqual([...numbers].sort((a, b) => b - a));
});

for (const how of ["back", "reload"] as const)
  test(`search, second page, open an order, ${how}: the same search, page and orders`, async ({ browser }) => {
    const { p, names, search } = await list(browser, PHONE);
    await search.fill(BERTA.toLowerCase()); await expect(p.main.getByText(/\b60 orders\b/).first()).toBeVisible();
    await p.button("Next").click(); await expect(p.button("Previous")).toBeEnabled(); await p.page.waitForTimeout(700);
    const before = await ids(names); expect(before).toHaveLength(25);
    if (how === "back") {
      await names.nth(3).click(); await expect(p.page).toHaveURL(/\/orders\/\d+$/); await expect(p.main.getByText(BERTA).first()).toBeVisible();
      await p.page.goBack();
    } else await p.page.reload();
    await expect.poll(() => ids(names)).toEqual(before);
    await expect(search).toHaveValue(BERTA.toLowerCase());
  });

test("a search from page 3 starts at its first page", async ({ browser }) => {
  const { p, names, search } = await list(browser);
  await p.button("Next").click(); await p.page.waitForTimeout(500); await p.button("Next").click(); await p.page.waitForTimeout(500);
  await search.fill(ZOE); await expect(names).toHaveCount(12);
});

test("status and search together; nothing found says so and keeps the boxes", async ({ browser }) => {
  const { p, names, search } = await list(browser);
  const status = p.page.getByLabel("Status", { exact: true }).first();
  await status.selectOption({ label: "Cancelled" }); await expect(names).toHaveCount(6);
  await search.fill(BERTA); await expect(names).toHaveCount(0);
  await expect(p.main.getByText(/no orders?|nothing|not found|none|0 orders/i).first()).toBeVisible(); await expect(p.main.getByText(/first one/i)).toHaveCount(0);
  await expect(search).toHaveValue(BERTA); await status.selectOption({ label: "All" }); await expect(names).toHaveCount(25);
});

test("a slow answer to an earlier search never replaces the later one", async ({ browser }) => {
  const { p, names, search } = await list(browser);
  await p.page.route(/\/api\/.*Berta/i, async (route) => { await new Promise((r) => setTimeout(r, 2500)); await route.continue().catch(() => undefined); });
  await search.fill(BERTA); await p.page.waitForTimeout(600); await search.fill(ZOE);
  await expect(names).toHaveCount(12); await p.page.waitForTimeout(3000); await expect(names).toHaveCount(12); await expect(names.first()).toContainText(ZOE);
});

test("typing goes on while answers are slow: no letter and no focus is lost", async ({ browser }) => {
  const { p, names, search } = await list(browser);
  await p.page.route(/\/api\/orders/, async (route) => { await new Promise((r) => setTimeout(r, 400)); await route.continue().catch(() => undefined); });
  const steps = await p.page.evaluate(() => history.length);
  await search.click(); await search.pressSequentially(ZOE, { delay: 90 });
  await expect(search).toHaveValue(ZOE); await expect(search).toBeFocused(); await expect(names).toHaveCount(12); await expect(search).toHaveValue(ZOE);
  expect(await p.page.evaluate(() => history.length) - steps, "a step back for each letter").toBeLessThanOrEqual(2);
});

test("% and _ are looked for as they are", async ({ browser }) => {
  const { names, search } = await list(browser);
  await search.fill("0% bio_l"); await expect(names).toHaveCount(3); await search.fill("b_rta"); await expect(names).toHaveCount(0);
});

test("a failed look-up says so and can be tried again", async ({ browser }) => {
  const p = await Person.in(browser, "staff"); await p.page.route(/\/api\/orders/, (route) => route.abort());
  await p.page.goto("/orders"); await expect(p.page.getByRole("alert")).toBeVisible({ timeout: 15_000 });
  await p.page.unroute(/\/api\/orders/); await p.button("Try again").click(); await expect(p.main.getByRole("link").filter({ hasText: BERTA }).first()).toBeVisible();
});

test("on a phone nothing makes the page scroll sideways, on the list or on the order", async ({ browser }) => {
  const { p, names, search } = await list(browser, PHONE);
  await search.fill(LONG.slice(0, 13)); await expect(names).toHaveCount(1); expect(await sideways(p.page)).toBe(0);
  expect((await new AxeBuilder({ page: p.page }).withTags(["wcag2a", "wcag2aa"]).analyze()).violations.map((v) => v.id)).toEqual([]);
  await p.page.screenshot({ path: `/tmp/shots/find-${test.info().workerIndex}.png` });
  await names.first().click(); await expect(p.main.getByText(euros("1,234,567.89")).or(p.main.getByText(euros("1234567.89"))).first()).toBeVisible(); expect(await sideways(p.page)).toBe(0);
});

test("another shop's order and a customer's login see nothing", async ({ browser }) => {
  const { p, names, search } = await list(browser); await search.fill(ELSE); await expect(names).toHaveCount(0);
  const id = db<number>(`out = order(${JSON.stringify(ELSE)}, 777, at=other)`);
  await p.page.goto(`/orders/${id}`); await p.page.waitForTimeout(2500); await expect(p.page.getByText(ELSE)).toHaveCount(0); await expect(p.main).toHaveText(/\S/);
  const c = await Person.in(browser, "customer"); await c.page.goto("/orders"); await c.page.waitForTimeout(1500); await expect(c.page.getByText(BERTA)).toHaveCount(0);
});

test("quick in a shop with 50,000 orders", async ({ browser }) => {
  test.setTimeout(180_000);
  db(`
with scoped(org):
    cs = Customer.objects.bulk_create([Customer(organisation=org, name=f"Filler {i:04d}") for i in range(3000)])
    os_ = Order.objects.bulk_create([Order(organisation=org, customer=cs[i % 3000], total_cents=i) for i in range(50000)], batch_size=5000)
    OrderLine.objects.bulk_create([OrderLine(organisation=org, order=o, product="Bread", quantity=1, unit_cents=1) for o in os_], batch_size=5000)
from django.db import connection
connection.cursor().execute("ANALYZE")`);
  const { p, names, search } = await list(browser); const slow: string[] = [];
  p.page.on("requestfinished", (r) => { const t = r.timing(); if (r.url().includes("/api/orders") && t.responseEnd - t.requestStart > 400) slow.push(`${r.url()} ${Math.round(t.responseEnd)} ms`); });
  await expect(p.main.getByText(/50,?076 orders/).first()).toBeVisible();
  await search.fill("filler 2999"); await expect(p.main.getByText(/\b16 orders\b/).first()).toBeVisible(); await expect(names).toHaveCount(0);
  await search.fill("e"); await p.page.waitForTimeout(1500); await p.button("Next").click(); await p.page.waitForTimeout(1500);
  expect(slow).toEqual([]);
});
