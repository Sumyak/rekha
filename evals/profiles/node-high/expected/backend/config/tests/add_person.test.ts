/** How the first login, and every later one, is made on the live site. */
import { expect, test } from "vitest";

import { addPerson } from "#config/add_person.ts";
import { ROLES } from "#modules/accounts/api.ts";
import { client } from "#tests/setup.ts";

const email = "First@Example.test";
const words = ["--email", email, "--role", ROLES[0], "--organisation", "Corner"];
const first = [...words, "--new-organisation"];
const signIn = async (password: string) => {
  const browser = client();
  const { status } = await browser.post("/_auth/auth/login", { email, password });
  return { browser, status };
};

test("the first person can sign in, and a new password signs them out", async () => {
  const old = await addPerson(first);
  const { browser, status } = await signIn(old);
  expect(status).toBe(200);
  const password = await addPerson(["--email", email, "--new-password"]);
  expect((await browser.get("/api/accounts/me")).status).toBe(401);
  expect((await signIn(old)).status).toBe(400);
  expect((await signIn(password)).status).toBe(200);
});

test("another person joins the same organisation, which isn't made twice", async () => {
  await addPerson(first);
  await addPerson(["--email", "second@example.test", ...words.slice(2)]);
  await expect(addPerson(["--email", "third@example.test", ...first.slice(2)])).rejects.toThrow("already");
});

test("what is wrong is said, and makes nothing", async () => {
  await expect(addPerson(["--email", email, "--new-password"])).rejects.toThrow("Nobody signs in");
  await expect(addPerson(["--email", email])).rejects.toThrow("Which role");
  await expect(addPerson(["--email", "somebody", ...first.slice(2)])).rejects.toThrow("email address");
  await expect(addPerson(words)).rejects.toThrow("no organisation of that name");
  await expect(addPerson(["--email", email, "--role", ROLES[0]])).rejects.toThrow("Which organisation");
  await addPerson(first);
  await expect(addPerson(words)).rejects.toThrow("already signs in");
});
