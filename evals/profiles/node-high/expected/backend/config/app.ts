/** The API: one Fastify app, and every feature's routes added here by name. */
import cookie from "@fastify/cookie";
import helmet from "@fastify/helmet";
import multipart from "@fastify/multipart";
import files from "@fastify/static";
import swagger from "@fastify/swagger";
import Fastify, {
  type FastifyBaseLogger,
  type FastifyError,
  type FastifyInstance,
  type FastifyReply,
  LogController,
} from "fastify";
import {
  hasZodFastifySchemaValidationErrors,
  jsonSchemaTransform,
  jsonSchemaTransformObject,
  serializerCompiler,
  validatorCompiler,
} from "fastify-type-provider-zod";
import { z } from "zod";

import { settings } from "#config/env.ts";
import { isReleased } from "#config/migrate.ts";
import { loadModules } from "#config/modules.ts";
import { guard } from "#modules/accounts/api.ts";
import { routes as accounts, signInRoutes } from "#modules/accounts/signin/endpoint.ts";
import { log, type Routes } from "#modules/core/api.ts";
import { databaseAnswers } from "#modules/core/db.ts";
import { troubleWithJobs } from "#modules/core/jobs.ts";
import { routes as placeOrder } from "#modules/orders/place_order/endpoint.ts";

const Health = z.object({ status: z.string() }).meta({ id: "Health" });

type Described = ReturnType<typeof jsonSchemaTransformObject>;
/** The API's description without the shapes no route uses: each Zod schema with an id comes twice, as what goes in and
 * as what comes out. */
function onlyUsed(given: Described): Described {
  const api = given as { paths?: object; components?: { schemas?: Record<string, object> } };
  const all = api.components?.schemas ?? {};
  const used = new Set<string>();
  const look = (at: unknown) => {
    for (const [, name] of JSON.stringify(at ?? {}).matchAll(/"#\/components\/schemas\/([^"]+)"/g)) {
      if (used.has(name!)) continue;
      used.add(name!);
      look(all[name!]);
    }
  };
  look(api.paths);
  const schemas = Object.fromEntries(Object.entries(all).filter(([name]) => used.has(name)));
  return { ...given, components: { ...api.components, schemas } };
}

/** Whether Postgres refused a text with a NUL character in it, or a json with half a character (a lone surrogate), which
 * only a broken or hostile caller sends. */
function holdsNul(error: Error): boolean {
  const first = (error.cause ?? error) as { code?: unknown; detail?: unknown };
  const half = first.code === "22P02" && String(first.detail).includes("surrogate");
  return half || first.code === "22021" || first.code === "22P05"; // in a text, in a json
}

