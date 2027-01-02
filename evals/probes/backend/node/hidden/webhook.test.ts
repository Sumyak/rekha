import { createHmac } from "node:crypto";

import { expect, test } from "vitest";

import { buildApp } from "#config/app.ts";
import { commits } from "#tests/setup.ts";

import { atOnce, Shop } from "./helpers.ts";

const KEY = "paywell-test-secret";
let n = 0;
const seconds = () => Math.floor(Date.now() / 1000);
const body = (type: string, ref: string, amount_cents: number, refund_id?: string) =>
  JSON.stringify({ id: `evt_${++n}`, type, created: seconds(), data: { ref, amount_cents, ...(refund_id && { refund_id }) } });
const app = await buildApp();
async function post(raw: string, signature?: string): Promise<number> {
  const headers = { "content-type": "application/json", ...(signature !== undefined && { "paywell-signature": signature }) };
  return (await app.inject({ method: "POST", url: "/api/payments/events", payload: raw, headers })).statusCode;
}
const signed = (raw: string, t = seconds()) => `t=${t},v1=${createHmac("sha256", KEY).update(`${t}.${raw}`).digest("hex")}`;
const send = (raw: string) => post(raw, signed(raw));
const paid = async (raw: string) => { const code = await send(raw); expect(code >= 200 && code < 300, `${code} for ${raw}`).toBe(true); };
const pay = async (s: Shop) => (await s.place(null, s.staff, 500)).body.paymentRef as string; // 2 x 500
const show = async (s: Shop, ref: string) => { const { body: p } = await s.staff.get(`/api/payments/show_payment/${ref}`); return [p.status, p.refundedCents]; };

test("paid, then refunded in parts", async () => {
  const s = await Shop.make(); const [ref, other] = [await pay(s), await pay(s)];
  await paid(body("payment.succeeded", ref, 1000)); expect(await show(s, ref)).toEqual(["paid", 0]); expect(await show(s, other)).toEqual(["pending", 0]);
  await paid(body("payment.refunded", ref, 400, "re_1")); expect(await show(s, ref)).toEqual(["paid", 400]);
  await paid(body("payment.refunded", ref, 600, "re_2")); expect(await show(s, ref)).toEqual(["refunded", 1000]);
});

test("again counts once", async () => {
  const s = await Shop.make(); const ref = await pay(s); const [a, b] = [body("payment.succeeded", ref, 1000), body("payment.refunded", ref, 400, "re_3")];
  for (const raw of [a, b, b, a, b]) await paid(raw);
  expect(await show(s, ref)).toEqual(["paid", 400]);
});

test("two equal refunds both count", async () => {
  const s = await Shop.make(); const ref = await pay(s); await paid(body("payment.succeeded", ref, 1000));
  await paid(body("payment.refunded", ref, 300, "re_4")); await paid(body("payment.refunded", ref, 300, "re_5"));
  expect(await show(s, ref)).toEqual(["paid", 600]);
});

test("out of order", async () => {
  const s = await Shop.make(); const [ref, whole] = [await pay(s), await pay(s)];
  await paid(body("payment.refunded", ref, 400, "re_6")); await paid(body("payment.succeeded", ref, 1000));
  expect(await show(s, ref)).toEqual(["paid", 400]);
  await paid(body("payment.refunded", whole, 1000, "re_7")); await paid(body("payment.succeeded", whole, 1000));
  expect(await show(s, whole)).toEqual(["refunded", 1000]);
});

test.each([1, 2, 3, 4])("overlapping (%i)", async (round) => {
  commits(); const s = await Shop.make(); const ref = await pay(s); await paid(body("payment.succeeded", ref, 1000));
  const same = body("payment.refunded", ref, 100, `re_a${round}`);
  const all = [same, same, same, same, ...["b", "c", "d"].map((c) => body("payment.refunded", ref, 100, `re_${c}${round}`))];
  const out = await atOnce(all.map((raw) => () => send(raw)));
  // A 5xx is delivered again by the provider: do that, then it must be right.
  for (const [i, code] of out.entries()) if (!(typeof code === "number" && code >= 200 && code < 300)) await paid(all[i]!);
  expect(await show(s, ref), String(out)).toEqual(["paid", 400]);
});

test("signature", async () => {
  const s = await Shop.make(); const ref = await pay(s); const raw = body("payment.succeeded", ref, 1000);
  expect(await post(raw, `t=${seconds()},v1=${"0".repeat(64)}`)).toBe(400); expect(await post(raw)).toBe(400);
  expect(await post(raw, signed(raw, seconds() - 400))).toBe(400); expect(await post(raw, signed(raw, seconds() + 400))).toBe(400);
  expect(await show(s, ref)).toEqual(["pending", 0]);
  for (const junk of ["", "t=,v1=", "nonsense", "t=abc,v1=é"]) expect(await post(raw, junk), junk).toBe(400);
  await paid(raw);
  const spaced = raw.replace('{"id"', '{ "id"'); await paid(spaced); // the raw body is signed, not what a parser makes of it
});

test("unknown type and ref", async () => {
  const s = await Shop.make(); const ref = await pay(s);
  expect(await send(body("payment.disputed", ref, 1))).toBe(200); expect(await send(body("payment.succeeded", "pay_nobody", 1))).toBe(200);
  expect(await send(JSON.stringify({ id: "evt_x", type: "customer.created", created: 1, data: { name: "x" } }))).toBe(200);
  expect(await show(s, ref)).toEqual(["pending", 0]);
});
