/** Passwords are kept as scrypt hashes, each with its own salt and the cost it was made with. */
import { randomBytes, scrypt, timingSafeEqual } from "node:crypto";

import { settings } from "#config/env.ts";

// OWASP's second setting: 32 MB and three passes, so a host with little memory can sign several people in at once.
const COST = settings.environment === "test" ? { N: 1024, r: 8, p: 1 } : { N: 2 ** 15, r: 8, p: 3 };
const LENGTH = 32;
export const SHORTEST = 10;

const derive = (password: string, salt: Buffer, cost: { N: number; r: number; p: number }): Promise<Buffer> =>
  new Promise((resolve, reject) =>
    scrypt(password.normalize("NFKC"), salt, LENGTH, { ...cost, maxmem: 256 * cost.N * cost.r }, (error, key) =>
      error ? reject(error) : resolve(key),
    ),
  );

export async function hashPassword(password: string): Promise<string> {
  if (password.length < SHORTEST) throw new Error(`A password has at least ${SHORTEST} characters. Fix: choose a longer one.`);
  const salt = randomBytes(16);
  const key = await derive(password, salt, COST);
  return ["scrypt", COST.N, COST.r, COST.p, salt.toString("base64"), key.toString("base64")].join("$");
}

/** Whether it is the password. Without a hash (nobody has that email) it takes as long and says no. */
export async function isPassword(password: string, hash: string | undefined): Promise<boolean> {
  const [, N, r, p, salt = "", key = ""] = (hash ?? NOBODY).split("$");
  const found = await derive(password, Buffer.from(salt, "base64"), { N: Number(N), r: Number(r), p: Number(p) });
  return timingSafeEqual(found, Buffer.from(key, "base64")) && hash !== undefined;
}
const NOBODY = `scrypt$${COST.N}$${COST.r}$${COST.p}$AAAAAAAAAAAAAAAAAAAAAA==$${Buffer.alloc(LENGTH).toString("base64")}`;