/** The app, with every route. A test may give it routes of its own (`more`, under /made). */
export async function buildApp(more?: Routes): Promise<FastifyInstance> {
  await loadModules();
  const logger: FastifyBaseLogger = log;
  const app: FastifyInstance = Fastify({
    loggerInstance: logger,
    logController: new LogController({ disableRequestLogging: true }), // the line below, without what an address holds,
    trustProxy: (_, hop) => settings.live && hop < settings.proxyCount, // the host's own; whoever is before can't be believed
    bodyLimit: 1024 ** 2,
    forceCloseConnections: "idle",
  });
  app.setValidatorCompiler(validatorCompiler);
  app.setSerializerCompiler(serializerCompiler);

  await app.register(helmet, { contentSecurityPolicy: { directives: { "style-src": ["'self'", "'unsafe-inline'"] } } });
  await app.register(cookie);
  await app.register(multipart, { limits: { fileSize: settings.fileMaxBytes, files: 5 } });
  await app.register(swagger, {
    openapi: { openapi: "3.1.0", info: { title: "API", version: "1" } },
    transform: jsonSchemaTransform,
    transformObject: (given) => onlyUsed(jsonSchemaTransformObject(given)),
  });

  // The live site is HTTPS only: the host's proxy says how a request came. Health checks may come from inside, without.
  if (settings.live)
    app.addHook("onRequest", async (request, reply) => {
      if (request.protocol !== "https" && !request.url.startsWith("/api/health"))
        return reply.code(308).header("location", `https://${request.host}${request.url}`).send(); // the same address
    });

  app.setErrorHandler((error: FastifyError, request, reply) => {
    if (hasZodFastifySchemaValidationErrors(error)) {
      const wrong = error.validation.map(
        (each) => `${each.instancePath.slice(1).replaceAll("/", ".") || error.validationContext}: ${each.message}`,
      );
      return reply.code(422).send({ detail: wrong.join("; ") });
    }
    if (holdsNul(error)) return reply.code(422).send({ detail: "The text holds a character that can't be kept." });
    const status = error.statusCode ?? 500;
    if (status < 500) return reply.code(status).send({ detail: error.message });
    request.log.error({ err: error, route: request.routeOptions.url }, "A request failed");
    return reply.code(500).send({ detail: "Something went wrong on our side." });
  });

  app.addHook("onResponse", async (request, reply) => {
    const { method, routeOptions } = request;
    log.info(
      { method, route: routeOptions.url ?? "none", status: reply.statusCode, ms: Math.round(reply.elapsedTime) },
      "Answered",
    );
  });

  guard(app);

  // For the host and for an uptime checker (docs/deploy.md): anyone may ask, so the answer is no more than a word.
  const up = { 200: Health, 503: Health };
  app.get(
    "/api/health",
    { config: { open: true }, schema: { operationId: "getHealth", tags: ["health"], response: up } },
    async (_, reply) => {
      if (!(await databaseAnswers())) return reply.code(503).send({ status: "no database" });
      if (settings.environment === "local") return { status: "ok" }; // where the browser tests start the app first
      return (await isReleased()) ? { status: "ok" } : reply.code(503).send({ status: "the release step has not run" });
    },
  );
  // Are background jobs being done? The app itself looks fine when its worker is dead.
  app.get(
    "/api/health/jobs",
    { config: { open: true }, schema: { operationId: "getJobsHealth", tags: ["health"], response: up } },
    async (_, reply) => {
      const trouble = await troubleWithJobs();
      return trouble ? reply.code(503).send({ status: trouble }) : { status: "ok" };
    },
  );
  if (settings.apiDocs)
    app.get("/api/openapi.json", { config: { open: true }, schema: { hide: true } }, async () => app.swagger());

  await app.register(signInRoutes, { prefix: "/_auth" });
  await app.register(accounts, { prefix: "/api/accounts" });
  // routes:begin (`make new-feature` adds one line here)
  await app.register(placeOrder, { prefix: "/api/orders/place_order" });
  // routes:end
  if (more) await app.register(more, { prefix: "/made" });

  // The live site's server also gives out the built frontend; an address it doesn't know is a screen's.
  if (settings.live) {
    const root = new URL("../../frontend/dist", import.meta.url).pathname;
    await app.register(files, { root, serve: false });
    await app.register(async (web) => {
      web.addHook("onRoute", (route) => void (route.config = { ...route.config, open: true }));
      // Those files are named by what is in them, so a browser may keep one for good.
      const setHeaders = (reply: FastifyReply, path: string) =>
        void (path.includes("/dist/assets/") && reply.header("cache-control", "public, max-age=31536000, immutable"));
      await web.register(files, { root, prefix: "/", wildcard: false, decorateReply: false, setHeaders });
    });
  }
  app.setNotFoundHandler((request, reply) => {
    const screen = settings.live && request.method === "GET" && !/^\/(api|_auth|assets)\//.test(request.url);
    return screen
      ? reply.header("cache-control", "no-cache").sendFile("index.html")
      : reply.code(404).send({ detail: "There is nothing here." });
  });
  await app.ready();
  return app;
}
