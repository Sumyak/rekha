/** Who may call what. Every route is closed by default: one that says nothing needs a signed-in user with one of the
 * product's roles (401 without a session, 403 for anyone else). `config: requireScreen(...)` or `requireRole(...)`
 * narrows it. Only `config: { open: true }` opens a route to everyone, and the owner decides which may
 * (docs/decisions/README.md).
 *
 * While a route answers, only the signed-in user's organisation opens. `across: true` in its `config` lifts that, for a
 * page that is meant to read across organisations: `config: { ...requireScreen("earnings"), across: true }`. That is the
 * owner's to decide too.
 */
import { randomBytes, timingSafeEqual } from "node:crypto";

import type { FastifyInstance, FastifyRequest } from "fastify";

import { settings } from "#config/env.ts";
import { answerFor, Refused } from "#modules/core/api.ts";

import { type Role, ROLES } from "./roles.ts";
import { userOf } from "./sessions.ts";
import type { users } from "./tables.ts";

declare module "fastify" {
  interface FastifyContextConfig {
    roles?: readonly Role[];
    open?: boolean;
    across?: boolean;
  }
  interface FastifyInstance {
    /** Every route, and who may call it. */
    allRoutes: { method: string; url: string; open: boolean; roles: readonly Role[]; across?: string }[];
  }
  interface FastifyRequest {
    user: Omit<typeof users.$inferSelect, "passwordHash"> | null;
  }
}

export const SESSION_COOKIE = "session";
export const CSRF_COOKIE = "csrftoken";
const CSRF_HEADER = "x-csrftoken";
const CHANGES_NOTHING = ["GET", "HEAD", "OPTIONS"];

export const cookieOptions = { path: "/", sameSite: "lax", secure: settings.live } as const;
export const newCsrfToken = (): string => randomBytes(24).toString("base64url");

/** A request that changes something carries the page's own token, which another site can't read: 403 without it. */
export function checkCsrf(request: FastifyRequest): void {
  if (CHANGES_NOTHING.includes(request.method)) return;
  const cookie = Buffer.from(request.cookies[CSRF_COOKIE] ?? "");
  const header = Buffer.from(String(request.headers[CSRF_HEADER] ?? ""));
  if (!cookie.length || cookie.length !== header.length || !timingSafeEqual(cookie, header)) {
    throw new Refused(403, "This page is too old. Reload it and try again.");
  }
}

/** Close every route of `app` (config/app.ts calls it before the routes are added). */
export function guard(app: FastifyInstance): void {
  app.decorateRequest("user", null);
  app.decorate("allRoutes", []);
  app.addHook("onRoute", ({ method, url, config, schema }) => {
    const across = config?.across ? { across: schema?.operationId ?? "a route with no operationId" } : {};
    for (const each of [method].flat()) {
      app.allRoutes.push({ method: each, url, open: config?.open ?? false, roles: config?.roles ?? ROLES, ...across });
    }
  });
  app.addHook("onRequest", async (request) => {
    const { config } = request.routeOptions;
    if (config.open || request.is404) return;
    request.user = await userOf(request.cookies[SESSION_COOKIE]);
    if (!request.user) throw new Refused(401, "Sign in first.");
    if (!(config.roles ?? ROLES).some((role) => role === request.user?.role)) throw new Refused(403, "This role can't do that.");
    checkCsrf(request);
  });
  // Once the body is in: what reads it would lose whom the app is answering.
  app.addHook("preValidation", (request, _, done) => {
    if (!request.user) return done();
    const { organisationId } = request.user;
    answerFor({ organisationId, across: request.routeOptions.config.across ?? false }, done);
  });
}
