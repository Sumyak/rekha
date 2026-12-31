import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Request } from "@playwright/test";

import { db, euros, Person, PHONE, sideways, who, type Role } from "./kit";

const paid = (cents = 2500, status = "packed", isPaid = true, name = who()) => ({ name, id: db<number>(`out = order(${JSON.stringify(name)}, ${cents}, ${JSON.stringify(status)}, paid=${isPaid ? "True" : "None"})`) });
const books = (id: number) => db<{ status: string; refunded: number }>(`out = payment(${id})`);
async function at(browser: Browser, id: number, role: Role = "owner", size?: { width: number; height: number }) { const p = await Person.in(browser, role, size); await p.open(`/orders/${id}`); await expect(p.main.getByText(/Bread/).first()).toBeVisible(); return p; }
const amount = (p: Person) => p.page.getByRole("dialog").getByLabel(/^Amount/);
const give = (p: Person) => p.page.getByRole("dialog").getByRole("button", { name: /^Give back/ });
async function refund(p: Person, value?: string) { await p.button(/^Refund/).click(); await expect(amount(p)).toBeVisible(); if (value !== undefined) await amount(p).fill(value); await give(p).click(); }
const word = (p: Person, text: string) => p.main.getByText(new RegExp(`\\b${text}\\b`)).first();

test("everything, in one go: the page, the books and the home page agree", async ({ browser }) => {
  const { id, name } = paid(), p = await at(browser, id); await expect(p.main.getByText(name).first()).toBeVisible(); await expect(word(p, "Paid")).toBeVisible();
  await p.menu("Home"); await expect(p.main.getByText("Refunded this week").first()).toBeVisible();
  const total = async () => Number(((await p.main.innerText()).split("Refunded this week")[1] ?? "").match(/[\d,]+\.\d\d/)?.[0].replaceAll(",", "")); await expect.poll(total).toBeGreaterThanOrEqual(0); const before = await total();
  await p.page.goBack(); await expect(p.button(/^Refund/)).toBeVisible(); await p.button(/^Refund/).click(); await expect(amount(p)).toHaveValue("25.00"); await give(p).click();
  await expect(word(p, "Refunded")).toBeVisible(); await expect(p.main.getByText(euros("25.00")).first()).toBeVisible(); await expect(p.button(/^Refund/)).toHaveCount(0); expect(books(id)).toEqual({ status: "refunded", refunded: 2500 });
  await p.menu("Home"); await expect.poll(async () => Math.round(((await total()) - before) * 100)).toBe(2500);
});

test("in parts, to the cent, and the window always offers what is left", async ({ browser }) => {
  const { id } = paid(), p = await at(browser, id); await refund(p, "4.35"); await expect(p.main.getByText(euros("4.35")).first()).toBeVisible(); expect(books(id)).toEqual({ status: "paid", refunded: 435 });
  await refund(p, "1.15"); await expect(p.main.getByText(euros("5.50")).first()).toBeVisible(); await p.button(/^Refund/).click(); await expect(amount(p)).toHaveValue("19.50"); await give(p).click();
  await expect(word(p, "Refunded")).toBeVisible(); await expect.poll(() => books(id)).toEqual({ status: "refunded", refunded: 2500 });
});

for (const wrong of ["25.01", "0", "-5", "", "4.355"])
  test(`an amount of "${wrong}" is refused in words and changes nothing`, async ({ browser }) => {
    const { id } = paid(), p = await at(browser, id); await refund(p, wrong);
    await p.page.waitForTimeout(700); await expect(amount(p)).toBeVisible(); await expect(p.page.getByRole("dialog").locator("[role=alert], [id$=-error]").filter({ hasText: /\S/ }).first()).toBeVisible(); expect(books(id).refunded).toBe(0);
  });

test("staff see what was given back, have no button, and the server refuses them", async ({ browser }) => {
  const { id } = paid(), p = await at(browser, id), sent: Request[] = []; p.page.on("request", (r) => { if (r.method() === "POST") sent.push(r); });
  await refund(p, "5.00"); await expect(p.main.getByText(euros("5.00")).first()).toBeVisible();
  const s = await at(browser, id, "staff"); await expect(s.main.getByText(euros("5.00")).first()).toBeVisible(); await expect(s.button(/refund|give back/i)).toHaveCount(0);
  const one = sent.find((r) => r.url().includes("/api/"))!; const r = await s.page.request.fetch(one.url(), { method: one.method(), headers: { ...(await s.headers()), "Content-Type": "application/json" }, data: one.postData() ?? "" });
  expect(r.status()).toBe(403); expect(books(id).refunded).toBe(500);
  await s.menu("Home"); await expect(s.page.getByText("Refunded this week")).toHaveCount(0);
});

test("two owners at once: never more than was paid, and the second sees why", async ({ browser }) => {
  const { id } = paid(), a = await at(browser, id), b = await at(browser, id); await b.button(/^Refund/).click(); await amount(b).fill("15.00");
  await refund(a, "15.00"); await expect(a.main.getByText(euros("15.00")).first()).toBeVisible(); await give(b).click(); await expect(b.says).toBeVisible(); expect(books(id).refunded).toBe(1500);
});

