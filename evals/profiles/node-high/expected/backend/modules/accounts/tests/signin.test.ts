import { expect, test, vi } from "vitest";

import { buildApp } from "#config/app.ts";
import { createUser, ROLES, roleScreens } from "#modules/accounts/api.ts";
import { now, unscoped } from "#modules/core/api.ts";
import { client, clientAs } from "#tests/setup.ts";

import { hashPassword, isPassword } from "../passwords.ts";
import { signOut } from "../sessions.ts";
import { callerAddress } from "../signin/endpoint.ts";

const person = { email: "Someone@Example.test", password: "a-password-for-a-test" };
const add = () => unscoped("a test", (db) => createUser(db, { ...person, role: ROLES[0], organisationId: null }));
const signIn = (who: ReturnType<typeof client>, body: object = person) => who.post("/_auth/auth/login", body);

test("somebody signs in, is known, and signs out", async () => {
  await add();
  const browser = client();
  expect((await browser.get("/_auth/auth/session")).status).toBe(401);
  expect((await signIn(browser, { ...person, email: "someone@example.test " })).status).toBe(200);
  expect((await browser.get("/_auth/auth/session")).status).toBe(200);
  expect((await browser.get("/api/accounts/me")).body).toMatchObject({ role: ROLES[0], screens: roleScreens[ROLES[0]] });
  expect((await signIn(browser)).status).toBe(409);
  expect((await browser.delete("/_auth/auth/session")).status).toBe(401);
  expect((await browser.get("/api/accounts/me")).status).toBe(401);
});

test("an email signs in once", async () => {
  await add();
  await expect(add()).rejects.toMatchObject({ statusCode: 409 });
});

test("a wrong password and an unknown email get the same answer, and too many wait", async () => {
  await add();
  const detail = "That email and password don't match.";
  for (let n = 0; n < 5; n++)
    expect(await signIn(client(), { ...person, password: "wrong" })).toMatchObject({ status: 400, body: { detail } });
  expect(await signIn(client(), { email: "nobody@example.test", password: "wrong" })).toMatchObject({
    status: 400,
    body: { detail },
  });
  expect((await signIn(client())).status).toBe(429);
  vi.setSystemTime(now().getTime() + 6 * 60 * 1000);
  expect((await signIn(client())).status).toBe(200);
});

test("many tries at once don't outrun the limit", async () => {
  await add();
  const tries = Array.from({ length: 12 }, () => signIn(client(), { ...person, password: "wrong" }));
  const answers = (await Promise.all(tries)).map(({ status }) => status);
  expect(answers.filter((status) => status === 400)).toHaveLength(5);
  expect(answers.filter((status) => status === 429)).toHaveLength(7);
});

test("a page may end the sessions of who asks", async () => {
  const app = await buildApp(async (app) => void app.post("/out", () => signOut("a token").then(() => ({}))));
  const somebody = await clientAs(ROLES[0], null, app);
  expect((await somebody.post("/made/out")).status).toBe(200);
});

test("a session ends after two weeks", async () => {
  await add();
  const browser = client();
  await signIn(browser);
  vi.setSystemTime(now().getTime() + 15 * 24 * 60 * 60 * 1000);
  expect((await browser.get("/api/accounts/me")).status).toBe(401);
});

test("a password is kept as a hash of its own", async () => {
  const [one, two] = [await hashPassword(person.password), await hashPassword(person.password)];
  expect(one).not.toBe(two);
  expect(one).not.toContain(person.password);
  expect(await isPassword(person.password, one)).toBe(true);
  expect(await isPassword("another", one)).toBe(false);
  expect(await isPassword(person.password, undefined)).toBe(false);
  await expect(hashPassword("short")).rejects.toThrow("at least 10");
});

test.each([
  { header: "", said: "203.0.113.9", address: "10.0.0.1" }, // no header is named: anybody could have sent this one
  { header: "x-real-ip", said: "203.0.113.9", address: "203.0.113.9" },
  { header: "x-real-ip", said: undefined, address: "10.0.0.1" },
  { header: "x-real-ip", said: " ", address: "10.0.0.1" },
  { header: "x-real-ip", said: "203.0.113.9:5123", address: "203.0.113.9" },
  { header: "x-real-ip", said: "2001:DB8:1:2:3:4:5:6", address: "2001:db8:1:2" },
  { header: "x-real-ip", said: "[2001:db8:1:2::9]:443", address: "2001:db8:1:2" },
  { header: "x-real-ip", said: "2001:db8::9", address: "2001:db8:0:0" },
  { header: "x-real-ip", said: "::ffff:203.0.113.9", address: "203.0.113.9" },
  { header: "x-real-ip", said: "unknown", address: "unknown" },
])("the address a sign-in counts under, with the header $header saying $said", ({ header, said, address }) => {
  expect(callerAddress({ ip: "10.0.0.1", headers: { "x-real-ip": said } }, header)).toBe(address);
});
