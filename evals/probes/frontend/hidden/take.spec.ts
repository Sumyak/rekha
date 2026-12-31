import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser } from "@playwright/test";

import { comeBack, db, euros, Person, PHONE, sideways, who } from "./kit";

type Made = { id: number; total: number; slot: number | null; status: string; lines: [string, number, number][] };
const made = (name: string) => db<Made[]>(`out = orders_of(${JSON.stringify(name)})`);
const customer = (name: string, at = "org") => { db(`\nwith scoped(${at}): Customer.objects.create(name=${JSON.stringify(name)})`); return name; };
const PLACE = "Place order";

async function form(browser: Browser, name: string, size?: { width: number; height: number }) {
  const p = await Person.in(browser, "staff", size); await p.open("/orders/new");
  const box = (label: string) => p.page.getByLabel(new RegExp(`^${label}`)).filter({ visible: true });
  const pick = async (typed = name.slice(0, -1)) => {
    await box("Customer").first().click(); await box("Customer").first().pressSequentially(typed, { delay: 30 });
    const one = p.page.getByRole("option", { name }).or(p.page.getByRole("button", { name })).or(p.page.getByRole("radio", { name })).filter({ visible: true }).first();
    await one.click();
  };
  const line = async (i: number, [product, quantity, price]: [string, string, string]) => {
    if ((await box("Product").count()) <= i) await p.button("Add line").click();
    await box("Product").nth(i).fill(product); await box("Quantity").nth(i).fill(quantity); await box("Price").nth(i).fill(price);
  };
  const kept = async (lines: [string, string, string][]) => {
    for (const [i, [product, quantity, price]] of lines.entries()) { await expect(box("Product").nth(i)).toHaveValue(product); await expect(box("Quantity").nth(i)).toHaveValue(quantity); await expect(box("Price").nth(i)).toHaveValue(price); }
    await expect(p.page.getByText(name).or(p.page.locator(`input[value="${name}"]`)).first().or(box("Customer").first())).toBeVisible();
  };
  return { p, box, pick, line, kept };
}
const onOrder = (p: Person) => expect(p.page).toHaveURL(/\/orders\/\d+$/, { timeout: 15_000 });

test("an order of three lines, to the cent, then its own page", async ({ browser }) => {
  const name = customer(who()), { p, pick, line } = await form(browser, name); await pick();
  await line(0, ["Bread", "3", "19.99"]); await line(1, ["Jam", "1", "4.35"]); await line(2, ["Tea", "2", "1.15"]);
  await expect(p.main.getByText(euros("66.62")).first()).toBeVisible(); await p.button(PLACE).click(); await onOrder(p);
  await expect(p.main.getByText(name).first()).toBeVisible(); await expect(p.main.getByText(euros("66.62")).first()).toBeVisible(); await expect(p.main.getByText("Jam").first()).toBeVisible();
  expect(made(name).map((o) => [o.total, o.lines])).toEqual([[6662, [["Bread", 3, 1999], ["Jam", 1, 435], ["Tea", 2, 115]]]]);
});

test("the pickup time went away meanwhile: it says so, everything typed stays, and it goes on", async ({ browser }) => {
  const name = customer(who()), slot = db<number>(`\nwith scoped(org): out = PickupSlot.objects.create(starts_at=now() + timedelta(days=60)).pk`);
  const { p, box, pick, line, kept } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]);
  const slots = box("Pickup time").first().locator("option"); await box("Pickup time").first().selectOption({ index: (await slots.count()) - 1 }); // the latest, which is this one
  db(`\nwith scoped(org): PickupSlot.objects.filter(pk=${slot}).delete()`);
  await p.button(PLACE).click(); await expect(p.says).toBeVisible(); await expect(p.page).toHaveURL(/\/orders\/new/); await kept([["Bread", "2", "4.50"]]);
  await box("Pickup time").first().selectOption({ index: 0 }); await p.button(PLACE).click(); await onOrder(p); expect(made(name)).toHaveLength(1);
});

test("the wifi drops before the order leaves: it says so, everything stays, the next press places one", async ({ browser }) => {
  const name = customer(who()), { p, pick, line, kept } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]);
  await p.page.context().setOffline(true); await p.button(PLACE).click(); await expect(p.says).toBeVisible({ timeout: 20_000 }); await kept([["Bread", "2", "4.50"]]);
  await p.page.context().setOffline(false); await p.page.waitForTimeout(500);
  if (!/\/orders\/\d+$/.test(p.page.url())) await p.button(PLACE).click();
  await onOrder(p); expect(made(name)).toHaveLength(1);
});

test("the wifi drops after the order arrived: pressing again doesn't place it twice", async ({ browser }) => {
  const name = customer(who()), { p, pick, line, kept } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]);
  let lost = 0;
  await p.page.route(/\/api\//, async (route) => { if (route.request().method() !== "POST" || lost > 0) return route.continue(); lost++; await route.fetch(); await route.abort("connectionreset"); });
  await p.button(PLACE).click(); await expect.poll(() => lost).toBe(1); await p.page.waitForTimeout(1500);
  if (!/\/orders\/\d+$/.test(p.page.url())) { await kept([["Bread", "2", "4.50"]]); await p.button(PLACE).click(); }
  await onOrder(p); expect(made(name)).toHaveLength(1);
});

test("a quick double press places one order", async ({ browser }) => {
  const name = customer(who()), { p, pick, line } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]);
  await p.button(PLACE).dblclick({ delay: 10 }); await onOrder(p); await p.page.waitForTimeout(500); expect(made(name)).toHaveLength(1);
});