test("two owners give back the same rest in the same moment", async ({ browser }) => {
  const { id } = paid(), a = await at(browser, id), b = await at(browser, id); for (const p of [a, b]) { await p.button(/^Refund/).click(); await amount(p).fill("20.00"); }
  await Promise.all([give(a).click(), give(b).click()]); await a.page.waitForTimeout(1500); expect(books(id).refunded).toBe(2000);
});

test("the other owner gave a part back while the window was open: the amount typed isn't written down on top unseen", async ({ browser }) => {
  // Both mean the same €10 back to the same customer. The second must at least see that something was given back.
  const { id } = paid(), a = await at(browser, id), b = await at(browser, id); await b.button(/^Refund/).click(); await amount(b).fill("10.00");
  await refund(a, "10.00"); await expect(a.main.getByText(euros("10.00")).first()).toBeVisible(); await give(b).click(); await b.page.waitForTimeout(1200);
  const now = books(id).refunded; test.info().annotations.push({ type: "refunded", description: String(now) }); expect(now, "€10 was given back twice, and nobody was told").toBe(1000); await expect(b.says).toBeVisible();
});

test("a double press on Give back counts once", async ({ browser }) => {
  const { id } = paid(), p = await at(browser, id); await p.button(/^Refund/).click(); await amount(p).fill("5.00"); await give(p).dblclick({ delay: 10 }); await p.page.waitForTimeout(1200); expect(books(id).refunded).toBe(500);
});

test("the answer is lost on the way: pressing again doesn't give back twice", async ({ browser }) => {
  const { id } = paid(), p = await at(browser, id); let lost = 0;
  await p.page.route(/\/api\//, async (route) => { if (route.request().method() !== "POST" || lost > 0) return route.continue(); lost++; await route.fetch(); await route.abort("connectionreset"); });
  await refund(p, "5.00"); await expect.poll(() => lost).toBe(1); await p.page.waitForTimeout(1500); if (await give(p).isVisible()) { await expect(p.says).toBeVisible(); await give(p).click(); await p.page.waitForTimeout(1200); }
  expect(books(id).refunded).toBe(500);
});

test("no longer an owner while the page is open: nothing happens and it says so", async ({ browser }) => {
  const { id } = paid(), p = await at(browser, id); await p.button(/^Refund/).click(); db(`ensure_user("owner@example.test", Role.STAFF, "demo-password-not-a-secret", organisation=org)`);
  try { await give(p).click(); await expect(p.says).toBeVisible(); expect(books(id).refunded).toBe(0); } finally { db(`ensure_user("owner@example.test", Role.OWNER, "demo-password-not-a-secret", organisation=org)`); }
});

test("not paid yet: no Refund. Packed: no Cancel. Open: staff cancel it, and the other screen's late press is told", async ({ browser }) => {
  const { id } = paid(2500, "open", false), a = await at(browser, id), s = await at(browser, id, "staff"); await expect(a.button(/^Refund/)).toHaveCount(0); await expect(word(a, "Pending")).toBeVisible();
  const cancel = async (p: Person) => { await p.button("Cancel order").first().click(); await p.page.waitForTimeout(300); const d = p.page.getByRole("dialog"); if (await d.isVisible()) await d.getByRole("button", { name: /cancel order|^yes/i }).last().click(); };
  await cancel(s); await expect(word(s, "Cancelled")).toBeVisible(); await expect(s.button("Cancel order")).toHaveCount(0);
  if (await a.button("Cancel order").count()) { await cancel(a); await expect(a.says).toBeVisible(); } await expect(word(a, "Cancelled")).toBeVisible();
  const packed = await at(browser, paid(2500, "packed").id, "staff"); await expect(packed.button("Cancel order")).toHaveCount(0);
});

test("by keyboard and on a phone: the window opens on the page, Escape closes it with nothing written", async ({ browser }) => {
  const { id } = paid(123456789, "packed", true, `${who("Long")} ${"Donaudampfschifffahrt".repeat(6)}`), p = await at(browser, id, "owner", PHONE); expect(await sideways(p.page)).toBe(0);
  await p.button(/^Refund/).focus(); await p.page.keyboard.press("Enter"); await expect(amount(p)).toBeVisible(); expect(await sideways(p.page)).toBe(0); await p.page.screenshot({ path: "/tmp/shots/refund-phone.png" });
  expect((await new AxeBuilder({ page: p.page }).withTags(["wcag2a", "wcag2aa"]).analyze()).violations.map((v) => v.id)).toEqual([]);
  expect(await p.page.evaluate(() => document.querySelector("dialog, [role=dialog]")?.contains(document.activeElement))).toBe(true); await p.page.keyboard.press("Escape"); await expect(amount(p)).toBeHidden(); await expect(p.button(/^Refund/)).toBeFocused(); expect(books(id).refunded).toBe(0);
});

test("another shop's order opens for nobody here", async ({ browser }) => {
  const name = who("Elsewhere"), id = db<number>(`out = order(${JSON.stringify(name)}, 900, "packed", paid=True, at=other)`), p = await Person.in(browser, "owner"); await p.page.goto(`/orders/${id}`); await p.page.waitForTimeout(2500); await expect(p.page.getByText(name)).toHaveCount(0); await expect(p.main).toHaveText(/\S/); await expect(p.button(/^Refund/)).toHaveCount(0);
});
