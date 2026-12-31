// What the hidden browser tests share: a signed-in person, and the browser tests' own database read and filled
// directly, so a test needs none of the names the agent picked. Only the words of the prompts are used on the screens.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { expect, test, type Browser, type Page } from "@playwright/test";

import { browserTests } from "../../worktree.ts";

export const PHONE = { width: 360, height: 740 }, WIDE = { width: 1280, height: 900 };
export type Role = "owner" | "staff" | "customer";
const backend = fileURLToPath(new URL("../../../backend", import.meta.url));

const HEAD = `
import json, os, sys
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
import django
django.setup()
from datetime import timedelta
from modules.accounts.api import Organisation, Role, ensure_user
from modules.core.api import now, scoped
from modules.orders.models import Customer, Order, OrderLine, PickupSlot
from modules.payments.models import Payment
org = Organisation.objects.get(name="Demo organisation")
other, _ = Organisation.objects.get_or_create(name="Other shop")
def order(name, cents=1250, status="open", paid=None, at=org, lines=None):
    with scoped(at):
        c = Customer.objects.filter(name=name).first() or Customer.objects.create(name=name)
        ref = f"pay_{os.urandom(8).hex()}"
        Payment.objects.create(ref=ref, amount_cents=cents, status="paid" if paid else "pending")
        o = Order.objects.create(customer=c, status=status, total_cents=cents, payment_ref=ref)
        OrderLine.objects.create(order=o, product=lines or "Bread", quantity=1, unit_cents=cents)
        return o.pk
def payment(pk):
    with scoped(org):
        p = Payment.objects.get(ref=Order.objects.get(pk=pk).payment_ref)
        return {"status": p.status, "refunded": p.refunded_cents}
def orders_of(name):
    with scoped(org):
        return [{"id": o.pk, "total": o.total_cents, "slot": o.slot_id, "status": o.status, "lines": [[l.product, l.quantity, l.unit_cents] for l in o.lines.order_by("pk")]} for o in Order.objects.filter(customer__name=name).order_by("pk")]
out = None
`;

/** Runs Python on the browser tests' database; what it leaves in `out` comes back. */
export function db<T = unknown>(code: string): T {
  const text = execFileSync("uv", ["run", "python", "-"], {
    cwd: backend, env: browserTests().childEnv, encoding: "utf8", stdio: ["pipe", "pipe", "inherit"],
    input: `${HEAD}\n${code}\nprint("OUT:" + json.dumps(out))`, maxBuffer: 1e8,
  });
  return JSON.parse(text.slice(text.lastIndexOf("OUT:") + 4)) as T;
}

let n = 0;
const run = String(Date.now()).slice(-6);
export const who = (what = "Asha") => `${what} ${run}${String(n++).padStart(2, "0")}`;
export const euros = (text: string) => new RegExp(`€\\s?${text.replaceAll(".", "\\.")}(?!\\d)|(?<!\\d)${text.replaceAll(".", "\\.")}\\s?€`);

export class Person {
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
  async headers() { return { "X-CSRFToken": (await this.page.context().cookies()).find((c) => c.name === "csrftoken")?.value ?? "" }; }
  async open(path: string) { await this.page.goto(path); await expect(this.page.getByRole("heading", { level: 1 }).first()).toBeVisible(); }
  /** Through the menu, without loading the app again. */
  async menu(label: string) {
    const link = this.page.getByRole("link", { name: label, exact: true }).filter({ visible: true });
    if ((await link.count()) === 0) await this.page.getByRole("button", { name: /menu/i }).first().click();
    await link.first().click();
  }
  button(name: string | RegExp) { return this.page.getByRole("button", { name }).filter({ visible: true }); }
  get main() { return this.page.locator("main").first(); }
  /** Something said on the screen, in a place a screen reader hears or beside a box. */
  get says() { return this.page.locator("[role=alert], [role=status], [aria-live], [id$=-error]").filter({ hasText: /\S/ }).filter({ visible: true }).first(); }
}
export const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
/** What the browser does by itself when somebody comes back to the tab: every open query asks again. */
export const comeBack = (page: Page) => page.evaluate(() => { document.dispatchEvent(new Event("visibilitychange", { bubbles: true })); });
