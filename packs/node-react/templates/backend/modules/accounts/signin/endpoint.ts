/** Signing in and out, and who is signed in. The browser holds only cookies: the session's, which the page's scripts
 * can't read, and the token that every change sends back in a header. */
import { isIP } from "node:net";

import type { FastifyRequest } from "fastify";

import { settings } from "#config/env.ts";
import type { Routes } from "#modules/core/api.ts";

import { currentUser } from "../api.ts";
import { checkCsrf, cookieOptions, CSRF_COOKIE, newCsrfToken, SESSION_COOKIE } from "../guard.ts";
import { type Role, roleScreens } from "../roles.ts";
import { SESSION_DAYS, signIn, signOut, userOf } from "../sessions.ts";
import { Login, Me } from "./schemas.ts";

/** Whose address a sign-in counts under. Without the right one everybody would share the proxy's, and one visitor's wrong
 * tries would lock all others out. */
export function callerAddress(request: Pick<FastifyRequest, "headers" | "ip">, header = settings.clientIpHeader): string {
  const said = header ? request.headers[header] : undefined;
  return oneVisitor((typeof said === "string" && said.trim()) || request.ip);
}

/** An address without its port. A home has a whole /64 of IPv6 addresses, so those are one visitor. */
function oneVisitor(address: string): string {
  const bare = address.replace(/^\[(.*)\](:\d+)?$/, "$1").replace(/^([\d.]+):\d+$/, "$1");
  if (isIP(bare) !== 6) return bare;
  const [head = "", tail = ""] = bare.replace(/%.*/, "").toLowerCase().split("::");
  const [first, last] = [head, tail].map((part) => part.split(":").filter(Boolean));
  const zeros = Array.from({ length: Math.max(0, 8 - first!.length - last!.length) }, () => "0");
  return /\d+\.\d+\.\d+\.\d+$/.exec(bare)?.[0] ?? [...first!, ...zeros, ...last!].slice(0, 4).join(":");
}

/** /api/accounts */
export const routes: Routes = async (app) => {
  app.get(
    "/me",
    { schema: { operationId: "getMe", summary: "The signed-in user, their role and their screens", response: { 200: Me } } },
    async (request) => {
      const user = currentUser(request);
      const role = user.role as Role;
      return { id: user.id, role, screens: roleScreens[role] };
    },
  );
};

/** /_auth: what the sign-in screen calls. Anyone may, so each checks the page's token itself. */
export const signInRoutes: Routes = async (app) => {
  const open = { config: { open: true }, schema: { hide: true } };

  app.get("/config", open, async (request, reply) => {
    if (!request.cookies[CSRF_COOKIE]) reply.setCookie(CSRF_COOKIE, newCsrfToken(), cookieOptions);
    return {};
  });

  app.post("/auth/login", { ...open, schema: { hide: true, body: Login } }, async (request, reply) => {
    checkCsrf(request);
    if (await userOf(request.cookies[SESSION_COOKIE])) return reply.code(409).send({ detail: "You are already signed in." });
    const token = await signIn(request.body.email, request.body.password, callerAddress(request));
    if (!token) return reply.code(400).send({ detail: "That email and password don't match." });
    return reply
      .setCookie(SESSION_COOKIE, token, { ...cookieOptions, httpOnly: true, maxAge: SESSION_DAYS * 24 * 60 * 60 })
      .setCookie(CSRF_COOKIE, newCsrfToken(), cookieOptions)
      .send({});
  });

  app.get("/auth/session", open, async (request, reply) => {
    const user = await userOf(request.cookies[SESSION_COOKIE]);
    return reply.code(user ? 200 : 401).send({});
  });

  app.delete("/auth/session", open, async (request, reply) => {
    checkCsrf(request);
    const token = request.cookies[SESSION_COOKIE];
    if (token) await signOut(token);
    return reply.clearCookie(SESSION_COOKIE, cookieOptions).code(401).send({});
  });
};