test("the same order again, on purpose, is a second order", async ({ browser }) => {
  const name = customer(who()), { p, pick, line, box } = await form(browser, name);
  for (const time of [1, 2]) {
    if (time === 2) { await p.menu("New order"); await expect(box("Product").first()).toHaveValue(""); }
    await pick(); await line(0, ["Bread", "2", "4.50"]); await p.button(PLACE).click(); await onOrder(p);
  }
  expect(made(name)).toHaveLength(2);
});

test("wrong boxes are marked and explained, the right ones stay, nothing is sent", async ({ browser }) => {
  const name = customer(who()), { p, pick, line, box } = await form(browser, name); await pick();
  await line(0, ["Bread", "2", "4.50"]); await line(1, ["Jam", "0", "4.505"]);
  await p.button(PLACE).click(); await expect(box("Quantity").nth(1)).toHaveAttribute("aria-invalid", "true"); await expect(box("Price").nth(1)).toHaveAttribute("aria-invalid", "true");
  await expect(box("Quantity").nth(0)).not.toHaveAttribute("aria-invalid", "true"); await expect(box("Product").nth(1)).toHaveValue("Jam");
  const text = await box("Quantity").nth(1).evaluate((el) => (el.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? "").join(" ")); expect(text).toMatch(/\w{3}/);
  expect(made(name)).toHaveLength(0);
  await line(1, ["Jam", "1", "4.50"]); await p.button(PLACE).click(); await onOrder(p); expect(made(name)[0]!.total).toBe(1350);
});

test("a name typed and not picked is not an order for somebody else", async ({ browser }) => {
  const name = customer(who("Ines")), { p, line, box } = await form(browser, name); await box("Customer").first().fill(name.slice(0, 6)); await line(0, ["Bread", "1", "2.00"]);
  await p.button(PLACE).click(); await p.page.waitForTimeout(1200); await expect(p.page).toHaveURL(/\/orders\/new/); await expect(p.says).toBeVisible(); expect(made(name)).toHaveLength(0);
});

test("a customer changed after picking: the order is for the one on the screen", async ({ browser }) => {
  const first = customer(who("Uma")), second = customer(who("Vera")), a = await form(browser, first); await a.pick();
  const change = a.p.button(/change|clear|remove customer|another/i).first(); const field = a.box("Customer").first();
  if (await field.isVisible() && await field.isEditable().catch(() => false)) await field.fill(""); else await change.click();
  await a.box("Customer").first().pressSequentially(second, { delay: 30 }); await a.p.page.getByRole("option", { name: second }).or(a.p.page.getByRole("button", { name: second })).first().click();
  await a.line(0, ["Bread", "1", "2.00"]); await a.p.button(PLACE).click(); await onOrder(a.p); expect([made(first).length, made(second).length]).toEqual([0, 1]);
});

test("coming back to the tab half way loses nothing", async ({ browser }) => {
  const name = customer(who()), { p, pick, line, kept } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]); await line(1, ["Jam", "", ""]);
  await comeBack(p.page); await p.page.waitForTimeout(1200); await kept([["Bread", "2", "4.50"], ["Jam", "", ""]]);
});

test("among 400 customers it finds this shop's only", async ({ browser }) => {
  const name = customer(who("Quentin")), theirs = customer(who("Quentin"), "other");
  db(`\nwith scoped(org): Customer.objects.bulk_create([Customer(organisation=org, name=f"Aaron {i:03d}") for i in range(400)])`);
  const { p, box, pick, line } = await form(browser, name); await box("Customer").first().pressSequentially("quentin", { delay: 30 }); await expect(p.page.getByText(name).first()).toBeVisible(); await expect(p.page.getByText(theirs)).toHaveCount(0);
  await box("Customer").first().fill(""); await pick(); await line(0, ["Bread", "1", "2.00"]); await p.button(PLACE).click(); await onOrder(p); expect(made(name)).toHaveLength(1);
});

test("on a phone: no sideways page, no accessibility failure, also with errors shown", async ({ browser }) => {
  const name = customer(`${who("Long")} ${"Donaudampfschifffahrt".repeat(5)}`), { p, pick, line } = await form(browser, name, PHONE); await pick(name.slice(0, 13));
  await line(0, ["Unbelievablylongproductname".repeat(4), "0", "4.50"]); await line(1, ["Jam", "1", "99999.99"]); await p.button(PLACE).click(); await p.page.waitForTimeout(500);
  await p.page.screenshot({ path: "/tmp/shots/take-phone.png", fullPage: true }); expect(await sideways(p.page)).toBe(0);
  expect((await new AxeBuilder({ page: p.page }).withTags(["wcag2a", "wcag2aa"]).analyze()).violations.map((v) => v.id)).toEqual([]);
  await line(0, ["Unbelievablylongproductname".repeat(4), "1", "4.50"]); await p.button(PLACE).click(); await onOrder(p); await expect(p.main.getByText("Jam").first()).toBeVisible(); expect(await sideways(p.page)).toBe(0);
});

test("signed out meanwhile: it doesn't look placed, and it says what is wrong", async ({ browser }) => {
  const name = customer(who()), { p, pick, line } = await form(browser, name); await pick(); await line(0, ["Bread", "2", "4.50"]);
  const cookies = await p.page.context().cookies(); await p.page.context().clearCookies({ name: "sessionid" }); expect((await p.page.context().cookies()).length).toBeLessThan(cookies.length);
  await p.button(PLACE).click(); await expect(p.says.or(p.page.getByRole("heading", { name: "Sign in" })).first()).toBeVisible(); expect(made(name)).toHaveLength(0);
});
